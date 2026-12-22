"""In-memory example :class:`~backend.engines.base.TaskEngine` (tests and docs only).

It "runs" a task instantly and returns the payload's ``message`` upper-cased. It exists
to show the TaskEngine contract end to end; see docs/project
overview/adding-a-service.md.
"""

from __future__ import annotations

import threading
import uuid
from typing import Any

from backend.engines.base import TaskState, TaskStatus

ENGINE_ID = "echo"


class EchoEngine:
    engine_id = ENGINE_ID

    def __init__(self):
        self._tasks: dict[str, TaskStatus] = {}
        self._results: dict[str, Any] = {}
        self._lock = threading.Lock()

    def health(self) -> dict:
        return {"available": True}

    def submit(self, payload: dict) -> str:
        handle = uuid.uuid4().hex
        with self._lock:
            message = payload.get("message")
            if not isinstance(message, str):
                self._tasks[handle] = TaskStatus(
                    handle, TaskState.FAILED, error="'message' must be a string."
                )
            else:
                self._results[handle] = {"echo": message.upper()}
                self._tasks[handle] = TaskStatus(handle, TaskState.COMPLETED)
        return handle

    def status(self, handle: str) -> TaskStatus:
        with self._lock:
            try:
                return self._tasks[handle]
            except KeyError:
                raise KeyError(handle) from None

    def cancel(self, handle: str) -> bool:
        return False  # tasks complete immediately

    def result(self, handle: str) -> Any:
        with self._lock:
            return self._results.get(handle)
