"""Domain errors and a uniform JSON error format: ``{"error": {"code", "message",
"details"}}``."""

from __future__ import annotations

import logging

from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response

logger = logging.getLogger(__name__)


class AppError(APIException):
    """Base class for expected, user-facing domain errors."""

    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "error"
    default_detail = "The request could not be processed."


class InvalidCredentials(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = "invalid_credentials"
    default_detail = "Invalid username or password."


class AccountDisabled(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "account_disabled"
    default_detail = "This account is disabled."


class UsernameTaken(AppError):
    status_code = status.HTTP_409_CONFLICT
    default_code = "username_taken"
    default_detail = "This username is already taken."


class RegistrationClosed(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "registration_closed"
    default_detail = "Registration is currently closed."


class InvalidRefreshToken(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = "invalid_refresh_token"
    default_detail = "The session has expired or was revoked. Please log in again."


class NotFound(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    default_code = "not_found"
    default_detail = "Not found."


def api_exception_handler(exc, context):
    # Imported lazily: rest_framework.views loads the DRF auth classes, which import
    # this module.
    from rest_framework.views import exception_handler

    if isinstance(exc, (ServerSelectionTimeoutError, ConnectionFailure)):
        logger.error("MongoDB unavailable: %s", exc)
        return Response(
            {
                "error": {
                    "code": "service_unavailable",
                    "message": "Database is unavailable.",
                    "details": None,
                }
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    response = exception_handler(exc, context)
    if response is None:
        return None  # unexpected error -> Django 500 (logged)

    data = response.data
    if isinstance(exc, ValidationError):
        body = {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": data,
        }
    elif isinstance(data, dict) and "detail" in data:
        code = exc.get_codes() if isinstance(exc, APIException) else "error"
        body = {
            "code": code if isinstance(code, str) else "error",
            "message": str(data["detail"]),
            "details": None,
        }
    else:
        body = {"code": "error", "message": "Request failed.", "details": data}
    response.data = {"error": body}
    return response


class FileTooLarge(AppError):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_code = "file_too_large"
    default_detail = "The file is too large to download through the web interface."
