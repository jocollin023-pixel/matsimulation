"""The real-workflow test runner (backend/apps/calculations/workflow_tests.py),
against the fake queue."""

import json

import pytest

from shared.enums import UserRole

from . import structures as st
from .helpers import vasp_task


def test_runner_submits_waits_and_saves(auth_client, catalog, gateway, tmp_path):
    from backend.apps.calculations import workflow_tests

    _, user = auth_client("ada", role=UserRole.ADMIN)
    material = workflow_tests.ensure_test_material(user)
    # reused
    assert (
        workflow_tests.ensure_test_material(user)["material_id"]
        == material["material_id"]
    )
    case = workflow_tests.submit(user, material["material_id"], "vasp", ["static"])
    assert case.calculation_id and case.status == "queued"
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: True, "COMPLETED")
    gateway.set_flow(flow, "COMPLETED")
    gateway.set_output(flow, lambda j: True, vasp_task(st.silicon()))
    workflow_tests.wait(case, timeout_s=5, poll_s=0)
    assert case.status == "completed"
    saved = workflow_tests.save(case.calculation_id, tmp_path)
    assert (
        json.loads((saved / "calculation.json").read_text())["calculation"][
            "calculation_id"
        ]
        == case.calculation_id
    )
    assert (saved / "results" / "overview.json").exists() and (
        saved / "README.md"
    ).exists()
    report = workflow_tests.write_report([case], tmp_path).read_text()
    assert case.calculation_id in report and "completed" in report


def test_runner_reports_unknown_programs_and_invalid_requests(
    auth_client, catalog, gateway
):
    from backend.apps.calculations import workflow_tests

    _, user = auth_client("ada", role=UserRole.ADMIN)
    material = workflow_tests.ensure_test_material(user)
    assert (
        workflow_tests.submit(
            user, material["material_id"], "nosuch", ["static"]
        ).status
        == "skipped"
    )
    assert workflow_tests.submit(
        user, material["material_id"], "vasp", ["nosuch"]
    ).status in ("invalid", "skipped")


def test_cluster_limits_override_is_scoped_and_validated():
    from backend.apps.calculations.request_service import (
        cluster_limits,
        override_cluster_limits,
    )

    stored = cluster_limits()
    with override_cluster_limits(cores_per_node=2, max_nodes=1):
        inside = cluster_limits()
        assert (inside.cores_per_node, inside.max_nodes) == (2, 1)
        assert inside.max_walltime_hours == stored.max_walltime_hours
    assert cluster_limits() == stored
    with (
        pytest.raises(ValueError, match="Unknown cluster limits"),
        override_cluster_limits(cpus=2),
    ):
        pass
