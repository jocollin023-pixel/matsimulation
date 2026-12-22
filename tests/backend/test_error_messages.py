"""Readable failure explanations (next.md C2)."""

import pytest

from backend.common.db import collection
from backend.engines.workflow.error_messages import (
    RAW_LIMIT,
    explain_failure,
    readable_error,
)
from backend.integrations.mongodb.collections import NOTIFICATIONS

from .helpers import detail, req, submitted


@pytest.mark.parametrize(
    "outcome, error, title",
    [
        ("walltime_exceeded", "CANCELLED DUE TO TIME LIMIT", "Out of walltime"),
        ("out_of_memory", "oom-kill event", "Out of memory"),
        (
            "convergence_error",
            "NELM reached: electronic steps",
            "Electronic (SCF) cycle did not converge",
        ),
        (
            "convergence_error",
            "NSW ionic steps exhausted",
            "Geometry optimization did not converge",
        ),
        ("convergence_error", "unconverged", "Did not converge"),
        ("missing_dependency", "POTCAR for Xx not found", "Pseudopotential not found"),
        (
            "missing_dependency",
            "vasp_std: command not found",
            "Missing file or program on the cluster",
        ),
        ("execution_error", "slurmstepd: NODE_FAIL", "A compute node failed"),
        ("input_error", "INCAR tag invalid", "Invalid input"),
        (None, "", "The job failed without an error message"),
        ("not-an-outcome", "boom", "The job failed"),
    ],
)
def test_explanations(outcome, error, title):
    explained = explain_failure(outcome, [error] if error else [], "static")
    assert (
        explained["title"] == title
        and explained["hint"]
        and explained["failed_stage"] == "static"
    )


def test_raw_log_is_kept_but_truncated():
    explained = explain_failure("execution_error", ["x" * (RAW_LIMIT + 50)])
    assert (
        explained["raw"].endswith("(truncated)")
        and len(explained["raw"]) < RAW_LIMIT + 50
    )


def test_readable_error_only_for_failures():
    assert (
        readable_error({"status": "running", "diagnostics": {"errors": ["x"]}}) is None
    )
    assert readable_error({"status": "completed", "outcome": "success"}) is None
    assert (
        readable_error(
            {
                "status": "failed",
                "outcome": "walltime_exceeded",
                "diagnostics": {"errors": ["TIME LIMIT"]},
            }
        )["title"]
        == "Out of walltime"
    )
    recovery = readable_error(
        {"status": "recovery_required", "submission": {"error": "timeout"}}
    )
    assert (
        recovery["title"] == "Submission needs recovery"
        and recovery["raw"] == "timeout"
    )


def test_failed_calculation_exposes_readable_error_and_notifies(setup, gateway):
    client, user, mid = setup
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
    assert calc["readable_error"]["title"] == "Out of walltime"
    assert "TIME LIMIT" in calc["readable_error"]["raw"]
    row = client.get("/api/v1/calculations/").json()["results"][0]
    assert row["error_title"] == "Out of walltime"
    note = collection(NOTIFICATIONS).find_one(
        {"user_id": user.id, "calculation_id": calc["calculation_id"]}
    )
    assert note["message"].endswith("failed. Out of walltime.")
