"""Output shapes of calculations for the API, and the list-query serializer.

``calculation_detail`` never includes server paths (``run_dir``). It also tells the
client whether the viewer may act on the calculation (owner or administrator: cancel,
retry).
"""

from rest_framework import serializers

from backend.apps.calculations.repository import MAX_PAGE_SIZE
from backend.common.timeutils import iso
from backend.engines.workflow.error_messages import readable_error
from shared.enums import TERMINAL_STATUSES, WorkflowStatus


class CalculationListQuerySerializer(serializers.Serializer):
    search = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default=""
    )
    status = serializers.ChoiceField(
        choices=[s.value for s in WorkflowStatus], required=False
    )
    program = serializers.RegexField(r"^[a-z0-9_\-]{1,64}$", required=False)
    project = serializers.RegexField(r"^[A-Za-z0-9_\-]{1,64}$", required=False)
    page = serializers.IntegerField(min_value=1, required=False, default=1)
    page_size = serializers.IntegerField(
        min_value=1, max_value=MAX_PAGE_SIZE, required=False, default=25
    )


PRIVATE_JOB_FIELDS = ("run_dir",)  # server paths are never sent to clients


def _job_public(job: dict) -> dict:
    return {
        **{k: v for k, v in job.items() if k not in PRIVATE_JOB_FIELDS},
        "start_time": iso(job.get("start_time")),
        "end_time": iso(job.get("end_time")),
    }


def calculation_detail(doc: dict, *, viewer_id: str, viewer_is_admin: bool) -> dict:
    """Full calculation view (webapp.md 4.4). Internal paths and fingerprints of
    other users are never exposed."""
    is_owner = doc.get("owner_id") == viewer_id
    return {
        **calculation_summary(doc),
        "material": doc.get("material"),
        "method_id": doc.get("method_id"),
        "profile_id": doc.get("profile_id"),
        "parameters": doc.get("parameters", {}),
        "plan": doc.get("plan"),
        "stages": [
            {**s, "jobs": [_job_public(j) for j in s.get("jobs", [])]}
            for s in doc.get("stages", [])
        ],
        "estimate": doc.get("estimate"),
        "submission_state": (doc.get("submission") or {}).get("state"),
        "submission_error": (doc.get("submission") or {}).get("error"),
        "workflow_id": (doc.get("workflow") or {}).get("flow_uuid"),
        "workflow_version": (doc.get("workflow") or {}).get("workflow_version"),
        "slurm_job_ids": doc.get("slurm_job_ids", []),
        "completed_properties": doc.get("completed_properties", []),
        "diagnostics": doc.get("diagnostics", {}),
        "cancellation_requested": doc.get("cancellation_requested", False),
        "retry_count": doc.get("retry_count", 0),
        "started_at": iso(doc.get("started_at")),
        "synced_at": iso(doc.get("synced_at")),
        "history": [{**h, "at": iso(h.get("at"))} for h in doc.get("history", [])][
            -50:
        ],
        "is_owner": is_owner,
        **viewer_actions(doc, viewer_id=viewer_id, viewer_is_admin=viewer_is_admin),
        "sync_error": doc.get("sync_error"),
        "approval": _approval_public(doc),
        "readable_error": readable_error(doc),
        "kind": doc.get("kind", "standard"),
        "custom_workflow": (
            {
                k: doc["custom_workflow"].get(k)
                for k in ("workflow_id", "name", "version")
            }
            if doc.get("custom_workflow")
            else None
        ),
        "warnings": list(doc.get("warnings") or []),
    }


def _approval_public(doc: dict) -> dict | None:
    """Approval decision for calculations that needed one (next.md B2); None
    otherwise."""
    approval = doc.get("approval") or {}
    if not approval.get("required"):
        return None
    return {
        "decision": approval.get("decision"),
        "at": iso(approval.get("at")),
        "reason": approval.get("reason"),
    }


def viewer_actions(doc: dict, *, viewer_id: str, viewer_is_admin: bool) -> dict:
    """What the viewer may do with the calculation (owner or administrator only)."""
    from backend.apps.calculations.submission_service import (
        CANCELLABLE,
        NOT_RETRYABLE_OUTCOMES,
        RETRYABLE,
    )
    from shared.enums import ScientificOutcome

    status = WorkflowStatus(doc["status"])
    can_act = doc.get("owner_id") == viewer_id or viewer_is_admin
    outcome = doc.get("outcome")
    return {
        "is_owner": doc.get("owner_id") == viewer_id,
        "can_cancel": can_act and status in CANCELLABLE,
        # job files may be removed once nothing runs that could still need them
        "can_delete_files": can_act and status in TERMINAL_STATUSES,
        "can_retry": (
            can_act
            and status in RETRYABLE
            and not (outcome and ScientificOutcome(outcome) in NOT_RETRYABLE_OUTCOMES)
        ),
    }


def calculation_summary(doc: dict) -> dict:
    """Row for the calculation table (webapp.md 4.2)."""
    material = doc.get("material") or {}
    credits = doc.get("credits") or {}
    return {
        "calculation_id": doc.get("calculation_id"),
        "project_id": doc.get("project_id"),
        "material": material.get("formula") or material.get("name"),
        "program": doc.get("program_id"),
        "properties": list(doc.get("properties") or []),
        "method": doc.get("method"),
        "status": doc.get("status"),
        "outcome": doc.get("outcome"),
        "submitted_at": iso(doc.get("submitted_at")),
        "completed_at": iso(doc.get("completed_at")),
        "updated_at": iso(doc.get("updated_at")),
        "credits": (
            credits["consumed"]
            if credits.get("consumed") is not None
            else credits.get("estimated")
        ),
        "error_title": (readable_error(doc) or {}).get("title"),
    }
