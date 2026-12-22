"""Conversations and messages (``<prefix>conversations``, ``<prefix>messages``).

conversation::

    {conversation_id, participants: [user_id, user_id] (sorted), pair_key, created_by,
     subject: {calculation_id} | None, created_at, last_message_at, preview,
     unread: {user_id: n}}

message::

    {conversation_id, sender_id, body, created_at}

``pair_key`` (participants + subject) is unique: one conversation per pair and topic.
"""

from __future__ import annotations

import uuid

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import CONVERSATIONS, MESSAGES

PREVIEW_LENGTH = 120


def pair_key(a: str, b: str, calculation_id: str | None) -> str:
    first, second = sorted((a, b))
    return f"{first}|{second}|{calculation_id or ''}"


class MessagingRepository:
    def __init__(self) -> None:
        self.conversations = collection(CONVERSATIONS)
        self.messages = collection(MESSAGES)

    # --- conversations -------------------------------------------------------------
    def get_or_create(
        self, creator_id: str, other_id: str, calculation_id: str | None
    ) -> tuple[dict, bool]:
        key = pair_key(creator_id, other_id, calculation_id)
        existing = self.conversations.find_one({"pair_key": key}, {"_id": 0})
        if existing:
            return existing, False
        now = utc_now()
        doc = {
            "conversation_id": "conv-" + uuid.uuid4().hex[:12],
            "participants": sorted((creator_id, other_id)),
            "pair_key": key,
            "created_by": creator_id,
            "subject": {"calculation_id": calculation_id} if calculation_id else None,
            "created_at": now,
            "last_message_at": now,
            "preview": "",
            "unread": {creator_id: 0, other_id: 0},
        }
        try:
            self.conversations.insert_one(dict(doc))
        except DuplicateKeyError:  # created concurrently
            return self.conversations.find_one({"pair_key": key}, {"_id": 0}), False
        return doc, True

    def get_for(self, user_id: str, conversation_id: str) -> dict | None:
        return self.conversations.find_one(
            {"conversation_id": conversation_id, "participants": user_id}, {"_id": 0}
        )

    def list_for(self, user_id: str, limit: int = 100) -> list[dict]:
        return list(
            self.conversations.find({"participants": user_id}, {"_id": 0})
            .sort("last_message_at", DESCENDING)
            .limit(limit)
        )

    def unread_total(self, user_id: str) -> int:
        rows = self.conversations.find(
            {"participants": user_id, f"unread.{user_id}": {"$gt": 0}},
            {f"unread.{user_id}": 1},
        )
        return sum(int((r.get("unread") or {}).get(user_id, 0)) for r in rows)

    def mark_read(self, user_id: str, conversation_id: str) -> None:
        self.conversations.update_one(
            {"conversation_id": conversation_id, "participants": user_id},
            {"$set": {f"unread.{user_id}": 0}},
        )

    # --- messages ------------------------------------------------------------------
    def add_message(
        self, conversation: dict, sender_id: str, body: str
    ) -> tuple[dict, int]:
        """Store a message; returns it and the recipient's unread count *before* it."""
        now = utc_now()
        message = {
            "conversation_id": conversation["conversation_id"],
            "sender_id": sender_id,
            "body": body,
            "created_at": now,
        }
        result = self.messages.insert_one(dict(message))
        recipient = next(p for p in conversation["participants"] if p != sender_id)
        before = self.conversations.find_one_and_update(
            {"conversation_id": conversation["conversation_id"]},
            {
                "$set": {
                    "last_message_at": now,
                    "preview": body[:PREVIEW_LENGTH],
                    f"unread.{sender_id}": 0,
                },
                "$inc": {f"unread.{recipient}": 1},
            },
            return_document=ReturnDocument.BEFORE,
        )
        message["id"] = str(result.inserted_id)
        return message, int(((before or {}).get("unread") or {}).get(recipient, 0))

    def list_messages(
        self, conversation_id: str, *, before_id: str | None = None, limit: int = 50
    ) -> list[dict]:
        """Up to ``limit`` messages older than the message ``before_id``, oldest first
        (newest last).

        The cursor is a message id, not a timestamp: MongoDB stores datetimes to the
        millisecond, so messages sent in the same millisecond are ordered by
        (created_at, _id)."""
        query: dict = {"conversation_id": conversation_id}
        if before_id is not None:
            try:
                oid = ObjectId(before_id)
            except (InvalidId, TypeError):
                return []
            anchor = self.messages.find_one(
                {"_id": oid, "conversation_id": conversation_id}, {"created_at": 1}
            )
            if anchor is None:
                return []
            query["$or"] = [
                {"created_at": {"$lt": anchor["created_at"]}},
                {"created_at": anchor["created_at"], "_id": {"$lt": oid}},
            ]
        newest = list(
            self.messages.find(query)
            .sort([("created_at", DESCENDING), ("_id", DESCENDING)])
            .limit(limit)
        )
        return sorted(newest, key=lambda m: (m["created_at"], m["_id"]))
