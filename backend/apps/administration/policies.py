"""Application resource and submission policies (webapp.md 5.6).

Administrators change these in the web interface; they are stored in ``app_settings``
(key ``policies``) and fall back to the environment settings (``CLUSTER_LIMITS``) when
never set. They are application policies only: SLURM partitions and the jobflow-remote
worker configuration still enforce the real limits on the HPC.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.conf import settings

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import SETTINGS

KEY = "policies"


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: type
    minimum: float
    maximum: float
    unit: str
    description: str


FIELDS: tuple[Field, ...] = (
    Field(
        "cores_per_node",
        "Cores per node",
        int,
        1,
        1024,
        "cores",
        "Cores of one compute node; used to size jobs in estimates.",
    ),
    Field(
        "max_nodes",
        "Maximum nodes per job",
        int,
        1,
        1024,
        "nodes",
        "Largest allocation a single job may request.",
    ),
    Field(
        "max_concurrent_jobs",
        "Concurrent jobs (estimate)",
        int,
        1,
        10000,
        "jobs",
        "How many jobs of one calculation are assumed to run at once when estimating"
        " the runtime.",
    ),
    Field(
        "max_walltime_hours",
        "Maximum walltime per job",
        float,
        0.25,
        720,
        "h",
        "Requests whose jobs need longer are rejected.",
    ),
    Field(
        "single_node_walltime_hours",
        "Single-node walltime threshold",
        float,
        0.25,
        720,
        "h",
        "Above this a job is spread over more nodes.",
    ),
    Field(
        "max_active_calculations_per_user",
        "Active calculations per user",
        int,
        0,
        10000,
        "",
        "Queued or running calculations a user may have at once (0 = unlimited).",
    ),
    Field(
        "max_submissions_per_user_per_day",
        "Submissions per user per day",
        int,
        0,
        100000,
        "",
        "Calculations a user may submit in 24 hours (0 = unlimited).",
    ),
    Field(
        "approval_required",
        "Approval of users' calculations",
        int,
        0,
        1,
        "",
        "1 = calculations submitted by users wait for an administrator's approval"
        " before they are queued; 0 = off. Experts and administrators never need"
        " approval.",
    ),
    Field(
        "max_batch_size",
        "Structures per batch",
        int,
        1,
        1000,
        "",
        "Most structures one batch calculation may contain.",
    ),
    Field(
        "max_core_hours_per_calculation",
        "Core-hours per calculation",
        float,
        0,
        10_000_000,
        "core-h",
        "Largest estimated cost of a single calculation (0 = unlimited).",
    ),
    # JupyterLab sessions on the cluster (backend/apps/labhub, jupyter/hub): the hub
    # caps every session request.
    Field(
        "lab_max_cores",
        "JupyterLab cores per session",
        int,
        1,
        1024,
        "cores",
        "Most CPU cores one JupyterLab session may request (at most the cores of a"
        " node).",
    ),
    Field(
        "lab_max_memory_gb",
        "JupyterLab memory per session",
        float,
        0.5,
        4096,
        "GB",
        "Most memory one JupyterLab session may request (leave room for the node's own"
        " processes).",
    ),
    Field(
        "lab_max_hours",
        "JupyterLab session length",
        float,
        0.25,
        720,
        "h",
        "Walltime of a JupyterLab session; Slurm ends it after this.",
    ),
    Field(
        "lab_max_env_mb",
        "Project environment size",
        int,
        100,
        1_000_000,
        "MB",
        "Largest per-project Python environment a user may build in JupyterLab.",
    ),
)
BY_KEY = {f.key: f for f in FIELDS}


def defaults() -> dict[str, Any]:
    c = settings.CLUSTER_LIMITS
    return {
        "cores_per_node": c["CORES_PER_NODE"],
        "max_nodes": c["MAX_NODES"],
        "max_concurrent_jobs": c["MAX_CONCURRENT_JOBS"],
        "max_walltime_hours": c["MAX_WALLTIME_HOURS"],
        "single_node_walltime_hours": c["SINGLE_NODE_WALLTIME_HOURS"],
        "max_active_calculations_per_user": 10,
        "max_submissions_per_user_per_day": 100,
        "max_core_hours_per_calculation": 0,
        "approval_required": 1,
        "max_batch_size": 50,
        "lab_max_cores": 4,
        "lab_max_memory_gb": 16.0,
        "lab_max_hours": 8.0,
        "lab_max_env_mb": 4096,
    }


def current() -> dict[str, Any]:
    stored = collection(SETTINGS).find_one({"key": KEY}, {"_id": 0}) or {}
    values = defaults()
    values.update(
        {k: v for k, v in (stored.get("values") or {}).items() if k in BY_KEY}
    )
    return values


def describe() -> dict:
    stored = collection(SETTINGS).find_one({"key": KEY}, {"_id": 0}) or {}
    return {
        "values": current(),
        "defaults": defaults(),
        "updated_at": stored.get("updated_at"),
        "updated_by": stored.get("updated_by"),
        "fields": [
            {
                "key": f.key,
                "label": f.label,
                "type": f.kind.__name__,
                "min": f.minimum,
                "max": f.maximum,
                "unit": f.unit,
                "description": f.description,
            }
            for f in FIELDS
        ],
    }


def validate(changes: dict) -> tuple[dict, dict[str, str]]:
    clean, errors = {}, {}
    for key, raw in changes.items():
        spec = BY_KEY.get(key)
        if spec is None:
            errors[key] = "Unknown policy."
            continue
        try:
            value = spec.kind(raw)
            if spec.kind is int and float(raw) != int(value):
                raise ValueError
        except (TypeError, ValueError):
            errors[key] = f"Must be a{'n integer' if spec.kind is int else ' number'}."
            continue
        if not spec.minimum <= value <= spec.maximum:
            errors[key] = f"Must be between {spec.minimum:g} and {spec.maximum:g}."
            continue
        clean[key] = value
    merged = {**current(), **clean}
    if merged["single_node_walltime_hours"] > merged["max_walltime_hours"]:
        errors["single_node_walltime_hours"] = "Must not exceed the maximum walltime."
    if merged["lab_max_cores"] > merged["cores_per_node"]:
        errors["lab_max_cores"] = "Must not exceed the cores of a node."
    return clean, errors


def update(changes: dict, actor_id: str) -> dict:
    stored = collection(SETTINGS).find_one({"key": KEY}) or {}
    values = {**(stored.get("values") or {}), **changes}
    collection(SETTINGS).update_one(
        {"key": KEY},
        {"$set": {"values": values, "updated_at": utc_now(), "updated_by": actor_id}},
        upsert=True,
    )
    return current()
