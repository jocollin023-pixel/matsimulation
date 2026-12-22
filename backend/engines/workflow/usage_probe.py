"""Measured resources of one Slurm job, written by the job itself (the workers'
``post_run``).

    python -m backend.engines.workflow.usage_probe        # in the job's run directory

It writes ``mpp_usage.json`` next to the job's files:

| key              | meaning                                                                       |
|------------------|-------------------------------------------------------------------------------|
| elapsed_s        | wall time since the job's ``pre_run`` (``MPP_JOB_START``)                      |
| cpu_s            | CPU time of every process of the job on this node (cgroup ``cpu.stat``)        |
| peak_memory_mb   | peak memory of the job on this node (cgroup ``memory.peak``, incl. page cache) |
| nodes, ntasks, cpus_per_node, slurm_job_id, hostname                                              |
| source           | ``cgroup2`` / ``cgroup1`` / ``none`` (wall time only)                           |

Slurm's cgroup plugins put every process of a job, including ``srun`` steps, under one
``job_<id>`` directory per node. That directory is found from ``/proc/self/cgroup``. A
multi-node job is measured on its first node; the backend scales CPU time by the node
count (see backend/apps/calculations/resource_usage.py). No Slurm accounting (slurmdbd)
is needed.

Pure standard library: it must work in any worker environment and never fail the job.
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
from pathlib import Path

OUTPUT = "mpp_usage.json"
CGROUP_ROOT = Path("/sys/fs/cgroup")


def _read(path: Path) -> str | None:
    try:
        return path.read_text()
    except OSError:
        return None


def job_cgroup(
    job_id: str | None, proc_cgroup: str | None = None, root: Path = CGROUP_ROOT
) -> dict | None:
    """{"kind": "cgroup2"|"cgroup1", "memory": dir, "cpu": dir} of the job's cgroup,
    or None outside one."""
    text = (
        proc_cgroup
        if proc_cgroup is not None
        else (_read(Path("/proc/self/cgroup")) or "")
    )
    pattern = re.compile(
        rf"/job_{re.escape(job_id)}(?=/|$)" if job_id else r"/job_\d+(?=/|$)"
    )
    v1: dict = {}
    for line in text.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        hierarchy, controllers, path = parts
        m = pattern.search(path)
        if not m:
            continue
        rel = path[: m.end()].lstrip("/")
        if hierarchy == "0" and controllers == "":
            return {"kind": "cgroup2", "memory": root / rel, "cpu": root / rel}
        names = controllers.split(",")
        if "memory" in names:
            v1["memory"] = root / controllers / rel
        if "cpuacct" in names:
            v1["cpu"] = root / controllers / rel
    return {"kind": "cgroup1", **v1} if v1 else None


def cgroup_usage(found: dict) -> dict:
    """CPU seconds and peak memory (MB) recorded by the job's cgroup."""
    out: dict = {"cpu_s": None, "peak_memory_mb": None}
    if found["kind"] == "cgroup2":
        m = re.search(
            r"^usage_usec\s+(\d+)", _read(found["cpu"] / "cpu.stat") or "", re.M
        )
        peak = _read(found["memory"] / "memory.peak")
        if m:
            out["cpu_s"] = int(m.group(1)) / 1e6
        if peak and peak.strip().isdigit():
            out["peak_memory_mb"] = int(peak) / 2**20
        return out
    if found.get("memory"):
        peak = _read(found["memory"] / "memory.max_usage_in_bytes")
        if peak and peak.strip().isdigit():
            out["peak_memory_mb"] = int(peak) / 2**20
    if found.get("cpu"):
        cpu = _read(found["cpu"] / "cpuacct.usage")
        if cpu and cpu.strip().isdigit():
            out["cpu_s"] = int(cpu) / 1e9
    return out


def _int_env(name: str) -> int | None:
    value = os.environ.get(name, "")
    m = re.match(r"\d+", value)
    return int(m.group(0)) if m else None


def measure(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    job_id = os.environ.get("SLURM_JOB_ID")
    start = os.environ.get("MPP_JOB_START")
    record = {
        "version": 1,
        "slurm_job_id": job_id,
        "hostname": socket.gethostname(),
        "nodes": _int_env("SLURM_JOB_NUM_NODES") or _int_env("SLURM_NNODES") or 1,
        "ntasks": _int_env("SLURM_NTASKS"),
        "cpus_per_node": (
            _int_env("SLURM_CPUS_ON_NODE") or _int_env("SLURM_JOB_CPUS_PER_NODE")
        ),
        "elapsed_s": round(now - float(start), 1) if start else None,
        "end_time": now,
        "cpu_s": None,
        "peak_memory_mb": None,
        "source": "none",
    }
    found = job_cgroup(job_id)
    if found:
        usage = cgroup_usage(found)
        record.update(
            {k: round(v, 1) if isinstance(v, float) else v for k, v in usage.items()}
        )
        record["source"] = found["kind"]
    return record


def main() -> int:
    try:
        record = measure()
        Path(OUTPUT).write_text(json.dumps(record, indent=1) + "\n")
    except Exception:  # noqa: BLE001 - measurement must never fail a job
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
