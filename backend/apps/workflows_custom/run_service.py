"""Running a saved custom workflow on a material (next.md D).

A run is an ordinary calculation record with ``kind = "custom"``, ``program_id =
"custom"``, ``workflow.implementation = "custom"`` and a snapshot of the workflow
version it ran (``custom_workflow``). It therefore uses the same pipeline as every other
calculation: idempotency, policies, administrator approval, durable submission, status
sync, cancel, retry, results, files and readable errors. Hand-edited inputs are executed
as written; ``warnings`` on the record says so.
"""

from __future__ import annotations

import uuid

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import submission_service as subs
from backend.apps.calculations.batch_service import _check_policies
from backend.apps.calculations.idempotency import (
    KEY_PATTERN,
    IdempotencyRepository,
    request_hash,
)
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.request_service import cluster_limits
from backend.apps.materials.repository import MaterialRepository
from backend.apps.modeling_programs.repository import CatalogRepository
from backend.apps.workflows_custom import workflow_service
from backend.common.timeutils import utc_now
from backend.engines.workflow.custom.builder import (
    WORKFLOW_VERSION,
    build_custom_workflow,
    build_plan,
)
from shared.enums import WorkflowStatus

LIMITED_VALIDATION = (
    "Hand-edited inputs are run as written. The platform checked the workflow's"
    " structure, files and resources, not the physics of the inputs."
)


def _plan(steps: list[dict], material: dict):
    limits = cluster_limits()
    return build_plan(
        steps,
        structure_hash=material["content_hash"],
        cores_per_node=limits.cores_per_node,
    )


def run(
    user, workflow_id: str, data: dict, idempotency_key: str | None
) -> tuple[dict, bool]:
    if not idempotency_key or not KEY_PATTERN.match(idempotency_key):
        raise ValidationError(
            {"Idempotency-Key": ["Header required: 8-100 characters [A-Za-z0-9_-]."]}
        )
    workflow = workflow_service.get_visible(user, workflow_id)
    version, steps = workflow_service.version_steps(workflow, data.get("version"))
    problems = workflow_service.check(steps, user)
    if problems:
        raise ValidationError({"steps": problems})
    material_id = data.get("material_id")
    material = (
        MaterialRepository().get_owned(user.id, material_id)
        if isinstance(material_id, str)
        else None
    )
    if material is None:
        raise ValidationError({"material_id": ["Material not found."]})
    mismatched = workflow_service.structure_mismatches(steps, material_id, user)
    if mismatched:
        raise ValidationError({"material_id": mismatched})
    plan = _plan(steps, material)

    req = {
        "custom_workflow": workflow_id,
        "version": version,
        "material_id": material_id,
    }
    idem = IdempotencyRepository()
    if not idem.col.find_one({"user_id": user.id, "key": idempotency_key}):
        _check_policies(user, 1, [{"core_hours": plan.estimate.total_core_hours}])
    calc_id = "calc-" + uuid.uuid4().hex[:12]
    existing = idem.reserve(user.id, idempotency_key, request_hash(req), calc_id)
    repo = CalculationRepository()
    if existing is not None:
        if existing["request_hash"] != request_hash(req):
            raise subs.IdempotencyConflict()
        doc = repo.get(existing["calculation_id"])
        if doc is not None:
            return subs.sync(doc, force=True), False
        calc_id = existing["calculation_id"]

    awaiting = subs.needs_approval(user)
    doc = _record(
        user,
        workflow,
        version,
        steps,
        material,
        plan,
        calc_id,
        idempotency_key,
        awaiting,
    )
    repo.insert(doc)
    AuditLog().record(
        "calculation.submitted",
        actor_id=user.id,
        target_type="calculation",
        target_id=calc_id,
        details={
            "custom_workflow": workflow_id,
            "version": version,
            "steps": len(steps),
        },
    )
    if awaiting:
        subs._notify_admins_pending(doc)
        return doc, True
    return subs._submit_to_queue(doc), True


def _record(
    user, workflow, version, steps, material, plan, calc_id, key, awaiting
) -> dict:
    now = utc_now()
    status = WorkflowStatus.PENDING_APPROVAL if awaiting else WorkflowStatus.SUBMITTED
    return {
        "calculation_id": calc_id,
        "owner_id": user.id,
        "shared_with": [],
        "batch_id": None,
        "kind": "custom",
        "custom_workflow": {
            "workflow_id": workflow["workflow_id"],
            "name": workflow["name"],
            "version": version,
            "steps": steps,
        },
        "material": subs.material_fields(material),
        "program_id": "custom",
        "properties": [s["key"] for s in steps],
        "method": workflow["name"],
        "method_id": None,
        "profile_id": None,
        "parameters": {},
        "request": {
            "custom_workflow": workflow["workflow_id"],
            "version": version,
            "material_id": material["material_id"],
        },
        "plan": plan.to_dict(),
        "stages": [
            {
                "key": s.key,
                "label": s.label,
                "properties": s.properties,
                "depends_on": s.depends_on,
                "fingerprint": s.fingerprint,
                "state": "pending",
                "jobs": [],
            }
            for s in plan.stages
        ],
        "status": str(status),
        "outcome": None,
        "submission": {
            "state": subs.AWAITING_APPROVAL if awaiting else "pending",
            "idempotency_key": key,
            "attempts": 0,
            "error": None,
        },
        "approval": {
            "required": awaiting,
            "decision": None,
            "by": None,
            "at": None,
            "reason": None,
        },
        "workflow": {
            "flow_uuid": None,
            "job_stages": {},
            "project": subs._cfg()["PROJECT"] or None,
            "implementation": "custom",
            "workflow_version": WORKFLOW_VERSION,
        },
        "credits": {"estimated": plan.estimate.credits, "consumed": None},
        "estimate": plan.estimate.to_dict(),
        "warnings": [LIMITED_VALIDATION],
        "cancellation_requested": False,
        "retry_count": 0,
        "diagnostics": {"errors": [], "failed_stage": None},
        "completed_properties": [],
        "submitted_at": now,
        "started_at": None,
        "completed_at": None,
        "updated_at": now,
        "synced_at": None,
        "history": [
            {"at": now, "event": "created"},
            *([{"at": now, "event": "awaiting_approval"}] if awaiting else []),
        ],
    }


def build_for_queue(doc: dict, structure):
    """submission_service hook: (built, stages, default exec_config, per-stage
    exec_config)."""
    from backend.apps.calculations.submission_service import program_exec_config

    snapshot = doc["custom_workflow"]
    steps = snapshot["steps"]
    material = MaterialRepository().get_owned(
        doc["owner_id"], doc["material"]["material_id"]
    )
    if material is None or workflow_service.check(steps):
        return None
    catalog = CatalogRepository()
    programs = {
        pid: catalog.program(pid) or {} for pid in {s["program_id"] for s in steps}
    }
    method_settings, stage_exec = {}, {}
    for s in steps:
        methods = {m["method_id"]: m for m in catalog.methods(s["program_id"])}
        method = methods.get(s.get("method_id")) or next(iter(methods.values()), {})
        method_settings[s["key"]] = method.get("program_settings") or {}
        stage_exec[s["key"]] = program_exec_config(
            {"program_id": s["program_id"], **programs[s["program_id"]]}
        )
    built = build_custom_workflow(
        steps, structure, doc["calculation_id"], method_settings
    )
    return (
        built,
        _plan(steps, material).stages,
        None,
        {k: v for k, v in stage_exec.items() if v},
    )


def runs_of(user, workflow_id: str) -> list[dict]:
    from backend.apps.calculations.serializers import calculation_summary

    workflow_service.get_visible(user, workflow_id)
    repo = CalculationRepository()
    query = {"custom_workflow.workflow_id": workflow_id}
    if not user.is_admin:
        query["owner_id"] = user.id
    return [
        calculation_summary(d)
        for d in repo.col.find(query, {"_id": 0}).sort("submitted_at", -1).limit(50)
    ]
