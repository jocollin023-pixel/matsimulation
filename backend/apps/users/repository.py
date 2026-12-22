"""PyMongo repository for application users (``<prefix>users``)."""

from __future__ import annotations

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError

from backend.apps.users.domain import PROFILE_FIELDS, AppUser, normalize_username
from backend.common.db import collection
from backend.common.exceptions import UsernameTaken
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import USERS
from shared.enums import AccountStatus, UserRole


def _oid(user_id: str) -> ObjectId | None:
    try:
        return ObjectId(user_id)
    except (InvalidId, TypeError):
        return None


class UserRepository:
    def __init__(self) -> None:
        self.col = collection(USERS)

    def create(
        self,
        *,
        username: str,
        password_hash: str,
        full_name: str,
        company: str = "",
        position: str = "",
        role: UserRole = UserRole.USER,
        status: AccountStatus = AccountStatus.ACTIVE,
    ) -> AppUser:
        now = utc_now()
        doc = {
            "username": username.strip(),
            "username_normalized": normalize_username(username),
            "full_name": full_name.strip(),
            "company": company.strip(),
            "position": position.strip(),
            "password_hash": password_hash,
            "role": str(role),
            "status": str(status),
            "created_at": now,
            "updated_at": now,
            "last_login_at": None,
            "password_changed_at": now,
        }
        try:
            result = self.col.insert_one(doc)
        except DuplicateKeyError as exc:
            raise UsernameTaken() from exc
        doc["_id"] = result.inserted_id
        return AppUser.from_doc(doc)

    def get_by_id(self, user_id: str) -> AppUser | None:
        oid = _oid(user_id)
        if oid is None:
            return None
        doc = self.col.find_one({"_id": oid})
        return AppUser.from_doc(doc) if doc else None

    def get_by_username(self, username: str) -> AppUser | None:
        doc = self.col.find_one({"username_normalized": normalize_username(username)})
        return AppUser.from_doc(doc) if doc else None

    def _set(self, user_id: str, fields: dict) -> bool:
        oid = _oid(user_id)
        if oid is None:
            return False
        fields = {**fields, "updated_at": utc_now()}
        return self.col.update_one({"_id": oid}, {"$set": fields}).matched_count == 1

    def set_password_hash(self, user_id: str, password_hash: str) -> bool:
        return self._set(
            user_id, {"password_hash": password_hash, "password_changed_at": utc_now()}
        )

    def set_last_login(self, user_id: str) -> bool:
        return self._set(user_id, {"last_login_at": utc_now()})

    def set_status(self, user_id: str, status: AccountStatus) -> bool:
        return self._set(user_id, {"status": str(status)})

    def set_role(self, user_id: str, role: UserRole) -> bool:
        return self._set(user_id, {"role": str(role)})

    def update_profile(self, user_id: str, **fields) -> bool:
        """Update profile fields only (full name, company, position); anything else
        is ignored."""
        updates = {
            k: str(v).strip()
            for k, v in fields.items()
            if k in PROFILE_FIELDS and v is not None
        }
        if not updates:
            return True
        return self._set(user_id, updates)
