"""MongoDB-backed fixed-window rate limiting (webapp.md 2.2).

Counters live in the ``rate_limits`` collection with a TTL index, so they are
shared by all backend processes without Redis or Django's per-process cache.
"""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import UTC, datetime

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError
from rest_framework.settings import api_settings
from rest_framework.throttling import BaseThrottle

from backend.common.db import collection
from backend.integrations.mongodb.collections import RATE_LIMITS

logger = logging.getLogger(__name__)

_PERIODS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_rate(rate: str) -> tuple[int, int]:
    """``"10/min"`` -> ``(10, 60)``."""
    num, period = rate.split("/")
    return int(num), _PERIODS[period.strip()[0].lower()]


class MongoRateThrottle(BaseThrottle):
    scope: str = ""

    def __init__(self) -> None:
        self.num_requests, self.duration = parse_rate(
            api_settings.DEFAULT_THROTTLE_RATES[self.scope]
        )
        self._wait: float | None = None

    def get_ident_key(self, request, view) -> str | None:  # pragma: no cover - abstract
        raise NotImplementedError

    def allow_request(self, request, view) -> bool:
        ident = self.get_ident_key(request, view)
        if ident is None:
            return True
        now = time.time()
        window = int(now // self.duration)
        window_end = (window + 1) * self.duration
        key = f"{self.scope}:{ident}:{window}"
        update = {
            "$inc": {"count": 1},
            "$setOnInsert": {
                "expires_at": datetime.fromtimestamp(window_end + 60, tz=UTC)
            },
        }
        try:
            # concurrent upserts on a unique key may collide once
            for attempt in range(2):
                try:
                    doc = collection(RATE_LIMITS).find_one_and_update(
                        {"key": key},
                        update,
                        upsert=True,
                        return_document=ReturnDocument.AFTER,
                    )
                    break
                except DuplicateKeyError:
                    if attempt:
                        raise
        except PyMongoError:
            # Fail open: the database being unreachable will surface elsewhere.
            logger.warning("Rate limiter unavailable; allowing request.", exc_info=True)
            return True
        self._wait = window_end - now
        return doc["count"] <= self.num_requests

    def wait(self) -> float | None:
        return self._wait


class UserRateThrottle(MongoRateThrottle):
    scope = "user"

    def get_ident_key(self, request, view):
        user = request.user
        if user is not None and getattr(user, "is_authenticated", False):
            return f"u:{user.id}"
        return None


class AnonRateThrottle(MongoRateThrottle):
    scope = "anon"

    def get_ident_key(self, request, view):
        user = request.user
        if user is not None and getattr(user, "is_authenticated", False):
            return None
        return f"ip:{self.get_ident(request)}"


class _IpScopedThrottle(MongoRateThrottle):
    def get_ident_key(self, request, view):
        return f"ip:{self.get_ident(request)}"


class LoginIpThrottle(_IpScopedThrottle):
    scope = "auth_login"


class RegisterIpThrottle(_IpScopedThrottle):
    scope = "auth_register"


class SubmitThrottle(MongoRateThrottle):
    """Calculation submissions per user."""

    scope = "calc_submit"

    def get_ident_key(self, request, view):
        user = request.user
        return (
            f"u:{user.id}"
            if user is not None and getattr(user, "is_authenticated", False)
            else None
        )


class RefreshIpThrottle(_IpScopedThrottle):
    scope = "auth_refresh"


class LoginUsernameThrottle(MongoRateThrottle):
    """Limits login attempts per target account, regardless of source IP."""

    scope = "auth_login_username"

    def get_ident_key(self, request, view):
        username = (
            request.data.get("username") if hasattr(request.data, "get") else None
        )
        if not isinstance(username, str) or not username.strip():
            return None
        return "n:" + hashlib.sha256(username.strip().lower().encode()).hexdigest()


class MessageThrottle(MongoRateThrottle):
    """Messages sent per user (next.md B3)."""

    scope = "message_send"

    def get_ident_key(self, request, view):
        if request.method != "POST":
            return None
        user = request.user
        return (
            f"u:{user.id}"
            if user is not None and getattr(user, "is_authenticated", False)
            else None
        )
