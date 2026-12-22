"""In-memory stand-in for the jobflow-remote gateway (tests only).

Stores the real jobflow Flow objects built by the adapters, and lets tests move
jobs between states the way the Runner would.
"""

from __future__ import annotations

from datetime import UTC, datetime

from backend.integrations.jobflow_remote.gateway import (
    CALCULATION_ID_KEY,
    FlowStatus,
    GatewayUnavailable,
    JobStatus,
)


class FakeGateway:
    def __init__(self):
        # flow uuid -> {"metadata", "jobs": {uuid: JobStatus}, "state"}
        self.flows: dict[str, dict] = {}
        self.submissions = []
        self.fail_submit: str | None = None  # None | "before_queue" | "after_queue"
        self.unreachable = False
        self.calls = {"flow_status": 0, "jobs": 0, "stop": 0, "retry": 0, "find": 0}
        # (job uuid, index) -> output document
        self.outputs: dict[tuple[str, int], object] = {}
        self.roots: list[str] = []  # worker work directories
        self.calls["output"] = 0
        # (job uuid, index) -> Slurm time limit (s)
        self.time_limits: dict[tuple[str, int], int] = {}

    # --- WorkflowGateway protocol ---------------------------------------------------
    def submit(self, flow, spec):
        self._check()
        if self.fail_submit == "before_queue":
            raise ConnectionError("queue database timeout")
        flow.metadata = {
            **(flow.metadata or {}),
            CALCULATION_ID_KEY: spec.calculation_id,
        }
        jobs = {}
        for job, parents in flow.iterflow():
            jobs[job.uuid] = JobStatus(
                uuid=job.uuid,
                index=1,
                db_id=str(len(jobs) + 1),
                name=job.name,
                state="WAITING" if parents else "READY",
                worker=None,
                slurm_job_id=None,
                queue_state=None,
                error=None,
                start_time=None,
                end_time=None,
            )
        self.flows[flow.uuid] = {
            "metadata": flow.metadata,
            "jobs": jobs,
            "state": "READY",
        }
        for job, res in spec.job_resources:
            self.time_limits[job.uuid, 1] = res["time_limit_seconds"]
        self.submissions.append((flow, spec))
        if self.fail_submit == "after_queue":
            raise ConnectionError("connection reset after insert")
        return [j.db_id for j in jobs.values()]

    def find_flows(self, calculation_id):
        self._check()
        self.calls["find"] += 1
        return [
            FlowStatus(u, f["state"], f["metadata"])
            for u, f in self.flows.items()
            if f["metadata"].get(CALCULATION_ID_KEY) == calculation_id
        ]

    def flow_status(self, flow_uuid):
        self._check()
        self.calls["flow_status"] += 1
        f = self.flows.get(flow_uuid)
        return FlowStatus(flow_uuid, f["state"], f["metadata"]) if f else None

    def jobs(self, flow_uuid):
        self._check()
        self.calls["jobs"] += 1
        return (
            list(self.flows[flow_uuid]["jobs"].values())
            if flow_uuid in self.flows
            else []
        )

    def stop(self, flow_uuid):
        self._check()
        self.calls["stop"] += 1
        stopped = []
        for j in self.flows[flow_uuid]["jobs"].values():
            if j.state in {"READY", "RUNNING", "SUBMITTED"}:
                j.state = "USER_STOPPED"
                stopped.append(j.db_id)
        self.flows[flow_uuid]["state"] = "STOPPED"
        return stopped

    def retry_failed(self, flow_uuid):
        self._check()
        self.calls["retry"] += 1
        retried = []
        for j in self.flows[flow_uuid]["jobs"].values():
            if j.state in {"FAILED", "REMOTE_ERROR"}:
                j.state, j.error = "READY", None
                retried.append(j.db_id)
        if retried:
            self.flows[flow_uuid]["state"] = "RUNNING"
        return retried

    def time_limit(self, uuid, index):
        return self.time_limits.get((uuid, index))

    def set_time_limit(self, uuid, index, seconds):
        self.time_limits[uuid, index] = int(seconds)
        return True

    # --- test helpers (what the Runner would do) --------------------------------------
    def _check(self):
        if self.unreachable:
            raise GatewayUnavailable("unreachable")

    def only_flow(self) -> str:
        assert len(self.flows) == 1, self.flows.keys()
        return next(iter(self.flows))

    def set_jobs(self, flow_uuid, predicate, state, *, error=None, slurm_job_id=None):
        now = datetime.now(UTC)
        for j in self.flows[flow_uuid]["jobs"].values():
            if predicate(j):
                j.state = state
                j.error = error
                j.slurm_job_id = slurm_job_id or j.slurm_job_id
                j.start_time = j.start_time or now
                if state in {"COMPLETED", "FAILED"}:
                    j.end_time = now

    def set_flow(self, flow_uuid, state):
        self.flows[flow_uuid]["state"] = state

    def add_dynamic_job(self, flow_uuid, name, state="RUNNING"):
        uuid = f"dyn-{len(self.flows[flow_uuid]['jobs'])}"
        self.flows[flow_uuid]["jobs"][uuid] = JobStatus(
            uuid=uuid,
            index=1,
            db_id=uuid,
            name=name,
            state=state,
            worker="vasp_single",
            slurm_job_id="999",
            queue_state=None,
            error=None,
            start_time=None,
            end_time=None,
        )

    # --- results (Phase 4) ------------------------------------------------------------
    def job_output(self, uuid, index):
        self._check()
        self.calls["output"] += 1
        if (uuid, index) not in self.outputs:
            raise KeyError(f"no output for {uuid}")
        return self.outputs[uuid, index]

    def worker_roots(self):
        return list(self.roots)

    def set_output(self, flow_uuid, predicate, output, *, run_dir=None):
        for j in self.flows[flow_uuid]["jobs"].values():
            if predicate(j):
                self.outputs[j.uuid, j.index] = output
                if run_dir is not None:
                    j.run_dir = str(run_dir)
