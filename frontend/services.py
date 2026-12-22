"""Navigation built from the backend's service registry (next.md A2).

Pages are still registered at startup in frontend/app.py (Dash needs them up front); the
backend decides which ones a user sees: ``GET /api/v1/services/`` returns each visible
service's navigation entries. A new service therefore appears in the navbar once it is
registered in ``settings.PLATFORM_SERVICES`` and its pages exist here.
"""

from __future__ import annotations

import logging

from frontend import session as auth_session
from frontend.api_client.client import ApiError, AuthExpired, session_client

logger = logging.getLogger(__name__)

# Used while the backend is unreachable, so the navbar never disappears.
FALLBACK_NAV = [
    {"label": "Dashboard", "path": "/dashboard", "order": 10},
    {"label": "Projects", "path": "/projects", "order": 15},
    {"label": "Submit", "path": "/submit", "order": 20},
    {"label": "My jobs", "path": "/jobs", "order": 30},
    {"label": "Batches", "path": "/batches", "order": 35},
    {"label": "Results", "path": "/results", "order": 40},
    {"label": "Workflows", "path": "/workflows", "order": 45},
    {"label": "Tools", "path": "/tools", "order": 60},
    {"label": "Messages", "path": "/messages", "order": 70},
    {"label": "Cluster", "path": "/cluster", "order": 80},
]


def nav_from_services(services: list[dict]) -> list[dict]:
    entries: list[dict] = []
    seen: set[str] = set()
    for service in services:
        for entry in service.get("nav", []):
            if entry["path"] not in seen:
                seen.add(entry["path"])
                entries.append(
                    {
                        "label": entry["label"],
                        "path": entry["path"],
                        "order": entry.get("order", 100),
                    }
                )
    return sorted(entries, key=lambda e: (e["order"], e["label"]))


def nav_entries() -> list[dict]:
    """Navigation entries for the logged-in user (cached in the session)."""
    cached = auth_session.current_nav()
    if cached is not None:
        return cached
    try:
        entries = nav_from_services(session_client().services())
    except ApiError as exc:
        logger.info(
            "Service list unavailable (%s); using the fallback navigation.", exc
        )
        return FALLBACK_NAV
    auth_session.set_nav(entries)
    return entries


# --- keeping the session's role current -----------------------------------------------

SKIP_PREFIXES = (
    "/assets/",
    "/_dash-component-suites/",
    "/_favicon",
    "/_reload",
    "/healthz",
)


def refresh_user() -> None:
    """Re-read the logged-in user from the backend (at most once a minute) so that a
    role an administrator changed applies without logging in again: the navigation and
    role-gated pages (Python Lab, Administration) follow. A disabled or deleted account
    ends the session. The backend checks the role on every request in any case; this
    only keeps the frontend's view current.
    """
    if not auth_session.is_logged_in() or not auth_session.user_check_due():
        return
    try:
        user = session_client().me()
    except AuthExpired:
        auth_session.logout_session()
        return
    except ApiError as exc:  # backend unreachable: keep the stored user for now
        logger.info("Could not refresh the session user (%s).", exc)
        return
    auth_session.refresh_user(user)


def init_user_refresh(server) -> None:
    from flask import request

    @server.before_request
    def _refresh_user():
        if not request.path.startswith(SKIP_PREFIXES):
            refresh_user()
        return None
