import pytest
import requests

from frontend.api_client import ApiClient, ApiError, AuthExpired, error_message

from .conftest import FakeHttp, token_pair

BASE = "http://api.test/api/v1"
EXPIRED = (
    401,
    {"error": {"code": "authentication_failed", "message": "Token has expired."}},
)


def test_success_and_bearer_header():
    http = FakeHttp({("GET", "/auth/me/"): (200, {"user": {"username": "alice"}})})
    assert ApiClient(BASE, token="tok", http=http).me() == {"username": "alice"}
    method, url, kwargs = http.calls[0]
    assert url == f"{BASE}/auth/me/"
    assert kwargs["headers"]["Authorization"] == "Bearer tok"
    assert kwargs["timeout"] == 15.0


def test_login_sends_username_without_auth_header():
    http = FakeHttp({("POST", "/auth/login/"): (200, token_pair())})
    ApiClient(BASE, http=http).login("alice", "pw")
    assert http.calls[0][2]["json"] == {"username": "alice", "password": "pw"}
    assert "Authorization" not in http.calls[0][2]["headers"]


def test_register_payload():
    http = FakeHttp({("POST", "/auth/register/"): (201, {"user": {}})})
    ApiClient(BASE, http=http).register(
        username="bob",
        password="pw",
        full_name="Bob",
        company="Acme",
        position="Engineer",
    )
    assert http.calls[0][2]["json"] == {
        "username": "bob",
        "password": "pw",
        "full_name": "Bob",
        "company": "Acme",
        "position": "Engineer",
    }


def test_204_returns_none():
    http = FakeHttp({("POST", "/auth/logout/"): (204, None)})
    assert ApiClient(BASE, token="t", http=http).logout() is None


def test_error_parsing_with_validation_details():
    body = {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"password": ["This password is too common."]},
        }
    }
    http = FakeHttp({("POST", "/auth/register/"): (400, body)})
    with pytest.raises(ApiError) as info:
        ApiClient(BASE, http=http).register(
            username="bob", password="password", full_name="B"
        )
    assert info.value.status == 400 and info.value.code == "validation_error"
    assert error_message(info.value) == "Password: This password is too common."


class SequencedHttp(FakeHttp):
    """Returns 401 for the first call to a path, then the configured route."""

    def __init__(self, routes, fail_first_on):
        super().__init__(routes)
        self.fail_first_on = fail_first_on
        self.failed = False

    def request(self, method, url, **kwargs):
        if url.endswith(self.fail_first_on) and not self.failed:
            self.failed = True
            self.calls.append((method, url, kwargs))
            from .conftest import FakeResponse

            return FakeResponse(*EXPIRED)
        return super().request(method, url, **kwargs)


def test_401_triggers_refresh_and_retry():
    new = token_pair(access="acc2", refresh="ref2")
    http = SequencedHttp(
        {
            ("GET", "/auth/me/"): (200, {"user": {"username": "alice"}}),
            ("POST", "/auth/refresh/"): (200, new),
        },
        fail_first_on="/auth/me/",
    )
    seen = []
    client = ApiClient(
        BASE, token="acc1", refresh_token="ref1", on_tokens=seen.append, http=http
    )
    assert client.me() == {"username": "alice"}
    urls = [(m, u.rsplit("/api/v1", 1)[1]) for m, u, _ in http.calls]
    assert urls == [
        ("GET", "/auth/me/"),
        ("POST", "/auth/refresh/"),
        ("GET", "/auth/me/"),
    ]
    assert http.calls[1][2]["json"] == {"refresh": "ref1"}
    assert "Authorization" not in http.calls[1][2]["headers"]
    assert http.calls[2][2]["headers"]["Authorization"] == "Bearer acc2"
    assert seen == [new] and client.refresh_token == "ref2"


def test_failed_refresh_raises_auth_expired():
    http = FakeHttp(
        {
            ("GET", "/auth/me/"): EXPIRED,
            ("POST", "/auth/refresh/"): (
                401,
                {"error": {"code": "invalid_refresh_token", "message": "x"}},
            ),
        }
    )
    with pytest.raises(AuthExpired):
        ApiClient(BASE, token="a", refresh_token="r", http=http).me()


def test_401_without_refresh_token_is_auth_expired_but_not_on_login():
    http = FakeHttp(
        {
            ("GET", "/auth/me/"): EXPIRED,
            ("POST", "/auth/login/"): (
                401,
                {"error": {"code": "invalid_credentials", "message": "bad"}},
            ),
        }
    )
    with pytest.raises(AuthExpired):
        ApiClient(BASE, token="t", http=http).me()
    with pytest.raises(ApiError) as info:
        ApiClient(BASE, http=http).login("alice", "x")
    assert not isinstance(info.value, AuthExpired)
    assert not any(u.endswith("/auth/refresh/") for _, u, _ in http.calls)


def test_network_failure_becomes_api_error():
    http = FakeHttp({}, exc=requests.ConnectionError("down"))
    with pytest.raises(ApiError) as info:
        ApiClient(BASE, http=http).dashboard_summary()
    assert info.value.code == "backend_unreachable" and info.value.status == 503


def test_list_calculations_params():
    http = FakeHttp({("GET", "/calculations/"): (200, {"results": [], "count": 0})})
    ApiClient(BASE, token="t", http=http).list_calculations(
        search="Si", status="running", page=2, page_size=10
    )
    assert http.calls[0][2]["params"] == {
        "page": 2,
        "page_size": 10,
        "search": "Si",
        "status": "running",
    }
