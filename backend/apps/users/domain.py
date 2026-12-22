"""Application user (stored in MongoDB, not the Django ORM). Users log in with a
username; no email is stored."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from backend.common.timeutils import ensure_aware, iso
from shared.enums import AccountStatus, UserRole

# 3-32 characters, starting with a letter or digit.
USERNAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.\-]{2,31}$"
_USERNAME_RE = re.compile(USERNAME_PATTERN)

PROFILE_FIELDS = ("full_name", "company", "position")


def normalize_username(username: str) -> str:
    return username.strip().lower()


def is_valid_username(username: str) -> bool:
    return bool(_USERNAME_RE.match(username.strip()))


@dataclass
class AppUser:
    id: str
    username: str
    full_name: str
    company: str
    position: str
    role: UserRole
    status: AccountStatus
    created_at: datetime | None = None
    last_login_at: datetime | None = None
    password_hash: str = field(default="", repr=False)

    # DRF/permission compatibility.
    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN

    @property
    def is_expert(self) -> bool:
        return self.role == UserRole.EXPERT

    @property
    def needs_approval(self) -> bool:
        """Calculations of plain users wait for an administrator's approval (next.md
        B2)."""
        return self.role == UserRole.USER

    @property
    def is_active(self) -> bool:
        return self.status == AccountStatus.ACTIVE

    @classmethod
    def from_doc(cls, doc: dict) -> AppUser:
        return cls(
            id=str(doc["_id"]),
            username=doc["username"],
            full_name=doc.get("full_name", ""),
            company=doc.get("company", ""),
            position=doc.get("position", ""),
            role=UserRole(doc.get("role", UserRole.USER)),
            status=AccountStatus(doc.get("status", AccountStatus.ACTIVE)),
            created_at=ensure_aware(doc.get("created_at")),
            last_login_at=ensure_aware(doc.get("last_login_at")),
            password_hash=doc.get("password_hash", ""),
        )

    def to_public_dict(self) -> dict:
        """Safe representation for API responses (never includes the password hash)."""
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "company": self.company,
            "position": self.position,
            "role": str(self.role),
            "status": str(self.status),
            "created_at": iso(self.created_at),
            "last_login_at": iso(self.last_login_at),
        }
