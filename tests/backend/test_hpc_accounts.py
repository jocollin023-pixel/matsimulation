"""Unix accounts created by the platform in LDAP (backend/apps/labhub/hpc_accounts.py,
backend/integrations/ldap).

LDAP is ldap3's in-memory MOCK_SYNC server; MongoDB is mongomock (conftest).
"""

from __future__ import annotations

import pytest
from django.test import override_settings
from ldap3 import MOCK_SYNC, Connection, Server

from backend.apps.labhub import config, hpc_accounts, tokens
from backend.common.db import collection
from backend.integrations.ldap import (
    AccountDirectory,
    DirectoryError,
    LdapSettings,
    is_valid_unix_name,
)
from backend.integrations.mongodb.collections import AUDIT_LOGS, LAB_HPC_ACCOUNTS
from shared.enums import UserRole
from tests.backend.conftest import login

BASE = "dc=example,dc=org"
CFG = LdapSettings(
    uri="ldap://mock",
    bind_dn=f"cn=mpplatform,{BASE}",
    bind_password="secret",
    users_dn=f"ou=people,{BASE}",
    groups_dn=f"ou=groups,{BASE}",
    home_template="/shared/home/{username}",
)
LDAP_SETTINGS = {
    "URI": CFG.uri,
    "BIND_DN": CFG.bind_dn,
    "BIND_PASSWORD": "secret",
    "USERS_DN": CFG.users_dn,
    "GROUPS_DN": CFG.groups_dn,
    "LAB_GROUP": "mpp-lab",
    "UID_MIN": 5000,
    "UID_MAX": 5005,
    "HOME_TEMPLATE": "/shared/home/{username}",
    "LOGIN_SHELL": "/bin/bash",
    "LOCKED_SHELL": "/usr/sbin/nologin",
    "LOCK_STYLE": "shadow",
    "CA_FILE": "",
    "START_TLS": True,
    "TIMEOUT_SECONDS": 5,
    "RESERVED_NAMES": ["labadmin"],
}


def mock_connection() -> Connection:
    conn = Connection(
        Server("mock"), user=CFG.bind_dn, password="secret", client_strategy=MOCK_SYNC
    )
    conn.strategy.add_entry(CFG.bind_dn, {"userPassword": "secret", "sn": "mpplatform"})
    conn.strategy.add_entry(
        CFG.users_dn, {"ou": "people", "objectClass": ["organizationalUnit"]}
    )
    conn.strategy.add_entry(
        CFG.groups_dn, {"ou": "groups", "objectClass": ["organizationalUnit"]}
    )
    conn.strategy.add_entry(
        f"cn=mpp-lab,{CFG.groups_dn}",
        {"cn": "mpp-lab", "objectClass": ["posixGroup"], "gidNumber": 4000},
    )
    # an account the site already had (not created by the platform)
    conn.strategy.add_entry(
        f"uid=bob,{CFG.users_dn}",
        {
            "uid": "bob",
            "objectClass": ["posixAccount"],
            "cn": "Bob",
            "uidNumber": 5000,
            "gidNumber": 5000,
            "homeDirectory": "/home/bob",
        },
    )
    assert conn.bind()
    return conn


@pytest.fixture
def ldap():
    conn = mock_connection()
    directory = AccountDirectory(CFG, connect=lambda: conn)
    with override_settings(LAB_LDAP=LDAP_SETTINGS):
        config.override_directory(lambda: directory)
        yield directory
        config.override_directory(None)


@pytest.fixture
def admin_client(auth_client):
    client, admin = auth_client(
        "root_admin", role=UserRole.ADMIN, full_name="Ada Admin"
    )
    return client, admin


def url(user_id: str, suffix: str = "") -> str:
    return f"/api/v1/lab/admin/users/{user_id}/hpc-account/{suffix}"


def audit_actions() -> list[str]:
    return [
        d["action"] for d in collection(AUDIT_LOGS).find({}, sort=[("created_at", 1)])
    ]


def test_unix_name_rules():
    assert (
        is_valid_unix_name("alice")
        and is_valid_unix_name("_svc")
        and is_valid_unix_name("a-b_9")
    )
    for bad in (
        "",
        "Alice",
        "9lives",
        "root",
        "slurm",
        "a" * 33,
        "al ice",
        "al;ice",
        "jupyterhub",
    ):
        assert not is_valid_unix_name(bad), bad


def test_create_account_in_ldap(ldap, admin_client, make_user):
    client, _ = admin_client
    alice = make_user("alice", role=UserRole.EXPERT, full_name="Alice Example")
    resp = client.post(url(alice.id), {}, format="json")
    assert resp.status_code == 201, resp.json()
    account = resp.json()["account"]
    # 5000 belongs to bob in LDAP, so the first free number of the range is taken
    assert account == {
        **account,
        "unix_username": "alice",
        "uid": 5001,
        "gid": 5001,
        "state": "active",
        "home": "/shared/home/alice",
    }
    entry = ldap.get("alice")
    assert (
        entry.uid == 5001
        and entry.gid == 5001
        and entry.groups == ("mpp-lab",)
        and not entry.locked
    )
    assert entry.home == "/shared/home/alice" and entry.full_name == "Alice Example"
    assert "hpc_account.created" in audit_actions()
    # a second create is refused; GET shows the account
    assert client.post(url(alice.id), {}, format="json").status_code == 409
    got = client.get(url(alice.id)).json()
    assert got["account"]["uid"] == 5001 and got["configured"] is True


def test_numbers_are_unique_and_never_reused(ldap, admin_client, make_user):
    client, _ = admin_client
    uids = []
    for name in ("carol", "dave", "erin"):
        user = make_user(name, role=UserRole.EXPERT)
        uids.append(
            client.post(url(user.id), {}, format="json").json()["account"]["uid"]
        )
    assert uids == [5001, 5002, 5003]
    # the next one continues after the highest number ever given out, even if lower ones
    # looked free
    collection(LAB_HPC_ACCOUNTS).update_one(
        {"uid": 5002}, {"$set": {"state": "locked"}}
    )
    frank = make_user("frank", role=UserRole.EXPERT)
    assert (
        client.post(url(frank.id), {}, format="json").json()["account"]["uid"] == 5004
    )


def test_reservation_retries_when_a_number_was_just_taken(
    ldap, admin_client, make_user, monkeypatch
):
    client, _ = admin_client
    gina = make_user("gina", role=UserRole.EXPERT)
    # another request reserved 5001 between our check and our insert
    collection(LAB_HPC_ACCOUNTS).insert_one(
        {
            "user_id": "other",
            "unix_username": "other",
            "uid": 5001,
            "gid": 5001,
            "state": "pending",
        }
    )
    real = hpc_accounts._next_candidate
    calls = iter([5001])
    monkeypatch.setattr(
        hpc_accounts, "_next_candidate", lambda start: next(calls, None) or real(start)
    )
    resp = client.post(url(gina.id), {}, format="json")
    assert resp.status_code == 201 and resp.json()["account"]["uid"] == 5002


def test_range_exhausted(ldap, admin_client, make_user):
    client, _ = admin_client
    with override_settings(
        LAB_LDAP={**LDAP_SETTINGS, "UID_MIN": 5000, "UID_MAX": 5000}
    ):
        user = make_user("henry", role=UserRole.EXPERT)
        resp = client.post(url(user.id), {}, format="json")
    assert resp.status_code == 409 and "exhausted" in resp.json()["error"]["message"]


def test_name_conflicts_and_custom_names(ldap, admin_client, make_user):
    client, _ = admin_client
    bob = make_user("bob", role=UserRole.EXPERT)  # 'bob' already exists in LDAP
    resp = client.post(url(bob.id), {}, format="json")
    assert (
        resp.status_code == 409
        and "already exists in the directory" in resp.json()["error"]["message"]
    )
    for bad in ("Root", "root", "labadmin", "bob;rm", "x" * 40):
        resp = client.post(url(bob.id), {"unix_username": bad}, format="json")
        assert resp.status_code in (400, 409), bad
    resp = client.post(url(bob.id), {"unix_username": "bsmith"}, format="json")
    assert (
        resp.status_code == 201 and resp.json()["account"]["unix_username"] == "bsmith"
    )
    # platform names that are not valid POSIX names need a chosen one
    odd = make_user("Ivy.Chen", role=UserRole.EXPERT)
    assert client.post(url(odd.id), {}, format="json").status_code == 400


def test_dry_run_writes_nothing(ldap, admin_client, make_user):
    client, _ = admin_client
    jill = make_user("jill", role=UserRole.EXPERT)
    resp = client.post(url(jill.id), {"dry_run": True}, format="json")
    assert resp.status_code == 200
    body = resp.json()
    assert (
        body["dry_run"]
        and body["uid"] == 5001
        and [e["op"] for e in body["entries"]] == ["add", "add", "modify"]
    )
    assert "secret" not in str(body)
    assert (
        ldap.get("jill") is None
        and collection(LAB_HPC_ACCOUNTS).count_documents({}) == 0
    )


def test_ldap_failure_is_recorded_and_can_be_retried(
    ldap, admin_client, make_user, monkeypatch
):
    client, _ = admin_client
    kim = make_user("kim", role=UserRole.EXPERT)
    original = AccountDirectory.create

    def broken(self, *args, **kwargs):
        raise DirectoryError(
            "The account directory is not reachable (LDAPSocketOpenError)."
        )

    monkeypatch.setattr(AccountDirectory, "create", broken)
    resp = client.post(url(kim.id), {}, format="json")
    assert (
        resp.status_code == 503 and "not reachable" in resp.json()["error"]["message"]
    )
    doc = collection(LAB_HPC_ACCOUNTS).find_one({"user_id": kim.id})
    assert doc["state"] == "failed" and doc["uid"] == 5001
    assert "hpc_account.failed" in audit_actions()
    monkeypatch.setattr(AccountDirectory, "create", original)
    resp = client.post(url(kim.id), {}, format="json")
    # same number, not a new one
    assert resp.status_code == 201 and resp.json()["account"]["uid"] == 5001


def test_lock_unlock_and_disable(ldap, admin_client, make_user):
    client, admin = admin_client
    lena = make_user("lena", role=UserRole.EXPERT)
    client.post(url(lena.id), {}, format="json")
    tokens.issue(lena.id, sid=None)
    resp = client.post(
        url(lena.id, "lock/"),
        {"locked": True, "reason": "left the group"},
        format="json",
    )
    assert resp.status_code == 200 and resp.json()["account"]["state"] == "locked"
    entry = ldap.get("lena")
    assert entry.locked and entry.shell == "/usr/sbin/nologin"
    assert tokens.active_count(lena.id) == 0
    resp = client.post(url(lena.id, "lock/"), {"locked": False}, format="json")
    assert resp.json()["account"]["state"] == "active" and not ldap.get("lena").locked
    # disabling the platform user locks the Unix account and revokes lab tokens
    tokens.issue(lena.id, sid=None)
    resp = client.patch(
        f"/api/v1/admin/users/{lena.id}/", {"status": "disabled"}, format="json"
    )
    assert resp.status_code == 200, resp.json()
    assert ldap.get("lena").locked and tokens.active_count(lena.id) == 0
    assert (
        collection(LAB_HPC_ACCOUNTS).find_one({"user_id": lena.id})["state"] == "locked"
    )


def test_only_admins(ldap, auth_client, make_user):
    client, _ = auth_client("expert1", role=UserRole.EXPERT)
    other = make_user("mike", role=UserRole.EXPERT)
    assert client.post(url(other.id), {}, format="json").status_code == 403
    assert client.get(url(other.id)).status_code == 403


def test_not_configured(admin_client, make_user):
    client, _ = admin_client
    nina = make_user("nina", role=UserRole.EXPERT)
    resp = client.post(url(nina.id), {}, format="json")
    assert (
        resp.status_code == 503 and resp.json()["error"]["code"] == "lab_not_configured"
    )


def test_directory_never_reveals_the_bind_password():
    cfg = LdapSettings(
        uri="ldap://127.0.0.1:1",
        bind_dn="cn=x",
        bind_password="topsecret",
        users_dn="ou=p",
        groups_dn="ou=g",
        timeout=1,
    )
    assert "topsecret" not in repr(cfg)
    with pytest.raises(DirectoryError) as err:
        AccountDirectory(cfg).name_in_use("alice")
    assert "topsecret" not in str(err.value)


def test_login_still_works_for_a_user_with_an_account(
    ldap, admin_client, make_user, api
):
    client, _ = admin_client
    olga = make_user("olga", role=UserRole.EXPERT)
    client.post(url(olga.id), {}, format="json")
    assert login(api, "olga")
