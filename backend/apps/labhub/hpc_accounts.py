"""Personal Unix accounts, created by the platform in LDAP (one per platform user, same
UID/GID on every node).

Lifecycle (administrators only):

* **create**: the Unix name is the platform user name when it is a valid POSIX name that
  nobody uses, otherwise the administrator chooses one. The number comes from the
  reserved range ``LAB_LDAP_UID_MIN..MAX``. It must be free in LDAP, and it is reserved
  atomically in MongoDB (unique indexes on user, name and number), so two concurrent
  requests can never get the same one. UID = GID (user-private group). Numbers and names
  are never reused.
* **lock / unlock**: no login and no new jobs (login shell nologin + account expiry).
  Disabling a platform user locks the account automatically (``LAB_LOCK_ON_DISABLE``)
  and revokes the user's JupyterLab tokens.
* Accounts are **never deleted** by the platform: home directories and results stay with
  their owner.

A dry run reports the entries that would be written, without writing anything. Home
directories are not created by LDAP. ``hpc/admin/mpp-mkhome`` does that, run by the
administrators or through the single sudoers rule documented in docs/project
overview/lab-operations.md.
"""

from __future__ import annotations

import logging

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.apps.administration.audit import AuditLog
from backend.apps.labhub import config, tokens
from backend.apps.users.domain import AppUser
from backend.apps.users.repository import UserRepository
from backend.common.db import collection
from backend.common.exceptions import AppError, NotFound
from backend.common.timeutils import iso, utc_now
from backend.integrations.ldap import DirectoryError, is_valid_unix_name
from backend.integrations.mongodb.collections import LAB_HPC_ACCOUNTS

logger = logging.getLogger(__name__)
MAX_PROBES = 2000
ACTIVE, PENDING, FAILED, LOCKED = "active", "pending", "failed", "locked"


class AccountConflict(AppError):
    status_code = 409
    default_code = "hpc_account_conflict"


class InvalidUnixName(AppError):
    status_code = 400
    default_code = "invalid_unix_name"


class DirectoryUnavailable(AppError):
    status_code = 503
    default_code = "directory_unavailable"


def _col():
    return collection(LAB_HPC_ACCOUNTS)


def public(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    return {
        "unix_username": doc["unix_username"],
        "uid": doc["uid"],
        "gid": doc["gid"],
        "home": doc.get("home"),
        "state": doc["state"],
        "error": doc.get("error"),
        "created_at": iso(doc.get("created_at")),
        "updated_at": iso(doc.get("updated_at")),
        "locked_reason": doc.get("locked_reason"),
    }


def get(user_id: str) -> dict | None:
    return _col().find_one({"user_id": user_id})


def get_by_unix_name(unix_username: str) -> dict | None:
    return _col().find_one({"unix_username": unix_username})


def status(user_id: str) -> dict:
    return {
        "configured": (
            config.accounts_configured() or config._directory_override is not None
        ),
        "account": public(get(user_id)),
    }


def _user(user_id: str) -> AppUser:
    user = UserRepository().get_by_id(user_id)
    if user is None:
        raise NotFound("User not found.")
    return user


def suggested_name(user: AppUser) -> str:
    name = user.username.strip().lower()
    return name if is_valid_unix_name(name) else ""


def _validate_name(name: str, user_id: str, directory) -> None:
    reserved = config.ldap_settings().reserved_names
    if not is_valid_unix_name(name) or name in reserved:
        raise InvalidUnixName(
            f"{name!r} cannot be used: use 1-32 lower-case letters, digits, '_' or '-',"
            " starting with a letter or '_', and not a system name."
        )
    other = _col().find_one({"unix_username": name})
    if other is not None and other["user_id"] != user_id:
        raise AccountConflict(
            f"The Unix name {name!r} already belongs to another platform user."
        )
    if other is None and directory.name_in_use(name):
        raise AccountConflict(
            f"The Unix name {name!r} already exists in the directory; choose another"
            " one."
        )


def _next_candidate(start: int) -> int:
    low, _ = config.uid_range()
    last = _col().find_one({}, sort=[("uid", -1)], projection={"uid": 1})
    return max(low, start, (last["uid"] + 1) if last else low)


def _reserve(user: AppUser, name: str, directory, actor: AppUser) -> dict:
    """Insert the pending record with the first number free in both MongoDB and LDAP."""
    low, high = config.uid_range()
    candidate = _next_candidate(low)
    for _ in range(MAX_PROBES):
        if candidate > high:
            raise AccountConflict(
                "The UID range for platform accounts is exhausted; ask the"
                " administrators to extend LAB_LDAP_UID_MAX."
            )
        if directory.number_in_use(candidate):
            candidate += 1
            continue
        doc = {
            "user_id": user.id,
            "unix_username": name,
            "uid": candidate,
            "gid": candidate,
            "home": config.ldap_settings().home_for(name),
            "state": PENDING,
            "error": None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "created_by": actor.id,
        }
        try:
            _col().insert_one(doc)
            return doc
        except DuplicateKeyError as exc:
            text = str(exc)
            if "user_id" in text:
                raise AccountConflict("This user already has a Unix account.") from None
            if "unix_username" in text:
                raise AccountConflict(
                    f"The Unix name {name!r} was just taken; choose another one."
                ) from None
            candidate = _next_candidate(candidate + 1)
    raise AccountConflict("No free UID found in the configured range.")


def create(
    user_id: str,
    *,
    actor: AppUser,
    unix_username: str | None = None,
    dry_run: bool = False,
    ip: str | None = None,
) -> dict:
    user = _user(user_id)
    if not user.is_active:
        raise AccountConflict("Enable the platform account first.")
    existing = get(user_id)
    if existing is not None and existing["state"] in (ACTIVE, LOCKED):
        raise AccountConflict("This user already has a Unix account.")
    name = (existing or {}).get("unix_username") or (
        unix_username or suggested_name(user)
    ).strip().lower()
    if not name:
        raise InvalidUnixName(
            f"{user.username!r} is not a valid Unix name; choose one for this user."
        )
    directory = config.directory()
    try:
        _validate_name(name, user.id, directory)
        if dry_run:
            uid = existing["uid"] if existing else _next_free_dry(directory)
            return {
                "dry_run": True,
                "unix_username": name,
                "uid": uid,
                "gid": uid,
                "entries": directory.plan_create(name, uid, uid, user.full_name),
            }
        doc = existing or _reserve(user, name, directory, actor)
        account = directory.create(name, doc["uid"], doc["gid"], user.full_name)
    except DirectoryError as exc:
        if not dry_run and (existing or get(user_id)):
            _col().update_one(
                {"user_id": user.id},
                {"$set": {"state": FAILED, "error": str(exc), "updated_at": utc_now()}},
            )
        AuditLog().record(
            "hpc_account.failed",
            actor_id=actor.id,
            target_type="user",
            target_id=user.id,
            details={
                "username": user.username,
                "unix_username": name,
                "error": str(exc),
            },
            ip=ip,
        )
        raise DirectoryUnavailable(str(exc)) from None
    doc = _col().find_one_and_update(
        {"user_id": user.id},
        {
            "$set": {
                "state": ACTIVE,
                "error": None,
                "home": account.home,
                "updated_at": utc_now(),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    AuditLog().record(
        "hpc_account.created",
        actor_id=actor.id,
        target_type="user",
        target_id=user.id,
        details={
            "username": user.username,
            "unix_username": name,
            "uid": doc["uid"],
            "gid": doc["gid"],
            "groups": list(account.groups),
        },
        ip=ip,
    )
    return {"dry_run": False, "account": public(doc)}


def _next_free_dry(directory) -> int:
    low, high = config.uid_range()
    candidate = _next_candidate(low)
    for _ in range(MAX_PROBES):
        if candidate > high:
            break
        if not directory.number_in_use(candidate) and not _col().find_one(
            {"uid": candidate}
        ):
            return candidate
        candidate += 1
    raise AccountConflict("No free UID found in the configured range.")


def set_locked(
    user_id: str,
    *,
    locked: bool,
    actor: AppUser | None,
    reason: str = "",
    ip: str | None = None,
) -> dict:
    doc = get(user_id)
    if doc is None or doc["state"] not in (ACTIVE, LOCKED):
        raise NotFound("This user has no Unix account.")
    try:
        config.directory().set_locked(doc["unix_username"], locked)
    except DirectoryError as exc:
        raise DirectoryUnavailable(str(exc)) from None
    revoked = tokens.revoke_for_user(user_id, "hpc account locked") if locked else 0
    doc = _col().find_one_and_update(
        {"user_id": user_id},
        {
            "$set": {
                "state": LOCKED if locked else ACTIVE,
                "locked_reason": reason if locked else None,
                "updated_at": utc_now(),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    AuditLog().record(
        "hpc_account.locked" if locked else "hpc_account.unlocked",
        actor_id=actor.id if actor else None,
        target_type="user",
        target_id=user_id,
        details={
            "unix_username": doc["unix_username"],
            "reason": reason,
            "tokens_revoked": revoked,
        },
        ip=ip,
    )
    return public(doc)


def lock_on_disable(user_id: str, actor: AppUser, ip: str | None = None) -> str | None:
    """Called when a platform user is disabled. Returns a warning when the account
    could not be locked."""
    doc = get(user_id)
    if doc is None or doc["state"] != ACTIVE or not config.lab()["LOCK_ON_DISABLE"]:
        return None
    try:
        set_locked(
            user_id, locked=True, actor=actor, reason="platform account disabled", ip=ip
        )
        return None
    except (DirectoryUnavailable, config.LabNotConfigured) as exc:
        logger.warning("Could not lock the Unix account of %s: %s", user_id, exc)
        return (
            f"The Unix account {doc['unix_username']} could not be locked: {exc.detail}"
        )
