"""Administrator approval of users' calculations (next.md B2).

A calculation submitted by a plain *user* is stored with status ``pending_approval`` and
``submission.state = "awaiting_approval"`` and is never sent to jobflow-remote. An
administrator then:

* **approves** it: it moves to ``submitted``/``pending`` and goes through the normal durable
  submission (``submission_service._submit_to_queue``), or
* **rejects** it with a reason: it becomes ``rejected`` (terminal).

Both are conditional updates, so two administrators acting at once cannot both win, and both
are written to the audit log and notified to the owner. The owner can cancel while it waits.
"""

from __future__ import annotations

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import submission_service as subs
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.serializers import calculation_summary
from backend.apps.notifications.repository import NotificationRepository
from backend.apps.users.repository import UserRepository
from backend.common.exceptions import NotFound
from backend.common.timeutils import iso, utc_now
from shared.enums import WorkflowStatus

MAX_REASON = 1000
PENDING = {"status": str(WorkflowStatus.PENDING_APPROVAL), "submission.state": subs.AWAITING_APPROVAL}


def _pending(calc_id: str) -> dict:
    doc = CalculationRepository().get(calc_id)
    if doc is None:
        raise NotFound("Calculation not found.")
    if doc["status"] != WorkflowStatus.PENDING_APPROVAL:
        raise subs.ActionNotAllowed(f"Only calculations waiting for approval can be approved or rejected "
                                    f"(this one is '{doc['status']}').")
    return doc


def list_pending(*, page: int = 1, page_size: int = 50) -> dict:
    col = CalculationRepository().col
    query = {"status": str(WorkflowStatus.PENDING_APPROVAL)}
    page, page_size = max(1, int(page)), min(max(1, int(page_size)), 200)
    total = col.count_documents(query)
    docs = list(col.find(query, {"_id": 0}).sort("submitted_at", 1).skip((page - 1) * page_size).limit(page_size))
    users = UserRepository()
    owners = {uid: users.get_by_id(uid) for uid in {d["owner_id"] for d in docs}}
    rows = []
    for d in docs:
        owner = owners.get(d["owner_id"])
        rows.append({**calculation_summary(d), "owner": owner.username if owner else None,
                     "owner_full_name": owner.full_name if owner else None,
                     "batch_id": d.get("batch_id"),
                     "estimate": {k: (d.get("estimate") or {}).get(k) for k in
                                  ("total_core_hours", "estimated_runtime_hours", "credits")}})
    return {"results": rows, "count": total, "page": page, "page_size": page_size}


def approve(admin, calc_id: str, *, ip: str | None = None) -> dict:
    doc = _pending(calc_id)
    repo = CalculationRepository()
    now = utc_now()
    if not repo.update_if(calc_id, PENDING,
                          {"status": str(WorkflowStatus.SUBMITTED), "submission.state": "pending",
                           "approval.decision": "approved", "approval.by": admin.id, "approval.at": now,
                           "updated_at": now},
                          {"history": {"at": now, "event": "approved", "by": admin.id}}):
        return repo.get(calc_id)  # someone else decided (or the owner cancelled) first
    AuditLog().record("calculation.approved", actor_id=admin.id, target_type="calculation", target_id=calc_id,
                      details={"owner_id": doc["owner_id"]}, ip=ip)
    NotificationRepository().create(doc["owner_id"], f"Calculation {calc_id} ({doc['material']['formula']}) was "
                                    "approved and submitted to the queue.", kind="success", calculation_id=calc_id)
    return subs._submit_to_queue(repo.get(calc_id))


def reject(admin, calc_id: str, reason, *, ip: str | None = None) -> dict:
    if not isinstance(reason, str) or not reason.strip():
        raise ValidationError({"reason": ["Give the user a reason for the rejection."]})
    reason = reason.strip()[:MAX_REASON]
    doc = _pending(calc_id)
    repo = CalculationRepository()
    now = utc_now()
    if not repo.update_if(calc_id, PENDING,
                          {"status": str(WorkflowStatus.REJECTED), "submission.state": subs.REJECTED_STATE,
                           "approval.decision": "rejected", "approval.by": admin.id, "approval.at": now,
                           "approval.reason": reason, "completed_at": now, "updated_at": now},
                          {"history": {"at": now, "event": "rejected", "by": admin.id}}):
        return repo.get(calc_id)
    AuditLog().record("calculation.rejected", actor_id=admin.id, target_type="calculation", target_id=calc_id,
                      details={"owner_id": doc["owner_id"], "reason": reason}, ip=ip)
    NotificationRepository().create(doc["owner_id"], f"Calculation {calc_id} ({doc['material']['formula']}) was "
                                    f"not approved: {reason}", kind="danger", calculation_id=calc_id)
    return repo.get(calc_id)


def approval_view(doc: dict) -> dict | None:
    """Public approval info for the calculation detail (None for calculations that never needed it)."""
    approval = doc.get("approval")
    if not approval or not approval.get("required"):
        return None
    by = UserRepository().get_by_id(approval["by"]) if approval.get("by") else None
    return {"decision": approval.get("decision"), "by": by.username if by else None,
            "at": iso(approval.get("at")), "reason": approval.get("reason")}
