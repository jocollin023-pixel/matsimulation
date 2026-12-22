"""Messaging rules (next.md B3).

* Who may *start* a conversation is decided by :mod:`backend.apps.messaging.policy`;
  participants may always reply.
* A conversation may be about a calculation; the sender must be able to see it.
* The recipient gets a notification for the first unread message of a conversation (not
  for every message, to keep the notification list readable).
* Delivery is by polling (no websockets).
"""

from __future__ import annotations

from rest_framework.exceptions import ValidationError

from backend.apps.calculations.repository import CalculationRepository
from backend.apps.messaging.policy import can_start, contact_roles
from backend.apps.messaging.repository import MessagingRepository, pair_key
from backend.apps.notifications.repository import NotificationRepository
from backend.apps.users.repository import UserRepository
from backend.common.exceptions import AppError, NotFound
from backend.common.timeutils import iso

MAX_BODY = 5000
PAGE_SIZE = 50


class MessagingNotAllowed(AppError):
    status_code = 403
    default_code = "messaging_not_allowed"
    default_detail = "You cannot start a conversation with this user."


def _body(body) -> str:
    if not isinstance(body, str) or not body.strip():
        raise ValidationError({"body": ["Write a message."]})
    if len(body) > MAX_BODY:
        raise ValidationError(
            {"body": [f"Messages are limited to {MAX_BODY} characters."]}
        )
    return body.strip()


def _user_card(user) -> dict | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": str(user.role),
    }


def conversation_public(conv: dict, viewer_id: str, users: dict) -> dict:
    other_id = next((p for p in conv["participants"] if p != viewer_id), viewer_id)
    return {
        "conversation_id": conv["conversation_id"],
        "with": _user_card(users.get(other_id)),
        "calculation_id": (conv.get("subject") or {}).get("calculation_id"),
        "preview": conv.get("preview", ""),
        "last_message_at": iso(conv.get("last_message_at")),
        "unread": int((conv.get("unread") or {}).get(viewer_id, 0)),
    }


def message_public(message: dict, viewer_id: str) -> dict:
    return {
        "id": str(message.get("id") or message.get("_id")),
        "sender_id": message["sender_id"],
        "mine": message["sender_id"] == viewer_id,
        "body": message["body"],
        "created_at": iso(message["created_at"]),
    }


def _users_for(conversations: list[dict]) -> dict:
    repo = UserRepository()
    ids = {p for c in conversations for p in c["participants"]}
    return {uid: u for uid in ids if (u := repo.get_by_id(uid)) is not None}


def list_conversations(user) -> dict:
    convs = MessagingRepository().list_for(user.id)
    users = _users_for(convs)
    return {
        "results": [conversation_public(c, user.id, users) for c in convs],
        "unread": sum(int((c.get("unread") or {}).get(user.id, 0)) for c in convs),
    }


def unread(user) -> int:
    return MessagingRepository().unread_total(user.id)


def contacts(user, search: str = "") -> list[dict]:
    """Active users this user may start a conversation with."""
    roles = contact_roles(user.role)
    query: dict = {
        "role": {"$in": roles},
        "status": "active",
        "_id": {"$ne": _oid(user.id)},
    }
    if search:
        import re

        rx = {"$regex": re.escape(search.strip().lower()), "$options": "i"}
        query["$or"] = [{"username_normalized": rx}, {"full_name": rx}]
    repo = UserRepository()
    docs = repo.col.find(query, {"_id": 1}).sort("username_normalized", 1).limit(200)
    return [_user_card(repo.get_by_id(str(d["_id"]))) for d in docs]


def _oid(user_id: str):
    from bson import ObjectId

    try:
        return ObjectId(user_id)
    except Exception:  # noqa: BLE001
        return user_id


def _check_calculation(user, calculation_id) -> str | None:
    if calculation_id in (None, ""):
        return None
    if not isinstance(calculation_id, str):
        raise ValidationError({"calculation_id": ["Must be a calculation id."]})
    repo = CalculationRepository()
    doc = (
        repo.get(calculation_id)
        if user.is_admin
        else repo.get_visible(user.id, calculation_id)
    )
    if doc is None:
        raise ValidationError({"calculation_id": ["Calculation not found."]})
    return calculation_id


def start(user, recipient: str, body, calculation_id=None) -> dict:
    """Open (or reuse) a conversation with ``recipient`` (a username) and post the
    first message."""
    text = _body(body)
    if not isinstance(recipient, str) or not recipient.strip():
        raise ValidationError({"recipient": ["Choose who to write to."]})
    other = UserRepository().get_by_username(recipient)
    if other is None or not other.is_active:
        raise ValidationError({"recipient": ["No such user."]})
    if other.id == user.id:
        raise ValidationError({"recipient": ["You cannot write to yourself."]})
    calc_id = _check_calculation(user, calculation_id)
    repo = MessagingRepository()
    existing = repo.conversations.find_one(
        {"pair_key": pair_key(user.id, other.id, calc_id)}, {"_id": 0}
    )
    if existing is None and not can_start(user.role, other.role):
        raise MessagingNotAllowed(
            f"A {user.role} cannot start a conversation with a {other.role}."
        )
    conv = existing or repo.get_or_create(user.id, other.id, calc_id)[0]
    message = _post(user, conv, text)
    conv = repo.get_for(user.id, conv["conversation_id"])
    return {
        "conversation": conversation_public(conv, user.id, _users_for([conv])),
        "message": message_public(message, user.id),
    }


def _conversation(user, conversation_id: str) -> dict:
    conv = MessagingRepository().get_for(user.id, conversation_id)
    if conv is None:
        raise NotFound("Conversation not found.")
    return conv


def _post(user, conv: dict, text: str) -> dict:
    message, unread_before = MessagingRepository().add_message(conv, user.id, text)
    if unread_before == 0:
        recipient = next(p for p in conv["participants"] if p != user.id)
        preview = text if len(text) <= 80 else text[:77] + "..."
        NotificationRepository().create(
            recipient,
            f"New message from {user.username}: {preview}",
            kind="info",
            calculation_id=(conv.get("subject") or {}).get("calculation_id"),
        )
    return message


def reply(user, conversation_id: str, body) -> dict:
    conv = _conversation(user, conversation_id)
    return message_public(_post(user, conv, _body(body)), user.id)


def messages(
    user, conversation_id: str, *, before: str | None = None, limit=PAGE_SIZE
) -> dict:
    """``before`` is a message id: returns the page of messages older than it."""
    conv = _conversation(user, conversation_id)
    try:
        limit = min(max(1, int(limit)), 200)
    except (TypeError, ValueError):
        limit = PAGE_SIZE
    rows = MessagingRepository().list_messages(
        conversation_id, before_id=before or None, limit=limit
    )
    return {
        "conversation": conversation_public(conv, user.id, _users_for([conv])),
        "results": [message_public(m, user.id) for m in rows],
        "has_more": len(rows) == limit,
    }


def mark_read(user, conversation_id: str) -> None:
    _conversation(user, conversation_id)
    MessagingRepository().mark_read(user.id, conversation_id)
