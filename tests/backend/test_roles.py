"""Expert role and sharing calculations with experts (next.md B1)."""

import pytest

from backend.common.db import collection
from backend.integrations.mongodb.collections import AUDIT_LOGS
from shared.enums import UserRole

from .helpers import req, submitted

ADMIN = "/api/v1/admin"


def share_url(calc_id):
    return f"/api/v1/calculations/{calc_id}/share/"


def test_admin_can_assign_expert_role(auth_client, make_user):
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    bob = make_user("bob")
    resp = admin.patch(f"{ADMIN}/users/{bob.id}/", {"role": "expert"}, format="json")
    assert resp.status_code == 200 and resp.json()["user"]["role"] == "expert"
    assert admin.get(f"{ADMIN}/users/", {"role": "expert"}).json()["count"] == 1


def test_owner_shares_with_expert_who_can_view_but_not_act(setup, auth_client):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    expert, _ = auth_client("erin", role=UserRole.EXPERT)
    other, _ = auth_client("olga")
    url = f"/api/v1/calculations/{calc['calculation_id']}/"

    assert expert.get(url).status_code == 404
    resp = client.post(
        share_url(calc["calculation_id"]), {"usernames": ["Erin"]}, format="json"
    )
    assert resp.status_code == 200 and [
        u["username"] for u in resp.json()["shared_with"]
    ] == ["erin"]

    seen = expert.get(url)
    assert seen.status_code == 200
    assert (
        seen.json()["calculation"]["can_cancel"] is False
        and seen.json()["calculation"]["is_owner"] is False
    )
    assert expert.post(f"{url}cancel/").status_code == 404
    assert (
        expert.post(
            share_url(calc["calculation_id"]), {"usernames": ["erin"]}, format="json"
        ).status_code
        == 404
    )
    assert other.get(url).status_code == 404
    listed = expert.get("/api/v1/calculations/").json()["results"]
    assert calc["calculation_id"] in [c["calculation_id"] for c in listed]

    resp = client.delete(
        share_url(calc["calculation_id"]), {"usernames": ["erin"]}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["shared_with"] == []
    assert expert.get(url).status_code == 404
    actions = [
        a["action"]
        for a in collection(AUDIT_LOGS).find({"target_id": calc["calculation_id"]})
    ]
    assert "calculation.shared" in actions and "calculation.unshared" in actions


@pytest.mark.parametrize(
    "usernames, message",
    [
        (["olga"], "is not an expert"),
        (["nobody"], "No active user"),
        ([], "non-empty"),
        ("erin", "non-empty"),
    ],
)
def test_share_only_with_existing_experts(setup, auth_client, usernames, message):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    auth_client("olga")
    resp = client.post(
        share_url(calc["calculation_id"]), {"usernames": usernames}, format="json"
    )
    assert resp.status_code == 400 and message in str(resp.json())


def test_sharing_is_idempotent(setup, auth_client):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    auth_client("erin", role=UserRole.EXPERT)
    for _ in range(2):
        client.post(
            share_url(calc["calculation_id"]), {"usernames": ["erin"]}, format="json"
        )
    assert len(client.get(share_url(calc["calculation_id"])).json()["shared_with"]) == 1
    assert collection(AUDIT_LOGS).count_documents({"action": "calculation.shared"}) == 1
