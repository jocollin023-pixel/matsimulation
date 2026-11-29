"""Navigation built from the backend's service registry (next.md A2).

Pages are still registered at startup in frontend/app.py (Dash needs them up front); the
backend decides which ones a user sees: ``GET /api/v1/services/`` returns each visible
service's navigation entries. A new service therefore appears in the navbar once it is
registered in ``settings.PLATFORM_SERVICES`` and its pages exist here.
"""

from __future__ import annotations

import logging

from frontend import session as auth_session
from frontend.api_client.client import ApiError, session_client

logger = logging.getLogger(__name__)

# Used while the backend is unreachable, so the navbar never disappears.
FALLBACK_NAV = [
    {"label": "Dashboard", "path": "/dashboard", "order": 10},
    {"label": "Submit calculation", "path": "/submit", "order": 20},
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
                entries.append({"label": entry["label"], "path": entry["path"], "order": entry.get("order", 100)})
    return sorted(entries, key=lambda e: (e["order"], e["label"]))


def nav_entries() -> list[dict]:
    """Navigation entries for the logged-in user (cached in the session)."""
    cached = auth_session.current_nav()
    if cached is not None:
        return cached
    try:
        entries = nav_from_services(session_client().services())
    except ApiError as exc:
        logger.info("Service list unavailable (%s); using the fallback navigation.", exc)
        return FALLBACK_NAV
    auth_session.set_nav(entries)
    return entries
