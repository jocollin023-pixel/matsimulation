"""Lab API (mounted at /api/v1/lab/).

Users (platform session):    GET status/, POST launch/
JupyterLab (MppToken):       POST audit/
Administrators:              GET/POST admin/users/<id>/hpc-account/, POST
                             admin/users/<id>/hpc-account/lock/
Hub (HMAC, no session):      POST hub/redeem/, GET hub/users/<unix name>/, POST
                             hub/tokens/renew/,
                             POST hub/tokens/revoke/, GET hub/policy/
"""

from __future__ import annotations

import json
import re

from rest_framework import status as http
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from backend.apps.administration import policies
from backend.apps.administration.audit import AuditLog
from backend.apps.authentication.authentication import TokenContext
from backend.apps.labhub import config, hpc_accounts, tickets, tokens
from backend.apps.labhub.hub_auth import HubSignature
from backend.apps.users.repository import UserRepository
from backend.common.permissions import IsAdmin, IsExpertOrAdmin
from backend.common.timeutils import iso

AUDIT_ACTION = re.compile(r"^[a-z_]{1,30}(\.[a-z_]{1,30}){1,2}$")
MAX_AUDIT_EVENTS = 50
MAX_AUDIT_DETAILS = 4096


def _ip(request) -> str | None:
    return BaseThrottle().get_ident(request) or None


def _body(request) -> dict:
    if not isinstance(request.data, dict):
        raise ValidationError({"body": ["Must be a JSON object."]})
    return request.data


def lab_policy() -> dict:
    values = policies.current()
    return {
        "max_cores": min(values["lab_max_cores"], values["cores_per_node"]),
        "max_memory_gb": values["lab_max_memory_gb"],
        "max_hours": values["lab_max_hours"],
        "max_env_mb": values["lab_max_env_mb"],
        "cores_per_node": values["cores_per_node"],
    }


def launch_state(user) -> tuple[bool, str, dict | None]:
    """(can_launch, reason, account)."""
    account = hpc_accounts.get(user.id)
    if not config.hub_configured():
        return (
            False,
            "JupyterLab on the cluster is not configured on this platform.",
            account,
        )
    if not (user.is_admin or user.is_expert):
        return False, "JupyterLab is available to experts and administrators.", account
    if account is None:
        return (
            False,
            (
                "You have no Unix account on the cluster yet; ask an administrator to"
                " create it."
            ),
            account,
        )
    if account["state"] == hpc_accounts.LOCKED:
        return False, "Your Unix account is locked; contact an administrator.", account
    if account["state"] != hpc_accounts.ACTIVE:
        return (
            False,
            "Your Unix account is not ready yet; contact an administrator.",
            account,
        )
    return True, "", account


def hub_user(user, account: dict | None) -> dict:
    allowed, reason, _ = (
        launch_state(user)
        if user and user.is_active
        else (False, "Account is disabled.", None)
    )
    return {
        "platform_user_id": user.id if user else None,
        "platform_username": user.username if user else None,
        "name": account["unix_username"] if account else None,
        "uid": account["uid"] if account else None,
        "gid": account["gid"] if account else None,
        "home": account.get("home") if account else None,
        "full_name": user.full_name if user else "",
        "admin": bool(user and user.is_admin),
        "allowed": allowed,
        "reason": reason,
    }


# --- users ----------------------------------------------------------------------------
class LabStatusView(APIView):
    def get(self, request):
        can, reason, account = launch_state(request.user)
        return Response(
            {
                "configured": config.hub_configured(),
                "hub_url": config.lab()["HUB_URL"] or None,
                "can_launch": can,
                "reason": reason,
                "account": hpc_accounts.public(account),
                "policy": lab_policy(),
            }
        )


class LabLaunchView(APIView):
    """Issue a single-use ticket; the frontend posts it to the hub in a form (new
    tab)."""

    permission_classes = [IsExpertOrAdmin]

    def post(self, request):
        if not isinstance(request.auth, TokenContext):
            raise PermissionDenied("Start JupyterLab from the platform.")
        can, reason, _ = launch_state(request.user)
        if not can:
            raise PermissionDenied(reason)
        raw, expires = tickets.issue(request.user.id, request.auth.sid)
        AuditLog().record(
            "lab.launch",
            actor_id=request.user.id,
            target_type="user",
            target_id=request.user.id,
            ip=_ip(request),
        )
        return Response(
            {
                "action": f"{config.lab()['HUB_URL']}/hub/mpp-login",
                "ticket": raw,
                "expires_at": iso(expires),
            },
            status=http.HTTP_201_CREATED,
        )


class LabAuditView(APIView):
    """Audit events from a user's JupyterLab server (package operations, submissions,
    imports)."""

    permission_classes = [IsExpertOrAdmin]

    def post(self, request):
        events = _body(request).get("events")
        if not isinstance(events, list) or not 0 < len(events) <= MAX_AUDIT_EVENTS:
            raise ValidationError({"events": [f"Send 1-{MAX_AUDIT_EVENTS} events."]})
        clean = []
        for event in events:
            action = event.get("action") if isinstance(event, dict) else None
            details = event.get("details", {}) if isinstance(event, dict) else None
            if (
                not isinstance(action, str)
                or not AUDIT_ACTION.match(action)
                or not isinstance(details, dict)
            ):
                raise ValidationError(
                    {
                        "events": [
                            "Each event needs an action like 'package.install' and details."
                        ]
                    }
                )
            if len(json.dumps(details, default=str)) > MAX_AUDIT_DETAILS:
                raise ValidationError({"events": ["Event details are too large."]})
            clean.append((action, {**details, "at": str(event.get("at", ""))[:40]}))
        log = AuditLog()
        for action, details in clean:
            log.record(
                f"lab.{action}",
                actor_id=request.user.id,
                target_type="user",
                target_id=request.user.id,
                details=details,
                ip=_ip(request),
            )
        return Response({"recorded": len(clean)}, status=http.HTTP_201_CREATED)


# --- administrators -------------------------------------------------------------------
class AdminHpcAccountView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request, user_id: str):
        user = UserRepository().get_by_id(user_id)
        if user is None:
            raise ValidationError({"user_id": ["Unknown user."]})
        return Response(
            {
                **hpc_accounts.status(user_id),
                "suggested_name": hpc_accounts.suggested_name(user),
                "active_tokens": tokens.active_count(user_id),
            }
        )

    def post(self, request, user_id: str):
        data = _body(request)
        name = data.get("unix_username")
        if name is not None and not isinstance(name, str):
            raise ValidationError({"unix_username": ["Must be a string."]})
        result = hpc_accounts.create(
            user_id,
            actor=request.user,
            unix_username=name or None,
            dry_run=bool(data.get("dry_run")),
            ip=_ip(request),
        )
        return Response(
            result,
            status=http.HTTP_200_OK if result["dry_run"] else http.HTTP_201_CREATED,
        )


class AdminHpcAccountLockView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, user_id: str):
        data = _body(request)
        if not isinstance(data.get("locked"), bool):
            raise ValidationError({"locked": ["Must be true or false."]})
        account = hpc_accounts.set_locked(
            user_id,
            locked=data["locked"],
            actor=request.user,
            reason=str(data.get("reason", ""))[:200],
            ip=_ip(request),
        )
        return Response({"account": account})


# --- hub (server to server) -----------------------------------------------------------
class HubView(APIView):
    authentication_classes: list = []
    permission_classes = [HubSignature]
    throttle_classes: list = []


class HubRedeemView(HubView):
    def post(self, request):
        doc = tickets.redeem(str(_body(request).get("ticket", "")))
        if doc is None:
            return Response(
                {
                    "error": {
                        "code": "invalid_ticket",
                        "message": (
                            "The link has expired; start "
                            "JupyterLab from the platform again."
                        ),
                    }
                },
                status=http.HTTP_403_FORBIDDEN,
            )
        user = UserRepository().get_by_id(doc["user_id"])
        account = hpc_accounts.get(doc["user_id"])
        info = hub_user(user, account)
        if not info["allowed"]:
            return Response(
                {"error": {"code": "not_allowed", "message": info["reason"]}},
                status=http.HTTP_403_FORBIDDEN,
            )
        raw, expires, token_id = tokens.issue(user.id, sid=doc.get("sid"))
        AuditLog().record(
            "lab.login",
            actor_id=user.id,
            target_type="user",
            target_id=user.id,
            details={"unix_username": info["name"], "token_id": token_id},
        )
        return Response(
            {
                "user": info,
                "token": raw,
                "token_expires_at": iso(expires),
                "policy": lab_policy(),
            }
        )


class HubUserView(HubView):
    """Used by the authenticator's refresh_user: is this person still allowed?"""

    def get(self, request, unix_username: str):
        account = hpc_accounts.get_by_unix_name(unix_username)
        user = UserRepository().get_by_id(account["user_id"]) if account else None
        if user is None:
            return Response(
                {"error": {"code": "not_found", "message": "Unknown user."}},
                status=http.HTTP_404_NOT_FOUND,
            )
        return Response({"user": hub_user(user, account)})


class HubTokenRenewView(HubView):
    def post(self, request):
        doc = tokens.lookup(str(_body(request).get("token", "")))
        if doc is None:
            return Response(
                {
                    "error": {
                        "code": "invalid_token",
                        "message": "Token expired or revoked.",
                    }
                },
                status=http.HTTP_403_FORBIDDEN,
            )
        user = UserRepository().get_by_id(doc["user_id"])
        info = hub_user(user, hpc_accounts.get(doc["user_id"]))
        if not info["allowed"]:
            tokens.revoke_for_user(doc["user_id"], "no longer allowed")
            return Response(
                {"error": {"code": "not_allowed", "message": info["reason"]}},
                status=http.HTTP_403_FORBIDDEN,
            )
        raw, expires, _ = tokens.issue(
            doc["user_id"], sid=doc.get("sid"), scopes=tuple(doc["scopes"])
        )
        tokens.revoke(str(request.data["token"]), "renewed")
        return Response({"token": raw, "token_expires_at": iso(expires)})


class HubTokenRevokeView(HubView):
    def post(self, request):
        account = hpc_accounts.get_by_unix_name(
            str(_body(request).get("unix_username", ""))
        )
        revoked = (
            tokens.revoke_for_user(account["user_id"], "revoked by the hub")
            if account
            else 0
        )
        return Response({"revoked": revoked})


class HubPolicyView(HubView):
    def get(self, request):
        return Response({"policy": lab_policy()})
