"""Server-side handling of the JWT pair (webapp.md 2.2).

The access and refresh tokens live in Flask's signed, HttpOnly session cookie.
They are never sent to browser JavaScript and are attached to backend calls
server-side only. The session lasts as long as the refresh token (the backend's
absolute session lifetime).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from flask import session

_ACCESS = "access"
_ACCESS_EXP = "access_expires_at"
_REFRESH = "refresh"
_REFRESH_EXP = "refresh_expires_at"
_USER = "user"
_USER_FIELDS = ("id", "username", "full_name", "role")
_USER_CHECKED = "user_checked_at"
USER_REFRESH_SECONDS = 60


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _expired(value: str | None, *, margin_seconds: int = 0) -> bool:
    when = _parse(value)
    return when is None or (when - datetime.now(timezone.utc)).total_seconds() <= margin_seconds


def login_session(tokens: dict, user: dict) -> None:
    # Prevent session fixation; this also rotates the CSRF token
    # (security.after_request issues a fresh one in the same response).
    session.clear()
    session.permanent = True
    update_tokens(tokens)
    session[_USER] = {k: user.get(k) for k in _USER_FIELDS}
    session[_USER_CHECKED] = time.time()


def update_tokens(tokens: dict) -> None:
    session[_ACCESS] = tokens["access"]
    session[_ACCESS_EXP] = tokens.get("access_expires_at")
    session[_REFRESH] = tokens["refresh"]
    session[_REFRESH_EXP] = tokens.get("refresh_expires_at")


def logout_session() -> None:
    session.clear()


def is_logged_in() -> bool:
    if not session.get(_REFRESH):
        return False
    if _expired(session.get(_REFRESH_EXP)):
        logout_session()
        return False
    return True


def current_token() -> str | None:
    """The access token (may be close to expiry; the API client refreshes it)."""
    return session.get(_ACCESS) if is_logged_in() else None


def current_refresh_token() -> str | None:
    return session.get(_REFRESH) if is_logged_in() else None


def access_token_expiring(margin_seconds: int = 30) -> bool:
    return _expired(session.get(_ACCESS_EXP), margin_seconds=margin_seconds)


def current_user() -> dict | None:
    return session.get(_USER) if is_logged_in() else None


def update_user(user: dict) -> None:
    if session.get(_USER) is not None:
        session[_USER] = {k: user.get(k) for k in _USER_FIELDS}


def user_check_due() -> bool:
    """Is the stored user (role, name) older than USER_REFRESH_SECONDS? See services.refresh_user."""
    return time.time() - float(session.get(_USER_CHECKED) or 0) >= USER_REFRESH_SECONDS


def refresh_user(user: dict) -> bool:
    """Store the user as the backend now reports it; True when the role changed. The cached navigation is
    dropped every time, so it is rebuilt from the backend: a changed role, or a service added or removed
    since login, shows in the sidebar within USER_REFRESH_SECONDS, without logging in again."""
    old = session.get(_USER) or {}
    update_user(user)
    session[_USER_CHECKED] = time.time()
    session.pop(_NAV, None)
    return old.get("role") != user.get("role")


# Navigation entries from the backend's service registry (GET /api/v1/services/), cached in the
# session; dropped at each periodic user check (refresh_user) and at login.
_NAV = "nav"


def current_nav() -> list | None:
    return session.get(_NAV) if is_logged_in() else None


def set_nav(nav: list) -> None:
    session[_NAV] = nav
