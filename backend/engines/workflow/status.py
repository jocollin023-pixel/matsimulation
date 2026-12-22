"""Map jobflow-remote states to application workflow status and scientific outcome
(webapp.md 6.5).

State names are those of jobflow-remote 1.0.1. Re-check this mapping whenever
the installed jobflow-remote version changes.

| jobflow-remote                                   | stage state |
|--------------------------------------------------|-------------|
| COMPLETED                                        | completed   |
| FAILED, REMOTE_ERROR                             | failed      |
| USER_STOPPED, STOPPED                            | stopped     |
| CHECKED_OUT .. DOWNLOADED, BATCH_*               | running     |
| WAITING, READY, PAUSED                           | queued      |

A flow is ``completed`` only when jobflow-remote reports the flow COMPLETED,
meaning outputs are parsed and stored, not merely that VASP finished.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from shared.enums import ScientificOutcome, WorkflowStatus

RUNNING_JOB_STATES = {
    "CHECKED_OUT",
    "UPLOADED",
    "SUBMITTED",
    "RUNNING",
    "RUN_FINISHED",
    "DOWNLOADED",
    "BATCH_SUBMITTED",
    "BATCH_RUNNING",
}
# WAITING, READY and PAUSED (and any state added in a later jobflow-remote version) map
# to "queued": job_stage_state() returns "queued" for everything not listed above.
FAILED_JOB_STATES = {"FAILED", "REMOTE_ERROR"}
STOPPED_JOB_STATES = {"USER_STOPPED", "STOPPED"}

STAGE_PRIORITY = ["failed", "stopped", "running", "queued", "completed"]


def job_stage_state(job_state: str) -> str:
    if job_state == "COMPLETED":
        return "completed"
    if job_state in FAILED_JOB_STATES:
        return "failed"
    if job_state in STOPPED_JOB_STATES:
        return "stopped"
    if job_state in RUNNING_JOB_STATES:
        return "running"
    return "queued"


def aggregate_stage_state(job_states: list[str]) -> str:
    """A stage is completed only when all of its jobs are; otherwise its 'worst' job
    decides."""
    if not job_states:
        return "queued"
    states = {job_stage_state(s) for s in job_states}
    if states == {"completed"}:
        return "completed"
    for candidate in STAGE_PRIORITY:
        if candidate in states:
            return candidate
    return "queued"  # pragma: no cover


_OUTCOME_PATTERNS: list[tuple[ScientificOutcome, re.Pattern]] = [
    (
        ScientificOutcome.WALLTIME_EXCEEDED,
        re.compile(r"time ?limit|timeout|walltime|DUE TO TIME", re.I),
    ),
    (
        ScientificOutcome.OUT_OF_MEMORY,
        re.compile(r"out of memory|oom|OUT_OF_MEMORY|memory limit|bad_alloc", re.I),
    ),
    (
        ScientificOutcome.CONVERGENCE_ERROR,
        re.compile(r"converg|NonConverging|unconverged|NELM|NSW", re.I),
    ),
    (
        ScientificOutcome.NUMERICAL_INSTABILITY,
        re.compile(
            r"ZBRENT|EDDDAV|EDWAV|ZPOTRF|Sub-Space-Matrix|BRIONS|numerical", re.I
        ),
    ),
    (
        ScientificOutcome.MISSING_DEPENDENCY,
        re.compile(
            r"No such file|ModuleNotFound|ImportError|command not found|POTCAR.*not"
            r" found",
            re.I,
        ),
    ),
    # custodian's ValidationError means the program's *output* failed a check (it
    # crashed or was killed), not that the input was wrong: such jobs can be retried
    (
        ScientificOutcome.EXECUTION_ERROR,
        re.compile(r"custodian[.\w]*ValidationError|Validation failed:", re.I),
    ),
    (
        ScientificOutcome.INPUT_ERROR,
        re.compile(r"INCAR|KPOINTS|POSCAR|invalid input|ValidationError", re.I),
    ),
    (
        ScientificOutcome.POST_PROCESSING_ERROR,
        re.compile(r"pars(e|ing)|TaskDoc|drone|vasprun\.xml", re.I),
    ),
]


def classify_failure(errors: list[str]) -> ScientificOutcome:
    text = "\n".join(e for e in errors if e)
    if not text:
        return ScientificOutcome.UNKNOWN
    for outcome, pattern in _OUTCOME_PATTERNS:
        if pattern.search(text):
            return outcome
    return ScientificOutcome.EXECUTION_ERROR


@dataclass
class DerivedStatus:
    status: WorkflowStatus
    outcome: ScientificOutcome | None
    stage_states: dict[str, str] = field(default_factory=dict)
    completed_properties: list[str] = field(default_factory=list)
    failed_stage: str | None = None
    errors: list[str] = field(default_factory=list)


def derive_status(
    *,
    flow_state: str | None,
    jobs_by_stage: dict[str, list[dict]],
    property_stages: dict[str, list[str]],
    cancellation_requested: bool,
) -> DerivedStatus:
    """``jobs_by_stage`` maps stage key -> job dicts with at least ``state`` and
    ``error``."""
    stage_states = {
        key: aggregate_stage_state([j["state"] for j in jobs])
        for key, jobs in jobs_by_stage.items()
    }
    completed_props = [
        p
        for p, keys in property_stages.items()
        if keys and all(stage_states.get(k) == "completed" for k in keys)
    ]
    errors = [
        j["error"] for jobs in jobs_by_stage.values() for j in jobs if j.get("error")
    ]
    failed_stage = next((k for k, s in stage_states.items() if s == "failed"), None)
    all_props = list(property_stages)

    def result(status, outcome=None):
        return DerivedStatus(
            status, outcome, stage_states, completed_props, failed_stage, errors
        )

    if flow_state is None:
        return result(WorkflowStatus.RECOVERY_REQUIRED)
    if flow_state == "COMPLETED":
        return result(WorkflowStatus.COMPLETED, ScientificOutcome.SUCCESS)
    if flow_state == "STOPPED" or (
        cancellation_requested and "stopped" in stage_states.values()
    ):
        if cancellation_requested:
            return result(WorkflowStatus.CANCELLED)
        if completed_props:
            return result(
                WorkflowStatus.PARTIALLY_COMPLETED, ScientificOutcome.PARTIAL_SUCCESS
            )
        return result(WorkflowStatus.FAILED, classify_failure(errors))
    if flow_state == "FAILED":
        if completed_props and len(completed_props) < len(all_props):
            return result(
                WorkflowStatus.PARTIALLY_COMPLETED, ScientificOutcome.PARTIAL_SUCCESS
            )
        return result(WorkflowStatus.FAILED, classify_failure(errors))
    if cancellation_requested:
        return result(WorkflowStatus.CANCELLATION_REQUESTED)
    if "running" in stage_states.values() or "completed" in stage_states.values():
        return result(WorkflowStatus.RUNNING)
    return result(WorkflowStatus.QUEUED)
