"""Administrator views of calculations, workflows, platform resource usage and audit
logs (webapp.md 5.4, 5.5, 5.7, 5.8). Everything here is read-only."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from rest_framework.exceptions import ValidationError

from backend.apps.administration.users_admin import usernames
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.serializers import calculation_summary
from backend.apps.cluster.monitor import get_monitor
from backend.common.db import collection
from backend.common.params import page_params
from backend.common.timeutils import iso
from backend.engines.workflow.adapters.registry import ADAPTERS
from backend.integrations.mongodb.collections import (
    AUDIT_LOGS,
    MODELING_PROGRAMS,
    PROPERTIES,
    USERS,
)

MAX_PAGE_SIZE = 100
MAX_REPORT_DAYS = 92
MAX_REPORT_CALCULATIONS = 2000
SACCT_BATCH = 200
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_date(value: str | None, field: str, *, end: bool = False) -> datetime | None:
    if not value:
        return None
    if not _DATE.match(value):
        raise ValidationError({field: ["Use the format YYYY-MM-DD."]})
    try:
        day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValidationError({field: ["Not a valid date."]}) from exc
    return day + timedelta(days=1) if end else day


def _user_id_for(username: str | None) -> str | None:
    if not username:
        return None
    doc = collection(USERS).find_one(
        {"username_normalized": username.strip().lower()}, {"_id": 1}
    )
    return str(doc["_id"]) if doc else "__none__"


# --- calculations (5.4) ---------------------------------------------------------------


def list_calculations(params: dict) -> dict:
    query: dict = {}
    owner = _user_id_for(params.get("user"))
    if owner:
        query["owner_id"] = owner
    for key, field in (("program", "program_id"), ("status", "status")):
        if params.get(key):
            query[field] = params[key]
    if params.get("property"):
        query["properties"] = params["property"]
    start, end = parse_date(params.get("from"), "from"), parse_date(
        params.get("to"), "to", end=True
    )
    if start or end:
        query["submitted_at"] = {k: v for k, v in (("$gte", start), ("$lt", end)) if v}
    if params.get("search"):
        pattern = {"$regex": re.escape(params["search"][:100]), "$options": "i"}
        query["$or"] = [
            {"calculation_id": pattern},
            {"material.name": pattern},
            {"material.formula": pattern},
        ]
    page, page_size = page_params(params, 25, MAX_PAGE_SIZE)
    col = CalculationRepository().col
    total = col.count_documents(query)
    docs = list(
        col.find(query, {"_id": 0})
        .sort("submitted_at", -1)
        .skip((page - 1) * page_size)
        .limit(page_size)
    )
    names = usernames([d.get("owner_id") for d in docs])
    rows = [
        {
            **calculation_summary(d),
            "owner": names.get(d.get("owner_id"), "?"),
            "outcome": d.get("outcome"),
            "failed_stage": (d.get("diagnostics") or {}).get("failed_stage"),
            "slurm_job_ids": d.get("slurm_job_ids", []),
        }
        for d in docs
    ]
    return {"results": rows, "count": total, "page": page, "page_size": page_size}


# --- workflows (5.5) ------------------------------------------------------------------


def workflows() -> dict:
    """Workflow implementations (code) with the catalog entries that use them and
    execution history."""
    programs = list(
        collection(MODELING_PROGRAMS).find(
            {},
            {
                "_id": 0,
                "program_id": 1,
                "name": 1,
                "enabled": 1,
                "workflow_implementation": 1,
                "validation_status": 1,
            },
        )
    )
    calcs = CalculationRepository().col
    stats: dict[str, dict] = defaultdict(
        lambda: {"by_status": {}, "outcomes": {}, "failed_stages": {}}
    )
    for row in calcs.aggregate(
        [{"$group": {"_id": {"p": "$program_id", "s": "$status"}, "n": {"$sum": 1}}}]
    ):
        stats[row["_id"]["p"]]["by_status"][row["_id"]["s"]] = row["n"]
    for row in calcs.aggregate(
        [
            {"$match": {"outcome": {"$nin": [None, "success"]}}},
            {
                "$group": {
                    "_id": {"p": "$program_id", "o": "$outcome"},
                    "n": {"$sum": 1},
                }
            },
        ]
    ):
        stats[row["_id"]["p"]]["outcomes"][row["_id"]["o"]] = row["n"]
    for row in calcs.aggregate(
        [
            {"$match": {"diagnostics.failed_stage": {"$ne": None}}},
            {
                "$group": {
                    "_id": {"p": "$program_id", "f": "$diagnostics.failed_stage"},
                    "n": {"$sum": 1},
                }
            },
        ]
    ):
        stats[row["_id"]["p"]]["failed_stages"][row["_id"]["f"]] = row["n"]
    versions = {
        row["_id"]: row["versions"]
        for row in calcs.aggregate(
            [
                {
                    "$group": {
                        "_id": "$program_id",
                        "versions": {"$addToSet": "$workflow.workflow_version"},
                    }
                }
            ]
        )
    }

    out = []
    for impl_id, adapter in sorted(ADAPTERS.items()):
        using = [p for p in programs if p.get("workflow_implementation") == impl_id]
        properties = []
        for p in using:
            properties += [
                {
                    "program_id": p["program_id"],
                    "property_id": d["property_id"],
                    "name": d["name"],
                    "stages": d.get("stages", []),
                    "relaxation": d.get("relaxation"),
                    "enabled": d.get("enabled", True),
                    "validation_status": d.get("validation_status"),
                }
                for d in (
                    collection(PROPERTIES)
                    .find({"program_id": p["program_id"]})
                    .sort("order", 1)
                )
            ]
        stage_labels = getattr(adapter, "stage_labels", {}) or {}
        dependencies = getattr(adapter, "stage_dependencies", {}) or {}
        sources = adapter.result_sources() if hasattr(adapter, "result_sources") else {}
        out.append(
            {
                "implementation": impl_id,
                "workflow_version": adapter.workflow_version,
                "code_module": type(adapter).__module__,
                "stages": [
                    {
                        "key": k,
                        "label": label,
                        "depends_on": [
                            d for d in dependencies.get(k, []) if d in stage_labels
                        ],
                        "results": list(sources.get(k, ((), None))[0]),
                    }
                    for k, label in stage_labels.items()
                ],
                "programs": using,
                "properties": properties,
                "execution": {
                    p["program_id"]: {
                        **stats[p["program_id"]],
                        "versions_used": sorted(
                            v for v in versions.get(p["program_id"], []) if v
                        ),
                    }
                    for p in using
                },
            }
        )
    return {"workflows": out}


# --- platform resource usage (5.7) ----------------------------------------------------


def usage_report(start_text: str | None, end_text: str | None) -> dict:
    """CPU-hours, node-hours and memory of platform jobs, by user, program and
    property (from ``sacct``)."""
    end = parse_date(end_text, "to", end=True) or (
        datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        + timedelta(days=1)
    )
    start = parse_date(start_text, "from") or end - timedelta(days=30)
    if end <= start:
        raise ValidationError({"to": ["Must be after the start date."]})
    if end - start > timedelta(days=MAX_REPORT_DAYS):
        raise ValidationError(
            {"from": [f"The range may span at most {MAX_REPORT_DAYS} days."]}
        )

    calcs = list(
        CalculationRepository()
        .col.find(
            {
                "submitted_at": {"$gte": start, "$lt": end},
                "slurm_job_ids.0": {"$exists": True},
            },
            {
                "_id": 0,
                "calculation_id": 1,
                "owner_id": 1,
                "program_id": 1,
                "properties": 1,
                "stages": 1,
                "slurm_job_ids": 1,
            },
        )
        .limit(MAX_REPORT_CALCULATIONS)
    )
    # SLURM job id -> (calculation, properties of the job's stage)
    job_owner: dict[str, tuple[dict, list[str]]] = {}
    for calc in calcs:
        for stage in calc.get("stages") or []:
            for job in stage.get("jobs") or []:
                if job.get("slurm_job_id"):
                    job_owner[str(job["slurm_job_id"])] = (
                        calc,
                        stage.get("properties") or calc["properties"],
                    )
        for jid in calc.get("slurm_job_ids") or []:
            job_owner.setdefault(str(jid), (calc, calc["properties"]))

    monitor = get_monitor()
    rows, problems = [], []
    ids = sorted(job_owner)
    for i in range(0, len(ids), SACCT_BATCH):
        usage = monitor.job_usage(ids[i : i + SACCT_BATCH])
        if not usage.get("available"):
            problems.append(usage.get("reason") or "Accounting data is not available.")
            break
        rows.extend(usage.get("jobs") or [])

    names = usernames([c["owner_id"] for c in calcs])
    totals = Counter()
    by_user, by_program, by_property = (defaultdict(Counter) for _ in range(3))
    jobs = []
    for job in rows:
        owner = job_owner.get(str(job.get("job_id")))
        if owner is None:
            continue
        calc, props = owner
        elapsed = job.get("elapsed_seconds") or 0
        cpus, nodes = job.get("allocated_cpus") or 0, job.get("nodes") or 0
        cpu_h, node_h = elapsed * cpus / 3600, elapsed * nodes / 3600
        used_h = (job.get("total_cpu_seconds") or 0) / 3600
        mem_gb_h = (job.get("max_rss_bytes") or 0) / 1024**3 * elapsed / 3600
        entry = Counter(
            {
                "jobs": 1,
                "cpu_hours": cpu_h,
                "node_hours": node_h,
                "used_cpu_hours": used_h,
                "memory_gb_hours": mem_gb_h,
            }
        )
        totals.update(entry)
        by_user[names.get(calc["owner_id"], calc["owner_id"])].update(entry)
        by_program[calc["program_id"]].update(entry)
        for prop in props:  # shared stages are split between their properties
            by_property[f"{calc['program_id']}/{prop}"].update(
                Counter({k: v / len(props) for k, v in entry.items()})
            )
        jobs.append(
            {
                "job_id": job.get("job_id"),
                "calculation_id": calc["calculation_id"],
                "user": names.get(calc["owner_id"]),
                "program": calc["program_id"],
                "name": job.get("name"),
                "state": job.get("state"),
                "cpu_hours": round(cpu_h, 3),
                "used_cpu_hours": round(used_h, 3),
                "cpu_efficiency": job.get("cpu_efficiency"),
                "max_rss_bytes": job.get("max_rss_bytes"),
                "allocated_cpus": cpus,
                "nodes": nodes,
                "elapsed_seconds": elapsed,
            }
        )

    def table(groups: dict) -> list[dict]:
        out = []
        for key, c in sorted(groups.items(), key=lambda kv: -kv[1]["cpu_hours"]):
            out.append(
                {
                    "key": key,
                    **{k: round(v, 3) for k, v in c.items()},
                    "cpu_efficiency": (
                        round(c["used_cpu_hours"] / c["cpu_hours"], 3)
                        if c["cpu_hours"]
                        else None
                    ),
                }
            )
        return out

    low_efficiency = sorted(
        (j for j in jobs if j["cpu_efficiency"] is not None and j["cpu_hours"] >= 1),
        key=lambda j: j["cpu_efficiency"],
    )[:50]
    return {
        "from": start.date().isoformat(),
        "to": (end - timedelta(days=1)).date().isoformat(),
        "calculations": len(calcs),
        "jobs_found": len(jobs),
        "jobs_expected": len(job_owner),
        "totals": {k: round(v, 3) for k, v in totals.items()},
        "by_user": table(by_user),
        "by_program": table(by_program),
        "by_property": table(by_property),
        "low_efficiency_jobs": low_efficiency,
        "problems": problems,
        "truncated": len(calcs) >= MAX_REPORT_CALCULATIONS,
    }


def queue_with_platform_jobs() -> dict:
    """Full SLURM queue (administrators only) with platform jobs linked to
    calculations."""
    queue = get_monitor().queue_jobs()
    if not queue.get("available"):
        return queue
    ids = [j["job_id"] for j in queue.get("jobs", [])]
    linked = {}
    for calc in CalculationRepository().col.find(
        {"slurm_job_ids": {"$in": ids}},
        {"_id": 0, "calculation_id": 1, "slurm_job_ids": 1},
    ):
        for jid in calc["slurm_job_ids"]:
            linked[str(jid)] = calc["calculation_id"]
    jobs = [
        {
            **j,
            "calculation_id": linked.get(j["job_id"]),
            "platform": j["job_id"] in linked,
        }
        for j in queue["jobs"]
    ]
    return {
        **queue,
        "jobs": jobs,
        "platform_jobs": sum(1 for j in jobs if j["platform"]),
    }


# --- audit logs (5.8) -----------------------------------------------------------------


def audit_logs(params: dict) -> dict:
    query: dict = {}
    if params.get("action"):
        query["action"] = {"$regex": "^" + re.escape(params["action"][:60])}
    actor = _user_id_for(params.get("actor"))
    if actor:
        query["actor_id"] = actor
    if params.get("target"):
        query["target_id"] = params["target"][:100]
    start, end = parse_date(params.get("from"), "from"), parse_date(
        params.get("to"), "to", end=True
    )
    if start or end:
        query["created_at"] = {k: v for k, v in (("$gte", start), ("$lt", end)) if v}
    page, page_size = page_params(params, 50, MAX_PAGE_SIZE)
    col = collection(AUDIT_LOGS)
    total = col.count_documents(query)
    docs = list(
        col.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip((page - 1) * page_size)
        .limit(page_size)
    )
    names = usernames(
        [d.get("actor_id") for d in docs]
        + [d.get("target_id") for d in docs if d.get("target_type") == "user"]
    )
    rows = [
        {
            "at": iso(d.get("created_at")),
            "action": d.get("action"),
            "actor_id": d.get("actor_id"),
            "actor": names.get(d.get("actor_id")) if d.get("actor_id") else "system",
            "target_type": d.get("target_type"),
            "target_id": d.get("target_id"),
            "target": (
                names.get(d.get("target_id"))
                if d.get("target_type") == "user"
                else d.get("target_id")
            ),
            "details": d.get("details") or {},
            "ip": d.get("ip"),
        }
        for d in docs
    ]
    actions = sorted(col.distinct("action"))
    return {
        "results": rows,
        "count": total,
        "page": page,
        "page_size": page_size,
        "actions": actions,
    }
