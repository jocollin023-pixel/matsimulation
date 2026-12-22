from datetime import timedelta
from io import StringIO

import jwt
import pytest
from django.conf import settings
from django.core.management import call_command
from rest_framework.test import APIClient

from backend.apps.authentication import jwt_tokens
from backend.apps.users.repository import UserRepository
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import AUTH_SESSIONS, USERS
from shared.enums import AccountStatus

from .conftest import PASSWORD, login, login_tokens

REGISTER = "/api/v1/auth/register/"
REFRESH = "/api/v1/auth/refresh/"
ME = "/api/v1/auth/me/"
NEW_PASSWORD = "Another-Strong-Passphrase-7"


def _register(api, **overrides):
    data = {
        "username": "bob",
        "password": PASSWORD,
        "full_name": "Bob Builder",
        "company": "Acme",
        "position": "Engineer",
        **overrides,
    }
    return api.post(REGISTER, data, format="json")


def _bearer(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


# --- registration and profile ------------------------------------------------------


def test_register_creates_user_with_profile_and_no_email(api, col):
    resp = _register(api, username="Bob.B")
    assert resp.status_code == 201
    user = resp.json()["user"]
    assert user["username"] == "Bob.B"
    assert (user["full_name"], user["company"], user["position"]) == (
        "Bob Builder",
        "Acme",
        "Engineer",
    )
    assert user["status"] == "active" and user["role"] == "user"
    assert "email" not in user and "password_hash" not in user
    doc = col(USERS).find_one({"username_normalized": "bob.b"})
    assert doc["password_hash"].startswith("argon2$")
    assert not any("email" in key for key in doc)


def test_company_and_position_are_optional(api):
    resp = api.post(
        REGISTER,
        {"username": "bob", "password": PASSWORD, "full_name": "Bob"},
        format="json",
    )
    assert resp.status_code == 201
    assert (
        resp.json()["user"]["company"] == "" and resp.json()["user"]["position"] == ""
    )


def test_register_rejects_duplicate_username_case_insensitively(api, make_user):
    make_user("bob")
    resp = _register(api, username="BOB")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "username_taken"


@pytest.mark.parametrize(
    "username", ["ab", "-bob", "bob smith", "bob@example.org", "x" * 33, "b$ob"]
)
def test_register_rejects_invalid_usernames(api, username):
    resp = _register(api, username=username)
    assert resp.status_code == 400
    assert "username" in resp.json()["error"]["details"]


@pytest.mark.parametrize("password", ["short", "password1234", "1234567890123"])
def test_register_rejects_weak_passwords(api, password):
    resp = _register(api, password=password)
    assert resp.status_code == 400
    err = resp.json()["error"]
    assert err["code"] == "validation_error" and "password" in err["details"]


@pytest.mark.parametrize(
    "username,password,label",
    [("bob.builder", "bob.builder.x", "username"), ("xq7", "Bob Builder", "full name")],
)
def test_register_rejects_passwords_similar_to_profile(api, username, password, label):
    resp = _register(api, username=username, password=password)
    assert resp.status_code == 400
    assert any(label in m for m in resp.json()["error"]["details"]["password"])


def test_register_closed(api, monkeypatch):
    monkeypatch.setitem(settings.APP_AUTH, "REGISTRATION_OPEN", False)
    assert _register(api).status_code == 403


def test_update_profile(auth_client):
    client, _ = auth_client()
    resp = client.patch(
        ME,
        {"full_name": "Alice B.", "company": "New Co", "position": "Lead Scientist"},
        format="json",
    )
    assert resp.status_code == 200
    user = resp.json()["user"]
    assert (user["full_name"], user["company"], user["position"]) == (
        "Alice B.",
        "New Co",
        "Lead Scientist",
    )


def test_profile_cannot_change_protected_fields(auth_client):
    client, _ = auth_client()
    resp = client.patch(
        ME, {"role": "admin", "status": "active", "username": "root"}, format="json"
    )
    assert resp.status_code == 200
    assert (
        resp.json()["user"]["role"] == "user"
        and resp.json()["user"]["username"] == "alice"
    )


# --- login and JWT ----------------------------------------------------------------


def test_login_returns_jwt_pair_and_me_works(api, make_user):
    make_user("alice")
    body = login_tokens(api, "ALICE")
    assert body["token_type"] == "Bearer" and body["user"]["username"] == "alice"
    claims = jwt.decode(
        body["access"],
        settings.JWT["SIGNING_KEY"],
        algorithms=["HS256"],
        audience=settings.JWT["AUDIENCE"],
        issuer=settings.JWT["ISSUER"],
    )
    assert (
        claims["type"] == "access"
        and claims["sub"] == body["user"]["id"]
        and claims["sid"]
    )
    resp = _bearer(body["access"]).get(ME)
    assert resp.status_code == 200 and resp.json()["user"]["last_login_at"] is not None


def test_access_token_lifetime_is_short(api, make_user):
    make_user()
    body = login_tokens(api, "alice")
    access = jwt.decode(body["access"], options={"verify_signature": False})
    refresh = jwt.decode(body["refresh"], options={"verify_signature": False})
    assert access["exp"] - access["iat"] <= settings.JWT["ACCESS_TTL_MINUTES"] * 60
    assert refresh["exp"] > access["exp"]


@pytest.mark.parametrize(
    "username,password", [("alice", "wrong-password-1"), ("nobody", PASSWORD)]
)
def test_login_failures_are_indistinguishable(api, make_user, username, password):
    make_user("alice")
    resp = api.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password},
        format="json",
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"


def test_me_requires_valid_token(api, make_user):
    assert api.get(ME).status_code == 401
    assert _bearer("not-a-jwt").get(ME).status_code == 401
    make_user()
    refresh = login_tokens(api, "alice")["refresh"]
    # refresh token is not an access token
    assert _bearer(refresh).get(ME).status_code == 401


def _forge(claims_override: dict, key: str | None = None, alg: str = "HS256") -> str:
    now = utc_now()
    claims = {
        "iss": settings.JWT["ISSUER"],
        "aud": settings.JWT["AUDIENCE"],
        "sub": "x",
        "sid": "x",
        "jti": "x",
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        **claims_override,
    }
    return jwt.encode(claims, key or settings.JWT["SIGNING_KEY"], algorithm=alg)


def test_tampered_or_foreign_tokens_rejected(api, make_user):
    user = make_user()
    sid = jwt.decode(login(api, "alice"), options={"verify_signature": False})["sid"]
    good = {"sub": user.id, "sid": sid}
    assert _bearer(_forge(good)).get(ME).status_code == 200  # control
    assert (
        _bearer(_forge(good, key="another-key-of-sufficient-length-1234567"))
        .get(ME)
        .status_code
        == 401
    )
    assert _bearer(_forge({**good, "aud": "other-service"})).get(ME).status_code == 401
    assert _bearer(_forge({**good, "iss": "someone-else"})).get(ME).status_code == 401
    assert (
        _bearer(_forge({**good, "sid": "unknown-session"})).get(ME).status_code == 401
    )
    unsigned = jwt.encode(
        {"sub": user.id, "sid": sid, "type": "access"}, key=None, algorithm="none"
    )
    assert _bearer(unsigned).get(ME).status_code == 401


def test_expired_access_token_rejected(api, make_user):
    user = make_user()
    sid = jwt.decode(login(api, "alice"), options={"verify_signature": False})["sid"]
    past = utc_now() - timedelta(minutes=10)
    token = _forge(
        {
            "sub": user.id,
            "sid": sid,
            "iat": int(past.timestamp()),
            "exp": int(past.timestamp()),
        }
    )
    resp = _bearer(token).get(ME)
    assert (
        resp.status_code == 401 and "expired" in resp.json()["error"]["message"].lower()
    )


def test_parallel_refresh_within_grace_joins_current_chain(api, make_user):
    make_user()
    first = login_tokens(api, "alice")
    a = api.post(REFRESH, {"refresh": first["refresh"]}, format="json")
    # concurrent duplicate
    b = api.post(REFRESH, {"refresh": first["refresh"]}, format="json")
    assert a.status_code == 200 and b.status_code == 200
    jti = lambda t: jwt.decode(t, options={"verify_signature": False})[  # noqa: E731
        "jti"
    ]
    assert jti(a.json()["refresh"]) == jti(b.json()["refresh"])
    assert _bearer(a.json()["access"]).get(ME).status_code == 200
    assert _bearer(b.json()["access"]).get(ME).status_code == 200
    assert (
        api.post(REFRESH, {"refresh": b.json()["refresh"]}, format="json").status_code
        == 200
    )


def test_refresh_rotates_and_detects_reuse(api, make_user, monkeypatch):
    monkeypatch.setitem(settings.JWT, "REFRESH_REUSE_GRACE_SECONDS", 0)
    make_user()
    first = login_tokens(api, "alice")
    resp = api.post(REFRESH, {"refresh": first["refresh"]}, format="json")
    assert resp.status_code == 200
    second = resp.json()
    assert second["refresh"] != first["refresh"]
    # absolute session lifetime
    assert second["refresh_expires_at"] == first["refresh_expires_at"]
    assert _bearer(second["access"]).get(ME).status_code == 200

    # Replaying the old refresh token revokes the whole session.
    resp = api.post(REFRESH, {"refresh": first["refresh"]}, format="json")
    assert (
        resp.status_code == 401
        and resp.json()["error"]["code"] == "invalid_refresh_token"
    )
    assert _bearer(second["access"]).get(ME).status_code == 401
    assert (
        api.post(REFRESH, {"refresh": second["refresh"]}, format="json").status_code
        == 401
    )


def test_refresh_rejects_access_tokens_and_garbage(api, make_user):
    make_user()
    body = login_tokens(api, "alice")
    assert (
        api.post(REFRESH, {"refresh": body["access"]}, format="json").status_code == 401
    )
    assert api.post(REFRESH, {"refresh": "garbage"}, format="json").status_code == 401


def test_access_never_outlives_session(api, make_user, col):
    make_user()
    body = login_tokens(api, "alice")
    col(AUTH_SESSIONS).update_many(
        {}, {"$set": {"expires_at": utc_now() - timedelta(seconds=1)}}
    )
    assert _bearer(body["access"]).get(ME).status_code == 401
    assert (
        api.post(REFRESH, {"refresh": body["refresh"]}, format="json").status_code
        == 401
    )


def test_logout_revokes_access_and_refresh(api, make_user):
    make_user()
    body = login_tokens(api, "alice")
    client = _bearer(body["access"])
    assert client.post("/api/v1/auth/logout/").status_code == 204
    assert client.get(ME).status_code == 401
    assert (
        api.post(REFRESH, {"refresh": body["refresh"]}, format="json").status_code
        == 401
    )


def test_disabled_account(api, make_user):
    user = make_user()
    body = login_tokens(api, "alice")
    UserRepository().set_status(user.id, AccountStatus.DISABLED)
    assert _bearer(body["access"]).get(ME).status_code == 401
    assert (
        api.post(REFRESH, {"refresh": body["refresh"]}, format="json").status_code
        == 401
    )
    resp = api.post(
        "/api/v1/auth/login/",
        {"username": "alice", "password": PASSWORD},
        format="json",
    )
    assert (
        resp.status_code == 403 and resp.json()["error"]["code"] == "account_disabled"
    )


def test_login_throttled_per_username(api, make_user):
    make_user()
    codes = [
        api.post(
            "/api/v1/auth/login/",
            {"username": "alice", "password": "wrong-password-1"},
            format="json",
        ).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [401] * 10 and codes[10] == 429


# --- passwords ----------------------------------------------------------------------


def test_change_password_keeps_current_session_only(auth_client, api):
    client, user = auth_client()
    other = login_tokens(api, user.username)

    resp = client.post(
        "/api/v1/auth/change-password/",
        {"current_password": "wrong", "new_password": NEW_PASSWORD},
        format="json",
    )
    assert resp.status_code == 400

    resp = client.post(
        "/api/v1/auth/change-password/",
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        format="json",
    )
    assert resp.status_code == 200
    assert client.get(ME).status_code == 200
    assert _bearer(other["access"]).get(ME).status_code == 401
    assert (
        api.post(REFRESH, {"refresh": other["refresh"]}, format="json").status_code
        == 401
    )
    login(api, user.username, NEW_PASSWORD)


def test_no_self_service_password_reset_endpoints(api):
    assert (
        api.post("/api/v1/auth/password-reset/", {}, format="json").status_code == 404
    )
    assert api.post("/api/v1/auth/verify-email/", {}, format="json").status_code == 404


def test_admin_reset_password_command(api, make_user, monkeypatch):
    make_user()
    body = login_tokens(api, "alice")
    monkeypatch.setenv("ADMIN_PASSWORD", NEW_PASSWORD)
    out = StringIO()
    call_command("reset_password", "--username", "alice", stdout=out)
    assert "1 session(s) revoked" in out.getvalue()
    assert _bearer(body["access"]).get(ME).status_code == 401
    login(api, "alice", NEW_PASSWORD)


def test_create_admin_command(api, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", NEW_PASSWORD)
    call_command(
        "create_admin",
        "--username",
        "root",
        "--full-name",
        "Root Admin",
        "--company",
        "HPC Center",
        stdout=StringIO(),
    )
    user = login_tokens(api, "root", NEW_PASSWORD)["user"]
    assert user["role"] == "admin" and user["company"] == "HPC Center"


def test_jwt_signing_key_never_in_tokens(api, make_user):
    make_user()
    body = login_tokens(api, "alice")
    assert settings.JWT["SIGNING_KEY"] not in body["access"]
    assert (
        jwt_tokens.decode(body["access"], jwt_tokens.ACCESS)["sub"]
        == body["user"]["id"]
    )
