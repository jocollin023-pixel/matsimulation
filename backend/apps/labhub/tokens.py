"""Opaque, scoped service tokens for the users' JupyterLab servers (``Authorization:
MppToken <token>``).

A JupyterLab server needs to call the platform for its user (materials, calculations,
cluster summary, lab audit). It gets a token from the hub at spawn time. The token:

* is random (``mpt_`` + 43 characters); only its SHA-256 is stored;
* expires (``LAB_TOKEN_TTL_HOURS``) and is revoked when the user is disabled or demoted
  below expert, changes or has their password reset, logs out of the platform session it
  came from, or when their HPC account is locked;
* is **deny by default**: it authenticates only requests whose (method, path) is on its
  scope's allow-list. Everything else is refused here, before any view runs, so a new
  endpoint is never reachable with a token by accident (tests/backend/test_labhub.py
  checks every URL pattern).

The allow-list mirrors the JupyterLab extension's proxy list
(jupyter/lab-extension/mpp_jupyterlab/ platform_client.py); a test keeps the two equal.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from backend.apps.labhub import config
from backend.apps.users.repository import UserRepository
from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import LAB_TOKENS

PREFIX = "mpt_"
API_PREFIX = "/api/v1/"
LAB_SCOPE = "lab"

# (method, path regex relative to /api/v1/)
SCOPES: dict[str, list[tuple[str, str]]] = {
    LAB_SCOPE: [
        ("GET", r"calculations/"),
        ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/"),
        ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/results/"),
        ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/results/[a-z_]{1,30}/"),
        (
            "GET",
            r"calculations/[A-Za-z0-9_-]{1,64}/(bands|dos|structures|resource-usage)/",
        ),
        ("POST", r"calculations/(validate|estimate|plan|submit)/"),
        ("GET", r"materials/"),
        ("GET", r"materials/[A-Za-z0-9_-]{1,64}/"),
        ("GET", r"materials/[A-Za-z0-9_-]{1,64}/structure/"),
        ("POST", r"materials/upload/"),
        ("GET", r"modeling-programs/"),
        (
            "GET",
            r"modeling-programs/[a-z0-9_-]{1,40}/(properties|methods|profiles|parameters)/",
        ),
        ("GET", r"cluster/summary/"),
        ("POST", r"lab/audit/"),
    ],
}
_COMPILED = {
    scope: [(m, re.compile(rf"^{p}$")) for m, p in rules]
    for scope, rules in SCOPES.items()
}
TOKEN_RE = re.compile(r"^mpt_[A-Za-z0-9_-]{43}$")


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def path_allowed(scopes: list[str], method: str, path: str) -> bool:
    if not path.startswith(API_PREFIX):
        return False
    rel = path[len(API_PREFIX) :]
    method = "GET" if method == "HEAD" else method
    return any(
        m == method and rx.match(rel) for s in scopes for m, rx in _COMPILED.get(s, [])
    )


@dataclass(frozen=True)
class ServiceTokenContext:
    """``request.auth`` for token requests. ``sid`` is the platform session the token
    was issued from."""

    token_id: str
    sid: str | None
    scopes: tuple[str, ...]
    claims: dict = field(default_factory=dict)


def issue(
    user_id: str,
    *,
    sid: str | None,
    scopes: tuple[str, ...] = (LAB_SCOPE,),
    hours: int | None = None,
    label: str = "jupyterlab",
) -> tuple[str, datetime, str]:
    """Return (raw token, expires_at, token_id). The raw token is shown once and
    never stored."""
    unknown = set(scopes) - set(SCOPES)
    if unknown:
        raise ValueError(f"Unknown scopes: {sorted(unknown)}")
    raw = PREFIX + secrets.token_urlsafe(32)
    now = utc_now()
    expires = now + timedelta(hours=hours or config.lab()["TOKEN_TTL_HOURS"])
    token_id = secrets.token_hex(8)
    collection(LAB_TOKENS).insert_one(
        {
            "token_id": token_id,
            "token_hash": _hash(raw),
            "user_id": user_id,
            "sid": sid,
            "scopes": list(scopes),
            "label": label,
            "created_at": now,
            "expires_at": expires,
            "revoked_at": None,
            "last_used_at": None,
        }
    )
    return raw, expires, token_id


def lookup(raw: str) -> dict | None:
    """The live token document for ``raw`` or None (unknown, expired or revoked)."""
    if not TOKEN_RE.match(raw or ""):
        return None
    doc = collection(LAB_TOKENS).find_one({"token_hash": _hash(raw)})
    if (
        doc is None
        or doc.get("revoked_at") is not None
        or doc["expires_at"] <= utc_now()
    ):
        return None
    return doc


def revoke(raw: str, reason: str) -> bool:
    if not TOKEN_RE.match(raw or ""):
        return False
    res = collection(LAB_TOKENS).update_one(
        {"token_hash": _hash(raw), "revoked_at": None},
        {"$set": {"revoked_at": utc_now(), "revoked_reason": reason}},
    )
    return res.modified_count == 1


def revoke_for_user(user_id: str, reason: str) -> int:
    res = collection(LAB_TOKENS).update_many(
        {"user_id": user_id, "revoked_at": None},
        {"$set": {"revoked_at": utc_now(), "revoked_reason": reason}},
    )
    return res.modified_count


def revoke_for_session(sid: str, reason: str = "logout") -> int:
    if not sid:
        return 0
    res = collection(LAB_TOKENS).update_many(
        {"sid": sid, "revoked_at": None},
        {"$set": {"revoked_at": utc_now(), "revoked_reason": reason}},
    )
    return res.modified_count


def active_count(user_id: str) -> int:
    return collection(LAB_TOKENS).count_documents(
        {"user_id": user_id, "revoked_at": None, "expires_at": {"$gt": utc_now()}}
    )


class MppTokenAuthentication(BaseAuthentication):
    keyword = b"mpptoken"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Invalid Authorization header.")
        try:
            raw = parts[1].decode("ascii")
        except UnicodeDecodeError:
            raise AuthenticationFailed("Invalid token.") from None
        doc = lookup(raw)
        if doc is None:
            raise AuthenticationFailed(
                "The JupyterLab token has expired or was revoked. Restart JupyterLab "
                "from the platform."
            )
        user = UserRepository().get_by_id(doc["user_id"])
        if user is None or not user.is_active or not (user.is_admin or user.is_expert):
            raise AuthenticationFailed("Account is not active.")
        if not path_allowed(doc.get("scopes", []), request.method, request.path):
            raise PermissionDenied(
                "This platform function is not available to JupyterLab."
            )
        collection(LAB_TOKENS).update_one(
            {"_id": doc["_id"]}, {"$set": {"last_used_at": utc_now()}}
        )
        return user, ServiceTokenContext(
            token_id=doc["token_id"],
            sid=doc.get("sid"),
            scopes=tuple(doc.get("scopes", [])),
        )

    def authenticate_header(self, request) -> str:
        return 'MppToken realm="api"'
