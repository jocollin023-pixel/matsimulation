"""HMAC signing of the hub's calls to the platform (stdlib only).

Must stay byte-for-byte compatible with backend/apps/labhub/hub_auth.py
(tests/backend/test_labhub.py and tests/jupyter/test_hub.py check it against the same
vector).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time


def signature(
    secret: bytes, ts: str, nonce: str, method: str, path: str, body: bytes
) -> str:
    msg = f"{ts}\n{nonce}\n{method.upper()}\n{path}\n".encode() + body
    return "v1=" + hmac.new(secret, msg, hashlib.sha256).hexdigest()


def signed_headers(
    secret: str, method: str, path: str, body: bytes = b""
) -> dict[str, str]:
    """Headers for one request. ``path`` is the URL path plus query string, as the
    platform sees it."""
    ts = str(int(time.time()))
    nonce = secrets.token_urlsafe(24)
    return {
        "X-MPP-Hub-Timestamp": ts,
        "X-MPP-Hub-Nonce": nonce,
        "X-MPP-Hub-Signature": signature(
            secret.encode(), ts, nonce, method, path, body
        ),
    }


# A fixed vector shared by both sides' tests.
TEST_VECTOR = {
    "secret": b"k" * 32,
    "ts": "1700000000",
    "nonce": "abcdefghijklmnop",
    "method": "POST",
    "path": "/api/v1/lab/hub/redeem/",
    "body": b'{"ticket": "t"}',
}
