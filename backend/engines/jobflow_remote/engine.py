"""The jobflow-remote/SLURM workflow engine (no Django imports).

A thin wrapper: the real work stays in backend/integrations/jobflow_remote/gateway.py, and
``override_gateway`` keeps working for tests because ``gateway()`` calls ``get_gateway``.
The project name is read on every call (``project`` is a callable) so configuration
changes behave exactly as before the engine layer existed.
"""

from __future__ import annotations

from collections.abc import Callable

from backend.integrations.jobflow_remote.gateway import WorkflowGateway, get_gateway

ENGINE_ID = "jobflow_remote"


class JobflowRemoteEngine:
    engine_id = ENGINE_ID

    def __init__(self, project: Callable[[], str | None]):
        self._project = project

    def gateway(self) -> WorkflowGateway:
        return get_gateway(self._project())

    def health(self) -> dict:
        try:
            self.gateway().find_flows("__health_check__")
            return {"available": True}
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return {"available": False, "reason": str(exc)[:200]}
