"""Measured resources of every job, and the estimator fitted to them.

Recording ========= When :func:`collect` (called by the status sync) sees a job of a
calculation that has finished (COMPLETED or FAILED) and is not yet recorded, it stores
one document in ``resource_usage``. Every calculation is recorded, including test runs
of properties that are not yet validated:

* **measured**: the job's ``mpp_usage.json``, written by ``usage_probe`` in the worker's
  ``post_run``. It holds wall time, CPU time and peak memory from the job's Slurm
  cgroup. Without the file (an older job, or a backend that cannot see the run
  directory), the wall time comes from jobflow-remote's start and end times and the
  cores from the plan. Memory is then unknown.
* **features**: the stage's features stored with the calculation's estimate at
  submission (backend/engines/workflow/estimation.py, :func:`stage_features`).
* **labels**: program, stage, method, profile, properties, the owner, whether the run
  was a test (any property not validated) and whether the job ran the program (``role =
  compute``) or was a light helper.

Estimating ========== :func:`predictor` is installed into ``estimation.set_predictor``
at start-up. For a (program, stage) it fits ``estimation.fit`` to the completed compute
jobs (at most ``MAX_ROWS``, newest first) and caches the model for ``CACHE_SECONDS``. A
method with at least ``MIN_SAMPLES_METHOD`` records gets its own model. Failed jobs are
kept for the record but never fitted, because their times are truncated.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import threading
import time
from pathlib import Path

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.engines.workflow import estimation
from backend.integrations.mongodb.collections import RESOURCE_USAGE

logger = logging.getLogger(__name__)

USAGE_FILE = "mpp_usage.json"
FINISHED = frozenset({"COMPLETED", "FAILED"})
MAX_ROWS = 400
CACHE_SECONDS = 60
MAX_USAGE_FILE_BYTES = 64 * 1024

_cache: dict[tuple, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def _col():
    return collection(RESOURCE_USAGE)


# --- recording ------------------------------------------------------------------------


def read_usage_file(run_dir: str | None, roots: list[Path]) -> dict | None:
    """The job's mpp_usage.json, only below an allowed root (the Files tab's rule)."""
    if not run_dir:
        return None
    try:
        path = (Path(run_dir) / USAGE_FILE).resolve()
    except OSError:
        return None
    if not any(path.parent == r or r in path.parents for r in roots):
        return None  # no known job root: read nothing
    try:
        if not path.is_file() or path.stat().st_size > MAX_USAGE_FILE_BYTES:
            return None
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _seconds(start, end) -> float | None:
    if not start or not end:
        return None
    try:
        return max(0.0, (end - start).total_seconds())
    except TypeError:
        return None


def build_record(doc: dict, job: dict, usage: dict | None) -> dict:
    """One resource_usage document for a finished job of calculation ``doc``."""
    stage_key = job.get("stage")
    est = next(
        (
            s
            for s in (doc.get("estimate") or {}).get("stages") or []
            if s.get("key") == stage_key
        ),
        {},
    )
    workflow = doc.get("workflow") or {}
    compute = job["uuid"] in set(workflow.get("compute_jobs") or []) or any(
        fnmatch.fnmatch((job.get("name") or "").lower(), f"*{f.lower()}*")
        for f in workflow.get("dynamic_filters") or []
    )
    if not workflow.get("compute_jobs") and not workflow.get("dynamic_filters"):
        # calculations submitted before compute jobs were stored
        compute = stage_key is not None
    usage = usage or {}
    nodes = int(usage.get("nodes") or est.get("nodes") or 1)
    cores = int((usage.get("cpus_per_node") or 0) * nodes) or int(est.get("cores") or 1)
    elapsed = usage.get("elapsed_s") or _seconds(
        job.get("start_time"), job.get("end_time")
    )
    cpu = usage.get("cpu_s")
    # the cgroup sees the first node only
    cpu_total = cpu * nodes if cpu is not None else None
    core_hours = elapsed * cores / 3600 if elapsed else None
    props = est.get("properties") or []
    return {
        "key": record_key(job),
        "job_uuid": job["uuid"],
        "job_index": job.get("index", 1),
        "job_name": job.get("name"),
        "calculation_id": doc["calculation_id"],
        "owner_id": doc.get("owner_id"),
        "program_id": doc.get("program_id"),
        "stage": stage_key,
        "method_id": doc.get("method_id"),
        "profile_id": doc.get("profile_id"),
        "properties": props,
        "kind": doc.get("kind") or "standard",
        "role": "compute" if compute else "helper",
        "test": bool(doc.get("is_test")),
        "state": job.get("state"),
        "features": est.get("features") or {},
        "requested": {
            "nodes": est.get("nodes"),
            "cores": est.get("cores"),
            "walltime_hours": est.get("walltime_hours_per_job"),
            "estimated_core_hours": est.get("core_hours_per_job"),
            "estimate_basis": est.get("basis"),
        },
        "measured": {
            "elapsed_s": elapsed,
            "cpu_s": cpu_total,
            "peak_memory_mb": usage.get("peak_memory_mb"),
            "nodes": nodes,
            "cores": cores,
            "ntasks": usage.get("ntasks"),
            "source": usage.get("source") or ("jobflow" if elapsed else "none"),
        },
        "core_hours": round(core_hours, 6) if core_hours is not None else None,
        "cpu_efficiency": (
            round(cpu_total / (elapsed * cores), 3)
            if cpu_total and elapsed and cores
            else None
        ),
        "slurm_job_id": usage.get("slurm_job_id") or job.get("slurm_job_id"),
        "started_at": job.get("start_time"),
        "finished_at": job.get("end_time"),
        "recorded_at": utc_now(),
    }


def record_key(job: dict) -> str:
    """One record per run of a job: a rerun (same uuid and index) finishes at another
    time and is recorded too, so a failed attempt and the successful rerun both count
    as measured usage."""
    end = job.get("end_time")
    stamp = (
        end.isoformat(timespec="seconds")
        if hasattr(end, "isoformat")
        else str(end or "-")
    )
    return f"{job['uuid']}:{job.get('index', 1)}@{stamp}"


def collect(doc: dict, jobs_by_stage: dict[str, list[dict]]) -> list[str]:
    """Record every finished job of ``doc`` that is not recorded yet; returns the new
    keys."""
    recorded = set(doc.get("usage_recorded") or [])
    pending = [
        (stage, job)
        for stage, jobs in jobs_by_stage.items()
        for job in jobs
        if job.get("state") in FINISHED and record_key(job) not in recorded
    ]
    if not pending:
        return []
    from backend.apps.calculations.files_service import allowed_roots

    roots: list[Path] = []
    if any(job.get("run_dir") for _, job in pending):
        try:
            roots = allowed_roots()
        except Exception:  # noqa: BLE001
            roots = []
    new = []
    col = _col()
    for stage, job in pending:
        try:
            record = build_record(
                doc,
                {**job, "stage": stage if stage != "other" else None},
                read_usage_file(job.get("run_dir"), roots),
            )
            col.update_one({"key": record["key"]}, {"$set": record}, upsert=True)
            new.append(record["key"])
        except Exception:  # noqa: BLE001 - recording must never break the status sync
            logger.warning(
                "Could not record resource usage of %s", job.get("uuid"), exc_info=True
            )
    if new:
        invalidate()
    return new


def backfill(limit: int = 500) -> dict:
    """Record the finished jobs of every submitted calculation (newest first, at most
    ``limit``)."""
    from backend.apps.calculations.repository import CalculationRepository
    from backend.apps.calculations.submission_service import _gateway

    repo = CalculationRepository()
    gateway = _gateway()
    checked = recorded = 0
    for doc in (
        repo.col.find(
            {"workflow.flow_uuid": {"$ne": None}, "submission.state": "submitted"},
            {"_id": 0, "history": 0},
        )
        .sort("submitted_at", -1)
        .limit(limit)
    ):
        checked += 1
        try:
            jobs = gateway.jobs(doc["workflow"]["flow_uuid"])
        except Exception:  # noqa: BLE001 - flow deleted from the queue
            continue
        stages = doc["workflow"].get("job_stages") or {}
        by_stage: dict[str, list[dict]] = {}
        for job in jobs:
            by_stage.setdefault(stages.get(job.uuid) or "other", []).append(
                job.to_dict()
            )
        new = collect(doc, by_stage)
        if new:
            recorded += len(new)
            repo.col.update_one(
                {"calculation_id": doc["calculation_id"]},
                {"$addToSet": {"usage_recorded": {"$each": new}}},
            )
    return {"checked": checked, "recorded": recorded}


# --- estimation -----------------------------------------------------------------------


def invalidate() -> None:
    with _cache_lock:
        _cache.clear()


MEASURED_FIELDS = (
    "stage",
    "role",
    "state",
    "test",
    "finished_at",
    "core_hours",
    "cpu_efficiency",
    "job_name",
)


def calculation_records(calculation_id: str) -> list[dict]:
    """The calculation's measured usage, one entry per job attempt, oldest first
    (calculation page)."""
    out = []
    for rec in (
        _col()
        .find({"calculation_id": calculation_id}, {"_id": 0})
        .sort("finished_at", 1)
    ):
        m = rec.get("measured") or {}
        out.append(
            {
                **{k: rec.get(k) for k in MEASURED_FIELDS},
                "measured": {
                    k: m.get(k)
                    for k in (
                        "elapsed_s",
                        "cpu_s",
                        "peak_memory_mb",
                        "cores",
                        "nodes",
                        "source",
                    )
                },
            }
        )
    return out


def failed_records(calculation_id: str) -> list[dict]:
    """The usage records of a calculation's FAILED jobs (retry looks for jobs that
    ran out of time)."""
    return list(
        _col().find({"calculation_id": calculation_id, "state": "FAILED"}, {"_id": 0})
    )


TIMEOUT_FRACTION = (
    0.95  # a failed job that ran this share of its time limit is taken as timed out
)


def timed_out(calculation_id: str) -> bool:
    """Whether a FAILED job of the calculation ran (nearly) its whole requested
    walltime: it was killed by the time limit whatever error the program wrapper
    reported afterwards."""
    for rec in failed_records(calculation_id):
        elapsed = (rec.get("measured") or {}).get("elapsed_s")
        hours = (rec.get("requested") or {}).get("walltime_hours")
        if elapsed and hours and elapsed >= TIMEOUT_FRACTION * hours * 3600:
            return True
    return False


def training_rows(
    program_id: str, stage: str, method_id: str | None = None
) -> list[dict]:
    query = {
        "program_id": program_id,
        "stage": stage,
        "state": "COMPLETED",
        "role": "compute",
        "core_hours": {"$gt": 0},
    }
    if method_id:
        query["method_id"] = method_id
    return list(
        _col()
        .find(
            query,
            {"_id": 0, "features": 1, "core_hours": 1, "measured.peak_memory_mb": 1},
        )
        .sort("finished_at", -1)
        .limit(MAX_ROWS)
    )


def _models(program_id: str, stage: str, method_id: str | None):
    key = (program_id, stage, method_id)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    rows = training_rows(program_id, stage, method_id)
    cpu = estimation.fit([(r["features"], r["core_hours"]) for r in rows], "core_hours")
    mem = estimation.fit(
        [
            (r["features"], (r.get("measured") or {}).get("peak_memory_mb"))
            for r in rows
        ],
        "memory_mb",
    )
    value = (cpu, mem, len(rows))
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def predictor(
    program_id: str, stage: str, method_id: str | None, features: dict
) -> estimation.Prediction | None:
    if not features:
        return None
    basis = "measured"
    cpu, mem, n = (None, None, 0)
    if method_id:
        cpu, mem, n = _models(program_id, stage, method_id)
        if n >= estimation.MIN_SAMPLES_METHOD:
            basis = "measured:method"
        else:
            cpu = None
    if cpu is None:
        cpu, mem, n = _models(program_id, stage, None)
    if cpu is None:
        return None
    core_hours, core_hours_high = cpu.predict(features)
    memory, memory_high = mem.predict(features) if mem else (None, None)
    return estimation.Prediction(
        core_hours=core_hours,
        core_hours_high=core_hours_high,
        memory_mb=memory,
        memory_mb_high=memory_high,
        samples=n,
        basis=basis,
    )


def install() -> None:
    estimation.set_predictor(predictor)


# --- admin view -----------------------------------------------------------------------


def summary(limit_records: int = 200) -> dict:
    """Records and one model per (program, stage) for Admin > Resources."""
    col = _col()
    groups = col.aggregate(
        [
            {"$match": {"role": "compute"}},
            {
                "$group": {
                    "_id": {"program_id": "$program_id", "stage": "$stage"},
                    "jobs": {"$sum": 1},
                    "completed": {
                        "$sum": {"$cond": [{"$eq": ["$state", "COMPLETED"]}, 1, 0]}
                    },
                    "core_hours": {"$sum": {"$ifNull": ["$core_hours", 0]}},
                    "max_memory_mb": {"$max": "$measured.peak_memory_mb"},
                    "last": {"$max": "$finished_at"},
                }
            },
            {"$sort": {"_id.program_id": 1, "_id.stage": 1}},
        ]
    )
    models = []
    for g in groups:
        pid, stage = g["_id"]["program_id"], g["_id"]["stage"]
        rows = training_rows(pid, stage)
        cpu_rows = [(r["features"], r["core_hours"]) for r in rows]
        mem_rows = [
            (r["features"], (r.get("measured") or {}).get("peak_memory_mb"))
            for r in rows
        ]
        cpu = estimation.fit(cpu_rows, "core_hours")
        mem = estimation.fit(mem_rows, "memory_mb")
        models.append(
            {
                "program_id": pid,
                "stage": stage,
                "jobs": g["jobs"],
                "completed": g["completed"],
                "core_hours": round(g["core_hours"], 3),
                "max_memory_mb": g.get("max_memory_mb"),
                "last": g.get("last"),
                "core_hours_model": cpu.to_dict() if cpu else None,
                "memory_model": mem.to_dict() if mem else None,
                "core_hours_error": estimation.model_error(cpu_rows, "core_hours"),
                "memory_error": estimation.model_error(
                    [r for r in mem_rows if r[1]], "memory_mb"
                ),
            }
        )
    records = list(
        col.find({}, {"_id": 0}).sort("recorded_at", -1).limit(limit_records)
    )
    return {"models": models, "records": records, "total": col.count_documents({})}
