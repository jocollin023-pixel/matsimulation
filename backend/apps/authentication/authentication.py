"""DRF authentication with JWT access tokens bound to MongoDB sessions (webapp.md
2.2)."""

from __future__ import annotations

from dataclasses import dataclass

from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from backend.apps.authentication.jwt_tokens import JWTService, TokenError
from backend.apps.users.repository import UserRepository


@dataclass(frozen=True)
class TokenContext:
    """Available as ``request.auth`` on authenticated requests."""

    sid: str
    claims: dict


class JWTAuthentication(BaseAuthentication):
    keyword = b"bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Invalid Authorization header.")
        try:
            token = parts[1].decode("ascii")
            claims = JWTService().verify_access(token)
        except (UnicodeDecodeError, TokenError) as exc:
            raise AuthenticationFailed(
                str(exc) if isinstance(exc, TokenError) else "Invalid token."
            ) from exc

        user = UserRepository().get_by_id(claims["sub"])
        if user is None or not user.is_active:
            raise AuthenticationFailed("Account is not active.")
        return user, TokenContext(sid=claims["sid"], claims=claims)

    def authenticate_header(self, request) -> str:
        # Makes DRF answer unauthenticated requests with 401 instead of 403.
        return 'Bearer realm="api"'
