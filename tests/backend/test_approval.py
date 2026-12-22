"""Approval gate for plain users' calculations (next.md B2)."""

import uuid

import pytest

from backend.common.db import collection
from backend.integrations.mongodb.collections import AUDIT_LOGS, NOTIFICATIONS
from shared.enums import UserRole

from . import structures as st
from .helpers import detail, req, submit, upload

APPROVALS = "/api/v1/admin/approvals/"


@pytest.fixture
def user_setup(auth_client, catalog, gateway):
    client, user = auth_client("ursula")  # role: user
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    admin, admin_user = auth_client("root", role=UserRole.ADMIN)
    return client, user, mid, admin, admin_user


def pending_calc(client, mid, key=None):
    resp = submit(client, req(mid, ["static"]), key)
    assert resp.status_code == 201, resp.json()
    return resp.json()["calculation"]


def test_user_submission_waits_for_approval_without_touching_queue(user_setup, gateway):
    client, _, mid, admin, admin_user = user_setup
    calc = pending_calc(client, mid)
    assert (
        calc["status"] == "pending_approval"
        and calc["submission_state"] == "awaiting_approval"
    )
    assert calc["approval"] == {"decision": None, "at": None, "reason": None}
    assert gateway.flows == {} and len(gateway.submissions) == 0
    # polling the detail never submits or resumes it
    assert detail(client, calc["calculation_id"])["status"] == "pending_approval"
    assert len(gateway.submissions) == 0
    # admins are told there is something to approve
    assert (
        collection(NOTIFICATIONS).count_documents(
            {"user_id": admin_user.id, "calculation_id": calc["calculation_id"]}
        )
        == 1
    )
    listing = admin.get(APPROVALS).json()
    assert listing["count"] == 1 and listing["results"][0]["owner"] == "ursula"


def test_approve_submits_to_queue(user_setup, gateway):
    client, user, mid, admin, _ = user_setup
    calc = pending_calc(client, mid)
    resp = admin.post(f"{APPROVALS}{calc['calculation_id']}/approve/")
    assert resp.status_code == 200, resp.json()
    assert (
        resp.json()["calculation"]["status"] == "queued"
        and len(gateway.submissions) == 1
    )
    after = detail(client, calc["calculation_id"])
    assert after["approval"]["decision"] == "approved"
    assert admin.get(APPROVALS).json()["count"] == 0
    assert (
        collection(AUDIT_LOGS).count_documents({"action": "calculation.approved"}) == 1
    )
    # a second decision is refused
    assert (
        admin.post(f"{APPROVALS}{calc['calculation_id']}/approve/").status_code == 409
    )
    assert (
        admin.post(
            f"{APPROVALS}{calc['calculation_id']}/reject/",
            {"reason": "x"},
            format="json",
        ).status_code
        == 409
    )


def test_reject_needs_reason_and_is_terminal(user_setup, gateway):
    client, user, mid, admin, _ = user_setup
    calc = pending_calc(client, mid)
    url = f"{APPROVALS}{calc['calculation_id']}/reject/"
    assert admin.post(url, {"reason": "  "}, format="json").status_code == 400
    resp = admin.post(url, {"reason": "Too expensive for a test run."}, format="json")
    assert (
        resp.status_code == 200 and resp.json()["calculation"]["status"] == "rejected"
    )
    after = detail(client, calc["calculation_id"])
    assert (
        after["approval"]["reason"] == "Too expensive for a test run."
        and after["can_cancel"] is False
    )
    note = collection(NOTIFICATIONS).find_one(
        {"user_id": user.id, "calculation_id": calc["calculation_id"]}
    )
    assert "Too expensive" in note["message"] and note["kind"] == "danger"
    assert len(gateway.submissions) == 0
    assert (
        collection(AUDIT_LOGS).count_documents({"action": "calculation.rejected"}) == 1
    )


def test_owner_can_cancel_while_pending(user_setup, gateway):
    client, _, mid, admin, _ = user_setup
    calc = pending_calc(client, mid)
    assert calc["can_cancel"] is True
    resp = client.post(f"/api/v1/calculations/{calc['calculation_id']}/cancel/")
    assert (
        resp.status_code == 200 and resp.json()["calculation"]["status"] == "cancelled"
    )
    assert gateway.calls["find"] == 0 and gateway.calls["stop"] == 0
    assert (
        admin.post(f"{APPROVALS}{calc['calculation_id']}/approve/").status_code == 409
    )


def test_replay_of_pending_submission_returns_it_unchanged(user_setup, gateway):
    client, _, mid, _, _ = user_setup
    key = uuid.uuid4().hex
    first = pending_calc(client, mid, key)
    again = submit(client, req(mid, ["static"]), key)
    assert (
        again.status_code == 200
        and again.json()["calculation"]["calculation_id"] == first["calculation_id"]
    )
    assert (
        again.json()["calculation"]["status"] == "pending_approval"
        and len(gateway.submissions) == 0
    )


def test_experts_and_admins_skip_approval(auth_client, catalog, gateway):
    for name, role in (("erin", UserRole.EXPERT), ("root", UserRole.ADMIN)):
        client, _ = auth_client(name, role=role)
        mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
            "material_id"
        ]
        assert (
            submit(client, req(mid, ["static"])).json()["calculation"]["status"]
            == "queued"
        )


def test_policy_can_turn_approval_off(user_setup, gateway):
    client, _, mid, admin, _ = user_setup
    assert (
        admin.patch(
            "/api/v1/admin/policies/", {"approval_required": 0}, format="json"
        ).status_code
        == 200
    )
    assert pending_calc(client, mid)["status"] == "queued"


def test_reconcile_skips_pending(user_setup, gateway):
    client, _, mid, admin, _ = user_setup
    pending_calc(client, mid)
    body = admin.post("/api/v1/admin/calculations/reconcile/").json()
    assert body["checked"] == 0 and len(gateway.submissions) == 0


def test_approvals_are_admin_only(user_setup, auth_client):
    client, _, mid, _, _ = user_setup
    calc = pending_calc(client, mid)
    expert, _ = auth_client("erin", role=UserRole.EXPERT)
    for c in (client, expert):
        assert c.get(APPROVALS).status_code == 403
        assert (
            c.post(f"{APPROVALS}{calc['calculation_id']}/approve/").status_code == 403
        )
