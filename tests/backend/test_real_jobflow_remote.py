"""Optional tests against a real jobflow-remote project (no Runner needed: nothing
executes).

Skipped unless JOBFLOW_REMOTE_TEST_PROJECT names a *development* project, e.g.:

    JOBFLOW_REMOTE_TEST_PROJECT=mp_dev \\
    JFREMOTE_PROJECTS_FOLDER=%LOCALAPPDATA%\\materials_platform\\jfremote \\
    pytest tests/backend/test_real_jobflow_remote.py

Every flow created here is deleted again. The project's queue database must end
in "_dev" (refused otherwise).
"""

import os
import uuid
import warnings

import pytest

from backend.engines.workflow.adapters.base import (
    HELPER_RESOURCES,
    resource_assignments,
)
from backend.engines.workflow.adapters.vasp.adapter import VaspAdapter
from backend.engines.workflow.planner import build_plan
from backend.integrations.jobflow_remote.gateway import (
    JobflowRemoteGateway,
    SubmissionSpec,
)

from .test_workflow_phase3_units import LIMITS, request_for

PROJECT = os.environ.get("JOBFLOW_REMOTE_TEST_PROJECT")
pytestmark = pytest.mark.skipif(
    not PROJECT, reason="JOBFLOW_REMOTE_TEST_PROJECT not set"
)


@pytest.fixture
def gw():
    gateway = JobflowRemoteGateway(PROJECT)
    assert gateway.controller.db.name.endswith(
        "_dev"
    ), "refusing to run against a non-development queue"
    created = []
    yield gateway, created
    if created:
        gateway.controller.delete_flows(flow_ids=created, max_limit=0)


def test_submit_query_stop_roundtrip(gw):
    gateway, created = gw
    structure, request = request_for(["band_structure", "dos", "phonons"])
    adapter = VaspAdapter()
    plan = build_plan(adapter, request, LIMITS, structure_hash="h")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        built = adapter.build_workflow(
            request, [s.key for s in plan.stages], structure, "calc-it"
        )
    job_res, dyn_res = resource_assignments(built, plan.stages, LIMITS)
    calc_id = "calc-it-" + uuid.uuid4().hex[:8]
    spec = SubmissionSpec(
        calculation_id=calc_id,
        workers={"single": "vasp_single", "multi": "vasp_multi"},
        default_resources=HELPER_RESOURCES.to_dict(),
        job_resources=[(j, r.to_dict()) for j, r in job_res],
        dynamic_resources=[(f, r.to_dict()) for f, r in dyn_res],
    )
    db_ids = gateway.submit(built.flow, spec)
    created.append(built.flow.uuid)
    assert db_ids

    flows = gateway.find_flows(calc_id)
    assert [f.flow_uuid for f in flows] == [built.flow.uuid] and flows[0].metadata[
        "mp_calculation_id"
    ] == calc_id

    jobs = {j.uuid: j for j in gateway.jobs(built.flow.uuid)}
    assert set(built.job_stages) <= set(jobs)
    relax_uuid = built.compute_jobs["relax"][0].uuid
    assert jobs[relax_uuid].state == "READY"

    # Per-job resources and workers were applied (stored in the job's manager config).
    docs = {
        d.uuid: d for d in gateway.controller.get_jobs_doc(flow_ids=[built.flow.uuid])
    }
    relax_cfg = docs[relax_uuid].job.config.manager_config
    assert relax_cfg["resources"].processes_per_node == LIMITS.cores_per_node
    helper = next(u for u, s in built.job_stages.items() if s == "phonon_analysis")
    assert docs[helper].worker == "vasp_single"

    stopped = gateway.stop(built.flow.uuid)
    assert stopped and gateway.flow_status(built.flow.uuid).state == "STOPPED"
