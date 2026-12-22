"""Calls from the user's JupyterLab server to the materials platform's REST API.

The platform credential (a scoped, revocable service token issued by the platform when
the hub starts the server, see backend/apps/labhub) lives only in this server process:
it is removed from the environment at start so kernels and terminals do not inherit it,
and the browser never sees it. The browser calls ``/mpp/api/platform/<path>`` on its own
server, which forwards **only** the allow-listed routes below.
"""

from __future__ import annotations

import json
import os
import re

# (method, path regex relative to /api/v1/) -> forwarded. Everything else is refused
# here (and the platform enforces the token's scopes again).
ALLOWED = [
    ("GET", r"calculations/"),
    ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/"),
    ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/results/"),
    ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/results/[a-z_]{1,30}/"),
    ("GET", r"calculations/[A-Za-z0-9_-]{1,64}/(bands|dos|structures|resource-usage)/"),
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
]
_COMPILED = [(m, re.compile(rf"^{p}$")) for m, p in ALLOWED]
MAX_BODY = 4 * 1024 * 1024


class PlatformError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def allowed(method: str, path: str) -> bool:
    return any(m == method and rx.match(path) for m, rx in _COMPILED)


def take_token() -> tuple[str, str]:
    """(api_url, token) from the environment; the token is removed so child processes
    cannot read it."""
    url = os.environ.get("MPP_PLATFORM_API_URL", "").rstrip("/")
    token = os.environ.pop("MPP_PLATFORM_TOKEN", "")
    return url, token


class PlatformClient:
    def __init__(self, api_url: str, token: str, *, timeout: float = 60.0):
        self.api_url = api_url.rstrip("/")
        self._token = token
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.api_url and self._token)

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: str = "",
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        check_allowed: bool = True,
    ) -> tuple[int, bytes]:
        from tornado.httpclient import AsyncHTTPClient, HTTPClientError, HTTPRequest

        path = path.lstrip("/")
        if check_allowed and not allowed(method, path):
            raise PlatformError(
                404, "This platform function is not available from JupyterLab."
            )
        if not self.configured:
            raise PlatformError(
                503,
                "JupyterLab is not connected to the platform (start it from the"
                " platform).",
            )
        if body is not None and len(body) > MAX_BODY:
            raise PlatformError(413, "Request too large.")
        send = {
            "Authorization": f"MppToken {self._token}",
            "Accept": "application/json",
        }
        for key in ("Content-Type", "Idempotency-Key"):
            if headers and headers.get(key):
                send[key] = headers[key]
        url = f"{self.api_url}/{path}" + (f"?{query}" if query else "")
        request = HTTPRequest(
            url,
            method=method,
            headers=send,
            body=body if method != "GET" else None,
            request_timeout=self.timeout,
            follow_redirects=False,
        )
        try:
            resp = await AsyncHTTPClient().fetch(request, raise_error=False)
        except (HTTPClientError, OSError) as exc:
            raise PlatformError(
                502, f"The platform is not reachable ({type(exc).__name__})."
            ) from exc
        if resp.code == 599:
            raise PlatformError(502, "The platform is not reachable.")
        if resp.code in (401, 403):
            raise PlatformError(
                resp.code,
                "Your platform session has ended: reopen JupyterLab from the platform.",
            )
        return resp.code, resp.body or b""

    async def json(self, method: str, path: str, **kwargs):
        status, body = await self.request(method, path, **kwargs)
        if status >= 400:
            try:
                message = (
                    json.loads(body).get("error", {}).get("message")
                    or body.decode()[:300]
                )
            except (ValueError, AttributeError):
                message = body.decode(errors="replace")[:300]
            raise PlatformError(status, message)
        return json.loads(body or b"{}")
