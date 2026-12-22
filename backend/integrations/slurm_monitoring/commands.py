"""Allow-listed, read-only SLURM queries (webapp.md 2.5).

* Only the templates below can run. User input is never interpolated except job IDs and
  partition names, which are validated against strict patterns first.
* Commands run with ``shell=False``, an absolute path, a minimal environment and a
  timeout.
* There are no job-control commands here (no sbatch, scancel or scontrol update).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

JOB_ID = re.compile(r"^\d{1,12}(_\d{1,8})?$")

SINFO_NODE_FORMAT = "%N|%P|%T|%C|%m|%e|%O"
SQUEUE_FORMAT = "%T|%P|%r"
SACCT_FIELDS = "JobID,JobName,State,Elapsed,TotalCPU,AllocCPUS,NNodes,MaxRSS,ExitCode"
# Administrators only (webapp.md 5.7): full queue with job owners and requested
# resources.
SQUEUE_JOBS_FORMAT = "%i|%u|%j|%T|%P|%D|%C|%m|%M|%l|%r|%V"
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class SlurmUnavailable(RuntimeError):
    """SLURM commands are missing, timed out, or failed. The message is safe to show."""


@dataclass(frozen=True)
class SlurmConfig:
    bin_dir: str = "/usr/bin"
    timeout_seconds: int = 10
    max_job_ids: int = 200


def _argv(config: SlurmConfig, name: str, args: list[str]) -> list[str]:
    executable = Path(config.bin_dir) / name
    if not executable.is_file():
        raise SlurmUnavailable(f"{name} is not available on this host.")
    return [str(executable), *args]


def _run(config: SlurmConfig, name: str, args: list[str]) -> str:
    env = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
    if os.environ.get("SLURM_CONF"):
        env["SLURM_CONF"] = os.environ["SLURM_CONF"]
    try:
        result = subprocess.run(
            _argv(config, name, args),
            shell=False,
            capture_output=True,
            text=True,
            timeout=config.timeout_seconds,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SlurmUnavailable(f"{name} timed out.") from exc
    except OSError as exc:
        raise SlurmUnavailable(f"{name} could not be executed.") from exc
    if result.returncode != 0:
        raise SlurmUnavailable(f"{name} failed (exit code {result.returncode}).")
    return result.stdout


def sinfo_nodes(config: SlurmConfig) -> str:
    return _run(
        config, "sinfo", ["--Node", "--noheader", "--format", SINFO_NODE_FORMAT]
    )


def squeue_all(config: SlurmConfig) -> str:
    return _run(config, "squeue", ["--noheader", "--all", "--format", SQUEUE_FORMAT])


def sacct_jobs(config: SlurmConfig, job_ids: list[str]) -> str:
    ids = [j for j in job_ids if JOB_ID.match(j)][: config.max_job_ids]
    if not ids:
        return ""
    return _run(
        config,
        "sacct",
        [
            "--noheader",
            "--parsable2",
            "--jobs",
            ",".join(ids),
            "--format",
            SACCT_FIELDS,
        ],
    )


def squeue_jobs(config: SlurmConfig) -> str:
    """Every job the service account can see (administrators only)."""
    return _run(
        config, "squeue", ["--noheader", "--all", "--format", SQUEUE_JOBS_FORMAT]
    )


def slurm_version(config: SlurmConfig) -> str:
    return _run(config, "sinfo", ["--version"])


def sacct_probe(config: SlurmConfig) -> str:
    """Cheap accounting query; fails when SLURM accounting storage is not available."""
    return _run(
        config,
        "sacct",
        [
            "--noheader",
            "--parsable2",
            "--allocations",
            "--starttime",
            "now-1hour",
            "--format",
            "JobID",
        ],
    )


def sreport_utilization(config: SlurmConfig, start: str, end: str) -> str:
    """Cluster utilization in CPU-hours between two dates (YYYY-MM-DD, validated)."""
    if not (DATE.match(start) and DATE.match(end)):
        raise SlurmUnavailable("Invalid date range.")
    return _run(
        config,
        "sreport",
        [
            "--parsable2",
            "cluster",
            "utilization",
            f"start={start}",
            f"end={end}",
            "-t",
            "Hours",
        ],
    )
