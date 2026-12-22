"""Frontend test setup. Runs in the frontend venv: ``pytest tests/frontend``.

The backend is never contacted: tests inject a fake HTTP layer into ApiClient.
"""

import os
import sys
from datetime import UTC
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["APP_ENV"] = "testing"

import pytest  # noqa: E402

from frontend.api_client import ApiClient  # noqa: E402
from frontend.app import create_app  # noqa: E402
from frontend.config import FrontendSettings  # noqa: E402

TEST_SETTINGS = FrontendSettings(
    app_env="testing",
    debug=False,
    secret_key="test-secret",
    backend_api_url="http://api.test/api/v1",
    api_timeout_seconds=1,
    session_cookie_secure=False,
    session_lifetime_hours=1,
    allowed_origins=(),
    behind_proxy=False,
    host="127.0.0.1",
    port=8050,
)


class FakeResponse:
    def __init__(self, status: int, body=None, headers: dict | None = None):
        self.status_code = status
        self._body = body
        self.ok = 200 <= status < 300
        self.headers = headers or {}

    def json(self):
        if self._body is None or isinstance(self._body, bytes):
            raise ValueError("no body")
        return self._body

    @property
    def content(self) -> bytes:
        return self._body if isinstance(self._body, bytes) else b""


class FakeHttp:
    """Records requests and replies from a {(method, path_suffix): (status, body)}
    table."""

    def __init__(self, routes: dict, exc: Exception | None = None):
        self.routes = routes
        self.exc = exc
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.exc:
            raise self.exc
        for (m, suffix), reply in self.routes.items():
            if m == method and url.endswith(suffix):
                return FakeResponse(*reply)  # (status, body) or (status, body, headers)
        return FakeResponse(
            404, {"error": {"code": "not_found", "message": "Not found."}}
        )


def iso_in(seconds: int) -> str:
    from datetime import datetime, timedelta

    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


def token_pair(access="acc", refresh="ref", access_in=900, refresh_in=3600) -> dict:
    return {
        "token_type": "Bearer",
        "access": access,
        "access_expires_at": iso_in(access_in),
        "refresh": refresh,
        "refresh_expires_at": iso_in(refresh_in),
    }


USER = {
    "id": "1",
    "username": "alice",
    "full_name": "Alice",
    "role": "user",
    "company": "Acme",
    "position": "Researcher",
}


@pytest.fixture(scope="session")
def app():
    return create_app(TEST_SETTINGS)


@pytest.fixture
def client(app):
    return app.server.test_client()


@pytest.fixture
def fake_api(monkeypatch):
    """Patch public/session clients used by callbacks and pages to use a FakeHttp."""

    def _install(routes: dict, *modules):
        http = FakeHttp(routes)

        def make_public():
            return ApiClient(TEST_SETTINGS.backend_api_url, http=http)

        def make_session():
            from frontend import session as s

            return ApiClient(
                TEST_SETTINGS.backend_api_url,
                token=s.current_token(),
                refresh_token=s.current_refresh_token(),
                on_tokens=s.update_tokens,
                http=http,
            )

        for module in modules:
            if hasattr(module, "public_client"):
                monkeypatch.setattr(module, "public_client", make_public)
            if hasattr(module, "session_client"):
                monkeypatch.setattr(module, "session_client", make_session)
        return http

    return _install
