"""Create and lock the users' Unix accounts in the site's LDAP directory (OpenLDAP or
389 Directory Server).

The eight compute nodes resolve users through their LDAP client (sssd or nslcd), so an
account created here has the same name, UID and GID on every node. Each account is:

* ``uid=<name>,<users_dn>``: objectClass inetOrgPerson + posixAccount + shadowAccount,
  with no password (people sign in through the platform; SSH access, if any, is the
  administrators' decision);
* ``cn=<name>,<groups_dn>``: the user-private posixGroup (gidNumber = the account's
  gidNumber);
* a ``memberUid`` of the lab group (``cn=<lab_group>,<groups_dn>``), which the sudoers
  rule for BatchSpawner and the lab's Slurm QOS are tied to.

The bind identity is the one service account the administrators created. Its ACLs should
allow writing only the users and groups subtrees (docs/project
overview/lab-operations.md). Its password is never logged or returned.

FreeIPA and Active Directory manage POSIX attributes through their own APIs. This module
refuses to run against them, and they need a different backend.

Numbers are **not** chosen here: the caller (backend/apps/labhub/hpc_accounts.py)
reserves them atomically and asks :meth:`AccountDirectory.number_in_use` whether the
directory already uses them.
"""

from __future__ import annotations

import re
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

POSIX_NAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
# Names that must never be given to a person, whatever the directory says.
RESERVED_NAMES = frozenset(
    {
        "root",
        "daemon",
        "bin",
        "sys",
        "sync",
        "games",
        "man",
        "lp",
        "mail",
        "news",
        "uucp",
        "proxy",
        "www-data",
        "backup",
        "list",
        "irc",
        "gnats",
        "nobody",
        "nogroup",
        "systemd-network",
        "systemd-resolve",
        "messagebus",
        "syslog",
        "sshd",
        "ubuntu",
        "admin",
        "administrator",
        "sudo",
        "wheel",
        "adm",
        "staff",
        "users",
        "slurm",
        "munge",
        "mysql",
        "postgres",
        "mongodb",
        "nginx",
        "ldap",
        "openldap",
        "sssd",
        "nslcd",
        "jupyterhub",
        "jupyter",
        "mpplatform",
        "mpp-lab",
        "test",
        "guest",
        "operator",
        "ftp",
        "docker",
        "lxd",
    }
)
LOCK_STYLES = ("shadow", "nsaccountlock", "shell")


def is_valid_unix_name(name: str) -> bool:
    return bool(POSIX_NAME.match(name or "")) and name not in RESERVED_NAMES


class DirectoryError(RuntimeError):
    """The directory refused or could not be reached. The message is safe to show to
    administrators."""


@dataclass(frozen=True)
class LdapSettings:
    uri: str = ""
    bind_dn: str = ""
    bind_password: str = field(default="", repr=False)
    users_dn: str = ""
    groups_dn: str = ""
    lab_group: str = "mpp-lab"
    home_template: str = "/home/{username}"
    login_shell: str = "/bin/bash"
    locked_shell: str = "/usr/sbin/nologin"
    lock_style: str = (
        # shadow (OpenLDAP) | nsaccountlock (389-DS) | shell (login shell only)
        "shadow"
    )
    ca_file: str = ""
    start_tls: bool = True
    timeout: int = 10
    reserved_names: frozenset = frozenset()

    @property
    def configured(self) -> bool:
        return bool(self.uri and self.bind_dn and self.users_dn and self.groups_dn)

    def home_for(self, username: str) -> str:
        return self.home_template.format(username=username)


@dataclass(frozen=True)
class PosixAccount:
    username: str
    uid: int
    gid: int
    home: str
    shell: str
    full_name: str
    locked: bool
    groups: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "username": self.username,
            "uid": self.uid,
            "gid": self.gid,
            "home": self.home,
            "shell": self.shell,
            "full_name": self.full_name,
            "locked": self.locked,
            "groups": list(self.groups),
        }


def _first(entry, attr: str, default=None):
    value = entry.get(attr)
    if isinstance(value, (list, tuple)):
        return value[0] if value else default
    return default if value is None else value


class AccountDirectory:
    """Small, explicit LDAP client. ``connect`` may be injected (tests use ldap3's
    MOCK_SYNC strategy)."""

    def __init__(self, cfg: LdapSettings, connect: Callable[[], object] | None = None):
        self.cfg = cfg
        self._inject = connect
        if cfg.lock_style not in LOCK_STYLES:
            raise ValueError(f"lock_style must be one of {', '.join(LOCK_STYLES)}")

    # --- connection -------------------------------------------------------------------
    def _connect(self):
        if not self.cfg.configured:
            raise DirectoryError("The account directory (LDAP) is not configured.")
        # imported lazily: the backend starts without LDAP
        from ldap3 import (
            Connection,
            Server,
            Tls,
        )

        secure = self.cfg.uri.lower().startswith("ldaps://")
        tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=self.cfg.ca_file or None)
        server = Server(
            self.cfg.uri, use_ssl=secure, tls=tls, connect_timeout=self.cfg.timeout
        )
        conn = Connection(
            server,
            user=self.cfg.bind_dn,
            password=self.cfg.bind_password,
            receive_timeout=self.cfg.timeout,
            raise_exceptions=False,
            read_only=False,
        )
        try:
            if not conn.open():
                raise DirectoryError("The account directory is not reachable.")
            if not secure and self.cfg.start_tls and not conn.start_tls():
                raise DirectoryError("STARTTLS with the account directory failed.")
            if not conn.bind():
                raise DirectoryError(
                    "The service account could not sign in to the account directory."
                )
        except DirectoryError:
            conn.unbind()
            raise
        # ldap3 raises many types; never leak the bind password
        except Exception as exc:  # noqa: BLE001
            raise DirectoryError(
                f"The account directory is not reachable ({type(exc).__name__})."
            ) from None
        return conn

    @contextmanager
    def _session(self) -> Iterator[object]:
        if self._inject is not None:
            yield self._inject()
            return
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.unbind()

    @staticmethod
    def _check(conn, ok: bool, what: str) -> None:
        if not ok:
            result = getattr(conn, "result", None) or {}
            raise DirectoryError(
                f"{what} failed: {result.get('description', 'error')} "
                f"{result.get('message', '')}".strip()
            )

    def _dn_user(self, username: str) -> str:
        from ldap3.utils.dn import escape_rdn

        return f"uid={escape_rdn(username)},{self.cfg.users_dn}"

    def _dn_group(self, name: str) -> str:
        from ldap3.utils.dn import escape_rdn

        return f"cn={escape_rdn(name)},{self.cfg.groups_dn}"

    @staticmethod
    def _f(value) -> str:
        from ldap3.utils.conv import escape_filter_chars

        return escape_filter_chars(str(value))

    def _search(self, conn, base: str, flt: str, attrs: list[str]) -> list[dict]:
        from ldap3 import SUBTREE

        ok = conn.search(
            base, flt, search_scope=SUBTREE, attributes=attrs, size_limit=50
        )
        if not ok:
            description = (getattr(conn, "result", None) or {}).get("description")
            if description in ("success", "noSuchObject", None):
                return []
            self._check(conn, False, "Directory search")
        return [
            {"dn": e["dn"], **e["attributes"]}
            for e in conn.response or []
            if e.get("type", "searchResEntry") == "searchResEntry" and "dn" in e
        ]

    # --- queries ----------------------------------------------------------------------
    def name_in_use(self, name: str) -> bool:
        """True when a user or a group with this name exists anywhere under the two
        subtrees."""
        with self._session() as conn:
            if self._search(conn, self.cfg.users_dn, f"(uid={self._f(name)})", ["uid"]):
                return True
            return bool(
                self._search(conn, self.cfg.groups_dn, f"(cn={self._f(name)})", ["cn"])
            )

    def number_in_use(self, number: int) -> bool:
        """True when ``number`` is any account's uidNumber or gidNumber, or any
        group's gidNumber."""
        n = int(number)
        with self._session() as conn:
            if self._search(
                conn, self.cfg.users_dn, f"(|(uidNumber={n})(gidNumber={n}))", ["uid"]
            ):
                return True
            return bool(
                self._search(conn, self.cfg.groups_dn, f"(gidNumber={n})", ["cn"])
            )

    def get(self, username: str) -> PosixAccount | None:
        with self._session() as conn:
            found = self._search(
                conn,
                self.cfg.users_dn,
                f"(&(objectClass=posixAccount)(uid={self._f(username)}))",
                [
                    "uid",
                    "uidNumber",
                    "gidNumber",
                    "homeDirectory",
                    "loginShell",
                    "cn",
                    "shadowExpire",
                    "nsAccountLock",
                ],
            )
            if not found:
                return None
            e = found[0]
            groups = self._search(
                conn,
                self.cfg.groups_dn,
                f"(&(objectClass=posixGroup)(memberUid={self._f(username)}))",
                ["cn"],
            )
        shell = str(_first(e, "loginShell", ""))
        locked = (
            shell == self.cfg.locked_shell
            or str(_first(e, "shadowExpire", "")) in ("0", "1")
            or str(_first(e, "nsAccountLock", "")).upper() == "TRUE"
        )
        return PosixAccount(
            username=str(_first(e, "uid", username)),
            uid=int(_first(e, "uidNumber", -1)),
            gid=int(_first(e, "gidNumber", -1)),
            home=str(_first(e, "homeDirectory", "")),
            shell=shell,
            full_name=str(_first(e, "cn", "")),
            locked=locked,
            groups=tuple(sorted(str(_first(g, "cn", "")) for g in groups)),
        )

    # --- changes ----------------------------------------------------------------------
    def plan_create(
        self, username: str, uid: int, gid: int, full_name: str
    ) -> list[dict]:
        """The entries :meth:`create` would write (for dry runs and the audit log)."""
        home = self.cfg.home_for(username)
        cn = (full_name or username).strip()[:128] or username
        return [
            {
                "op": "add",
                "dn": self._dn_group(username),
                "attributes": {
                    "objectClass": ["top", "posixGroup"],
                    "cn": username,
                    "gidNumber": gid,
                },
            },
            {
                "op": "add",
                "dn": self._dn_user(username),
                "attributes": {
                    "objectClass": [
                        "top",
                        "inetOrgPerson",
                        "posixAccount",
                        "shadowAccount",
                    ],
                    "uid": username,
                    "cn": cn,
                    "sn": cn.split()[-1] if cn.split() else username,
                    "uidNumber": uid,
                    "gidNumber": gid,
                    "homeDirectory": home,
                    "loginShell": self.cfg.login_shell,
                },
            },
            {
                "op": "modify",
                "dn": self._dn_group(self.cfg.lab_group),
                "add": {"memberUid": username},
            },
        ]

    def create(self, username: str, uid: int, gid: int, full_name: str) -> PosixAccount:
        if not is_valid_unix_name(username) or username in self.cfg.reserved_names:
            raise DirectoryError(f"{username!r} is not an allowed Unix user name.")
        from ldap3 import MODIFY_ADD

        group, user, lab = self.plan_create(username, uid, gid, full_name)
        with self._session() as conn:
            self._check(
                conn,
                conn.add(group["dn"], attributes=group["attributes"]),
                "Creating the user's group",
            )
            try:
                self._check(
                    conn,
                    conn.add(user["dn"], attributes=user["attributes"]),
                    "Creating the account",
                )
            except DirectoryError:
                # roll back: no half-created account stays behind
                conn.delete(group["dn"])
                raise
            ok = conn.modify(lab["dn"], {"memberUid": [(MODIFY_ADD, [username])]})
            if (
                not ok
                and (conn.result or {}).get("description") != "attributeOrValueExists"
            ):
                conn.delete(user["dn"])
                conn.delete(group["dn"])
                self._check(
                    conn, False, f"Adding the account to the {self.cfg.lab_group} group"
                )
        account = self.get(username)
        if account is None:
            raise DirectoryError("The account was created but cannot be read back.")
        return account

    def add_to_group(self, username: str, group: str) -> None:
        from ldap3 import MODIFY_ADD

        with self._session() as conn:
            ok = conn.modify(
                self._dn_group(group), {"memberUid": [(MODIFY_ADD, [username])]}
            )
            if (
                not ok
                and (conn.result or {}).get("description") != "attributeOrValueExists"
            ):
                self._check(conn, False, f"Adding {username} to {group}")

    def set_locked(self, username: str, locked: bool) -> PosixAccount:
        """Lock (no login, no new jobs: the shell becomes nologin and the account
        expires) or unlock."""
        from ldap3 import MODIFY_DELETE, MODIFY_REPLACE

        current = self.get(username)
        if current is None:
            raise DirectoryError(
                f"The account {username!r} does not exist in the directory."
            )
        changes: dict = {
            "loginShell": [
                (
                    MODIFY_REPLACE,
                    [self.cfg.locked_shell if locked else self.cfg.login_shell],
                )
            ]
        }
        if self.cfg.lock_style == "shadow":
            changes["shadowExpire"] = (
                [(MODIFY_REPLACE, ["1"])] if locked else [(MODIFY_DELETE, [])]
            )
        elif self.cfg.lock_style == "nsaccountlock":
            changes["nsAccountLock"] = (
                [(MODIFY_REPLACE, ["TRUE"])] if locked else [(MODIFY_DELETE, [])]
            )
        with self._session() as conn:
            ok = conn.modify(self._dn_user(username), changes)
            if (
                not ok
                and (conn.result or {}).get("description") == "noSuchAttribute"
                and not locked
            ):
                ok = conn.modify(
                    self._dn_user(username), {"loginShell": changes["loginShell"]}
                )
            self._check(
                conn, ok, "Locking the account" if locked else "Unlocking the account"
            )
        return self.get(username)  # type: ignore[return-value]
