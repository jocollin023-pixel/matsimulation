"""Authentication use cases. Views stay thin; all rules live here.

Users log in with a username. No email is stored, so there is no
self-service password reset: administrators reset passwords
(``manage.py reset_password`` now, admin API in Phase 6).
"""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.authentication.jwt_tokens import JWTService, TokenError, TokenPair
from backend.apps.users.domain import AppUser
from backend.apps.users.repository import UserRepository
from backend.common.exceptions import (
    AccountDisabled,
    InvalidCredentials,
    InvalidRefreshToken,
    RegistrationClosed,
)

# Hash checked when the username is unknown, so response time does not reveal which
# usernames exist.
_DUMMY_HASH = make_password("dummy-password-for-timing-equalisation")


@dataclass
class LoginResult:
    tokens: TokenPair
    user: AppUser


@dataclass
class _PasswordCandidate:
    username: str
    full_name: str


def validate_new_password(
    password: str, *, username: str, full_name: str, field: str = "password"
) -> None:
    try:
        password_validation.validate_password(
            password, user=_PasswordCandidate(username, full_name)
        )
    except DjangoValidationError as exc:
        raise ValidationError({field: list(exc.messages)}) from exc


class AuthService:
    def __init__(self) -> None:
        self.users = UserRepository()
        self.jwt = JWTService()
        self.audit = AuditLog()

    def register(
        self,
        *,
        username: str,
        password: str,
        full_name: str,
        company: str = "",
        position: str = "",
        ip: str | None = None,
    ) -> AppUser:
        if not settings.APP_AUTH["REGISTRATION_OPEN"]:
            raise RegistrationClosed()
        validate_new_password(password, username=username, full_name=full_name)
        user = self.users.create(
            username=username,
            password_hash=make_password(password),
            full_name=full_name,
            company=company,
            position=position,
        )
        self.audit.record(
            "user.registered",
            actor_id=user.id,
            target_type="user",
            target_id=user.id,
            ip=ip,
        )
        return user

    def login(
        self,
        *,
        username: str,
        password: str,
        ip: str | None = None,
        user_agent: str = "",
    ) -> LoginResult:
        user = self.users.get_by_username(username)
        if user is None:
            check_password(password, _DUMMY_HASH)
            raise InvalidCredentials()

        # re-hash if hasher settings changed
        def _upgrade_hash(
            raw_password: str,
        ) -> None:
            self.users.set_password_hash(user.id, make_password(raw_password))

        if not check_password(password, user.password_hash, setter=_upgrade_hash):
            self.audit.record(
                "auth.login_failed",
                actor_id=user.id,
                target_type="user",
                target_id=user.id,
                ip=ip,
            )
            raise InvalidCredentials()
        if not user.is_active:
            raise AccountDisabled()

        tokens = self.jwt.start_session(user.id, user_agent=user_agent, ip=ip)
        self.users.set_last_login(user.id)
        return LoginResult(tokens=tokens, user=self.users.get_by_id(user.id))

    def refresh(self, refresh_token: str) -> TokenPair:
        try:
            user_id, tokens = self.jwt.refresh(refresh_token)
        except TokenError as exc:
            raise InvalidRefreshToken() from exc
        user = self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            self.jwt.sessions.revoke_all_for_user(user_id)
            raise InvalidRefreshToken()
        return tokens

    def logout(self, sid: str) -> None:
        from backend.apps.labhub import tokens as lab_tokens

        self.jwt.sessions.revoke(sid)
        # JupyterLab sessions started from this platform session
        lab_tokens.revoke_for_session(sid)

    def change_password(
        self,
        user: AppUser,
        *,
        current_password: str,
        new_password: str,
        current_sid: str,
        ip: str | None = None,
    ) -> None:
        if not check_password(current_password, user.password_hash):
            raise ValidationError(
                {"current_password": ["Current password is incorrect."]}
            )
        validate_new_password(
            new_password,
            username=user.username,
            full_name=user.full_name,
            field="new_password",
        )
        self.users.set_password_hash(user.id, make_password(new_password))
        # Sign out every other session; keep the one that made the change.
        self.jwt.sessions.revoke_all_for_user(user.id, keep_sid=current_sid)
        from backend.apps.labhub import tokens as lab_tokens

        lab_tokens.revoke_for_user(user.id, "password changed")
        self.audit.record(
            "user.password_changed",
            actor_id=user.id,
            target_type="user",
            target_id=user.id,
            ip=ip,
        )
