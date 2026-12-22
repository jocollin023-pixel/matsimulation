"""Engine contracts (no Django imports).

An *engine* executes work on behalf of a *service* (backend/services). Two shapes exist:

* :class:`WorkflowEngine`: runs jobflow flows on the cluster. Its operations are the
  :class:`~backend.integrations.jobflow_remote.gateway.WorkflowGateway` protocol, which
  the calculations service already uses (submit, find_flows, flow_status, jobs, stop,
  retry_failed, job_output, worker_roots).
* :class:`TaskEngine`: runs one self-contained task and returns its result. This is the
  shape for future engines such as a sandboxed Python runner or a database query engine.

Every engine has an ``engine_id`` and a ``health()`` that never raises.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class EngineUnavailable(RuntimeError):
    """The engine (or the system behind it) cannot be reached right now."""


class TaskState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATES = frozenset(
    {TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED}
)


@dataclass
class TaskStatus:
    handle: str
    state: TaskState
    error: str | None = None
    details: dict = field(default_factory=dict)


@runtime_checkable
class Engine(Protocol):
    engine_id: str

    def health(self) -> dict:
        """``{"available": bool, ...}``. Must not raise."""
        ...


@runtime_checkable
class TaskEngine(Engine, Protocol):
    def submit(self, payload: dict) -> str:
        """Start a task and return its handle."""
        ...

    def status(self, handle: str) -> TaskStatus: ...

    def cancel(self, handle: str) -> bool: ...

    def result(self, handle: str) -> Any:
        """Output of a completed task."""
        ...


class WorkflowEngine(Engine, Protocol):
    """A jobflow workflow back-end. ``gateway()`` returns the WorkflowGateway to use."""

    def gateway(self) -> Any: ...
