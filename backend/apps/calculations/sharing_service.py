"""Sharing a calculation with experts (next.md B1).

The owner (or an administrator) shares a calculation with users who have the *expert*
role. Experts it is shared with can view it and its results (``repository.visible_to``)
but not cancel or retry it. Every change is audited.
"""

from __future__ import annotations

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.users.repository import UserRepository
from backend.common.exceptions import NotFound
from backend.common.timeutils import utc_now
from shared.enums import UserRole

MAX_SHARES = 20


def _owned(user, calc_id: str) -> dict:
    doc = CalculationRepository().get(calc_id)
    if doc is None or (doc["owner_id"] != user.id and not user.is_admin):
        raise NotFound("Calculation not found.")
    return doc


def _experts(usernames) -> list:
    if (
        not isinstance(usernames, list)
        or not usernames
        or not all(isinstance(u, str) for u in usernames)
    ):
        raise ValidationError({"usernames": ["Give a non-empty list of usernames."]})
    repo = UserRepository()
    found, errors = [], []
    for name in dict.fromkeys(u.strip().lower() for u in usernames):
        user = repo.get_by_username(name)
        if user is None or not user.is_active:
            errors.append(f"No active user '{name}'.")
        elif user.role != UserRole.EXPERT:
            errors.append(
                f"'{name}' is not an expert; calculations can only be shared with"
                " experts."
            )
        else:
            found.append(user)
    if errors:
        raise ValidationError({"usernames": errors})
    return found


def shared_with(doc: dict) -> list[dict]:
    repo = UserRepository()
    users = [repo.get_by_id(uid) for uid in doc.get("shared_with", [])]
    return [
        {"id": u.id, "username": u.username, "full_name": u.full_name}
        for u in users
        if u is not None
    ]


def list_shares(user, calc_id: str) -> list[dict]:
    return shared_with(_owned(user, calc_id))


def share(user, calc_id: str, usernames, *, ip: str | None = None) -> list[dict]:
    doc = _owned(user, calc_id)
    experts = [e for e in _experts(usernames) if e.id != doc["owner_id"]]
    current = list(doc.get("shared_with", []))
    added = [e for e in experts if e.id not in current]
    if len(current) + len(added) > MAX_SHARES:
        raise ValidationError(
            {
                "usernames": [
                    f"A calculation can be shared with at most {MAX_SHARES} experts."
                ]
            }
        )
    if added:
        repo = CalculationRepository()
        repo.col.update_one(
            {"calculation_id": calc_id},
            {
                "$addToSet": {"shared_with": {"$each": [e.id for e in added]}},
                "$set": {"updated_at": utc_now()},
            },
        )
        AuditLog().record(
            "calculation.shared",
            actor_id=user.id,
            target_type="calculation",
            target_id=calc_id,
            details={"usernames": [e.username for e in added]},
            ip=ip,
        )
    return list_shares(user, calc_id)


def unshare(user, calc_id: str, usernames, *, ip: str | None = None) -> list[dict]:
    doc = _owned(user, calc_id)
    if not isinstance(usernames, list) or not all(
        isinstance(u, str) for u in usernames
    ):
        raise ValidationError({"usernames": ["Give a list of usernames."]})
    repo = UserRepository()
    ids = {
        u.id: u.username
        for name in usernames
        if (u := repo.get_by_username(name.strip().lower()))
    }
    removed = [uid for uid in ids if uid in doc.get("shared_with", [])]
    if removed:
        CalculationRepository().col.update_one(
            {"calculation_id": calc_id},
            {
                "$pull": {"shared_with": {"$in": removed}},
                "$set": {"updated_at": utc_now()},
            },
        )
        AuditLog().record(
            "calculation.unshared",
            actor_id=user.id,
            target_type="calculation",
            target_id=calc_id,
            details={"usernames": [ids[r] for r in removed]},
            ip=ip,
        )
    return list_shares(user, calc_id)
