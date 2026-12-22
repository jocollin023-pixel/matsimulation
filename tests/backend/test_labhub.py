"""JupyterLab hand-off, hub API, scoped service tokens and their revocation
(backend/apps/labhub)."""

from __future__ import annotations

import importlib.util
import json
import re
import secrets
import time
from pathlib import Path

import pytest
from django.test import override_settings
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.test import APIClient

from backend.apps.labhub import hub_auth, tokens
from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import (
    AUDIT_LOGS,
    LAB_HPC_ACCOUNTS,
    LAB_TOKENS,
)
from shared.enums import UserRole
from tests.backend.conftest import PASSWORD, login_tokens

ROOT = Path(__file__).resolve().parents[2]
SECRET = "s" * 40
LAB = {
    "HUB_URL": "https://lab.example.org",
    "HUB_SECRET": SECRET,
    "HUB_SECRET_PREVIOUS": "",
    "SIGNATURE_MAX_SKEW_SECONDS": 60,
    "TICKET_TTL_SECONDS": 60,
    "TOKEN_TTL_HOURS": 12,
    "LOCK_ON_DISABLE": True,
}


@pytest.fixture(autouse=True)
def lab_configured():
    with override_settings(LAB=LAB):
        yield


def give_account(user, name=None, state="active", uid=5001):
    collection(LAB_HPC_ACCOUNTS).insert_one(
        {
            "user_id": user.id,
            "unix_username": name or user.username,
            "uid": uid,
            "gid": uid,
            "home": f"/home/{name or user.username}",
            "state": state,
        }
    )


def signed(
    client: APIClient,
    method: str,
    path: str,
    body: dict | None = None,
    *,
    secret: str = SECRET,
    ts: int | None = None,
    nonce: str | None = None,
):
    raw = json.dumps(body).encode() if body is not None else b""
    ts = str(ts if ts is not None else int(time.time()))
    nonce = nonce or secrets.token_urlsafe(16)
    sig = hub_auth.signature(secret.encode(), ts, nonce, method, path, raw)
    headers = {
        "HTTP_X_MPP_HUB_TIMESTAMP": ts,
        "HTTP_X_MPP_HUB_NONCE": nonce,
        "HTTP_X_MPP_HUB_SIGNATURE": sig,
    }
    return client.generic(method, path, raw, content_type="application/json", **headers)


@pytest.fixture
def expert(auth_client):
    client, user = auth_client("eve", role=UserRole.EXPERT)
    give_account(user)
    return client, user


def launch(client) -> str:
    resp = client.post("/api/v1/lab/launch/", {}, format="json")
    assert resp.status_code == 201, resp.json()
    assert resp.json()["action"] == "https://lab.example.org/hub/mpp-login"
    return resp.json()["ticket"]


def redeem(ticket: str):
    return signed(APIClient(), "POST", "/api/v1/lab/hub/redeem/", {"ticket": ticket})


# --- launch and status ----------------------------------------------------------------
def test_status_and_launch_rules(auth_client, make_user):
    plain, plain_user = auth_client("uma", role=UserRole.USER)
    give_account(plain_user, uid=5009)
    body = plain.get("/api/v1/lab/status/").json()
    assert body["configured"] and not body["can_launch"] and "experts" in body["reason"]
    assert plain.post("/api/v1/lab/launch/", {}, format="json").status_code == 403

    noacct, _ = auth_client("vic", role=UserRole.EXPERT)
    body = noacct.get("/api/v1/lab/status/").json()
    assert not body["can_launch"] and "no Unix account" in body["reason"]
    assert noacct.post("/api/v1/lab/launch/", {}, format="json").status_code == 403

    locked, locked_user = auth_client("wes", role=UserRole.EXPERT)
    give_account(locked_user, state="locked", uid=5010)
    assert "locked" in locked.get("/api/v1/lab/status/").json()["reason"]

    with override_settings(LAB={**LAB, "HUB_SECRET": "short"}):
        assert not noacct.get("/api/v1/lab/status/").json()["configured"]


def test_ticket_is_single_use_and_returns_identity_and_token(expert):
    client, user = expert
    ticket = launch(client)
    resp = redeem(ticket)
    assert resp.status_code == 200, resp.json()
    body = resp.json()
    assert (
        body["user"]["name"] == "eve"
        and body["user"]["uid"] == 5001
        and body["user"]["allowed"]
    )
    assert body["user"]["admin"] is False and body["token"].startswith("mpt_")
    assert body["policy"]["max_cores"] <= body["policy"]["cores_per_node"]
    assert redeem(ticket).status_code == 403  # used
    assert redeem("not-a-ticket").status_code == 403
    actions = [d["action"] for d in collection(AUDIT_LOGS).find()]
    assert "lab.launch" in actions and "lab.login" in actions
    # tickets are stored hashed
    assert ticket not in json.dumps(
        [{k: str(v) for k, v in d.items()} for d in collection("lab_tickets").find()]
    )


def test_expired_ticket(expert):
    client, _ = expert
    ticket = launch(client)
    collection("lab_tickets").update_many({}, {"$set": {"expires_at": utc_now()}})
    assert redeem(ticket).status_code == 403


def test_redeem_refuses_users_no_longer_allowed(expert):
    client, user = expert
    ticket = launch(client)
    collection(LAB_HPC_ACCOUNTS).update_one(
        {"user_id": user.id}, {"$set": {"state": "locked"}}
    )
    resp = redeem(ticket)
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "not_allowed"


# --- hub signatures -------------------------------------------------------------------
def test_hub_signature_checks():
    c = APIClient()
    path = "/api/v1/lab/hub/policy/"
    assert signed(c, "GET", path).status_code == 200
    assert signed(c, "GET", path, secret="x" * 40).status_code == 403  # wrong secret
    assert signed(c, "GET", path, ts=int(time.time()) - 600).status_code == 403  # stale
    nonce = secrets.token_urlsafe(16)
    assert signed(c, "GET", path, nonce=nonce).status_code == 200
    assert signed(c, "GET", path, nonce=nonce).status_code == 403  # replay
    assert c.get(path).status_code == 403  # unsigned
    # rotation: the previous secret still works while both are configured
    with override_settings(
        LAB={**LAB, "HUB_SECRET": "n" * 40, "HUB_SECRET_PREVIOUS": SECRET}
    ):
        assert signed(c, "GET", path).status_code == 200
    with override_settings(LAB={**LAB, "HUB_SECRET": ""}):
        assert signed(c, "GET", path).status_code == 403  # not configured


def test_signature_covers_the_body(expert):
    client, _ = expert
    ticket = launch(client)
    raw = json.dumps({"ticket": ticket}).encode()
    ts, nonce = str(int(time.time())), secrets.token_urlsafe(16)
    sig = hub_auth.signature(
        SECRET.encode(),
        ts,
        nonce,
        "POST",
        "/api/v1/lab/hub/redeem/",
        b'{"ticket": "other"}',
    )
    resp = APIClient().generic(
        "POST",
        "/api/v1/lab/hub/redeem/",
        raw,
        content_type="application/json",
        HTTP_X_MPP_HUB_TIMESTAMP=ts,
        HTTP_X_MPP_HUB_NONCE=nonce,
        HTTP_X_MPP_HUB_SIGNATURE=sig,
    )
    assert resp.status_code == 403


def test_hub_user_renew_and_revoke(expert):
    client, user = expert
    token = redeem(launch(client)).json()["token"]
    resp = signed(APIClient(), "GET", "/api/v1/lab/hub/users/eve/")
    assert resp.status_code == 200 and resp.json()["user"]["allowed"]
    assert (
        signed(APIClient(), "GET", "/api/v1/lab/hub/users/nobody/").status_code == 404
    )
    renewed = signed(
        APIClient(), "POST", "/api/v1/lab/hub/tokens/renew/", {"token": token}
    )
    assert renewed.status_code == 200
    new = renewed.json()["token"]
    assert (
        new != token and tokens.lookup(token) is None and tokens.lookup(new) is not None
    )
    resp = signed(
        APIClient(), "POST", "/api/v1/lab/hub/tokens/revoke/", {"unix_username": "eve"}
    )
    assert resp.json()["revoked"] == 1 and tokens.lookup(new) is None


# --- service tokens -------------------------------------------------------------------
def token_client(token: str) -> APIClient:
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"MppToken {token}")
    return c


def test_token_reaches_only_its_scope(expert):
    client, user = expert
    tc = token_client(redeem(launch(client)).json()["token"])
    assert tc.get("/api/v1/materials/").status_code == 200
    assert tc.get("/api/v1/modeling-programs/").status_code == 200
    resp = tc.post(
        "/api/v1/lab/audit/",
        {
            "events": [
                {
                    "action": "package.install",
                    "details": {"project": "p", "packages": ["six"]},
                }
            ]
        },
        format="json",
    )
    assert resp.status_code == 201
    assert (
        collection(AUDIT_LOGS).find_one({"action": "lab.package.install"})["actor_id"]
        == user.id
    )
    for method, path in (
        ("GET", "/api/v1/auth/me/"),
        ("POST", "/api/v1/auth/logout/"),
        ("GET", "/api/v1/admin/users/"),
        ("POST", "/api/v1/lab/launch/"),
        ("GET", "/api/v1/notifications/"),
        ("POST", "/api/v1/auth/change-password/"),
    ):
        assert tc.generic(method, path).status_code == 403, path
    assert token_client("mpt_" + "A" * 43).get("/api/v1/materials/").status_code == 401
    assert token_client("garbage").get("/api/v1/materials/").status_code == 401


def test_lab_audit_validation(expert):
    client, _ = expert
    tc = token_client(redeem(launch(client)).json()["token"])
    for events in (
        [],
        [{"action": "Rm -rf", "details": {}}],
        [{"action": "package.install", "details": "x"}],
        [{"action": "package.install", "details": {"x": "y" * 5000}}],
        "nope",
    ):
        assert (
            tc.post("/api/v1/lab/audit/", {"events": events}, format="json").status_code
            == 400
        )


def test_tokens_are_stored_hashed(expert):
    client, _ = expert
    token = redeem(launch(client)).json()["token"]
    doc = collection(LAB_TOKENS).find_one()
    assert token not in str(doc) and doc["token_hash"] != token


def test_revocation_on_logout_password_change_demote_and_disable(
    auth_client, make_user
):
    # logout of the platform session the lab was started from
    client, user = auth_client("fay", role=UserRole.EXPERT)
    give_account(user, uid=5002)
    token = redeem(launch(client)).json()["token"]
    assert client.post("/api/v1/auth/logout/", {}, format="json").status_code in (
        200,
        204,
    )
    assert tokens.lookup(token) is None

    # password change
    api = APIClient()
    access = login_tokens(api, "fay")["access"]
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    token = redeem(launch(api)).json()["token"]
    resp = api.post(
        "/api/v1/auth/change-password/",
        {"current_password": PASSWORD, "new_password": "Another-Long-Passphrase-77"},
        format="json",
    )
    assert resp.status_code in (200, 204), resp.json()
    assert tokens.lookup(token) is None

    # demotion and disabling by an administrator
    admin, _ = auth_client("boss", role=UserRole.ADMIN)
    gus = make_user("gus", role=UserRole.EXPERT)
    t1, _, _ = tokens.issue(gus.id, sid=None)
    assert (
        admin.patch(
            f"/api/v1/admin/users/{gus.id}/", {"role": "user"}, format="json"
        ).status_code
        == 200
    )
    assert tokens.lookup(t1) is None
    admin.patch(f"/api/v1/admin/users/{gus.id}/", {"role": "expert"}, format="json")
    t2, _, _ = tokens.issue(gus.id, sid=None)
    assert (
        admin.patch(
            f"/api/v1/admin/users/{gus.id}/", {"status": "disabled"}, format="json"
        ).status_code
        == 200
    )
    assert tokens.lookup(t2) is None


def test_token_of_a_demoted_user_stops_working_immediately(expert):
    client, user = expert
    tc = token_client(redeem(launch(client)).json()["token"])
    from backend.apps.users.repository import UserRepository

    # even without the admin endpoint's revocation
    UserRepository().set_role(user.id, UserRole.USER)
    assert tc.get("/api/v1/materials/").status_code == 401


# --- the scope matrix -----------------------------------------------------------------
def all_paths() -> list[str]:
    out = []

    def walk(resolver, prefix=""):
        for entry in resolver.url_patterns:
            pattern = prefix + str(entry.pattern)
            if isinstance(entry, URLResolver):
                walk(entry, pattern)
            elif isinstance(entry, URLPattern):
                out.append(
                    "/"
                    + re.sub(r"<(?:\w+:)?\w+>", "x1", pattern).lstrip("^").rstrip("$")
                )

    walk(get_resolver())
    return sorted(p for p in set(out) if p.startswith("/api/v1/"))


def test_scope_matrix_token_grants_nothing_beyond_the_allow_list(expert, monkeypatch):
    """For every URL and method: a token request succeeds only on the allow-list, or
    where anonymous does too."""
    client, _ = expert
    token = redeem(launch(client)).json()["token"]
    # keep the matrix fast and side-effect free: no real cluster or workflow back-ends
    # are called
    paths = all_paths()
    assert len(paths) > 40
    anonymous = APIClient()
    for path in paths:
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            if tokens.path_allowed(["lab"], method, path):
                continue
            resp = token_client(token).generic(
                method, path, b"{}", content_type="application/json"
            )
            if resp.status_code in (401, 403, 404, 405):
                continue  # refused
            # anything else (public endpoints like login): the token must not change the
            # answer
            anon = anonymous.generic(
                method, path, b"{}", content_type="application/json"
            )
            assert (
                anon.status_code == resp.status_code
            ), f"token reached {method} {path} ({resp.status_code})"


SAMPLE_ALLOWED = [
    ("GET", "calculations/"),
    ("GET", "calculations/calc-1/"),
    ("GET", "calculations/calc-1/results/"),
    ("GET", "calculations/calc-1/results/band_structure/"),
    ("GET", "calculations/calc-1/bands/"),
    ("GET", "calculations/calc-1/dos/"),
    ("GET", "calculations/calc-1/structures/"),
    ("GET", "calculations/calc-1/resource-usage/"),
    ("POST", "calculations/validate/"),
    ("POST", "calculations/estimate/"),
    ("POST", "calculations/plan/"),
    ("POST", "calculations/submit/"),
    ("GET", "materials/"),
    ("GET", "materials/m-1/"),
    ("GET", "materials/m-1/structure/"),
    ("POST", "materials/upload/"),
    ("GET", "modeling-programs/"),
    ("GET", "modeling-programs/vasp/properties/"),
    ("GET", "cluster/summary/"),
    ("POST", "lab/audit/"),
]


def test_every_allow_list_rule_names_a_real_endpoint():
    from django.urls import resolve

    for method, rel in SAMPLE_ALLOWED:
        assert tokens.path_allowed(["lab"], method, "/api/v1/" + rel), rel
        resolve("/api/v1/" + rel)  # raises Resolver404 if the route is gone
    for _method, rx in tokens.SCOPES["lab"]:
        assert any(
            re.fullmatch(rx, rel) for _m, rel in SAMPLE_ALLOWED
        ), f"no sample for {rx}"


def test_allow_list_matches_the_jupyterlab_extension():
    path = ROOT / "jupyter" / "lab-extension" / "mpp_jupyterlab" / "platform_client.py"
    spec = importlib.util.spec_from_file_location("mpp_platform_client", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert tokens.SCOPES["lab"] == module.ALLOWED


def test_hub_and_platform_sign_identically():
    path = ROOT / "jupyter" / "hub" / "mpp_jupyterhub" / "signing.py"
    spec = importlib.util.spec_from_file_location("mpp_hub_signing", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    v = module.TEST_VECTOR
    args = (v["secret"], v["ts"], v["nonce"], v["method"], v["path"], v["body"])
    assert module.signature(*args) == hub_auth.signature(*args)
    # and a request signed by the hub's helper is accepted by the platform
    headers = module.signed_headers(SECRET, "GET", "/api/v1/lab/hub/policy/")
    resp = APIClient().get(
        "/api/v1/lab/hub/policy/",
        **{"HTTP_" + k.upper().replace("-", "_"): val for k, val in headers.items()},
    )
    assert resp.status_code == 200 and "max_cores" in resp.json()["policy"]
