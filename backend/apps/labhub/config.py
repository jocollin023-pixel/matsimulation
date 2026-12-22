"""Settings access for the lab service (``settings.LAB`` and ``settings.LAB_LDAP``)."""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings

from backend.common.exceptions import AppError
from backend.integrations.ldap import AccountDirectory, LdapSettings

MIN_SECRET_LENGTH = 32
_directory_override: Callable[[], AccountDirectory] | None = None


class LabNotConfigured(AppError):
    status_code = 503
    default_code = "lab_not_configured"
    default_detail = "JupyterLab on the cluster is not configured on this platform."


def lab() -> dict:
    return settings.LAB


def hub_configured() -> bool:
    cfg = lab()
    return bool(cfg["HUB_URL"]) and len(cfg["HUB_SECRET"]) >= MIN_SECRET_LENGTH


def hub_secrets() -> list[bytes]:
    cfg = lab()
    return [
        s.encode()
        for s in (cfg["HUB_SECRET"], cfg["HUB_SECRET_PREVIOUS"])
        if len(s) >= MIN_SECRET_LENGTH
    ]


def ldap_settings() -> LdapSettings:
    c = settings.LAB_LDAP
    return LdapSettings(
        uri=c["URI"],
        bind_dn=c["BIND_DN"],
        bind_password=c["BIND_PASSWORD"],
        users_dn=c["USERS_DN"],
        groups_dn=c["GROUPS_DN"],
        lab_group=c["LAB_GROUP"],
        home_template=c["HOME_TEMPLATE"],
        login_shell=c["LOGIN_SHELL"],
        locked_shell=c["LOCKED_SHELL"],
        lock_style=c["LOCK_STYLE"],
        ca_file=c["CA_FILE"],
        start_tls=c["START_TLS"],
        timeout=c["TIMEOUT_SECONDS"],
        reserved_names=frozenset(n.lower() for n in c["RESERVED_NAMES"]),
    )


def uid_range() -> tuple[int, int]:
    c = settings.LAB_LDAP
    return int(c["UID_MIN"]), int(c["UID_MAX"])


def accounts_configured() -> bool:
    low, high = uid_range()
    return ldap_settings().configured and 1000 <= low < high


def directory() -> AccountDirectory:
    if _directory_override is not None:
        return _directory_override()
    if not accounts_configured():
        raise LabNotConfigured(
            "Unix accounts cannot be created: the LDAP directory or the UID range "
            "(LAB_LDAP_*) is not configured."
        )
    return AccountDirectory(ldap_settings())


def override_directory(factory: Callable[[], AccountDirectory] | None) -> None:
    """Tests: use a directory backed by ldap3's MOCK_SYNC strategy."""
    global _directory_override
    _directory_override = factory
