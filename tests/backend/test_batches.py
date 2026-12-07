"""Batch calculations over many structures (next.md C3)."""

import base64
import io
import uuid
import zipfile

import pytest

from backend.common.db import collection
from backend.integrations.mongodb.collections import AUDIT_LOGS, CALCULATIONS, NOTIFICATIONS
from shared.enums import UserRole

from . import structures as st
from .test_catalog_and_requests import req
from .test_submission import gateway, no_sync_throttle  # noqa: F401  (fixtures)

M = "/api/v1/materials"
B = "/api/v1/calculations/batches"


def config():
    body = req("unused", ["static"])
    body.pop("material_id")
    return body


def add_structures(client, **payload):
    resp = client.post(f"{M}/bulk/", payload, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()["results"]


def zip_of(files: dict) -> str:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return base64.b64encode(buffer.getvalue()).decode()


def submit_batch(client, material_ids, key=None, **extra):
    return client.post(f"{B}/", {"config": config(), "material_ids": material_ids, **extra}, format="json",
                       HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex)


@pytest.fixture
def expert(auth_client, catalog, gateway):
    client, user = auth_client("erin", role=UserRole.EXPERT)
    return client, user


@pytest.fixture
def three(expert):
    client, _ = expert
    results = add_structures(client, files=[{"filename": "si.cif", "content": st.cif(st.silicon())},
                                            {"filename": "POSCAR", "content": st.poscar(st.rocksalt())}],
                             zip=zip_of({"fe.cif": st.cif(st.iron()), "notes.txt": "hello"}))
    ok = [r for r in results if r["ok"]]
    assert len(ok) == 3
    return [r["material"]["material_id"] for r in ok]


def test_bulk_structures_report_each_file(expert):
    client, _ = expert
    results = add_structures(client, files=[{"filename": "si.cif", "content": st.cif(st.silicon())},
                                            {"filename": "broken.cif", "content": "not a cif"},
                                            {"filename": "again.cif", "content": st.cif(st.silicon())}],
                             zip=zip_of({"nested/nacl.cif": st.cif(st.rocksalt()), "readme.md": "x"}))
    by_label = {r["label"]: r for r in results}
    assert by_label["si.cif"]["ok"] and not by_label["broken.cif"]["ok"]
    assert by_label["again.cif"]["duplicate"]
    assert by_label["nacl.cif"]["ok"] and not by_label["readme.md"]["ok"]


def test_bulk_validation(expert):
    client, _ = expert
    assert client.post(f"{M}/bulk/", {}, format="json").status_code == 400
    assert client.post(f"{M}/bulk/", {"zip": "!!!"}, format="json").status_code == 400
    assert client.post(f"{M}/bulk/", {"zip": base64.b64encode(b"plain").decode()}, format="json").status_code == 400


def test_validate_reports_per_structure(expert, three):
    client, _ = expert
    body = client.post(f"{B}/validate/", {"config": config(), "material_ids": [*three, "mat-missing"]},
                       format="json").json()
    assert body["count"] == 4 and body["valid"] is False and body["needs_approval"] is False
    assert [i["valid"] for i in body["items"]] == [True, True, True, False]
    assert "Material not found" in body["items"][3]["errors"][0]
    assert body["total_core_hours"] > 0
    assert collection(CALCULATIONS).count_documents({}) == 0    # validation creates nothing


def test_submit_batch_creates_children_and_is_idempotent(expert, three, gateway):
    client, _ = expert
    key = uuid.uuid4().hex
    resp = submit_batch(client, three, key, name="Screening")
    assert resp.status_code == 201, resp.json()
    batch = resp.json()["batch"]
    assert batch["name"] == "Screening" and batch["count"] == 3 and len(batch["children"]) == 3
    assert {c["status"] for c in batch["children"]} == {"queued"} and len(gateway.submissions) == 3
    assert collection(CALCULATIONS).count_documents({"batch_id": batch["batch_id"]}) == 3

    again = submit_batch(client, three, key, name="Screening")
    assert again.status_code == 200 and again.json()["batch"]["batch_id"] == batch["batch_id"]
    assert len(gateway.submissions) == 3                              # no duplicate children
    assert submit_batch(client, three[:2], key).status_code == 409   # same key, different batch

    listing = client.get(f"{B}/").json()
    assert listing["count"] == 1 and listing["results"][0]["status"] == "active"
    assert collection(AUDIT_LOGS).count_documents({"action": "batch.submitted"}) == 1


def test_invalid_structure_blocks_the_whole_batch(expert, three, gateway):
    client, _ = expert
    resp = submit_batch(client, [*three, "mat-missing"])
    assert resp.status_code == 400 and "Material not found" in str(resp.json())
    assert collection(CALCULATIONS).count_documents({}) == 0 and gateway.submissions == []


def test_policies_apply_to_the_whole_batch(expert, three, auth_client):
    client, _ = expert
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    admin.patch("/api/v1/admin/policies/", {"max_active_calculations_per_user": 2}, format="json")
    resp = submit_batch(client, three)
    assert resp.status_code == 429 and "limit is 2" in resp.json()["error"]["message"]
    admin.patch("/api/v1/admin/policies/", {"max_active_calculations_per_user": 10, "max_batch_size": 2},
                format="json")
    assert submit_batch(client, three).status_code == 400


def test_batch_status_cancel_and_retry(expert, three, gateway):
    client, _ = expert
    batch = submit_batch(client, three).json()["batch"]
    bid = batch["batch_id"]
    first, second, _third = (c["calculation_id"] for c in batch["children"])
    flows = {f["metadata"]["mp_calculation_id"]: uuid_ for uuid_, f in gateway.flows.items()}
    gateway.set_jobs(flows[first], lambda j: True, "COMPLETED")
    gateway.set_flow(flows[first], "COMPLETED")
    gateway.set_jobs(flows[second], lambda j: True, "FAILED", error="TIME LIMIT")
    gateway.set_flow(flows[second], "FAILED")

    detail = client.get(f"{B}/{bid}/").json()["batch"]
    assert detail["counts"] == {"completed": 1, "failed": 1, "queued": 1} and detail["done"] == 2

    retried = client.post(f"{B}/{bid}/retry/").json()
    assert retried["done"] == [second] and retried["errors"] == []
    cancelled = client.post(f"{B}/{bid}/cancel/").json()
    assert set(cancelled["done"]) == {second, _third}
    statuses = {c["calculation_id"]: c["status"] for c in client.get(f"{B}/{bid}/").json()["batch"]["children"]}
    assert statuses[first] == "completed"


def test_users_batch_waits_for_one_approval(auth_client, catalog, gateway):
    client, user = auth_client("ursula")
    admin, admin_user = auth_client("root", role=UserRole.ADMIN)
    results = add_structures(client, files=[{"filename": "si.cif", "content": st.cif(st.silicon())},
                                            {"filename": "fe.cif", "content": st.cif(st.iron())}])
    ids = [r["material"]["material_id"] for r in results]
    batch = submit_batch(client, ids).json()["batch"]
    assert batch["status"] == "pending_approval" and gateway.submissions == []
    # one notification for the batch, none per child
    assert collection(NOTIFICATIONS).count_documents({"user_id": admin_user.id}) == 1

    pending = admin.get("/api/v1/admin/approvals/").json()
    assert pending["results"] == [] and pending["batches"][0]["count"] == 2 and pending["count"] == 1

    resp = admin.post(f"/api/v1/admin/approvals/batches/{batch['batch_id']}/approve/")
    assert resp.status_code == 200 and set(resp.json()["statuses"].values()) == {"queued"}
    assert len(gateway.submissions) == 2
    assert admin.post(f"/api/v1/admin/approvals/batches/{batch['batch_id']}/approve/").status_code == 409


def test_users_batch_can_be_rejected(auth_client, catalog, gateway):
    client, _ = auth_client("ursula")
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    ids = [r["material"]["material_id"] for r in add_structures(
        client, files=[{"filename": "si.cif", "content": st.cif(st.silicon())}])]
    bid = submit_batch(client, ids).json()["batch"]["batch_id"]
    url = f"/api/v1/admin/approvals/batches/{bid}/reject/"
    assert admin.post(url, {"reason": ""}, format="json").status_code == 400
    assert admin.post(url, {"reason": "Too many."}, format="json").status_code == 200
    assert client.get(f"{B}/{bid}/").json()["batch"]["status"] == "rejected"


def test_batches_are_private(expert, three, auth_client):
    client, _ = expert
    bid = submit_batch(client, three).json()["batch"]["batch_id"]
    other, _ = auth_client("mallory")
    assert other.get(f"{B}/{bid}/").status_code == 404
    assert other.post(f"{B}/{bid}/cancel/").status_code == 404
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    assert admin.get(f"{B}/{bid}/").status_code == 200
