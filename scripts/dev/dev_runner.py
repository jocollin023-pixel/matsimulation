"""Development-only jobflow-remote Runner for Windows PCs (never use on the HPC).

The real Runner submits each job through the worker's shell scheduler (``bash`` +
the ``jf`` CLI) and polls it with ``ps``. Neither works on Windows (the ``jf`` CLI
imports ``supervisor``, which needs the Unix-only ``pwd`` module). This runner keeps
every other Runner step (checkout, upload, download, completion, insertion of jobs
created at runtime) and only replaces those two:

* ``submit`` runs the job in this process with jobflow-remote's own
  ``run_remote_job`` (what ``jf execution run`` calls), then marks it submitted;
* the queue manager reports no running jobs, so finished jobs move on.

Jobs therefore run one at a time on this PC. That is enough for development with
cheap calculations (for example atomate2 force-field jobs with ASE's EMT
potential). VASP, CP2K, ABINIT and FHI-aims jobs will fail here: the programs are
not installed.

    .venv-backend\\Scripts\\python.exe scripts\\dev\\dev_runner.py            # run
    until idle
    .venv-backend\\Scripts\\python.exe scripts\\dev\\dev_runner.py --forever  # keep
    polling

It only accepts the development project (queue database name ending in ``_dev``).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import warnings
from pathlib import Path

DEFAULT_FOLDER = (
    Path(os.environ.get("LOCALAPPDATA", Path.home()))
    / "materials_platform"
    / "jfremote"
)


def _configure_environment(project: str, folder: Path) -> None:
    os.environ.setdefault("JFREMOTE_PROJECTS_FOLDER", str(folder))
    os.environ["JFREMOTE_PROJECT"] = project


class _IdleQueue:
    """Queue manager stand-in: every job has already finished when it is polled."""

    def get_jobs_list(self, *args, **kwargs):
        return []


def make_runner(project: str):
    from jobflow_remote.jobs.run import run_remote_job
    from jobflow_remote.jobs.runner import Runner
    from jobflow_remote.jobs.state import JobState

    class DevRunner(Runner):
        def submit(self, lock):
            doc = lock.locked_document
            if doc is None:
                raise RuntimeError("No document found in the lock.")
            run_dir = Path(doc["run_dir"])
            print(
                f"  running {doc['job']['name']!r} ({doc['uuid'][:8]}) in {run_dir}",
                flush=True,
            )
            cwd = os.getcwd()
            try:
                run_remote_job(run_dir)
            finally:
                os.chdir(cwd)
            lock.update_on_release = {
                "$set": {
                    "remote.process_id": f"dev-{doc['db_id']}",
                    "state": JobState.SUBMITTED.value,
                }
            }

        def get_queue_manager(self, worker_name):
            return _IdleQueue()

    runner = DevRunner(project_name=project)
    database = runner.project.queue.store.get("database", "")
    if not str(database).endswith("_dev"):
        raise SystemExit(
            f"Refusing to run: queue database {database!r} does not end in '_dev'."
        )
    return runner


def run(project: str, forever: bool, poll_seconds: float) -> int:
    from jobflow_remote.jobs.state import JobState

    runner = make_runner(project)
    states = [
        JobState.CHECKED_OUT.value,
        JobState.UPLOADED.value,
        JobState.RUN_FINISHED.value,
        JobState.DOWNLOADED.value,
    ]
    controller = runner.job_controller
    idle_rounds = 0
    while True:
        while controller.checkout_job():
            pass
        for _ in range(4):  # upload -> submit (runs the job) -> download -> complete
            runner.advance_state(states)
            runner.check_run_status()
        runner.advance_state(states)
        active = controller.count_jobs(
            states=[
                JobState.READY,
                JobState.CHECKED_OUT,
                JobState.UPLOADED,
                JobState.SUBMITTED,
                JobState.RUNNING,
                JobState.RUN_FINISHED,
                JobState.DOWNLOADED,
            ]
        )
        if active == 0:
            idle_rounds += 1
            if not forever and idle_rounds >= 2:
                print("No jobs left to run.", flush=True)
                return 0
        else:
            idle_rounds = 0
        time.sleep(poll_seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project", default="mp_dev")
    parser.add_argument("--projects-folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument(
        "--forever", action="store_true", help="Keep polling for new jobs."
    )
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()
    _configure_environment(args.project, args.projects_folder)
    warnings.filterwarnings("ignore")
    return run(args.project, args.forever, args.poll_seconds)


if __name__ == "__main__":
    sys.exit(main())
