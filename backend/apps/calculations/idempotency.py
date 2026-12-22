"""Idempotency keys for submissions (webapp.md 9: idempotent, retry-safe submission).

A unique index on (user_id, key) makes the reservation atomic. Records expire
through a TTL index; calculation records themselves never expire.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta

from pymongo.errors import DuplicateKeyError

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import IDEMPOTENCY_KEYS

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{8,100}$")
TTL = timedelta(days=7)


def request_hash(normalized_request: dict) -> str:
    return hashlib.sha256(
        json.dumps(normalized_request, sort_keys=True, default=str).encode()
    ).hexdigest()


class IdempotencyRepository:
    def __init__(self) -> None:
        self.col = collection(IDEMPOTENCY_KEYS)

    def reserve(
        self, user_id: str, key: str, req_hash: str, calculation_id: str
    ) -> dict | None:
        """Reserve the key. Returns None if newly reserved, else the existing record."""
        now = utc_now()
        try:
            self.col.insert_one(
                {
                    "user_id": user_id,
                    "key": key,
                    "request_hash": req_hash,
                    "calculation_id": calculation_id,
                    "created_at": now,
                    "expires_at": now + TTL,
                }
            )
            return None
        except DuplicateKeyError:
            return self.col.find_one({"user_id": user_id, "key": key}, {"_id": 0})
