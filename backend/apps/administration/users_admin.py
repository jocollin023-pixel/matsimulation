"""User management for administrators (webapp.md 5.1).

* Search by username, full name, company or position.
* Detail: profile, calculation history and counts, active sessions, recent account
  activity.
* Change the role, enable/disable the account (disabling signs the user out everywhere).
* Reset the password, the only password-recovery path (also signs the user out
  everywhere).

Safeguards: administrators cannot disable or demote themselves, and the last active
administrator cannot be disabled or demoted (the platform would become unmanageable).
Every change is audit-logged. Credit balances and adjustments come with Phase 5.
"""

from __future__ import annotations

import re

from bson import ObjectId
from django.contrib.auth.hashers import make_password
from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.authentication.jwt_tokens import SessionRepository
from backend.apps.authentication.services import validate_new_password
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.serializers import calculation_summary
from backend.apps.users.domain import AppUser
from backend.apps.users.repository import UserRepository
from backend.common.db import collection
from backend.common.exceptions import AppError, NotFound
from backend.common.timeutils import iso, utc_now
from backend.integrations.mongodb.collections import (
    AUDIT_LOGS,
    AUTH_SESSIONS,
    MATERIALS,
    USERS,
)
from shared.enums import AccountStatus, UserRole

MAX_PAGE_SIZE = 100


class AdminSafeguard(AppError):
    status_code = 409
    default_code = "admin_safeguard"


def _search_query(search: str, role: str | None, status: str | None) -> dict:
    query: dict = {}
    if search:
        pattern = {"$regex": re.escape(search.strip()[:100]), "$options": "i"}
        query["$or"] = [
            {"username": pattern},
            {"full_name": pattern},
            {"company": pattern},
            {"position": pattern},
        ]
    if role:
        query["role"] = role
    if status:
        query["status"] = status
    return query


def list_users(
    *,
    search: str = "",
    role: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    col = collection(USERS)
    query = _search_query(search, role, status)
    total = col.count_documents(query)
    docs = (
        col.find(query)
        .sort("username_normalized", 1)
        .skip((max(page, 1) - 1) * page_size)
        .limit(page_size)
    )
    users = [AppUser.from_doc(d).to_public_dict() for d in docs]
    counts = _calculation_counts([u["id"] for u in users])
    for u in users:
        u["calculations"] = counts.get(u["id"], 0)
    return {"results": users, "count": total, "page": page, "page_size": page_size}


def _calculation_counts(user_ids: list[str]) -> dict[str, int]:
    if not user_ids:
        return {}
    pipeline = [
        {"$match": {"owner_id": {"$in": user_ids}}},
        {"$group": {"_id": "$owner_id", "n": {"$sum": 1}}},
    ]
    return {
        row["_id"]: row["n"] for row in CalculationRepository().col.aggregate(pipeline)
    }


def _get(user_id: str) -> AppUser:
    user = UserRepository().get_by_id(user_id)
    if user is None:
        raise NotFound("User not found.")
    return user


def detail(user_id: str) -> dict:
    user = _get(user_id)
    calcs = CalculationRepository().col
    by_status = {
        row["_id"]: row["n"]
        for row in calcs.aggregate(
            [
                {"$match": {"owner_id": user.id}},
                {"$group": {"_id": "$status", "n": {"$sum": 1}}},
            ]
        )
    }
    recent = [
        calculation_summary(d)
        for d in (
            calcs.find({"owner_id": user.id}, {"_id": 0})
            .sort("submitted_at", -1)
            .limit(20)
        )
    ]
    now = utc_now()
    sessions = [
        {
            "created_at": iso(s.get("created_at")),
            "last_refreshed_at": iso(s.get("last_refreshed_at")),
            "expires_at": iso(s.get("expires_at")),
            "ip": s.get("ip"),
            "user_agent": s.get("user_agent"),
        }
        for s in (
            collection(AUTH_SESSIONS)
            .find({"user_id": user.id, "expires_at": {"$gt": now}})
            .sort("created_at", -1)
            .limit(20)
        )
    ]
    activity = [
        {
            "action": a["action"],
            "at": iso(a.get("created_at")),
            "actor_id": a.get("actor_id"),
            "details": a.get("details") or {},
            "ip": a.get("ip"),
        }
        for a in (
            collection(AUDIT_LOGS)
            .find({"$or": [{"actor_id": user.id}, {"target_id": user.id}]})
            .sort("created_at", -1)
            .limit(30)
        )
    ]
    return {
        "user": user.to_public_dict(),
        "calculations": {
            "by_status": by_status,
            "total": sum(by_status.values()),
            "recent": recent,
        },
        "materials": collection(MATERIALS).count_documents({"owner_id": user.id}),
        "sessions": sessions,
        "activity": activity,
        "credits": {
            "available": False,
            "reason": "Credit accounts arrive with Phase 5.",
        },
    }


def _active_admin_ids() -> set[str]:
    return {
        str(d["_id"])
        for d in collection(USERS).find(
            {"role": str(UserRole.ADMIN), "status": str(AccountStatus.ACTIVE)},
            {"_id": 1},
        )
    }


def update(
    user_id: str,
    *,
    actor: AppUser,
    role: str | None = None,
    status: str | None = None,
    ip: str | None = None,
) -> dict:
    user = _get(user_id)
    repo = UserRepository()
    errors = {}
    if role is not None and role not in {str(r) for r in UserRole}:
        errors["role"] = [f"Must be one of: {', '.join(str(r) for r in UserRole)}."]
    if status is not None and status not in {str(s) for s in AccountStatus}:
        errors["status"] = [
            f"Must be one of: {', '.join(str(s) for s in AccountStatus)}."
        ]
    if errors:
        raise ValidationError(errors)

    loses_admin = (
        user.is_admin
        and user.is_active
        and (
            (role is not None and role != str(UserRole.ADMIN))
            or (status == str(AccountStatus.DISABLED))
        )
    )
    if loses_admin and user.id == actor.id:
        raise AdminSafeguard(
            "You cannot remove your own administrator access or disable your own"
            " account."
        )
    if loses_admin and _active_admin_ids() == {user.id}:
        raise AdminSafeguard(
            "This is the last active administrator; promote another user first."
        )

    # the lab service depends on this module
    from backend.apps.labhub import (
        hpc_accounts,
    )
    from backend.apps.labhub import tokens as lab_tokens

    audit = AuditLog()
    warnings: list[str] = []
    if role is not None and role != str(user.role):
        repo.set_role(user.id, UserRole(role))
        # JupyterLab is for experts and administrators: a demoted user's lab tokens stop
        # working at once.
        lab_revoked = (
            lab_tokens.revoke_for_user(user.id, "role changed")
            if role == str(UserRole.USER)
            else 0
        )
        audit.record(
            "user.role_changed",
            actor_id=actor.id,
            target_type="user",
            target_id=user.id,
            details={
                "username": user.username,
                "from": str(user.role),
                "to": role,
                "lab_tokens_revoked": lab_revoked,
            },
            ip=ip,
        )
    if status is not None and status != str(user.status):
        repo.set_status(user.id, AccountStatus(status))
        disabled = status == str(AccountStatus.DISABLED)
        revoked = SessionRepository().revoke_all_for_user(user.id) if disabled else 0
        lab_revoked = (
            lab_tokens.revoke_for_user(user.id, "account disabled") if disabled else 0
        )
        audit.record(
            "user.disabled" if disabled else "user.enabled",
            actor_id=actor.id,
            target_type="user",
            target_id=user.id,
            details={
                "username": user.username,
                "sessions_revoked": revoked,
                "lab_tokens_revoked": lab_revoked,
            },
            ip=ip,
        )
        if disabled:
            warning = hpc_accounts.lock_on_disable(user.id, actor, ip=ip)
            if warning:
                warnings.append(warning)
    result = detail(user.id)
    if warnings:
        result["warnings"] = warnings
    return result


def reset_password(
    user_id: str, *, actor: AppUser, new_password: str, ip: str | None = None
) -> dict:
    user = _get(user_id)
    validate_new_password(
        new_password,
        username=user.username,
        full_name=user.full_name,
        field="new_password",
    )
    UserRepository().set_password_hash(user.id, make_password(new_password))
    revoked = SessionRepository().revoke_all_for_user(user.id)
    from backend.apps.labhub import tokens as lab_tokens

    lab_revoked = lab_tokens.revoke_for_user(user.id, "password reset")
    AuditLog().record(
        "user.password_reset",
        actor_id=actor.id,
        target_type="user",
        target_id=user.id,
        details={
            "username": user.username,
            "via": "admin interface",
            "sessions_revoked": revoked,
            "lab_tokens_revoked": lab_revoked,
        },
        ip=ip,
    )
    return {"sessions_revoked": revoked}


def usernames(user_ids: list[str]) -> dict[str, str]:
    """id -> username for display (audit logs, calculation lists)."""
    oids = [ObjectId(i) for i in set(user_ids) if i and ObjectId.is_valid(i)]
    if not oids:
        return {}
    return {
        str(d["_id"]): d["username"]
        for d in collection(USERS).find({"_id": {"$in": oids}}, {"username": 1})
    }
