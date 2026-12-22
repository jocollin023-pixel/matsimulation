"""Batch calculations: one configuration over many structures (next.md C3).

A batch is a parent record (``<prefix>batches``) whose children are ordinary
calculations carrying ``batch_id``. Children go through ``submission_service.submit``
with keys derived from the batch's Idempotency-Key, so resubmitting a batch never
duplicates a child, and all the single-calculation machinery (durable submission, status
sync, cancel, retry, results, approval) applies to each child unchanged.

* **Validation first:** every structure is validated with the same configuration before
  anything is created. The batch is refused if any structure is invalid.
* **Policies:** the per-user limits are checked once for the whole batch (N new
  calculations), then each child skips its own check.
* **Approval:** children of a plain user are created ``pending_approval``.
  Administrators get one notification per batch and can approve or reject the batch as a
  whole.
* **Status:** derived from the children on every read; never stored.

Document::

    {batch_id, owner_id, name, idempotency_key, request_hash, config: {program_id,
    properties,
     method_id, profile_id, parameters}, material_ids: [...], children: [calculation_id,
     ...],
     created_at}
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from datetime import timedelta

from pymongo.errors import DuplicateKeyError
from rest_framework.exceptions import ValidationError

from backend.apps.administration import policies
from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import submission_service as subs
from backend.apps.calculations.idempotency import KEY_PATTERN
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.request_service import cluster_limits, validate_request
from backend.apps.calculations.serializers import calculation_summary, viewer_actions
from backend.apps.materials.repository import MaterialRepository
from backend.common.db import collection
from backend.common.exceptions import NotFound
from backend.common.timeutils import iso, utc_now
from backend.engines.workflow.adapters.registry import get_adapter
from backend.integrations.mongodb.collections import BATCHES
from shared.enums import TERMINAL_STATUSES, WorkflowStatus

CONFIG_KEYS = ("program_id", "properties", "method_id", "profile_id", "parameters")
MAX_KEY_LENGTH = (
    90  # the child key is "<key>-<index>" and must stay within 100 characters
)
TERMINAL = {str(s) for s in TERMINAL_STATUSES}


class BatchConflict(subs.IdempotencyConflict):
    default_detail = "This Idempotency-Key was already used for a different batch."


def _config(config) -> dict:
    if not isinstance(config, dict):
        raise ValidationError(
            {
                "config": [
                    "Must be an object with program_id, properties, method_id, profile_id."
                ]
            }
        )
    missing = [k for k in CONFIG_KEYS[:4] if not config.get(k)]
    if missing:
        raise ValidationError({"config": [f"Missing: {', '.join(missing)}."]})
    if not isinstance(config["properties"], list):
        raise ValidationError({"config": ["properties must be a list."]})
    return {
        "program_id": str(config["program_id"]),
        "properties": [str(p) for p in config["properties"]],
        "method_id": str(config["method_id"]),
        "profile_id": str(config["profile_id"]),
        "parameters": dict(config.get("parameters") or {}),
    }


def _material_ids(user, material_ids) -> list[str]:
    if (
        not isinstance(material_ids, list)
        or not material_ids
        or not all(isinstance(m, str) for m in material_ids)
    ):
        raise ValidationError(
            {"material_ids": ["Give a non-empty list of material ids."]}
        )
    ids = list(dict.fromkeys(material_ids))
    limit = int(policies.current()["max_batch_size"])
    if len(ids) > limit:
        raise ValidationError(
            {"material_ids": [f"A batch is limited to {limit} structures."]}
        )
    return ids


def validate(user, config, material_ids) -> dict:
    """Per-structure validation and estimate; creates nothing."""
    cfg = _config(config)
    ids = _material_ids(user, material_ids)
    materials = MaterialRepository()
    items, total_core_hours = [], 0.0
    for mid in ids:
        material = materials.get_owned(user.id, mid)
        report = validate_request(user.id, {**cfg, "material_id": mid})
        item = {
            "material_id": mid,
            "name": (material or {}).get("name"),
            "formula": (material or {}).get("formula"),
            "valid": report.valid,
            "errors": [f"{e.field}: {e.message}" for e in report.errors],
            "warnings": [f"{w.field}: {w.message}" for w in report.warnings],
            "core_hours": None,
        }
        if report.valid:
            estimate = get_adapter(
                report.request.program["workflow_implementation"]
            ).estimate(report.request, cluster_limits())
            item["core_hours"] = round(estimate.total_core_hours, 2)
            total_core_hours += estimate.total_core_hours
        items.append(item)
    return {
        "items": items,
        "valid": all(i["valid"] for i in items),
        "count": len(items),
        "total_core_hours": round(total_core_hours, 2),
        "needs_approval": subs.needs_approval(user),
    }


def _check_policies(user, n: int, items: list[dict]) -> None:
    if user.is_admin:
        return
    p = policies.current()
    col = CalculationRepository().col
    active_limit = int(p["max_active_calculations_per_user"])
    if active_limit:
        active = col.count_documents(
            {"owner_id": user.id, "status": {"$nin": sorted(TERMINAL)}}
        )
        if active + n > active_limit:
            raise subs.SubmissionLimitReached(
                f"This batch adds {n} calculations to your {active} active ones; the"
                f" limit is {active_limit}."
            )
    daily_limit = int(p["max_submissions_per_user_per_day"])
    if daily_limit:
        recent = col.count_documents(
            {
                "owner_id": user.id,
                "submitted_at": {"$gte": utc_now() - timedelta(days=1)},
            }
        )
        if recent + n > daily_limit:
            raise subs.SubmissionLimitReached(
                f"This batch adds {n} submissions to the {recent} of the last 24 hours;"
                f" the limit is {daily_limit}."
            )
    max_core_hours = float(p["max_core_hours_per_calculation"])
    too_big = [
        i for i in items if max_core_hours and (i["core_hours"] or 0) > max_core_hours
    ]
    if too_big:
        raise subs.SubmissionLimitReached(
            f"{len(too_big)} structure(s) exceed the limit of {max_core_hours:g}"
            " core-hours per calculation."
        )


def _hash(cfg: dict, ids: list[str]) -> str:
    return hashlib.sha256(
        json.dumps({"config": cfg, "materials": ids}, sort_keys=True).encode()
    ).hexdigest()


def submit(user, data: dict, idempotency_key: str | None) -> tuple[dict, bool]:
    if (
        not idempotency_key
        or not KEY_PATTERN.match(idempotency_key)
        or len(idempotency_key) > MAX_KEY_LENGTH
    ):
        raise ValidationError(
            {
                "Idempotency-Key": [
                    f"Header required: 8-{MAX_KEY_LENGTH} characters [A-Za-z0-9_-]."
                ]
            }
        )
    cfg = _config(data.get("config"))
    ids = _material_ids(user, data.get("material_ids"))
    name = str(data.get("name") or "").strip()[:200]
    from backend.apps.projects.project_service import resolve_for_submit

    project_id = resolve_for_submit(user, data.get("project_id"))
    col = collection(BATCHES)
    request_hash = _hash(cfg, ids)

    existing = col.find_one(
        {"owner_id": user.id, "idempotency_key": idempotency_key}, {"_id": 0}
    )
    created = False
    if existing is None:
        report = validate(user, cfg, ids)
        if not report["valid"]:
            bad = [
                f"{i['name'] or i['material_id']}: {'; '.join(i['errors'])}"
                for i in report["items"]
                if not i["valid"]
            ]
            raise ValidationError({"material_ids": bad})
        _check_policies(user, len(ids), report["items"])
        doc = {
            "batch_id": "batch-" + uuid.uuid4().hex[:12],
            "owner_id": user.id,
            "name": name or f"Batch of {len(ids)}",
            "idempotency_key": idempotency_key,
            "request_hash": request_hash,
            "config": cfg,
            "material_ids": ids,
            "children": [],
            "project_id": project_id,
            "created_at": utc_now(),
        }
        try:
            col.insert_one(dict(doc))
            created = True
        except DuplicateKeyError:  # the same batch submitted concurrently
            existing = col.find_one(
                {"owner_id": user.id, "idempotency_key": idempotency_key}, {"_id": 0}
            )
    if existing is not None:
        if existing["request_hash"] != request_hash:
            raise BatchConflict()
        doc, created = existing, False

    # Create (or, on a replay, finish creating) the children; each child is idempotent
    # on its own key.
    children = list(doc.get("children") or [])
    for index, mid in enumerate(ids):
        if index < len(children):
            continue
        child, _ = subs.submit(
            user,
            {**cfg, "material_id": mid},
            f"{idempotency_key}-{index}",
            batch_id=doc["batch_id"],
            check_policies=False,
            project_id=doc.get("project_id") or project_id,
        )
        children.append(child["calculation_id"])
        col.update_one({"batch_id": doc["batch_id"]}, {"$set": {"children": children}})
    doc["children"] = children

    if created:
        AuditLog().record(
            "batch.submitted",
            actor_id=user.id,
            target_type="batch",
            target_id=doc["batch_id"],
            details={
                "count": len(ids),
                "program": cfg["program_id"],
                "properties": cfg["properties"],
            },
        )
        if subs.needs_approval(user):
            subs.notify_admins(
                f"Batch {doc['batch_id']} ({len(ids)} calculations) by {user.username}"
                " is waiting for approval."
            )
    return doc, created


# --- reading --------------------------------------------------------------------------


def _children(batch: dict) -> list[dict]:
    return list(
        CalculationRepository().col.find(
            {"batch_id": batch["batch_id"]},
            {"_id": 0, "plan": 0, "history": 0, "request": 0},
        )
    )


def derived_status(statuses: list[str]) -> str:
    """Aggregate status of a batch from its children."""
    if not statuses:
        return "empty"
    counts = Counter(statuses)
    active = [s for s in statuses if s not in TERMINAL]
    if active:
        if counts.get(WorkflowStatus.PENDING_APPROVAL) == len(active):
            return "pending_approval"
        return (
            "running" if any(s == WorkflowStatus.RUNNING for s in active) else "active"
        )
    if counts.get(WorkflowStatus.COMPLETED) == len(statuses):
        return "completed"
    if counts.get(WorkflowStatus.REJECTED) == len(statuses):
        return "rejected"
    if counts.get(WorkflowStatus.CANCELLED) == len(statuses):
        return "cancelled"
    if any(
        s in (WorkflowStatus.COMPLETED, WorkflowStatus.PARTIALLY_COMPLETED)
        for s in statuses
    ):
        return "partially_completed"
    return "failed"


def batch_public(batch: dict, user, *, with_children: bool) -> dict:
    kids = _children(batch)
    statuses = [k["status"] for k in kids]
    body = {
        "batch_id": batch["batch_id"],
        "name": batch.get("name"),
        "config": batch["config"],
        "count": len(batch.get("material_ids") or []),
        "created_at": iso(batch.get("created_at")),
        "status": derived_status(statuses),
        "counts": dict(Counter(statuses)),
        "done": sum(1 for s in statuses if s in TERMINAL),
        "is_owner": batch["owner_id"] == user.id,
    }
    if with_children:
        order = {cid: i for i, cid in enumerate(batch.get("children") or [])}
        kids.sort(key=lambda k: order.get(k["calculation_id"], len(order)))
        body["children"] = [
            {
                **calculation_summary(k),
                **viewer_actions(k, viewer_id=user.id, viewer_is_admin=user.is_admin),
            }
            for k in kids
        ]
    return body


def _get(user, batch_id: str) -> dict:
    query = {"batch_id": batch_id}
    if not user.is_admin:
        query["owner_id"] = user.id
    batch = collection(BATCHES).find_one(query, {"_id": 0})
    if batch is None:
        raise NotFound("Batch not found.")
    return batch


def detail(user, batch_id: str) -> dict:
    batch = _get(user, batch_id)
    for child in _children(batch):  # bring the children's status up to date (throttled)
        if child["status"] not in TERMINAL:
            subs.sync(CalculationRepository().get(child["calculation_id"]))
    return batch_public(batch, user, with_children=True)


def list_batches(user, *, page: int = 1, page_size: int = 25) -> dict:
    col = collection(BATCHES)
    query = {"owner_id": user.id}
    page, page_size = max(1, page), min(max(1, page_size), 100)
    total = col.count_documents(query)
    docs = (
        col.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "results": [batch_public(b, user, with_children=False) for b in docs],
        "count": total,
        "page": page,
        "page_size": page_size,
    }


# --- actions --------------------------------------------------------------------------


def _each_child(batch: dict, action, wanted) -> dict:
    done, errors = [], []
    for child in _children(batch):
        if not wanted(child):
            continue
        try:
            action(child["calculation_id"])
            done.append(child["calculation_id"])
        except Exception as exc:  # noqa: BLE001 - report per child, keep going
            errors.append(
                {
                    "calculation_id": child["calculation_id"],
                    "error": str(getattr(exc, "detail", exc)),
                }
            )
    return {"done": done, "errors": errors}


def cancel(user, batch_id: str) -> dict:
    batch = _get(user, batch_id)
    cancellable = {str(s) for s in subs.CANCELLABLE}
    result = _each_child(
        batch, lambda cid: subs.cancel(user, cid), lambda c: c["status"] in cancellable
    )
    AuditLog().record(
        "batch.cancel",
        actor_id=user.id,
        target_type="batch",
        target_id=batch_id,
        details={"cancelled": len(result["done"])},
    )
    return {**result, "batch": batch_public(batch, user, with_children=True)}


def retry(user, batch_id: str) -> dict:
    batch = _get(user, batch_id)
    retryable = {str(s) for s in subs.RETRYABLE}
    result = _each_child(
        batch, lambda cid: subs.retry(user, cid), lambda c: c["status"] in retryable
    )
    AuditLog().record(
        "batch.retry",
        actor_id=user.id,
        target_type="batch",
        target_id=batch_id,
        details={"retried": len(result["done"])},
    )
    return {**result, "batch": batch_public(batch, user, with_children=True)}
