from datetime import timedelta

import pytest

from backend.apps.notifications.repository import NotificationRepository
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import CALCULATIONS


def _calc(cid, owner, status="completed", formula="Si", shared_with=(), minutes_ago=0):
    t = utc_now() - timedelta(minutes=minutes_ago)
    return {
        "calculation_id": cid,
        "owner_id": owner,
        "shared_with": list(shared_with),
        "material": {"formula": formula, "name": formula},
        "program_id": "vasp",
        "properties": ["band_structure"],
        "method": "PBE",
        "status": status,
        "submitted_at": t,
        "updated_at": t,
        "completed_at": t if status == "completed" else None,
        "credits": {"estimated": 10},
    }


@pytest.fixture
def two_users(auth_client, col):
    alice_client, alice = auth_client("alice")
    bob_client, bob = auth_client("bob")
    col(CALCULATIONS).insert_many(
        [
            _calc("calc-a1", alice.id, "completed", "Si", minutes_ago=3),
            _calc("calc-a2", alice.id, "running", "GaAs", minutes_ago=2),
            _calc("calc-a3", alice.id, "queued", "NaCl", minutes_ago=1),
            _calc("calc-b1", bob.id, "failed", "Fe2O3"),
            _calc("calc-b2", bob.id, "completed", "MgO", shared_with=[alice.id]),
        ]
    )
    return alice_client, alice, bob_client, bob


def _ids(resp):
    return {r["calculation_id"] for r in resp.json()["results"]}


def test_list_shows_owned_and_shared_only(two_users):
    alice_client, _, bob_client, _ = two_users
    assert _ids(alice_client.get("/api/v1/calculations/")) == {
        "calc-a1",
        "calc-a2",
        "calc-a3",
        "calc-b2",
    }
    assert _ids(bob_client.get("/api/v1/calculations/")) == {"calc-b1", "calc-b2"}


def test_list_search_filter_and_pagination(two_users):
    client = two_users[0]
    assert _ids(client.get("/api/v1/calculations/", {"search": "gaas"})) == {"calc-a2"}
    # bob's, not shared
    assert _ids(client.get("/api/v1/calculations/", {"search": "Fe2O3"})) == set()
    assert _ids(client.get("/api/v1/calculations/", {"status": "completed"})) == {
        "calc-a1",
        "calc-b2",
    }
    # regex metacharacters are treated literally
    assert client.get("/api/v1/calculations/", {"search": ".*"}).json()["count"] == 0
    page = client.get("/api/v1/calculations/", {"page_size": 2, "page": 2}).json()
    assert page["count"] == 4 and len(page["results"]) == 2


def test_list_rejects_invalid_params(two_users):
    client = two_users[0]
    assert client.get("/api/v1/calculations/", {"status": "bogus"}).status_code == 400
    assert client.get("/api/v1/calculations/", {"page_size": 1000}).status_code == 400
    assert client.get("/api/v1/calculations/", {"program": "$where"}).status_code == 400


def test_detail_enforces_ownership(two_users):
    alice_client = two_users[0]
    assert alice_client.get("/api/v1/calculations/calc-a1/").status_code == 200
    # shared
    assert alice_client.get("/api/v1/calculations/calc-b2/").status_code == 200
    resp = alice_client.get("/api/v1/calculations/calc-b1/")
    assert resp.status_code == 404


def test_calculations_require_auth(api):
    assert api.get("/api/v1/calculations/").status_code == 401
    assert api.get("/api/v1/dashboard/summary/").status_code == 401


def test_dashboard_summary(two_users):
    alice_client, alice, _, _ = two_users
    NotificationRepository().create(
        alice.id, "Calculation calc-a1 completed", calculation_id="calc-a1"
    )
    body = alice_client.get("/api/v1/dashboard/summary/").json()
    assert body["counts"] == {
        "total": 4,
        "pending": 0,
        "queued": 1,
        "running": 1,
        "completed": 2,
        "failed": 0,
    }
    assert body["credits"] == {"enabled": False, "available": None}
    assert body["recent_activity"][0]["calculation_id"] == "calc-b2"
    assert {r["calculation_id"] for r in body["recent_results"]} == {
        "calc-a1",
        "calc-b2",
    }
    assert body["unread_notifications"] == 1


def test_notifications_are_per_user(two_users):
    alice_client, alice, bob_client, bob = two_users
    nid = NotificationRepository().create(alice.id, "hello")
    assert bob_client.get("/api/v1/notifications/").json()["results"] == []
    # bob cannot mark alice's notification read
    bob_client.post("/api/v1/notifications/mark-read/", {"ids": [nid]}, format="json")
    assert alice_client.get("/api/v1/notifications/").json()["unread"] == 1
    resp = alice_client.post(
        "/api/v1/notifications/mark-read/", {"ids": [nid, "not-an-id"]}, format="json"
    )
    assert resp.json()["updated"] == 1
    assert alice_client.get("/api/v1/notifications/").json()["unread"] == 0


def test_notifications_are_paged_newest_first(two_users):
    alice_client, alice, _, _ = two_users
    repo = NotificationRepository()
    for i in range(25):
        repo.create(alice.id, f"note {i}")

    first = alice_client.get("/api/v1/notifications/?page_size=10").json()
    assert first["count"] == 25 and first["page"] == 1 and first["page_size"] == 10
    assert [n["message"] for n in first["results"]][:2] == ["note 24", "note 23"]

    last = alice_client.get("/api/v1/notifications/?page=3&page_size=10").json()
    assert [n["message"] for n in last["results"]] == [
        f"note {i}" for i in range(4, -1, -1)
    ]

    too_big = alice_client.get("/api/v1/notifications/?page_size=1000")
    assert too_big.status_code == 400
