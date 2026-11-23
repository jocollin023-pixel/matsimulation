"""Append-only audit log (webapp.md 5.8). Entries are never updated or deleted by the application."""

from __future__ import annotations

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import AUDIT_LOGS


class AuditLog:
    def __init__(self) -> None:
        self.col = collection(AUDIT_LOGS)

    def record(
        self,
        action: str,
        *,
        actor_id: str | None,
        target_type: str | None = None,
        target_id: str | None = None,
        details: dict | None = None,
        ip: str | None = None,
    ) -> None:
        self.col.insert_one(
            {
                "action": action,
                "actor_id": actor_id,
                "target_type": target_type,
                "target_id": target_id,
                "details": details or {},
                "ip": ip,
                "created_at": utc_now(),
            }
        )
