"""Thin gateway around the jobflow-remote Python API (verified against jobflow-remote
1.0.1).

* Submission writes to the jobflow-remote queue in MongoDB. The Runner on the head
  node (infrastructure) submits the SLURM jobs.
* Cancellation uses ``JobController.stop_jobs``. jobflow-remote cancels the
  queued or running SLURM process itself through the worker's queue manager.
  The application never calls scancel.
* Everything else only reads the queue database.

The backend depends on the :class:`WorkflowGateway` protocol. Tests replace it
with an in-memory fake through :func:`override_gateway`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

CALCULATION_ID_KEY = "mp_calculation_id"
MAX_ERROR_LENGTH = 2000


@dataclass
class JobStatus:
    uuid: str
    index: int
    db_id: str | None
    name: str
    state: str  # jobflow-remote JobState name, e.g. "RUNNING"
    worker: str | None
    slurm_job_id: str | None
    queue_state: str | None
    error: str | None
    start_time: datetime | None
    end_time: datetime | None
    run_dir: str | None = (
        None  # job directory on the worker file system (never sent to clients)
    )

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class FlowStatus:
    flow_uuid: str
    state: str  # jobflow-remote FlowState name
    metadata: dict


@dataclass
class SubmissionSpec:
    """Where and with which resources each job runs. Resources are dicts with keys
    worker_kind ("single" | "multi"), nodes, processes_per_node, time_limit_seconds."""

    calculation_id: str
    workers: dict[str, str]  # worker_kind -> jobflow-remote worker name
    default_resources: dict  # helper jobs
    job_resources: list[tuple[Any, dict]]  # (jobflow Job, resources)
    # (job name filter, resources) for runtime-created jobs
    dynamic_resources: list[tuple[str, dict]]
    exec_config: str | None = (
        None  # jobflow-remote exec_config for compute jobs (module loads)
    )


class WorkflowGateway(Protocol):
    def submit(self, flow: Any, spec: SubmissionSpec) -> list[str]: ...
    def find_flows(self, calculation_id: str) -> list[FlowStatus]: ...
    def flow_status(self, flow_uuid: str) -> FlowStatus | None: ...
    def jobs(self, flow_uuid: str) -> list[JobStatus]: ...
    def stop(self, flow_uuid: str) -> list[str]: ...
    def retry_failed(self, flow_uuid: str) -> list[str]: ...
    def time_limit(self, uuid: str, index: int) -> int | None: ...
    def set_time_limit(self, uuid: str, index: int, seconds: int) -> bool: ...
    def job_output(self, uuid: str, index: int) -> Any: ...
    def worker_roots(self) -> list[str]: ...


class GatewayUnavailable(RuntimeError):
    """jobflow-remote is not configured or its queue database cannot be reached."""


def _job_status(info) -> JobStatus:
    remote = getattr(info, "remote", None)
    error = info.error or (getattr(remote, "error", None) if remote else None)
    process_id = getattr(remote, "process_id", None) if remote else None
    queue_state = getattr(remote, "queue_state", None) if remote else None
    return JobStatus(
        uuid=info.uuid,
        index=info.index,
        db_id=info.db_id,
        name=info.name,
        state=info.state.name,
        worker=info.worker,
        slurm_job_id=str(process_id) if process_id else None,
        queue_state=getattr(queue_state, "name", None) if queue_state else None,
        error=str(error)[:MAX_ERROR_LENGTH] if error else None,
        start_time=info.start_time,
        end_time=info.end_time,
        run_dir=getattr(info, "run_dir", None),
    )


class JobflowRemoteGateway:
    def __init__(self, project: str | None = None):
        if not project:
            raise GatewayUnavailable("JOBFLOW_REMOTE_PROJECT is not configured.")
        self.project = project
        self._controller = None
        self._lock = threading.Lock()

    @property
    def controller(self):
        if self._controller is None:
            with self._lock:
                if self._controller is None:
                    try:
                        from jobflow_remote import JobController

                        self._controller = JobController.from_project_name(self.project)
                    except Exception as exc:  # noqa: BLE001
                        raise GatewayUnavailable(
                            f"Cannot open jobflow-remote project {self.project!r}."
                        ) from exc
        return self._controller

    def submit(self, flow, spec: SubmissionSpec) -> list[str]:
        from jobflow_remote import set_run_config, submit_flow
        from qtoolkit.core.data_objects import QResources

        def qres(r: dict) -> QResources:
            return QResources(
                nodes=r["nodes"],
                processes_per_node=r["processes_per_node"],
                time_limit=r["time_limit_seconds"],
            )

        extra = {"exec_config": spec.exec_config} if spec.exec_config else {}
        for job, res in spec.job_resources:
            # A job may name its own exec_config (custom workflows mixing programs,
            # next.md D).
            own = (
                {"exec_config": res["exec_config"]} if res.get("exec_config") else extra
            )
            set_run_config(
                job,
                resources=qres(res),
                worker=spec.workers[res["worker_kind"]],
                dynamic=False,
                **own,
            )
        for name_filter, res in spec.dynamic_resources:
            set_run_config(
                flow,
                name_filter=name_filter,
                resources=qres(res),
                worker=spec.workers[res["worker_kind"]],
                dynamic=True,
                **extra,
            )
        flow.metadata = {
            **(flow.metadata or {}),
            CALCULATION_ID_KEY: spec.calculation_id,
        }
        default = spec.default_resources
        return submit_flow(
            flow,
            worker=spec.workers[default["worker_kind"]],
            project=self.project,
            resources=qres(default),
        )

    def find_flows(self, calculation_id: str) -> list[FlowStatus]:
        infos = self.controller.get_flows_info(
            metadata={CALCULATION_ID_KEY: calculation_id}
        )
        return [
            FlowStatus(i.flow_id, i.state.name, dict(i.flow_metadata or {}))
            for i in infos
        ]

    def flow_status(self, flow_uuid: str) -> FlowStatus | None:
        infos = self.controller.get_flows_info(flow_ids=[flow_uuid])
        return (
            FlowStatus(
                infos[0].flow_id,
                infos[0].state.name,
                dict(infos[0].flow_metadata or {}),
            )
            if infos
            else None
        )

    def jobs(self, flow_uuid: str) -> list[JobStatus]:
        return [
            _job_status(i) for i in self.controller.get_jobs_info(flow_ids=[flow_uuid])
        ]

    def stop(self, flow_uuid: str) -> list[str]:
        from jobflow_remote.jobs.state import RUNNING_STATES, JobState

        # Only READY and running Jobs can be stopped; waiting children then never start.
        return self.controller.stop_jobs(
            flow_ids=[flow_uuid],
            states=[JobState.READY, *RUNNING_STATES],
            raise_on_error=False,
        )

    def retry_failed(self, flow_uuid: str) -> list[str]:
        from jobflow_remote.jobs.state import JobState

        # REMOTE_ERROR: infrastructure problem -> retry. FAILED: the job itself failed
        # -> rerun.
        retried = self.controller.retry_jobs(
            flow_ids=[flow_uuid], states=[JobState.REMOTE_ERROR], raise_on_error=False
        )
        rerun = self.controller.rerun_jobs(
            flow_ids=[flow_uuid], states=[JobState.FAILED], raise_on_error=False
        )
        return [*retried, *rerun]

    def _resources(self, uuid: str, index: int) -> dict | None:
        doc = self.controller.get_job_doc(job_id=uuid, job_index=index)
        if doc is None or doc.resources is None:
            return None
        res = doc.resources
        return dict(res.as_dict() if hasattr(res, "as_dict") else res)

    def time_limit(self, uuid: str, index: int) -> int | None:
        """The Slurm time limit (seconds) the job was queued with."""
        res = self._resources(uuid, index) or {}
        limit = res.get("time_limit")
        return int(limit) if isinstance(limit, (int, float)) else None

    def set_time_limit(self, uuid: str, index: int, seconds: int) -> bool:
        """Give a FAILED job a new time limit before it is rerun (the other resources
        are kept)."""
        from qtoolkit.core.data_objects import QResources

        res = self._resources(uuid, index)
        if res is None:
            return False
        res["time_limit"] = int(seconds)
        keep = {
            k: v
            for k, v in res.items()
            if k in QResources.__dataclass_fields__ and v is not None
        }
        done = self.controller.set_job_run_properties(
            resources=QResources(**keep), job_ids=[(uuid, index)], raise_on_error=False
        )
        return bool(done)

    def job_output(self, uuid: str, index: int):
        """Output document of one job run, with large objects (band structures, DOS)
        loaded from the jobstore's additional stores."""
        return self.controller.get_job_output(job_id=uuid, job_index=index, load=True)

    def worker_roots(self) -> list[str]:
        """Work directories of the project's workers: the only places job files may
        be read from."""
        workers = getattr(self.controller.project, "workers", {}) or {}
        return sorted(
            {str(w.work_dir) for w in workers.values() if getattr(w, "work_dir", None)}
        )


_override: WorkflowGateway | None = None
_default: JobflowRemoteGateway | None = None
_default_lock = threading.Lock()


def get_gateway(project: str | None) -> WorkflowGateway:
    global _default
    if _override is not None:
        return _override
    if _default is None or _default.project != project:
        with _default_lock:
            if _default is None or _default.project != project:
                _default = JobflowRemoteGateway(project)
    return _default


def override_gateway(gateway: WorkflowGateway | None) -> None:
    """Install a fake gateway (tests only). Pass None to remove it."""
    global _override
    _override = gateway
