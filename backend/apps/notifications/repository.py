"""User notifications (``<prefix>notifications``). Created when status changes are
observed (webapp.md 2.3)."""

from __future__ import annotations

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import DESCENDING

from backend.common.db import collection
from backend.common.timeutils import iso, utc_now
from backend.integrations.mongodb.collections import NOTIFICATIONS


def to_public(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "kind": doc.get("kind", "info"),
        "message": doc.get("message", ""),
        "calculation_id": doc.get("calculation_id"),
        "read": bool(doc.get("read", False)),
        "created_at": iso(doc.get("created_at")),
    }


class NotificationRepository:
    def __init__(self) -> None:
        self.col = collection(NOTIFICATIONS)

    def create(
        self,
        user_id: str,
        message: str,
        *,
        kind: str = "info",
        calculation_id: str | None = None,
    ) -> str:
        result = self.col.insert_one(
            {
                "user_id": user_id,
                "kind": kind,
                "message": message,
                "calculation_id": calculation_id,
                "read": False,
                "created_at": utc_now(),
            }
        )
        return str(result.inserted_id)

    def list_for_user(self, user_id: str, limit: int = 20, skip: int = 0) -> list[dict]:
        return list(
            self.col.find({"user_id": user_id})
            .sort([("created_at", DESCENDING), ("_id", DESCENDING)])
            .skip(skip)
            .limit(limit)
        )

    def count_for_user(self, user_id: str) -> int:
        return self.col.count_documents({"user_id": user_id})

    def unread_count(self, user_id: str) -> int:
        return self.col.count_documents({"user_id": user_id, "read": False})

    def mark_read(self, user_id: str, ids: list[str] | None = None) -> int:
        query: dict = {"user_id": user_id, "read": False}
        if ids is not None:
            oids = []
            for raw in ids:
                try:
                    oids.append(ObjectId(raw))
                except (InvalidId, TypeError):
                    continue
            query["_id"] = {"$in": oids}
        return self.col.update_many(query, {"$set": {"read": True}}).modified_count
