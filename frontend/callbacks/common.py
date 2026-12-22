"""Helpers shared by the callback modules (not a callback module itself)."""

from __future__ import annotations

from frontend import session as auth_session
from frontend.components.common import login_required_notice


def session_expired():
    """End the local session after the API refused the token; returns the notice
    asking the user to log in."""
    auth_session.logout_session()
    return login_required_notice()
