"""Starting a calculation from the completed geometry optimization of an earlier job
in the same project (reuse_service)."""

from pymatgen.core import Structure

from backend.apps.calculations import submission_service
from backend.common.db import collection
from backend.integrations.mongodb.collections import CALCULATIONS

from . import structures as st
from .helpers import complete_flow, detail, req, submit, submitted, vasp_task

PLAN = "/api/v1/calculations/plan/"


def _relaxed_silicon() -> Structure:
    relaxed = st.silicon()
    relaxed.scale_lattice(relaxed.volume * 1.06)
    return relaxed


def _optimized_job(client, gateway, mid) -> str:
    """A completed band-structure job whose geometry optimization gave
    ``_relaxed_silicon``."""
    calc = submitted(client, req(mid, ["band_structure"]))
    relaxed = _relaxed_silicon()
    complete_flow(
        gateway,
        {
            "relax": vasp_task(relaxed),
            "static": vasp_task(relaxed),
            "nscf_line": vasp_task(relaxed),
        },
    )
    assert detail(client, calc["calculation_id"])["status"] == "completed"
    return calc["calculation_id"]


def _plan(client, body) -> dict:
    resp = client.post(PLAN, body, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def _input_lattice_lengths(flow) -> set[float]:
    """Lattice lengths of every structure handed to the flow's jobs."""
    return {
        round(arg.lattice.a, 3)
        for job, _ in flow.iterflow()
        for arg in [*job.function_args, *job.function_kwargs.values()]
        if isinstance(arg, Structure)
    }


def test_plan_offers_the_optimized_geometry_of_an_earlier_job(setup, gateway):
    client, _, mid = setup
    source = _optimized_job(client, gateway, mid)

    body = _plan(client, req(mid, ["dos"]))
    candidate = body["reuse_candidate"]
    assert candidate["calculation_id"] == source and candidate["selected"] is False
    assert candidate["core_hours"] > 0
    full = body["plan"]

    reused = _plan(client, {**req(mid, ["dos"]), "reuse_relax_from": source})
    plan = reused["plan"]
    assert reused["valid"] and reused["submission_allowed"]
    assert "relax" not in {s["key"] for s in plan["stages"]}
    assert plan["reused_stages"] == [
        {"key": "relax", "label": "Geometry optimization", "calculation_id": source}
    ]
    assert reused["reuse_candidate"] == {"calculation_id": source, "selected": True}
    saved = full["estimate"]["total_core_hours"] - plan["estimate"]["total_core_hours"]
    assert saved > 0


def test_no_offer_when_settings_differ(setup, gateway):
    client, _, mid = setup
    _optimized_job(client, gateway, mid)
    body = _plan(client, req(mid, ["dos"], profile="custom", encut=600))
    assert body["reuse_candidate"] is None


def test_submission_starts_from_the_optimized_structure(setup, gateway):
    client, _, mid = setup
    source = _optimized_job(client, gateway, mid)
    calc = submitted(client, {**req(mid, ["dos"]), "reuse_relax_from": source})

    doc = collection(CALCULATIONS).find_one({"calculation_id": calc["calculation_id"]})
    assert doc["reuse"]["calculation_id"] == source
    assert "relax" not in {s["key"] for s in doc["stages"]}
    flow, _ = gateway.submissions[-1]
    assert not any(job.name == "relax" for job, _ in flow.iterflow())
    relaxed_a = round(_relaxed_silicon().lattice.a, 3)
    assert _input_lattice_lengths(flow) == {relaxed_a}
    # the job page names the earlier job; the copied structure stays internal
    shown = detail(client, calc["calculation_id"])
    assert shown["plan"]["reused_stages"][0]["calculation_id"] == source
    assert "reuse" not in shown

    # rebuilds use the copied structure, even without the earlier job
    collection(CALCULATIONS).delete_one({"calculation_id": source})
    built = submission_service._build_for_queue(doc)
    assert built is not None
    flow = built[0].flow
    assert _input_lattice_lengths(flow) == {relaxed_a}


def test_reuse_is_limited_to_the_same_project_and_matching_jobs(
    setup, gateway, auth_client
):
    client, _, mid = setup
    source = _optimized_job(client, gateway, mid)
    other = client.post("/api/v1/projects/", {"name": "Other"}, format="json").json()[
        "project"
    ]["project_id"]

    assert (
        _plan(client, {**req(mid, ["dos"]), "project_id": other})["reuse_candidate"]
        is None
    )
    body = {**req(mid, ["dos"]), "reuse_relax_from": source}
    resp = submit(client, {**body, "project_id": other})
    assert resp.status_code == 400 and "reuse_relax_from" in str(resp.json())
    # settings that change the optimization, or an unknown job, are refused
    changed = {
        **req(mid, ["dos"], profile="custom", encut=600),
        "reuse_relax_from": source,
    }
    assert submit(client, changed).status_code == 400
    planned = _plan(client, {**req(mid, ["dos"]), "reuse_relax_from": "calc-unknown"})
    assert not planned["valid"] and planned["plan"] is None
    assert planned["errors"][0]["field"] == "reuse_relax_from"
    # another user's job is never used
    intruder, _ = auth_client("mallory")
    upload_id = mid  # not theirs: validation fails before any reuse lookup
    assert (
        submit(
            intruder, {**req(upload_id, ["dos"]), "reuse_relax_from": source}
        ).status_code
        == 400
    )
