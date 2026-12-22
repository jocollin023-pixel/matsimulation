"""Input validation for authentication endpoints (plain DRF serializers, no ORM)."""

from rest_framework import serializers

from backend.apps.users.domain import USERNAME_PATTERN

_PASSWORD = {"write_only": True, "trim_whitespace": False, "max_length": 256}
_USERNAME_ERROR = (
    "3-32 characters: letters, digits, '.', '_' or '-', starting with a letter or"
    " digit."
)


class RegisterSerializer(serializers.Serializer):
    username = serializers.RegexField(
        USERNAME_PATTERN, max_length=32, error_messages={"invalid": _USERNAME_ERROR}
    )
    password = serializers.CharField(**_PASSWORD)
    full_name = serializers.CharField(max_length=200)
    company = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    position = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=32)
    password = serializers.CharField(**_PASSWORD)


class RefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField(max_length=4096)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(**_PASSWORD)
    new_password = serializers.CharField(**_PASSWORD)


class ProfileUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=200, required=False)
    company = serializers.CharField(max_length=200, required=False, allow_blank=True)
    position = serializers.CharField(max_length=200, required=False, allow_blank=True)
