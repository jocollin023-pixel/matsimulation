"""HMAC authentication of the hub's server-to-server calls (no user session involved).

Headers::

    X-MPP-Hub-Timestamp: <unix seconds>
    X-MPP-Hub-Nonce:     <16-64 url-safe characters, never reused>
    X-MPP-Hub-Signature: v1=<hex HMAC-SHA256(secret,
    "<ts>\\n<nonce>\\n<METHOD>\\n<path>\\n" + body)>

The timestamp must be within ``LAB_SIGNATURE_MAX_SKEW_SECONDS``, and a nonce is accepted
once (stored with a TTL), so captured requests cannot be replayed. Both the current and
the previous secret are accepted, so the secret can be rotated without downtime.
jupyter/hub/mpp_jupyterhub/platform.py implements the signing side.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from datetime import timedelta

from pymongo.errors import DuplicateKeyError
from rest_framework.permissions import BasePermission

from backend.apps.labhub import config
from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import LAB_NONCES

NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def signature(
    secret: bytes, ts: str, nonce: str, method: str, path: str, body: bytes
) -> str:
    msg = f"{ts}\n{nonce}\n{method.upper()}\n{path}\n".encode() + body
    return "v1=" + hmac.new(secret, msg, hashlib.sha256).hexdigest()


def verify(request) -> tuple[bool, str]:
    """(ok, reason). ``request`` is a DRF/Django request; the body is read raw."""
    if not config.hub_configured():
        return False, "lab not configured"
    ts = request.headers.get("X-MPP-Hub-Timestamp", "")
    nonce = request.headers.get("X-MPP-Hub-Nonce", "")
    sig = request.headers.get("X-MPP-Hub-Signature", "")
    if not ts.isdigit() or not NONCE_RE.match(nonce) or not sig.startswith("v1="):
        return False, "missing signature"
    skew = config.lab()["SIGNATURE_MAX_SKEW_SECONDS"]
    if abs(time.time() - int(ts)) > skew:
        return False, "stale signature"
    body = request.body or b""
    path = request.get_full_path()
    if not any(
        hmac.compare_digest(signature(s, ts, nonce, request.method, path, body), sig)
        for s in config.hub_secrets()
    ):
        return False, "bad signature"
    try:
        collection(LAB_NONCES).insert_one(
            {"nonce": nonce, "expires_at": utc_now() + timedelta(seconds=2 * skew)}
        )
    except DuplicateKeyError:
        return False, "replayed request"
    return True, ""


class HubSignature(BasePermission):
    message = "Hub signature required."

    def has_permission(self, request, view) -> bool:
        ok, reason = verify(
            request._request if hasattr(request, "_request") else request
        )
        if not ok:
            self.message = f"Hub signature required ({reason})."
        return ok
