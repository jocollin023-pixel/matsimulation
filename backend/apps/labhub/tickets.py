"""Single-use hand-off tickets: the platform (where the user is signed in) -> the hub
(another origin).

The browser posts the ticket to ``<hub>/hub/mpp-login`` in a form (never in a URL, so it
is not logged). The hub redeems it once, server to server (``POST
/api/v1/lab/hub/redeem/``, HMAC-signed). A ticket lives ``LAB_TICKET_TTL_SECONDS`` (60
s). Only its SHA-256 is stored, and redeeming is atomic.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from pymongo import ReturnDocument

from backend.apps.labhub import config
from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import LAB_TICKETS


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue(user_id: str, sid: str | None) -> tuple[str, object]:
    raw = secrets.token_urlsafe(32)
    expires = utc_now() + timedelta(seconds=config.lab()["TICKET_TTL_SECONDS"])
    collection(LAB_TICKETS).insert_one(
        {
            "ticket_hash": _hash(raw),
            "user_id": user_id,
            "sid": sid,
            "created_at": utc_now(),
            "expires_at": expires,
            "used_at": None,
        }
    )
    return raw, expires


def redeem(raw: str) -> dict | None:
    """The ticket document (user_id, sid) if valid, unused and unexpired; marks it
    used. Otherwise None."""
    if not raw or len(raw) > 128:
        return None
    return collection(LAB_TICKETS).find_one_and_update(
        {"ticket_hash": _hash(raw), "used_at": None, "expires_at": {"$gt": utc_now()}},
        {"$set": {"used_at": utc_now()}},
        return_document=ReturnDocument.AFTER,
    )
