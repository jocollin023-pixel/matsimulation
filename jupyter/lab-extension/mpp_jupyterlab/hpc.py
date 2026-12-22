"""The user's own Slurm jobs, for the HPC Monitor (runs as the user, so Slurm shows
exactly what they may see).

Fixed argv (no shell, no user input in the command), the same approach as the platform's
backend/integrations/slurm_monitoring/commands.py.
"""

from __future__ import annotations

import os
import shutil
import subprocess

FIELDS = (
    "job_id",
    "name",
    "state",
    "partition",
    "nodes",
    "cpus",
    "memory",
    "elapsed",
    "time_limit",
    "reason",
    "nodelist",
)
SQUEUE_FORMAT = "%i|%j|%T|%P|%D|%C|%m|%M|%l|%r|%N"


def parse_squeue(text: str) -> list[dict[str, str]]:
    jobs = []
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) == len(FIELDS):
            job = dict(zip(FIELDS, (p.strip() for p in parts)))
            # JupyterLab sessions started by the hub
            job["interactive"] = job["name"].startswith("jhub-")
            jobs.append(job)
    return jobs


def my_jobs(slurm_bin: str = "/usr/bin", timeout: int = 10) -> dict:
    squeue = os.path.join(slurm_bin, "squeue")
    if not os.path.isfile(squeue):
        squeue = shutil.which("squeue") or ""
    if not squeue:
        return {
            "available": False,
            "reason": "Slurm commands are not available here.",
            "jobs": [],
        }
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    try:
        res = subprocess.run(
            [squeue, "--noheader", "--user", user, "--format", SQUEUE_FORMAT],
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "available": False,
            "reason": f"squeue failed ({type(exc).__name__}).",
            "jobs": [],
        }
    if res.returncode != 0:
        return {
            "available": False,
            "reason": (res.stderr or "squeue failed").strip()[:200],
            "jobs": [],
        }
    return {
        "available": True,
        "jobs": parse_squeue(res.stdout),
        "this_session": os.environ.get("SLURM_JOB_ID"),
        "session_end": os.environ.get("SLURM_JOB_END_TIME"),
    }
