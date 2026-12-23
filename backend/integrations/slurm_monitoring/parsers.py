"""Parsers for the fixed-format SLURM outputs requested in commands.py (pure
functions)."""

from __future__ import annotations

import re
from collections import Counter

NODE_STATE_GROUPS = {
    "idle": {"idle"},
    "mixed": {"mixed"},
    "allocated": {"allocated", "completing"},
    "down": {
        "down",
        "not_responding",
        "fail",
        "failing",
        "future",
        "unknown",
        "no_respond",
    },
    "drained": {"drained", "draining", "drain"},
    "reserved": {"reserved", "maint", "planned"},
}


def _node_group(state: str) -> str:
    base = state.lower().rstrip("*~#!%$@^-+").split("+")[0]
    for group, members in NODE_STATE_GROUPS.items():
        if base in members:
            return group
    return "other"


def _int(value: str) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def parse_sinfo_nodes(text: str) -> list[dict]:
    """``%N|%P|%T|%C|%m|%e|%O`` -> one entry per node and partition."""
    rows = []
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 7:
            continue
        name, partition, state, cpus, memory, free_mem, load = parts
        alloc, idle, other, total = (
            _int(x) or 0 for x in (cpus.split("/") + ["0"] * 4)[:4]
        )
        rows.append(
            {
                "node": name,
                "partition": partition.rstrip("*"),
                "default_partition": partition.endswith("*"),
                "state": state,
                "state_group": _node_group(state),
                "cpus_allocated": alloc,
                "cpus_idle": idle,
                "cpus_other": other,
                "cpus_total": total,
                "memory_mb": _int(memory),
                "free_memory_mb": _int(free_mem),
                "cpu_load": float(load) if re.match(r"^[\d.]+$", load) else None,
            }
        )
    return rows


def summarize_nodes(rows: list[dict]) -> dict:
    nodes: dict[str, dict] = {}
    for r in rows:  # a node in several partitions is counted once
        nodes.setdefault(r["node"], r)
    states = Counter(r["state_group"] for r in nodes.values())
    partitions: dict[str, dict] = {}
    for r in rows:
        p = partitions.setdefault(
            r["partition"],
            {
                "partition": r["partition"],
                "default": r["default_partition"],
                "nodes": 0,
                "cpus_allocated": 0,
                "cpus_idle": 0,
                "cpus_total": 0,
                "memory_mb": 0,
                "free_memory_mb": 0,
                "state_counts": Counter(),
            },
        )
        p["nodes"] += 1
        for key in ("cpus_allocated", "cpus_idle", "cpus_total"):
            p[key] += r[key]
        p["memory_mb"] += r["memory_mb"] or 0
        p["free_memory_mb"] += r["free_memory_mb"] or 0
        p["state_counts"][r["state_group"]] += 1
    for p in partitions.values():
        p["state_counts"] = dict(p["state_counts"])
    return {
        "nodes_total": len(nodes),
        "node_states": dict(states),
        "cpus": {
            k: sum(n[f"cpus_{k}"] for n in nodes.values())
            for k in ("allocated", "idle", "other", "total")
        },
        "cpu_load": _cpu_load(nodes.values()),
        "memory": _memory_usage(nodes.values()),
        "partitions": sorted(partitions.values(), key=lambda p: p["partition"]),
    }


def _cpu_load(nodes) -> dict:
    """Actual CPU use: the summed load average of the nodes that report one (down or
    drained nodes report N/A), against those nodes' cores."""
    reporting = [n for n in nodes if n["cpu_load"] is not None]
    load = sum(n["cpu_load"] for n in reporting)
    cpus = sum(n["cpus_total"] for n in reporting)
    return {
        "load": round(load, 2),
        "cpus": cpus,
        "percent": round(min(100.0, 100 * load / cpus), 1) if cpus else None,
    }


def _memory_usage(nodes) -> dict:
    """Actual memory use (total minus the free memory slurmd reports) of the nodes
    that report their free memory."""
    reporting = [n for n in nodes if n["memory_mb"] and n["free_memory_mb"] is not None]
    total = sum(n["memory_mb"] for n in reporting)
    used = max(0, total - sum(n["free_memory_mb"] for n in reporting))
    return {
        "total_mb": total,
        "used_mb": used,
        "percent": round(100 * used / total, 1) if total else None,
        "nodes": len(reporting),
    }


def parse_squeue(text: str) -> dict:
    """``%T|%P|%r`` -> aggregated counts only (no users or job names: webapp.md 2.5
    privacy)."""
    states: Counter = Counter()
    reasons: Counter = Counter()
    by_partition: dict[str, Counter] = {}
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3:
            continue
        state, partition, reason = parts
        states[state] += 1
        by_partition.setdefault(partition, Counter())[state] += 1
        if state == "PENDING" and reason and reason != "None":
            reasons[reason] += 1
    return {
        "running": states.get("RUNNING", 0),
        "pending": states.get("PENDING", 0),
        "by_state": dict(states),
        "pending_reasons": reasons.most_common(5),
        "by_partition": {p: dict(c) for p, c in by_partition.items()},
    }


_DURATION = re.compile(r"^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$")
_SIZE = re.compile(r"^([\d.]+)([KMGTP]?)$", re.I)
_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4, "P": 1024**5}


def duration_seconds(value: str) -> float | None:
    """SLURM durations: ``[DD-][HH:]MM:SS[.mmm]``."""
    m = _DURATION.match(value.strip())
    if not m:
        return None
    days, hours, minutes, seconds = m.groups()
    return (
        int(days or 0) * 86400
        + int(hours or 0) * 3600
        + int(minutes) * 60
        + float(seconds)
    )


def size_bytes(value: str) -> int | None:
    m = _SIZE.match(value.strip())
    return int(float(m.group(1)) * _UNITS[m.group(2).upper()]) if m else None


def parse_sacct(text: str) -> list[dict]:
    """Aggregate job steps per allocation: max MaxRSS over steps; CPU efficiency from
    the allocation line."""
    jobs: dict[str, dict] = {}
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 9:
            continue
        (
            job_id,
            name,
            state,
            elapsed,
            total_cpu,
            alloc_cpus,
            nnodes,
            max_rss,
            exit_code,
        ) = parts
        base = job_id.split(".")[0]
        job = jobs.setdefault(base, {"job_id": base, "max_rss_bytes": None})
        if "." not in job_id:
            elapsed_s = duration_seconds(elapsed)
            cpu_s = duration_seconds(total_cpu)
            cpus = _int(alloc_cpus)
            job.update(
                {
                    "name": name,
                    "state": state.split()[0] if state else state,
                    "elapsed_seconds": elapsed_s,
                    "total_cpu_seconds": cpu_s,
                    "allocated_cpus": cpus,
                    "nodes": _int(nnodes),
                    "exit_code": exit_code,
                    "cpu_efficiency": (
                        round(cpu_s / (elapsed_s * cpus), 3)
                        if cpu_s is not None and elapsed_s and cpus
                        else None
                    ),
                }
            )
        rss = size_bytes(max_rss) if max_rss else None
        if rss is not None:
            job["max_rss_bytes"] = max(job["max_rss_bytes"] or 0, rss)
    return list(jobs.values())


def parse_squeue_jobs(text: str) -> list[dict]:
    """``%i|%u|%j|%T|%P|%D|%C|%m|%M|%l|%r|%V`` -> one row per job (administrators
    only)."""
    rows = []
    for line in text.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 12:
            continue
        (
            job_id,
            user,
            name,
            state,
            partition,
            nodes,
            cpus,
            memory,
            used,
            limit,
            reason,
            submitted,
        ) = parts
        rows.append(
            {
                "job_id": job_id,
                "user": user,
                "name": name,
                "state": state,
                "partition": partition,
                "nodes": _int(nodes),
                "cpus": _int(cpus),
                "memory": memory,
                "time_used": used,
                "time_limit": limit,
                "reason": None if reason in ("None", "") else reason,
                "submitted": submitted,
            }
        )
    return rows


def parse_version(text: str) -> str | None:
    """``slurm 23.11.4`` -> ``23.11.4``."""
    parts = text.strip().split()
    return parts[-1] if parts else None


def parse_sreport_utilization(text: str) -> list[dict]:
    """``sreport --parsable2 cluster utilization`` (with its header lines) -> one row
    per cluster.

    Column names differ between SLURM versions (``Allocate``/``Allocated``, ``PLND
    Down``), so they are matched by prefix. Values are CPU-hours.
    """
    lines = [ln.strip() for ln in text.splitlines() if "|" in ln]
    if not lines:
        return []
    header = [h.strip().lower() for h in lines[0].split("|")]
    wanted = {
        "cluster": "cluster",
        "alloc": "allocated",
        "down": "down",
        "plnd": "planned_down",
        "idle": "idle",
        "planned": "planned",
        "reserved": "reserved",
        "reported": "reported",
    }
    columns = {}
    for i, h in enumerate(header):
        for prefix, key in wanted.items():
            if h.startswith(prefix) and key not in columns.values():
                columns[i] = key
                break
    rows = []
    for line in lines[1:]:
        parts = line.split("|")
        row = {}
        for i, key in columns.items():
            if i < len(parts):
                row[key] = (
                    parts[i] if key == "cluster" else _int(parts[i].replace(",", ""))
                )
        if row.get("reported"):
            row["utilization"] = round((row.get("allocated") or 0) / row["reported"], 4)
        rows.append(row)
    return rows
