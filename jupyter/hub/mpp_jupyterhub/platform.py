"""The hub's client for the platform's lab API (/api/v1/lab/hub/...), HMAC-signed,
over HTTPS."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlparse

from tornado.httpclient import AsyncHTTPClient, HTTPClientError, HTTPRequest

from .signing import signed_headers


class PlatformUnavailable(RuntimeError):
    """The platform could not be reached or answered with a server error."""


class PlatformAPI:
    def __init__(
        self,
        api_url: str,
        secret: str,
        *,
        timeout: float = 15.0,
        ca_file: str | None = None,
        client: AsyncHTTPClient | None = None,
    ):
        if not api_url:
            raise ValueError("platform_api_url is not configured")
        if len(secret or "") < 32:
            raise ValueError("MPP_HUB_SECRET must be set (at least 32 characters)")
        self.api_url = api_url.rstrip("/")
        self._secret = secret
        self.timeout = timeout
        self.ca_file = ca_file
        self.client = client or AsyncHTTPClient()

    def __repr__(self) -> str:  # never print the secret
        return f"PlatformAPI({self.api_url!r})"

    async def call(
        self, method: str, rel: str, body: dict | None = None
    ) -> tuple[int, dict[str, Any]]:
        url = f"{self.api_url}/lab/hub/{rel}"
        raw = json.dumps(body).encode() if body is not None else b""
        parsed = urlparse(url)
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            **signed_headers(self._secret, method, path, raw),
        }
        request = HTTPRequest(
            url,
            method=method,
            headers=headers,
            body=raw if method != "GET" else None,
            request_timeout=self.timeout,
            connect_timeout=self.timeout,
            ca_certs=self.ca_file,
            validate_cert=True,
            follow_redirects=False,
        )
        try:
            resp = await self.client.fetch(request, raise_error=False)
        except (OSError, HTTPClientError) as exc:
            raise PlatformUnavailable(
                f"platform not reachable: {type(exc).__name__}"
            ) from None
        if resp.code == 599 or resp.code >= 500:
            raise PlatformUnavailable(f"platform answered {resp.code}")
        try:
            data = json.loads(resp.body or b"{}")
        except ValueError:
            data = {}
        return resp.code, data

    async def redeem(self, ticket: str) -> tuple[int, dict]:
        return await self.call("POST", "redeem/", {"ticket": ticket})

    async def user(self, unix_name: str) -> tuple[int, dict]:
        return await self.call("GET", f"users/{quote(unix_name, safe='')}/")

    async def renew(self, token: str) -> tuple[int, dict]:
        return await self.call("POST", "tokens/renew/", {"token": token})

    async def revoke(self, unix_name: str) -> tuple[int, dict]:
        return await self.call("POST", "tokens/revoke/", {"unix_username": unix_name})

    async def policy(self) -> tuple[int, dict]:
        return await self.call("GET", "policy/")
