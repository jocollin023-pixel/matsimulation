"""Phase 3: planning, idempotent submission, recovery, status sync, cancel, retry,
reconcile."""

from django.conf import settings

from backend.common.db import collection
from backend.integrations.mongodb.collections import (
    CALCULATIONS,
    NOTIFICATIONS,
    PROPERTIES,
)
from shared.enums import UserRole

from . import structures as st
from .helpers import SUBMIT, detail, req, submit, submitted, upload

# --- plan ----------------------------------------------------------------------------


def test_plan_returns_dag_with_shared_stages(setup):
    client, _, mid = setup
    body = client.post(
        "/api/v1/calculations/plan/",
        req(mid, ["band_structure", "dos", "phonons"]),
        format="json",
    ).json()
    assert body["valid"] and body["submission_allowed"] is True
    plan = body["plan"]
    stages = {s["key"]: s for s in plan["stages"]}
    assert stages["relax"]["shared"] and set(stages["relax"]["properties"]) == {
        "band_structure",
        "dos",
        "phonons",
    }
    assert stages["static"]["shared"] and not stages["phonon_displacement"]["shared"]
    assert ["relax", "phonon_displacement"] in plan["edges"] and [
        "static",
        "nscf_line",
    ] in plan["edges"]
    assert (
        stages["relax"]["position"][0] == 0 and stages["nscf_line"]["position"][0] == 2
    )
    assert plan["property_stages"]["dos"] == ["relax", "static", "nscf_uniform"]


def test_fingerprints_depend_on_exact_inputs(setup):
    client, _, mid = setup

    def fps(payload):
        plan = client.post("/api/v1/calculations/plan/", payload, format="json").json()[
            "plan"
        ]
        return {s["key"]: s["fingerprint"] for s in plan["stages"]}

    base = fps(req(mid, ["band_structure"]))
    assert base == fps(req(mid, ["band_structure"]))
    # shared stage, same inputs
    assert fps(req(mid, ["band_structure", "dos"]))["static"] == base["static"]
    changed = fps(req(mid, ["band_structure"], profile="custom", encut=600))
    assert (
        changed["relax"] != base["relax"] and changed["nscf_line"] != base["nscf_line"]
    )
    strained = st.silicon()
    strained.apply_strain(0.01)
    mid2 = upload(client, "si2.cif", st.cif(strained)).json()["material"]["material_id"]
    # same formula, different structure
    assert fps(req(mid2, ["band_structure"]))["relax"] != base["relax"]


# --- submission -----------------------------------------------------------------------


def test_submit_creates_record_and_queues_flow(setup, gateway):
    client, user, mid = setup
    calc = submitted(client, req(mid, ["band_structure", "dos"]))
    assert calc["status"] == "queued" and calc["submission_state"] == "submitted"
    assert calc["workflow_id"] == gateway.only_flow()
    flow, spec = gateway.submissions[0]
    assert flow.metadata["mp_calculation_id"] == calc["calculation_id"]
    assert spec.workers == {"single": "vasp_single", "multi": "vasp_multi"}
    assert {j.name for j, _ in spec.job_resources} == {
        "relax",
        "static",
        "nscf_line",
        "nscf_uniform",
    }
    assert spec.default_resources["processes_per_node"] == 1
    assert calc["material"]["formula"] == "Si8" and calc["method"] == "PBE"
    assert calc["credits"] is not None and calc["can_cancel"] and not calc["can_retry"]
    listing = client.get("/api/v1/calculations/").json()
    assert listing["results"][0]["calculation_id"] == calc["calculation_id"]


def test_submit_requires_idempotency_key(setup):
    client, _, mid = setup
    resp = client.post(SUBMIT, req(mid), format="json")
    assert (
        resp.status_code == 400 and "Idempotency-Key" in resp.json()["error"]["details"]
    )
    assert submit(client, req(mid), key="bad key!").status_code == 400


def test_replayed_submission_returns_same_calculation(setup, gateway):
    client, _, mid = setup
    first = submit(client, req(mid), key="key-12345678")
    second = submit(client, req(mid), key="key-12345678")
    assert first.status_code == 201 and second.status_code == 200
    assert (
        first.json()["calculation"]["calculation_id"]
        == second.json()["calculation"]["calculation_id"]
    )
    assert (
        len(gateway.submissions) == 1
        and collection(CALCULATIONS).count_documents({}) == 1
    )


def test_reused_key_with_different_request_is_rejected(setup):
    client, _, mid = setup
    submit(client, req(mid, ["dos"]), key="key-12345678")
    resp = submit(client, req(mid, ["band_structure"]), key="key-12345678")
    assert (
        resp.status_code == 409
        and resp.json()["error"]["code"] == "idempotency_conflict"
    )


def test_invalid_request_is_not_submitted(setup, gateway):
    client, _, mid = setup
    resp = submit(client, req(mid, ["phonons"], method="hse06"))
    assert resp.status_code == 400 and gateway.submissions == []


def test_unvalidated_properties_blocked_unless_allowed(setup, monkeypatch, gateway):
    client, _, mid = setup
    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "ALLOW_UNVALIDATED_SUBMISSION", False)
    resp = submit(client, req(mid, ["dos"]))
    assert (
        resp.status_code == 409
        and resp.json()["error"]["code"] == "property_not_validated"
    )
    plan = client.post(
        "/api/v1/calculations/plan/", req(mid, ["dos"]), format="json"
    ).json()
    assert plan["submission_allowed"] is False
    collection(PROPERTIES).update_one(
        {"property_id": "dos"}, {"$set": {"validation_status": "validated"}}
    )
    assert submit(client, req(mid, ["dos"])).status_code == 201


def test_admins_run_testing_properties_as_test_calculations(
    auth_client, catalog, gateway, monkeypatch
):
    """In production only administrators see and submit ``testing`` properties; the
    run is a test run."""
    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "ALLOW_UNVALIDATED_SUBMISSION", False)
    monkeypatch.setitem(settings.CATALOG, "INCLUDE_UNVALIDATED", False)
    client, _ = auth_client("ada", role=UserRole.ADMIN)
    props = client.get("/api/v1/modeling-programs/vasp/properties/").json()["results"]
    assert "dos" in {p["property_id"] for p in props}
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    plan = client.post(
        "/api/v1/calculations/plan/", req(mid, ["dos"]), format="json"
    ).json()
    assert plan["submission_allowed"] is True
    assert any("test calculation" in w["message"] for w in plan["warnings"])
    calc = submitted(client, req(mid, ["dos"]))
    assert (
        collection(CALCULATIONS).find_one({"calculation_id": calc["calculation_id"]})[
            "is_test"
        ]
        is True
    )


# --- reliability ----------------------------------------------------------------------


def test_submit_error_after_flow_reached_queue_is_reconciled(setup, gateway):
    client, _, mid = setup
    gateway.fail_submit = "after_queue"
    calc = submitted(client, req(mid))
    assert calc["status"] == "queued" and calc["submission_state"] == "submitted"
    assert len(gateway.flows) == 1


def test_submit_error_before_queue_is_recovered_on_later_request(
    setup, gateway, monkeypatch
):
    client, _, mid = setup
    gateway.fail_submit = "before_queue"
    calc = submitted(client, req(mid))
    assert (
        calc["status"] == "recovery_required" and calc["submission_state"] == "failed"
    )
    assert "timeout" in calc["submission_error"]
    gateway.fail_submit = None
    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "SUBMISSION_STALE_SECONDS", 0)
    calc = detail(client, calc["calculation_id"])
    assert (
        calc["status"] == "queued"
        and calc["submission_state"] == "submitted"
        and len(gateway.flows) == 1
    )


def test_unreachable_queue_marks_submission_uncertain(setup, gateway, monkeypatch):
    client, _, mid = setup
    gateway.unreachable = True
    calc = submitted(client, req(mid))
    assert (
        calc["submission_state"] == "uncertain"
        and calc["status"] == "recovery_required"
    )
    gateway.unreachable = False
    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "SUBMISSION_STALE_SECONDS", 0)
    assert detail(client, calc["calculation_id"])["status"] == "queued"


def test_resubmission_attempts_are_bounded(setup, gateway, monkeypatch):
    client, _, mid = setup
    gateway.fail_submit = "before_queue"
    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "SUBMISSION_STALE_SECONDS", 0)
    calc = submitted(client, req(mid))
    for _ in range(5):
        calc = detail(client, calc["calculation_id"])
    doc = collection(CALCULATIONS).find_one({"calculation_id": calc["calculation_id"]})
    assert doc["submission"]["attempts"] == 3 and calc["status"] == "recovery_required"


# --- status synchronization -----------------------------------------------------------


def test_lists_and_dashboard_follow_running_calculations(setup, gateway, monkeypatch):
    """A multi-property calculation shows as running on the dashboard and in the job
    list without anyone opening its page (those views synchronize active ones)."""
    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "STATUS_SYNC_MIN_INTERVAL_SECONDS", 0)
    client, _, mid = setup
    calc = submitted(client, req(mid, ["band_structure", "dos"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "relax", "COMPLETED")
    gateway.set_jobs(flow, lambda j: j.name == "static", "RUNNING", slurm_job_id="77")
    gateway.set_flow(flow, "RUNNING")

    summary = client.get("/api/v1/dashboard/summary/").json()
    assert summary["counts"]["running"] == 1 and summary["counts"]["queued"] == 0

    listing = client.get("/api/v1/calculations/").json()["results"]
    assert [(c["calculation_id"], c["status"]) for c in listing] == [
        (calc["calculation_id"], "running")
    ]


def test_status_progression_and_completion(setup, gateway):
    client, user, mid = setup
    calc = submitted(client, req(mid, ["band_structure"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "relax", "RUNNING", slurm_job_id="4242")
    gateway.set_flow(flow, "RUNNING")
    calc = detail(client, calc["calculation_id"])
    stages = {s["key"]: s for s in calc["stages"]}
    assert calc["status"] == "running" and stages["relax"]["state"] == "running"
    assert stages["static"]["state"] == "queued" and calc["slurm_job_ids"] == ["4242"]
    assert stages["relax"]["jobs"][0]["slurm_job_id"] == "4242" and calc["started_at"]

    gateway.set_jobs(flow, lambda j: True, "COMPLETED")
    gateway.set_flow(flow, "COMPLETED")
    calc = detail(client, calc["calculation_id"])
    assert (
        calc["status"] == "completed"
        and calc["outcome"] == "success"
        and calc["completed_at"]
    )
    assert calc["completed_properties"] == ["band_structure"] and not calc["can_cancel"]
    notes = list(collection(NOTIFICATIONS).find({"user_id": user.id}))
    assert len(notes) == 1 and "completed" in notes[0]["message"]
    # terminal: no further transitions or notifications
    detail(client, calc["calculation_id"])
    assert collection(NOTIFICATIONS).count_documents({"user_id": user.id}) == 1


def test_failure_is_classified(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "relax", "COMPLETED")
    gateway.set_jobs(
        flow,
        lambda j: j.name == "static",
        "FAILED",
        error="slurmstepd: *** JOB 77 CANCELLED DUE TO TIME LIMIT ***",
    )
    gateway.set_flow(flow, "FAILED")
    calc = detail(client, calc["calculation_id"])
    assert calc["status"] == "failed" and calc["outcome"] == "walltime_exceeded"
    assert calc["diagnostics"]["failed_stage"] == "static" and calc["can_retry"]


def test_partial_completion(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["band_structure", "dos"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name != "nscf_uniform", "COMPLETED")
    gateway.set_jobs(
        flow,
        lambda j: j.name == "nscf_uniform",
        "FAILED",
        error="EDDDAV: Call to ZHEGV failed",
    )
    gateway.set_flow(flow, "FAILED")
    calc = detail(client, calc["calculation_id"])
    assert (
        calc["status"] == "partially_completed" and calc["outcome"] == "partial_success"
    )
    assert calc["completed_properties"] == ["band_structure"]


def test_dynamic_phonon_jobs_mapped_by_name(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["phonons"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "relax", "COMPLETED")
    gateway.add_dynamic_job(flow, "phonon static 1/1")
    gateway.set_flow(flow, "RUNNING")
    stages = {s["key"]: s for s in detail(client, calc["calculation_id"])["stages"]}
    assert stages["phonon_displacement"]["state"] == "running"
    assert any(
        j["name"] == "phonon static 1/1" for j in stages["phonon_displacement"]["jobs"]
    )


def test_sync_respects_minimum_interval(setup, gateway, monkeypatch):
    client, _, mid = setup
    calc = submitted(client, req(mid))
    monkeypatch.setitem(
        settings.JOBFLOW_REMOTE, "STATUS_SYNC_MIN_INTERVAL_SECONDS", 300
    )
    detail(client, calc["calculation_id"])
    before = gateway.calls["jobs"]
    detail(client, calc["calculation_id"])
    assert gateway.calls["jobs"] == before


def test_unreachable_manager_shows_last_known_state(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid))
    gateway.unreachable = True
    calc = detail(client, calc["calculation_id"])
    assert calc["status"] == "queued" and "could not be reached" in calc["sync_error"]


def test_other_users_cannot_see_or_act(setup, auth_client):
    client, _, mid = setup
    calc = submitted(client, req(mid))
    bob, _ = auth_client("bob")
    cid = calc["calculation_id"]
    assert bob.get(f"/api/v1/calculations/{cid}/").status_code == 404
    assert bob.post(f"/api/v1/calculations/{cid}/cancel/").status_code == 404
    assert bob.post(f"/api/v1/calculations/{cid}/retry/").status_code == 404


# --- cancel / retry -------------------------------------------------------------------


def test_cancel_running_calculation(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "relax", "RUNNING")
    gateway.set_flow(flow, "RUNNING")
    resp = client.post(f"/api/v1/calculations/{calc['calculation_id']}/cancel/")
    assert resp.status_code == 200
    calc = resp.json()["calculation"]
    assert (
        gateway.calls["stop"] == 1
        and calc["status"] == "cancelled"
        and calc["cancellation_requested"]
    )
    resp = client.post(f"/api/v1/calculations/{calc['calculation_id']}/cancel/")
    assert resp.status_code == 409


def test_cancel_before_queue_cancels_locally(setup, gateway):
    client, _, mid = setup
    gateway.fail_submit = "before_queue"
    calc = submitted(client, req(mid))
    resp = client.post(f"/api/v1/calculations/{calc['calculation_id']}/cancel/")
    assert resp.json()["calculation"]["status"] == "cancelled" and gateway.flows == {}


def test_admin_can_cancel_any_calculation(setup, auth_client, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid))
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    assert (
        admin.get(f"/api/v1/calculations/{calc['calculation_id']}/").status_code == 200
    )
    assert (
        admin.post(f"/api/v1/calculations/{calc['calculation_id']}/cancel/").status_code
        == 200
    )


def test_retry_failed_calculation(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "relax", "FAILED", error="node failure")
    gateway.set_flow(flow, "FAILED")
    assert detail(client, calc["calculation_id"])["status"] == "failed"
    resp = client.post(f"/api/v1/calculations/{calc['calculation_id']}/retry/")
    assert resp.status_code == 200, resp.json()
    calc = resp.json()["calculation"]
    assert (
        calc["status"] in ("queued", "running")
        and calc["retry_count"] == 1
        and gateway.calls["retry"] == 1
    )


def test_input_errors_and_completed_runs_are_not_retryable(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    flow = gateway.only_flow()
    gateway.set_jobs(
        flow, lambda j: j.name == "relax", "FAILED", error="Invalid INCAR tag"
    )
    gateway.set_flow(flow, "FAILED")
    resp = client.post(f"/api/v1/calculations/{calc['calculation_id']}/retry/")
    assert resp.status_code == 409 and "Input errors" in resp.json()["error"]["message"]

    calc2 = submitted(client, req(mid, ["relaxation"]))
    flow2 = next(u for u in gateway.flows if u != flow)
    gateway.set_jobs(flow2, lambda j: True, "COMPLETED")
    gateway.set_flow(flow2, "COMPLETED")
    assert (
        client.post(
            f"/api/v1/calculations/{calc2['calculation_id']}/retry/"
        ).status_code
        == 409
    )


# --- admin reconcile ------------------------------------------------------------------


def test_admin_reconcile(setup, auth_client, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: True, "COMPLETED")
    gateway.set_flow(flow, "COMPLETED")
    assert client.post("/api/v1/admin/calculations/reconcile/").status_code == 403
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    result = admin.post("/api/v1/admin/calculations/reconcile/").json()
    assert result == {"checked": 1, "changed": 1}
    doc = collection(CALCULATIONS).find_one({"calculation_id": calc["calculation_id"]})
    assert doc["status"] == "completed"


def test_reuse_candidate_reported_for_identical_completed_stage(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["band_structure"]))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: True, "COMPLETED")
    gateway.set_flow(flow, "COMPLETED")
    detail(client, calc["calculation_id"])
    plan = client.post(
        "/api/v1/calculations/plan/", req(mid, ["dos"]), format="json"
    ).json()["plan"]
    stages = {s["key"]: s for s in plan["stages"]}
    assert stages["relax"]["reusable_from"] == calc["calculation_id"]
    assert stages["static"]["reusable_from"] == calc["calculation_id"]
    assert stages["nscf_uniform"]["reusable_from"] is None
