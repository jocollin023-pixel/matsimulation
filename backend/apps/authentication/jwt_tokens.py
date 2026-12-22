"""JWT issuing and verification, bound to revocable server-side sessions (webapp.md
2.2).

* **Access token** (``type=access``): short-lived (default 15 minutes), sent as
  ``Authorization: Bearer <jwt>``.
* **Refresh token** (``type=refresh``): exchanged at ``/auth/refresh/`` for a new
  pair. Rotated on every use. Its lifetime is the absolute session lifetime.
* **Session** (``<prefix>auth_sessions``): created at login. Both tokens carry its
  ``sid``. Deleting the session revokes both tokens immediately (logout, password
  change, admin action). The session stores the ``jti`` of the only refresh token
  that is currently valid. Presenting an older refresh token means it was replayed,
  so the whole session is revoked. One exception: the token replaced by the
  most recent rotation is accepted for ``REFRESH_REUSE_GRACE_SECONDS``. The
  caller then joins the current chain (no new rotation), so parallel browser
  requests that refresh at the same moment do not log the user out.

Claims: ``iss``, ``aud``, ``sub`` (user ID), ``sid``, ``jti``, ``type``, ``iat``,
``exp``. HS256 with ``JWT_SIGNING_KEY``; the algorithm is pinned on decode.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt
from django.conf import settings
from pymongo import ReturnDocument

from backend.common.db import collection
from backend.common.timeutils import ensure_aware, iso, to_mongo_precision, utc_now
from backend.integrations.mongodb.collections import AUTH_SESSIONS

ACCESS = "access"
REFRESH = "refresh"
MAX_TOKEN_LENGTH = 4096


class TokenError(Exception):
    """The token is malformed, has a bad signature, has expired, or is of the wrong
    type."""


@dataclass(frozen=True)
class TokenPair:
    access: str
    access_expires_at: datetime
    refresh: str
    refresh_expires_at: datetime

    def to_dict(self) -> dict:
        return {
            "token_type": "Bearer",
            "access": self.access,
            "access_expires_at": iso(self.access_expires_at),
            "refresh": self.refresh,
            "refresh_expires_at": iso(self.refresh_expires_at),
        }


def _cfg() -> dict:
    return settings.JWT


def encode(
    user_id: str,
    sid: str,
    token_type: str,
    expires_at: datetime,
    jti: str | None = None,
) -> str:
    cfg = _cfg()
    now = utc_now()
    claims = {
        "iss": cfg["ISSUER"],
        "aud": cfg["AUDIENCE"],
        "sub": user_id,
        "sid": sid,
        "jti": jti or uuid.uuid4().hex,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(claims, cfg["SIGNING_KEY"], algorithm=cfg["ALGORITHM"])


def decode(token: str, expected_type: str) -> dict:
    if not token or len(token) > MAX_TOKEN_LENGTH:
        raise TokenError("Invalid token.")
    cfg = _cfg()
    try:
        claims = jwt.decode(
            token,
            cfg["SIGNING_KEY"],
            algorithms=[cfg["ALGORITHM"]],
            audience=cfg["AUDIENCE"],
            issuer=cfg["ISSUER"],
            leeway=cfg["LEEWAY_SECONDS"],
            options={
                "require": ["exp", "iat", "iss", "aud", "sub", "sid", "jti", "type"]
            },
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid token.") from exc
    if claims.get("type") != expected_type:
        raise TokenError("Wrong token type.")
    return claims


class SessionRepository:
    def __init__(self) -> None:
        self.col = collection(AUTH_SESSIONS)

    def create(
        self,
        user_id: str,
        refresh_jti: str,
        expires_at: datetime,
        *,
        user_agent: str = "",
        ip: str | None = None,
    ) -> str:
        sid = uuid.uuid4().hex
        now = utc_now()
        self.col.insert_one(
            {
                "sid": sid,
                "user_id": user_id,
                "refresh_jti": refresh_jti,
                "created_at": now,
                "last_refreshed_at": None,
                "expires_at": expires_at,
                "user_agent": (user_agent or "")[:256],
                "ip": ip,
            }
        )
        return sid

    def get_active(self, sid: str) -> dict | None:
        doc = self.col.find_one({"sid": sid})
        if not doc or ensure_aware(doc["expires_at"]) <= utc_now():
            return None
        return doc

    def rotate(self, sid: str, old_jti: str, new_jti: str) -> bool:
        """Atomically replace the current refresh jti. False if ``old_jti`` is no
        longer current."""
        doc = self.col.find_one_and_update(
            {"sid": sid, "refresh_jti": old_jti},
            {
                "$set": {
                    "refresh_jti": new_jti,
                    "previous_jti": old_jti,
                    "last_refreshed_at": utc_now(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return doc is not None

    def revoke(self, sid: str) -> None:
        self.col.delete_one({"sid": sid})

    def revoke_all_for_user(self, user_id: str, *, keep_sid: str | None = None) -> int:
        query: dict = {"user_id": user_id}
        if keep_sid:
            query["sid"] = {"$ne": keep_sid}
        return self.col.delete_many(query).deleted_count


class JWTService:
    def __init__(self) -> None:
        self.sessions = SessionRepository()
        self.cfg = _cfg()

    def _access_expiry(self, session_expires_at: datetime) -> datetime:
        return min(
            utc_now() + timedelta(minutes=self.cfg["ACCESS_TTL_MINUTES"]),
            session_expires_at,
        )

    def start_session(
        self, user_id: str, *, user_agent: str = "", ip: str | None = None
    ) -> TokenPair:
        session_expires = to_mongo_precision(
            utc_now() + timedelta(hours=self.cfg["REFRESH_TTL_HOURS"])
        )
        refresh_jti = uuid.uuid4().hex
        sid = self.sessions.create(
            user_id, refresh_jti, session_expires, user_agent=user_agent, ip=ip
        )
        access_exp = self._access_expiry(session_expires)
        return TokenPair(
            access=encode(user_id, sid, ACCESS, access_exp),
            access_expires_at=access_exp,
            refresh=encode(user_id, sid, REFRESH, session_expires, jti=refresh_jti),
            refresh_expires_at=session_expires,
        )

    def refresh(self, refresh_token: str) -> tuple[str, TokenPair]:
        """Return ``(user_id, new pair)``. Raises TokenError if the session is
        invalid or the token was replayed."""
        claims = decode(refresh_token, REFRESH)
        session = self.sessions.get_active(claims["sid"])
        if session is None or session["user_id"] != claims["sub"]:
            raise TokenError("Session expired or revoked.")
        new_jti = uuid.uuid4().hex
        if not self.sessions.rotate(claims["sid"], claims["jti"], new_jti):
            current = self.sessions.get_active(claims["sid"])
            if current is not None and self._is_benign_concurrent_refresh(
                current, claims["jti"]
            ):
                # Parallel requests refreshed with the same token: join the current
                # chain.
                new_jti = current["refresh_jti"]
            else:
                # An already-used refresh token: treat it as stolen and end the session.
                self.sessions.revoke(claims["sid"])
                raise TokenError("Refresh token reuse detected; session revoked.")
        session_expires = ensure_aware(session["expires_at"])
        access_exp = self._access_expiry(session_expires)
        return claims["sub"], TokenPair(
            access=encode(claims["sub"], claims["sid"], ACCESS, access_exp),
            access_expires_at=access_exp,
            refresh=encode(
                claims["sub"], claims["sid"], REFRESH, session_expires, jti=new_jti
            ),
            refresh_expires_at=session_expires,
        )

    def _is_benign_concurrent_refresh(self, session: dict, presented_jti: str) -> bool:
        """The token was replaced by a refresh only moments ago (parallel browser
        requests)."""
        rotated_at = ensure_aware(session.get("last_refreshed_at"))
        return (
            session.get("previous_jti") == presented_jti
            and rotated_at is not None
            and utc_now() - rotated_at
            <= timedelta(seconds=self.cfg["REFRESH_REUSE_GRACE_SECONDS"])
        )

    def verify_access(self, access_token: str) -> dict:
        """Signature, expiry and type checks, and the session must still exist."""
        claims = decode(access_token, ACCESS)
        session = self.sessions.get_active(claims["sid"])
        if session is None or session["user_id"] != claims["sub"]:
            raise TokenError("Session expired or revoked.")
        return claims
