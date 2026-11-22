"""Allow-listed, read-only SLURM queries (webapp.md 2.5).

* Only the templates below can run. User input is never interpolated except job
  IDs and partition names, which are validated against strict patterns first.
* Commands run with ``shell=False``, an absolute path, a minimal environment and a timeout.
* There are no job-control commands here (no sbatch, scancel or scontrol update).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

JOB_ID = re.compile(r"^\d{1,12}(_\d{1,8})?$")
PARTITION = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")

SINFO_NODE_FORMAT = "%N|%P|%T|%C|%m|%e|%O"
SQUEUE_FORMAT = "%T|%P|%r"
SACCT_FIELDS = "JobID,JobName,State,Elapsed,TotalCPU,AllocCPUS,NNodes,MaxRSS,ExitCode"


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
        result = subprocess.run(_argv(config, name, args), shell=False, capture_output=True, text=True,
                                timeout=config.timeout_seconds, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        raise SlurmUnavailable(f"{name} timed out.") from exc
    except OSError as exc:
        raise SlurmUnavailable(f"{name} could not be executed.") from exc
    if result.returncode != 0:
        raise SlurmUnavailable(f"{name} failed (exit code {result.returncode}).")
    return result.stdout


def sinfo_nodes(config: SlurmConfig) -> str:
    return _run(config, "sinfo", ["--Node", "--noheader", "--format", SINFO_NODE_FORMAT])


def squeue_all(config: SlurmConfig) -> str:
    return _run(config, "squeue", ["--noheader", "--all", "--format", SQUEUE_FORMAT])


def sacct_jobs(config: SlurmConfig, job_ids: list[str]) -> str:
    ids = [j for j in job_ids if JOB_ID.match(j)][: config.max_job_ids]
    if not ids:
        return ""
    return _run(config, "sacct", ["--noheader", "--parsable2", "--jobs", ",".join(ids), "--format", SACCT_FIELDS])
