"""Planning, idempotent submission, on-demand status sync, cancel, retry,
reconciliation.

webapp.md 2.3, 6.1 and 9 (submission reliability). There are no background
workers: everything below runs inside an API request.

Submission states (``submission.state``):

    pending -> submitting -> submitted
                      \\-> uncertain   (the submit call failed; the queue could not be checked)
                      \\-> failed      (the queue was checked: the flow is not there)

* Before the queue is touched, the flow uuid and the job -> stage map are saved
  (durable intent).
* Every flow carries ``mp_calculation_id`` in its metadata. A request that finds
  a submission in ``pending``, ``submitting`` or ``uncertain`` first searches the
  queue by that id. It resubmits only when the queue was checked and holds no
  flow, and the record is older than ``SUBMISSION_STALE_SECONDS``.
* All status transitions are conditional updates on the previous status, so
  concurrent requests cannot move a calculation backwards or report a transition twice.
"""

from __future__ import annotations

import logging
import uuid
import warnings
from dataclasses import replace
from datetime import timedelta

from django.conf import settings
from rest_framework import status as http
from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import reuse_service
from backend.apps.calculations.idempotency import (
    KEY_PATTERN,
    IdempotencyRepository,
    request_hash,
)
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.request_service import cluster_limits, validate_request
from backend.apps.calculations.reuse_service import StageReuse
from backend.apps.materials.repository import MaterialRepository
from backend.apps.modeling_programs.service import VALIDATED
from backend.apps.notifications.repository import NotificationRepository
from backend.common.exceptions import AppError, NotFound
from backend.common.timeutils import ensure_aware, utc_now
from backend.engines.jobflow_remote import ENGINE_ID as JOBFLOW_REMOTE_ENGINE
from backend.engines.registry import get_engine
from backend.engines.workflow.adapters.base import (
    HELPER_RESOURCES,
    Issue,
    resource_assignments,
)
from backend.engines.workflow.adapters.registry import get_adapter
from backend.engines.workflow.error_messages import readable_error
from backend.engines.workflow.planner import build_plan
from backend.engines.workflow.status import derive_status
from backend.integrations.jobflow_remote.gateway import (
    GatewayUnavailable,
    SubmissionSpec,
)
from backend.services.registry import load_services
from shared.enums import TERMINAL_STATUSES, ScientificOutcome, WorkflowStatus

logger = logging.getLogger(__name__)

MAX_SUBMISSION_ATTEMPTS = 3
CANCELLABLE = {
    WorkflowStatus.PENDING_APPROVAL,
    WorkflowStatus.SUBMITTED,
    WorkflowStatus.VALIDATING,
    WorkflowStatus.QUEUED,
    WorkflowStatus.RUNNING,
    WorkflowStatus.RECOVERY_REQUIRED,
}
RETRYABLE = {WorkflowStatus.FAILED, WorkflowStatus.PARTIALLY_COMPLETED}
NOT_RETRYABLE_OUTCOMES = {ScientificOutcome.INPUT_ERROR}
TERMINAL = {str(s) for s in TERMINAL_STATUSES}
NOTIFY = {
    WorkflowStatus.COMPLETED: ("success", "completed"),
    WorkflowStatus.PARTIALLY_COMPLETED: ("warning", "partially completed"),
    WorkflowStatus.FAILED: ("danger", "failed"),
    WorkflowStatus.CANCELLED: ("info", "was cancelled"),
}
AWAITING_APPROVAL = (  # submission.state while status is PENDING_APPROVAL
    "awaiting_approval"
)
REJECTED_STATE = "rejected"


class IdempotencyConflict(AppError):
    status_code = http.HTTP_409_CONFLICT
    default_code = "idempotency_conflict"
    default_detail = "This Idempotency-Key was already used for a different request."


class PropertyNotValidated(AppError):
    status_code = http.HTTP_409_CONFLICT
    default_code = "property_not_validated"
    default_detail = "A selected property has not been validated on the cluster yet."


class ActionNotAllowed(AppError):
    status_code = http.HTTP_409_CONFLICT
    default_code = "action_not_allowed"


class SubmissionLimitReached(AppError):
    status_code = http.HTTP_429_TOO_MANY_REQUESTS
    default_code = "submission_limit_reached"
    default_detail = "A submission limit set by the administrators has been reached."


class WorkflowManagerUnavailable(AppError):
    status_code = http.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "workflow_manager_unavailable"
    default_detail = "The workflow manager is not reachable. Please try again later."


def _cfg() -> dict:
    return settings.JOBFLOW_REMOTE


def _gateway():
    """The jobflow-remote gateway, through the calculations service's workflow
    engine."""
    # registers the engine on first use (management commands load no URLs)
    load_services()
    return get_engine(JOBFLOW_REMOTE_ENGINE).gateway()


def _event(name: str, **details) -> dict:
    return {"history": {"at": utc_now(), "event": name, **details}}


# --- planning ----------------------------------------------------------------------


def project_scope(owner_id: str, project_id: str | None) -> dict:
    """Jobs filter of the owner's project (their default project when ``project_id``
    is empty or not theirs: submission rejects a foreign project anyway)."""
    from backend.apps.projects.project_service import ensure_default
    from backend.apps.projects.repository import ProjectRepository

    repo = ProjectRepository()
    project = repo.get_owned(owner_id, str(project_id)) if project_id else None
    return ProjectRepository.jobs_filter(project or ensure_default(owner_id))


def _plan(
    owner_id: str,
    report,
    *,
    scope: dict | None = None,
    reuse: StageReuse | None = None,
):
    """(adapter, plan, reuse). Reuse candidates are looked for within ``scope`` (the
    project's jobs). A request naming ``reuse_relax_from`` is checked against the
    plan (raises ReuseNotPossible) unless the checked ``reuse`` is given (rebuilds);
    with a reuse, the plan leaves the geometry optimization out."""
    adapter = get_adapter(report.request.program["workflow_implementation"])
    material = MaterialRepository().get_owned(
        owner_id, report.normalized["material_id"]
    )
    repo = CalculationRepository()

    def plan_for(request, reused_from=None):
        return build_plan(
            adapter,
            request,
            cluster_limits(),
            structure_hash=material["content_hash"],
            find_reusable=lambda fp: repo.find_completed_stage(owner_id, fp, scope),
            reused_from=reused_from,
        )

    plan = plan_for(report.request)
    source_id = report.normalized.get("reuse_relax_from")
    if source_id and reuse is None:
        reuse = reuse_service.resolve(
            owner_id, scope or {"owner_id": owner_id}, plan, source_id
        )
    if reuse is not None:
        report.request = replace(
            report.request, reused_stages={reuse.stage: reuse.fingerprint}
        )
        plan = plan_for(report.request, {reuse.stage: reuse.calculation_id})
    return adapter, plan, reuse


def plan_request(user_id: str, data: dict, project_id: str | None = None) -> dict:
    """Validation report, workflow plan and whether submission is allowed. The plan
    names a reusable geometry optimization of the project (``reuse_candidate``)."""
    report = validate_request(user_id, data)
    plan = None
    if report.valid:
        try:
            _, plan, _ = _plan(
                user_id, report, scope=project_scope(user_id, project_id)
            )
        except reuse_service.ReuseNotPossible as exc:
            report.errors.append(Issue("reuse_relax_from", str(exc)))
    body = report.to_dict()
    body["plan"] = plan.to_dict() if plan else None
    body["reuse_candidate"] = _reuse_candidate(user_id, report, plan, project_id)
    body["submission_allowed"] = bool(plan) and _submission_allowed(report)
    return body


def _reuse_candidate(user_id, report, plan, project_id) -> dict | None:
    """The completed geometry optimization the user may start from: the one chosen
    (when the plan reuses it) or the newest identical one in the project."""
    if plan is None:
        return None
    if plan.reused_stages:
        reused = plan.reused_stages[0]
        return {"calculation_id": reused["calculation_id"], "selected": True}
    calc_id = reuse_service.candidate(plan)
    if calc_id is None:
        return None
    relax = plan.stage(reuse_service.REUSABLE_STAGE)
    return {
        "calculation_id": calc_id,
        "selected": False,
        "core_hours": round(relax.core_hours, 2),
    }


def _submission_allowed(report) -> bool:
    """Validated properties are open to everyone; ``testing`` ones only to
    administrators (test runs) or everywhere when ``ALLOW_UNVALIDATED_SUBMISSION`` is
    on (development)."""
    if _cfg()["ALLOW_UNVALIDATED_SUBMISSION"] or report.admin:
        return True
    return all(
        p.get("validation_status") == VALIDATED for p in report.request.properties
    )


# --- submission ----------------------------------------------------------------------


def submit(
    user,
    data: dict,
    idempotency_key: str | None,
    *,
    batch_id: str | None = None,
    check_policies: bool = True,
    project_id: str | None = None,
) -> tuple[dict, bool]:
    """Validate and submit one calculation. ``batch_id`` marks it as a child of a
    batch (next.md C3): the batch checks the submission policies once for all
    children and notifies administrators once, so neither happens per child.
    ``project_id`` is the user's project the calculation goes into (default: their
    default project)."""
    from backend.apps.projects.project_service import resolve_for_submit

    if not idempotency_key or not KEY_PATTERN.match(idempotency_key):
        raise ValidationError(
            {"Idempotency-Key": ["Header required: 8-100 characters [A-Za-z0-9_-]."]}
        )
    report = validate_request(user.id, data)
    if not report.valid:
        raise ValidationError(
            {"request": [f"{e.field}: {e.message}" for e in report.errors]}
        )
    if not _submission_allowed(report):
        raise PropertyNotValidated()
    project_id = resolve_for_submit(user, project_id)
    reuse = _checked_reuse(user, report, project_id)

    if check_policies and not IdempotencyRepository().col.find_one(
        {"user_id": user.id, "key": idempotency_key}
    ):
        # replays of an accepted submission are never blocked
        _check_submission_policies(user, report)

    calc_id = "calc-" + uuid.uuid4().hex[:12]
    existing = IdempotencyRepository().reserve(
        user.id, idempotency_key, request_hash(report.normalized), calc_id
    )
    repo = CalculationRepository()
    if existing is not None:
        if existing["request_hash"] != request_hash(report.normalized):
            raise IdempotencyConflict()
        doc = repo.get(existing["calculation_id"])
        # reservation made but the request died before the record was written
        if doc is None:
            return (
                _create_and_queue(
                    user,
                    report,
                    existing["calculation_id"],
                    idempotency_key,
                    batch_id,
                    project_id,
                    reuse,
                ),
                True,
            )
        return sync(doc, force=True), False

    return (
        _create_and_queue(
            user, report, calc_id, idempotency_key, batch_id, project_id, reuse
        ),
        True,
    )


def _checked_reuse(user, report, project_id: str) -> StageReuse | None:
    """The geometry optimization the request starts from (``reuse_relax_from``),
    checked against the project's jobs; None when the request names none."""
    if not report.normalized.get("reuse_relax_from"):
        return None
    try:
        _, _, reuse = _plan(user.id, report, scope=project_scope(user.id, project_id))
    except reuse_service.ReuseNotPossible as exc:
        raise ValidationError({"reuse_relax_from": [str(exc)]}) from exc
    return reuse


def needs_approval(user) -> bool:
    """Plain users' calculations wait for an administrator when the policy is on
    (next.md B2)."""
    if not getattr(user, "needs_approval", False):
        return False
    from backend.apps.administration import policies

    return bool(int(policies.current()["approval_required"]))


def _create_and_queue(
    user,
    report,
    calc_id: str,
    key: str,
    batch_id: str | None = None,
    project_id: str | None = None,
    reuse: StageReuse | None = None,
) -> dict:
    if needs_approval(user):
        doc = _create_record(
            user,
            report,
            calc_id,
            key,
            awaiting_approval=True,
            batch_id=batch_id,
            project_id=project_id,
            reuse=reuse,
        )
        if batch_id is None:
            _notify_admins_pending(doc)
        return doc
    return _submit_to_queue(
        _create_record(
            user,
            report,
            calc_id,
            key,
            batch_id=batch_id,
            project_id=project_id,
            reuse=reuse,
        )
    )


def _notify_admins_pending(doc: dict) -> None:
    notify_admins(
        f"Calculation {doc['calculation_id']} ({doc['material']['formula']}) is waiting"
        " for approval.",
        calculation_id=doc["calculation_id"],
    )


def notify_admins(message: str, *, calculation_id: str | None = None) -> None:
    from backend.apps.users.repository import UserRepository
    from shared.enums import UserRole

    admins = UserRepository().col.find(
        {"role": str(UserRole.ADMIN), "status": "active"}, {"_id": 1}
    )
    for admin in admins:
        NotificationRepository().create(
            str(admin["_id"]), message, kind="info", calculation_id=calculation_id
        )


def _check_submission_policies(user, report) -> None:
    """Per-user limits set by administrators (webapp.md 5.6). Administrators are
    exempt."""
    if getattr(user, "is_admin", False):
        return
    from backend.apps.administration import policies

    p = policies.current()
    col = CalculationRepository().col
    active_limit = int(p["max_active_calculations_per_user"])
    if active_limit:
        active = col.count_documents(
            {"owner_id": user.id, "status": {"$nin": list(TERMINAL)}}
        )
        if active >= active_limit:
            raise SubmissionLimitReached(
                f"You already have {active} active calculations; the limit is "
                f"{active_limit}. Wait for some to finish or cancel one."
            )
    daily_limit = int(p["max_submissions_per_user_per_day"])
    if daily_limit:
        recent = col.count_documents(
            {
                "owner_id": user.id,
                "submitted_at": {"$gte": utc_now() - timedelta(days=1)},
            }
        )
        if recent >= daily_limit:
            raise SubmissionLimitReached(
                f"You have submitted {recent} calculations in the last 24 hours; the "
                f"limit is {daily_limit}."
            )
    max_core_hours = float(p["max_core_hours_per_calculation"])
    if max_core_hours:
        adapter = get_adapter(report.request.program.get("workflow_implementation"))
        estimate = adapter.estimate(report.request, cluster_limits())
        if estimate.total_core_hours > max_core_hours:
            raise SubmissionLimitReached(
                f"The estimated cost ({estimate.total_core_hours:.0f} core-hours)"
                f" exceeds the limit of {max_core_hours:g} core-hours per calculation."
            )


def material_fields(material: dict) -> dict:
    """Material identity copied onto the calculation;
    ``elements``/``reduced_formula`` are the search fields of the results browser
    (next.md C1)."""
    return {
        "material_id": material["material_id"],
        "name": material["name"],
        "formula": material["formula"],
        "reduced_formula": material.get("reduced_formula"),
        "elements": sorted((material.get("facts") or {}).get("elements") or []),
    }


def _create_record(
    user,
    report,
    calc_id: str,
    key: str,
    *,
    awaiting_approval: bool = False,
    batch_id: str | None = None,
    project_id: str | None = None,
    reuse: StageReuse | None = None,
) -> dict:
    _, plan, _ = _plan(user.id, report, reuse=reuse)
    material = MaterialRepository().get_owned(user.id, report.normalized["material_id"])
    now = utc_now()
    doc = {
        "calculation_id": calc_id,
        "owner_id": user.id,
        "shared_with": [],
        "batch_id": batch_id,
        "project_id": project_id,
        "material": material_fields(material),
        "program_id": report.normalized["program_id"],
        "properties": report.normalized["properties"],
        "method": report.request.method["name"],
        "method_id": report.normalized["method_id"],
        "profile_id": report.normalized["profile_id"],
        "parameters": report.normalized["parameters"],
        "request": report.normalized,
        # a run of a property that is not validated yet (resource records keep the flag)
        "is_test": report.test_run,
        "plan": plan.to_dict(),
        # the geometry optimization taken from an earlier calculation (with its
        # optimized structure, so rebuilds do not depend on that calculation)
        "reuse": reuse.to_record() if reuse else None,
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
        "status": str(
            WorkflowStatus.PENDING_APPROVAL
            if awaiting_approval
            else WorkflowStatus.SUBMITTED
        ),
        "outcome": None,
        "submission": {
            "state": AWAITING_APPROVAL if awaiting_approval else "pending",
            "idempotency_key": key,
            "attempts": 0,
            "error": None,
        },
        "approval": {
            "required": awaiting_approval,
            "decision": None,
            "by": None,
            "at": None,
            "reason": None,
        },
        "workflow": {
            "flow_uuid": None,
            "job_stages": {},
            "project": _cfg()["PROJECT"] or None,
            "implementation": report.request.program["workflow_implementation"],
            "workflow_version": plan.workflow_version,
        },
        "credits": {"estimated": plan.estimate.credits, "consumed": None},
        "estimate": plan.estimate.to_dict(),
        "cancellation_requested": False,
        "retry_count": 0,
        "diagnostics": {"errors": [], "failed_stage": None},
        "completed_properties": [],
        "submitted_at": now,
        "started_at": None,
        "completed_at": None,
        "updated_at": now,
        "synced_at": None,
        "history": (
            [{"at": now, "event": "created"}]
            + ([{"at": now, "event": "awaiting_approval"}] if awaiting_approval else [])
        ),
    }
    CalculationRepository().insert(doc)
    AuditLog().record(
        "calculation.submitted",
        actor_id=user.id,
        target_type="calculation",
        target_id=calc_id,
        details={"properties": doc["properties"], "program": doc["program_id"]},
    )
    return doc


def _rebuild(doc: dict):
    """Re-validate the stored request (as its owner) to rebuild the flow."""
    report = validate_request(doc["owner_id"], doc["request"])
    if not report.valid:
        return None, None, None
    reuse = StageReuse.from_record(doc.get("reuse"))
    adapter, plan, _ = _plan(doc["owner_id"], report, reuse=reuse)
    return report, adapter, plan


def program_exec_config(program: dict | None) -> str | None:
    """The jobflow-remote exec_config a program's compute jobs run with.

    An administrator may name one (Admin > Catalog); otherwise it is the program's id.
    The standard project file (deploy/jfremote/mp_prod.yaml) has one exec_config per
    program id, each sourcing the site's generated program environment
    (docs/programs-and-data.md), so no catalog edit is needed.
    """
    program = program or {}
    return (
        (program.get("execution") or {}).get("exec_config")
        or program.get("program_id")
        or None
    )


def _build_for_queue(doc: dict):
    """(built workflow, planned stages, default exec_config, per-stage exec_config) or
    None when the stored request is no longer valid. Custom workflows (next.md D) are
    built from their snapshot.
    """
    from pymatgen.core import Structure

    material = MaterialRepository().get_owned(
        doc["owner_id"], doc["material"]["material_id"], with_structure=True
    )
    if material is None:
        return None
    reused = doc.get("reuse")
    structure = Structure.from_dict(
        reused["structure"] if reused else material["structure"]
    )
    if doc.get("kind") == "custom":
        from backend.apps.workflows_custom import run_service

        return run_service.build_for_queue(doc, structure)
    report, adapter, plan = _rebuild(doc)
    if report is None:
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        built = adapter.build_workflow(
            report.request,
            [s.key for s in plan.stages],
            structure,
            name=doc["calculation_id"],
        )
    return built, plan.stages, program_exec_config(report.request.program), {}


def _submit_to_queue(doc: dict) -> dict:
    repo = CalculationRepository()
    calc_id = doc["calculation_id"]
    prepared = _build_for_queue(doc)
    if prepared is None:
        repo.update_if(
            calc_id,
            {},
            {
                "submission.state": "failed",
                "status": str(WorkflowStatus.FAILED),
                "outcome": str(ScientificOutcome.INPUT_ERROR),
                "updated_at": utc_now(),
                "submission.error": "The request is no longer valid.",
            },
            _event("submit_failed"),
        )
        return repo.get(calc_id)
    built, stages, exec_config, stage_exec = prepared
    job_res, dyn_res = resource_assignments(built, stages, cluster_limits())
    stage_of = built.job_stages
    cfg = _cfg()
    spec = SubmissionSpec(
        calculation_id=calc_id,
        workers={
            "single": cfg["WORKER_SINGLE_NODE"],
            "multi": cfg["WORKER_MULTI_NODE"],
        },
        default_resources=HELPER_RESOURCES.to_dict(),
        job_resources=[
            (
                job,
                {
                    **r.to_dict(),
                    **(
                        {"exec_config": stage_exec[stage_of[job.uuid]]}
                        if stage_exec.get(stage_of.get(job.uuid))
                        else {}
                    ),
                },
            )
            for job, r in job_res
        ],
        dynamic_resources=[(flt, r.to_dict()) for flt, r in dyn_res],
        exec_config=exec_config,
    )
    # Durable intent: record what is about to be submitted before touching the queue.
    if not repo.update_if(
        calc_id,
        {"submission.state": {"$in": ["pending", "submitting", "uncertain", "failed"]}},
        {
            "submission.state": "submitting",
            "workflow.flow_uuid": built.flow.uuid,
            "workflow.job_stages": built.job_stages,
            # which jobs run the program (resource_usage fits only these)
            "workflow.compute_jobs": [job.uuid for job, _ in job_res],
            "workflow.dynamic_filters": [flt for flt, _ in dyn_res],
            "updated_at": utc_now(),
        },
        {"history": {"at": utc_now(), "event": "submitting"}},
    ):
        return repo.get(calc_id)
    repo.col.update_one(
        {"calculation_id": calc_id}, {"$inc": {"submission.attempts": 1}}
    )

    try:
        db_ids = _gateway().submit(built.flow, spec)
    # the outcome is uncertain until the queue is checked
    except Exception as exc:  # noqa: BLE001
        logger.exception("Submission of %s failed", calc_id)
        return _resolve_uncertain(calc_id, str(exc)[:500])

    repo.update_if(
        calc_id,
        {"submission.state": "submitting"},
        {
            "submission.state": "submitted",
            "submission.error": None,
            "workflow.db_ids": db_ids,
            "status": str(WorkflowStatus.QUEUED),
            "updated_at": utc_now(),
        },
        _event("queued"),
    )
    return repo.get(calc_id)


def _resolve_uncertain(calc_id: str, error: str) -> dict:
    repo = CalculationRepository()
    try:
        flows = _gateway().find_flows(calc_id)
    except Exception:  # noqa: BLE001 - cannot tell: keep it for later reconciliation
        repo.update_if(
            calc_id,
            {},
            {
                "submission.state": "uncertain",
                "submission.error": error,
                "status": str(WorkflowStatus.RECOVERY_REQUIRED),
                "updated_at": utc_now(),
            },
            _event("submission_uncertain"),
        )
        return repo.get(calc_id)
    if flows:
        repo.update_if(
            calc_id,
            {},
            {
                "submission.state": "submitted",
                "submission.error": None,
                "workflow.flow_uuid": flows[0].flow_uuid,
                "status": str(WorkflowStatus.QUEUED),
                "updated_at": utc_now(),
            },
            _event("queued", reconciled=True),
        )
    else:
        repo.update_if(
            calc_id,
            {},
            {
                "submission.state": "failed",
                "submission.error": error,
                "status": str(WorkflowStatus.RECOVERY_REQUIRED),
                "updated_at": utc_now(),
            },
            _event("submission_failed"),
        )
    return repo.get(calc_id)


def _resume_submission(doc: dict) -> dict:
    """Finish an interrupted submission (request-driven recovery)."""
    state = doc["submission"]["state"]
    if state in ("submitted", AWAITING_APPROVAL, REJECTED_STATE) or doc.get(
        "cancellation_requested"
    ):
        # nothing to resume; calculations awaiting approval never touch the queue
        return doc
    stale = utc_now() - ensure_aware(doc["updated_at"]) > timedelta(
        seconds=_cfg()["SUBMISSION_STALE_SECONDS"]
    )
    if state in ("pending", "submitting") and not stale:
        return doc  # another request may be submitting right now
    try:
        flows = _gateway().find_flows(doc["calculation_id"])
    except Exception:  # noqa: BLE001
        return doc
    repo = CalculationRepository()
    if flows:
        repo.update_if(
            doc["calculation_id"],
            {"submission.state": state},
            {
                "submission.state": "submitted",
                "workflow.flow_uuid": flows[0].flow_uuid,
                "status": str(WorkflowStatus.QUEUED),
                "updated_at": utc_now(),
            },
            _event("queued", reconciled=True),
        )
        return repo.get(doc["calculation_id"])
    # The queue was checked and holds no flow for this calculation: submitting again is
    # safe.
    if doc["submission"].get("attempts", 0) >= MAX_SUBMISSION_ATTEMPTS:
        repo.update_if(
            doc["calculation_id"],
            {"status": doc["status"]},
            {"status": str(WorkflowStatus.RECOVERY_REQUIRED), "updated_at": utc_now()},
        )
        return repo.get(doc["calculation_id"])
    return _submit_to_queue(doc)


# --- status synchronization ----------------------------------------------------------


def sync(doc: dict, *, force: bool = False) -> dict:
    if "submission" not in doc or "workflow" not in doc:
        return doc  # not created by the submission pipeline (nothing to synchronize)
    doc = _resume_submission(doc)
    if doc["submission"]["state"] != "submitted" or doc["status"] in TERMINAL:
        return doc
    synced_at = ensure_aware(doc.get("synced_at"))
    if (
        not force
        and synced_at
        and utc_now() - synced_at
        < timedelta(seconds=_cfg()["STATUS_SYNC_MIN_INTERVAL_SECONDS"])
    ):
        return doc
    try:
        gateway = _gateway()
        flow = gateway.flow_status(doc["workflow"]["flow_uuid"])
        jobs = gateway.jobs(doc["workflow"]["flow_uuid"])
    except Exception:  # noqa: BLE001 - show the last known state
        logger.warning(
            "Status sync failed for %s", doc["calculation_id"], exc_info=True
        )
        return {
            **doc,
            "sync_error": (
                "The workflow manager could not be reached; showing the last known"
                " state."
            ),
        }

    adapter = get_adapter(doc["workflow"].get("implementation"))
    job_stages = doc["workflow"].get("job_stages") or {}
    planned = [s["key"] for s in doc["stages"]]
    by_stage: dict[str, list[dict]] = {k: [] for k in planned}
    for job in jobs:
        stage = job_stages.get(job.uuid) or (
            adapter.stage_for_job_name(job.name) if adapter else None
        )
        by_stage.setdefault(stage if stage in by_stage else "other", []).append(
            job.to_dict()
        )

    derived = derive_status(
        flow_state=flow.state if flow else None,
        jobs_by_stage={k: v for k, v in by_stage.items() if k != "other"},
        property_stages=doc["plan"]["property_stages"],
        cancellation_requested=doc.get("cancellation_requested", False),
    )
    starts = [j.start_time for j in jobs if j.start_time]
    ends = [j.end_time for j in jobs if j.end_time]
    now = utc_now()
    new_status = str(derived.status)
    stages = [
        {
            **s,
            "state": derived.stage_states.get(s["key"], "queued"),
            "jobs": [_job_view(j) for j in by_stage.get(s["key"], [])],
        }
        for s in doc["stages"]
    ]
    fields = {
        "status": new_status,
        "outcome": str(derived.outcome) if derived.outcome else None,
        "stages": stages,
        "completed_properties": derived.completed_properties,
        "diagnostics": {
            "errors": derived.errors[:20],
            "failed_stage": derived.failed_stage,
        },
        "started_at": min(starts) if starts else None,
        "synced_at": now,
        "updated_at": now,
        "slurm_job_ids": sorted({j.slurm_job_id for j in jobs if j.slurm_job_id}),
    }
    if new_status in TERMINAL:
        fields["completed_at"] = max(ends) if ends else now
    from backend.apps.calculations import resource_usage

    recorded = resource_usage.collect(doc, by_stage)
    if recorded:
        fields["usage_recorded"] = sorted(
            set(doc.get("usage_recorded") or []) | set(recorded)
        )
    if derived.status == WorkflowStatus.FAILED and resource_usage.timed_out(
        doc["calculation_id"]
    ):
        fields["outcome"] = str(ScientificOutcome.WALLTIME_EXCEEDED)
    push = _event("status", status=new_status) if new_status != doc["status"] else None
    repo = CalculationRepository()
    if (
        repo.update_if(doc["calculation_id"], {"status": doc["status"]}, fields, push)
        and push
    ):
        _notify(doc, derived.status)
    return repo.get(doc["calculation_id"])


# Most calculations one list request synchronizes; the rest follow on later requests
# (the least recently synchronized go first).
SYNC_ACTIVE_LIMIT = 20


def sync_active(user_id: str, limit: int = SYNC_ACTIVE_LIMIT) -> None:
    """Synchronize the user's queued and running calculations before a list or the
    dashboard is shown, so their status follows the workflow manager without opening
    each job page. sync() skips calculations synchronized within
    STATUS_SYNC_MIN_INTERVAL_SECONDS and never raises for an unreachable manager."""
    repo = CalculationRepository()
    for doc in repo.in_queue_for_user(user_id, sorted(TERMINAL), limit):
        try:
            sync(doc)
        except Exception:  # noqa: BLE001 - one broken record must not hide the list
            logger.warning(
                "Status sync failed for %s", doc.get("calculation_id"), exc_info=True
            )


def _job_view(job: dict) -> dict:
    return {
        k: job.get(k)
        for k in (
            "uuid",
            "index",
            "name",
            "state",
            "worker",
            "slurm_job_id",
            "queue_state",
            "start_time",
            "end_time",
            "error",
            "run_dir",
        )
    }


def _notify(doc: dict, status: WorkflowStatus) -> None:
    if status in NOTIFY:
        kind, verb = NOTIFY[status]
        message = (
            f"Calculation {doc['calculation_id']} ({doc['material']['formula']})"
            f" {verb}."
        )
        if status in (WorkflowStatus.FAILED, WorkflowStatus.PARTIALLY_COMPLETED):
            fresh = CalculationRepository().get(doc["calculation_id"]) or doc
            explained = readable_error({**fresh, "status": str(status)})
            if explained:
                message += f" {explained['title']}."
        NotificationRepository().create(
            doc["owner_id"], message, kind=kind, calculation_id=doc["calculation_id"]
        )


# --- actions -------------------------------------------------------------------------


def _actionable(user, calc_id: str) -> dict:
    doc = CalculationRepository().get(calc_id)
    if doc is None or (doc["owner_id"] != user.id and not user.is_admin):
        raise NotFound("Calculation not found.")
    return doc


def cancel(user, calc_id: str) -> dict:
    doc = _actionable(user, calc_id)
    if "submission" not in doc or WorkflowStatus(doc["status"]) not in CANCELLABLE:
        raise ActionNotAllowed(
            f"A calculation in status '{doc['status']}' cannot be cancelled."
        )
    repo = CalculationRepository()
    if doc["status"] == WorkflowStatus.PENDING_APPROVAL:
        # Never reached the queue: cancel locally, no gateway call.
        if repo.update_if(
            calc_id,
            {"status": str(WorkflowStatus.PENDING_APPROVAL)},
            {
                "status": str(WorkflowStatus.CANCELLED),
                "cancellation_requested": True,
                "completed_at": utc_now(),
                "updated_at": utc_now(),
            },
            _event("status", status="cancelled", by=user.id),
        ):
            AuditLog().record(
                "calculation.cancel",
                actor_id=user.id,
                target_type="calculation",
                target_id=calc_id,
            )
            _notify(doc, WorkflowStatus.CANCELLED)
        return repo.get(calc_id)
    if not repo.update_if(
        calc_id,
        {"status": doc["status"]},
        {
            "cancellation_requested": True,
            "status": str(WorkflowStatus.CANCELLATION_REQUESTED),
            "updated_at": utc_now(),
        },
        _event("cancellation_requested", by=user.id),
    ):
        return repo.get(calc_id)
    AuditLog().record(
        "calculation.cancel",
        actor_id=user.id,
        target_type="calculation",
        target_id=calc_id,
    )
    flow_uuid = doc["workflow"].get("flow_uuid")
    if doc["submission"]["state"] != "submitted" or not flow_uuid:
        # Not (known to be) in the queue: stop anything that did reach it, then cancel
        # locally.
        try:
            gateway = _gateway()
            for flow in gateway.find_flows(calc_id):
                gateway.stop(flow.flow_uuid)
        except Exception:  # noqa: BLE001 - nothing reachable to stop
            pass
        repo.update_if(
            calc_id,
            {},
            {
                "status": str(WorkflowStatus.CANCELLED),
                "completed_at": utc_now(),
                "updated_at": utc_now(),
            },
            _event("status", status="cancelled"),
        )
        _notify(doc, WorkflowStatus.CANCELLED)
        return repo.get(calc_id)
    try:
        _gateway().stop(flow_uuid)
    except GatewayUnavailable as exc:
        raise WorkflowManagerUnavailable() from exc
    return sync(repo.get(calc_id), force=True)


def _extend_timed_out_jobs(doc: dict) -> list[dict]:
    """Double the Slurm time limit of failed jobs that ran out of time (capped at the
    cluster limit), so a retry does not hit the same wall. Uses the measured elapsed
    time of the resource-usage records.
    """
    from backend.apps.calculations import resource_usage

    gateway = _gateway()
    cap = int(cluster_limits().max_walltime_hours * 3600)
    extended = []
    for rec in resource_usage.failed_records(doc["calculation_id"]):
        elapsed = (rec.get("measured") or {}).get("elapsed_s")
        limit = gateway.time_limit(rec["job_uuid"], rec["job_index"])
        if (
            not elapsed
            or not limit
            or elapsed < resource_usage.TIMEOUT_FRACTION * limit
            or limit >= cap
        ):
            continue
        new = min(cap, 2 * int(limit))
        if gateway.set_time_limit(rec["job_uuid"], rec["job_index"], new):
            extended.append(
                {
                    "job": rec.get("job_name") or rec.get("stage"),
                    "from_s": int(limit),
                    "to_s": new,
                }
            )
    return extended


def retry(user, calc_id: str) -> dict:
    doc = sync(_actionable(user, calc_id), force=True)
    status = WorkflowStatus(doc["status"])
    if status not in RETRYABLE or doc["submission"]["state"] != "submitted":
        raise ActionNotAllowed(
            f"A calculation in status '{doc['status']}' cannot be retried."
        )
    from backend.apps.calculations import resource_usage

    if (
        doc.get("outcome")
        and ScientificOutcome(doc["outcome"]) in NOT_RETRYABLE_OUTCOMES
        and not resource_usage.timed_out(calc_id)
    ):
        raise ActionNotAllowed(
            "Input errors cannot be fixed by retrying; submit a corrected calculation."
        )
    try:
        extended = _extend_timed_out_jobs(doc)
        retried = _gateway().retry_failed(doc["workflow"]["flow_uuid"])
    except GatewayUnavailable as exc:
        raise WorkflowManagerUnavailable() from exc
    if not retried:
        raise ActionNotAllowed("There are no failed jobs to retry.")
    repo = CalculationRepository()
    repo.update_if(
        calc_id,
        {"status": doc["status"]},
        {
            "status": str(WorkflowStatus.QUEUED),
            "outcome": None,
            "completed_at": None,
            # an explicit retry supersedes an earlier cancel
            "cancellation_requested": False,
            "retry_count": doc.get("retry_count", 0) + 1,
            "updated_at": utc_now(),
        },
        _event("retried", by=user.id, jobs=len(retried), time_limits=extended),
    )
    AuditLog().record(
        "calculation.retry",
        actor_id=user.id,
        target_type="calculation",
        target_id=calc_id,
        details={"jobs": len(retried)},
    )
    return sync(repo.get(calc_id), force=True)


def reconcile_all() -> dict:
    """Admin 'reconcile now': synchronize non-terminal calculations in one bounded
    batch."""
    repo = CalculationRepository()
    # Calculations awaiting approval have nothing in the queue to reconcile.
    docs = repo.non_terminal(
        sorted(TERMINAL | {str(WorkflowStatus.PENDING_APPROVAL)}),
        _cfg()["RECONCILE_BATCH_SIZE"],
    )
    changed = 0
    for doc in docs:
        after = sync(doc, force=True)
        changed += after["status"] != doc["status"]
    return {"checked": len(docs), "changed": changed}
