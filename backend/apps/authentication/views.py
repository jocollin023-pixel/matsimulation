"""Authentication API (webapp.md 8: /api/v1/auth/...)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from backend.apps.authentication import serializers as s
from backend.apps.authentication.services import AuthService
from backend.apps.users.repository import UserRepository
from backend.common.throttling import (
    LoginIpThrottle,
    LoginUsernameThrottle,
    RefreshIpThrottle,
    RegisterIpThrottle,
)


def _client_ip(request) -> str | None:
    # DRF's get_ident honours REST_FRAMEWORK["NUM_PROXIES"].
    return BaseThrottle().get_ident(request) or None


def _validated(serializer_cls, request) -> dict:
    serializer = serializer_cls(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class RegisterView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [RegisterIpThrottle]

    def post(self, request):
        data = _validated(s.RegisterSerializer, request)
        user = AuthService().register(**data, ip=_client_ip(request))
        return Response({"user": user.to_public_dict()}, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginIpThrottle, LoginUsernameThrottle]

    def post(self, request):
        data = _validated(s.LoginSerializer, request)
        result = AuthService().login(
            username=data["username"],
            password=data["password"],
            ip=_client_ip(request),
            user_agent=request.META.get("HTTP_USER_AGENT", ""),
        )
        return Response(
            {**result.tokens.to_dict(), "user": result.user.to_public_dict()}
        )


class RefreshView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [RefreshIpThrottle]

    def post(self, request):
        data = _validated(s.RefreshSerializer, request)
        return Response(AuthService().refresh(data["refresh"]).to_dict())


class LogoutView(APIView):
    def post(self, request):
        AuthService().logout(request.auth.sid)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response({"user": request.user.to_public_dict()})

    def patch(self, request):
        data = _validated(s.ProfileUpdateSerializer, request)
        users = UserRepository()
        users.update_profile(request.user.id, **data)
        return Response({"user": users.get_by_id(request.user.id).to_public_dict()})


class ChangePasswordView(APIView):
    def post(self, request):
        data = _validated(s.ChangePasswordSerializer, request)
        AuthService().change_password(
            request.user,
            current_password=data["current_password"],
            new_password=data["new_password"],
            current_sid=request.auth.sid,
            ip=_client_ip(request),
        )
        return Response(
            {"detail": "Password changed. Other sessions have been signed out."}
        )
