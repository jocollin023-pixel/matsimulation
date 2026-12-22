"""Python Lab WebSocket: one connection per open notebook, relaying its IPython kernel
in real time.

``/ws/pylab/<notebook_id>/?ticket=<ticket>`` (Django Channels, served by daphne). The
ticket comes from ``POST /api/v1/pylab/notebooks/<id>/ticket/`` (signed, 60 s, bound to
the user and the notebook); the browser asks the frontend for it, so it never holds the
JWT. Ticket auth also makes cross-site WebSocket hijacking moot: there is no cookie to
ride on.

The consumer opens the notebook's Jupyter session (its kernel keeps running between
connections until idle-culled) and a WebSocket to the kernel's channels on the Jupyter
Server, and translates:

browser -> server  ``{"type": "execute", "cell_id", "code"}``, ``{"type":
                   "interrupt"}``,
                   ``{"type": "restart"}``, ``{"type": "save", "notebook"}``, ``{"type":
                   "ping"}``
server -> browser  ``notebook`` (the saved .ipynb, on connect), ``kernel`` (state:
                   starting, idle, busy,
                   restarting, dead), ``execute_input`` (cell_id, execution_count),
                   ``output`` (cell_id, an
                   nbformat output), ``clear`` (cell_id, wait), ``done`` (cell_id,
                   status,
                   execution_count), ``saved`` (last_modified), ``error`` (message),
                   ``pong``

Outputs are nbformat outputs (stream, execute_result, display_data, error), so the
browser keeps the notebook in .ipynb form and saving sends it back unchanged.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs

import websockets
from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.core import signing

from backend.apps.pylab import notebook_service as svc
from backend.apps.pylab import packages
from backend.apps.users.repository import UserRepository
from backend.engines.jupyter import ENGINE_ID, JupyterError
from backend.engines.registry import get_engine

logger = logging.getLogger(__name__)
MAX_INCOMING_BYTES = svc.MAX_NOTEBOOK_BYTES + 1024 * 1024
OUTPUT_TYPES = (
    "stream",
    "execute_result",
    "display_data",
    "error",
    "update_display_data",
)


def _allowed(user) -> bool:
    return (
        user is not None
        and getattr(user, "is_active", True)
        and (user.is_admin or user.is_expert)
    )


class NotebookConsumer(AsyncJsonWebsocketConsumer):
    kernel_ws = None
    pump = None

    async def connect(self):
        notebook_id = self.scope["url_route"]["kwargs"]["notebook_id"]
        ticket = (
            parse_qs(self.scope.get("query_string", b"").decode()).get("ticket") or [""]
        )[0]
        try:
            user_id, ticket_notebook = svc.read_ticket(ticket)
        except signing.BadSignature:  # also expired tickets (SignatureExpired)
            await self.close(code=4401)
            return
        user = await sync_to_async(UserRepository().get_by_id)(user_id)
        if ticket_notebook != notebook_id or not _allowed(user):
            await self.close(code=4403)
            return
        try:
            self.doc = await sync_to_async(svc.get_owned)(user, notebook_id)
        except Exception:  # noqa: BLE001 - not found (deleted meanwhile)
            await self.close(code=4404)
            return
        self.user, self.engine = user, get_engine(ENGINE_ID)
        self.pending: dict[str, str] = {}  # Jupyter msg_id -> cell_id
        self.client_session = uuid.uuid4().hex
        await self.accept()
        try:
            notebook = await sync_to_async(self.engine.get_notebook)(self.doc["path"])
            await self.send_json(
                {"type": "notebook", "notebook": notebook, "name": self.doc["name"]}
            )
            await self.send_json({"type": "kernel", "state": "starting"})
            await self._open_kernel()
        except (JupyterError, OSError, websockets.WebSocketException) as exc:
            await self._error(f"The notebook server is not available: {exc}")
            await self.close(code=4503)

    async def _open_kernel(self) -> None:
        # the project's environment, if any
        kernel = await sync_to_async(packages.kernel_for)(self.doc)
        session = await sync_to_async(self.engine.session_for)(self.doc["path"], kernel)
        self.kernel_id, self.session_id = session["kernel"]["id"], session["id"]
        url, headers = self.engine.channels(self.kernel_id, self.session_id)
        self.kernel_ws = await websockets.connect(
            url,
            additional_headers=headers,
            max_size=None,
            open_timeout=30,
            ping_interval=30,
        )
        self.pump = asyncio.create_task(self._from_kernel())
        await self.send_json(
            {
                "type": "kernel",
                "state": session["kernel"].get("execution_state") or "idle",
            }
        )

    async def disconnect(self, code):
        if self.pump:
            self.pump.cancel()
        if self.kernel_ws is not None:
            with contextlib.suppress(Exception):
                # the kernel keeps running until culled when idle
                await self.kernel_ws.close()

    # --- browser -> kernel ------------------------------------------------------------
    async def receive(self, text_data=None, bytes_data=None, **kwargs):
        if text_data is not None and len(text_data) > MAX_INCOMING_BYTES:
            await self._error("Message too large.")
            return
        await super().receive(text_data=text_data, bytes_data=bytes_data, **kwargs)

    async def receive_json(self, content, **kwargs):
        kind = content.get("type") if isinstance(content, dict) else None
        try:
            if kind == "execute":
                await self._execute(
                    str(content.get("cell_id") or ""), str(content.get("code") or "")
                )
            elif kind == "interrupt":
                await sync_to_async(self.engine.interrupt)(self.kernel_id)
            elif kind == "restart":
                await self.send_json({"type": "kernel", "state": "restarting"})
                self.pending.clear()
                await sync_to_async(self.engine.restart)(self.kernel_id)
            elif kind == "save":
                await self._save(content.get("notebook"))
            elif kind == "ping":
                await self.send_json({"type": "pong"})
            else:
                await self._error(f"Unknown message type {kind!r}.")
        except JupyterError as exc:
            await self._error(str(exc))

    async def _execute(self, cell_id: str, code: str) -> None:
        if self.kernel_ws is None:
            await self._error("The kernel is not connected.")
            return
        msg_id = uuid.uuid4().hex
        self.pending[msg_id] = cell_id
        await self.kernel_ws.send(
            json.dumps(
                {
                    "header": {
                        "msg_id": msg_id,
                        "username": self.user.username,
                        "session": self.client_session,
                        "msg_type": "execute_request",
                        "version": "5.3",
                        "date": datetime.now(UTC).isoformat(),
                    },
                    "parent_header": {},
                    "metadata": {"cellId": cell_id},
                    "channel": "shell",
                    "buffers": [],
                    "content": {
                        "code": code,
                        "silent": False,
                        "store_history": True,
                        "user_expressions": {},
                        "allow_stdin": False,
                        "stop_on_error": True,
                    },
                }
            )
        )

    async def _save(self, notebook) -> None:
        try:
            clean = svc.validate_notebook(notebook)
        except ValueError as exc:
            await self.send_json(
                {"type": "error", "message": str(exc), "context": "save"}
            )
            return
        saved = await sync_to_async(self.engine.save_notebook)(self.doc["path"], clean)
        await sync_to_async(svc.touch)(self.doc["notebook_id"])
        await self.send_json(
            {"type": "saved", "last_modified": saved.get("last_modified")}
        )

    # --- kernel -> browser ------------------------------------------------------------
    async def _from_kernel(self) -> None:
        try:
            async for raw in self.kernel_ws:
                if isinstance(raw, bytes):
                    continue  # binary-framed messages (widgets); not used here
                await self._relay(json.loads(raw))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the kernel channel dropped
            logger.info("Python Lab kernel channel closed: %s", exc)
        with contextlib.suppress(Exception):
            await self.send_json({"type": "kernel", "state": "dead"})
            # The kernel was stopped (idle, restarted elsewhere, or the project's
            # environment changed): close so the browser reconnects and gets the
            # notebook's current kernel. Unsaved edits stay in the browser.
            await self.close(code=4000)

    async def _relay(self, msg: dict) -> None:
        kind = msg.get("msg_type") or msg.get("header", {}).get("msg_type")
        content = msg.get("content") or {}
        cell_id = self.pending.get((msg.get("parent_header") or {}).get("msg_id"))
        if kind == "status":
            await self.send_json(
                {
                    "type": "kernel",
                    "state": content.get("execution_state"),
                    "cell_id": cell_id,
                }
            )
            return
        if cell_id is None:
            return  # e.g. another browser tab's execution
        if kind == "execute_input":
            await self.send_json(
                {
                    "type": "execute_input",
                    "cell_id": cell_id,
                    "execution_count": content.get("execution_count"),
                }
            )
        elif kind in OUTPUT_TYPES:
            output = {
                "output_type": "display_data" if kind == "update_display_data" else kind
            }
            if kind == "stream":
                output.update(
                    {
                        "name": content.get("name", "stdout"),
                        "text": content.get("text", ""),
                    }
                )
            elif kind == "error":
                output.update(
                    {
                        "ename": content.get("ename", ""),
                        "evalue": content.get("evalue", ""),
                        "traceback": content.get("traceback") or [],
                    }
                )
            else:
                output.update(
                    {
                        "data": content.get("data") or {},
                        "metadata": content.get("metadata") or {},
                    }
                )
                if kind == "execute_result":
                    output["execution_count"] = content.get("execution_count")
            await self.send_json(
                {"type": "output", "cell_id": cell_id, "output": output}
            )
        elif kind == "clear_output":
            await self.send_json(
                {"type": "clear", "cell_id": cell_id, "wait": bool(content.get("wait"))}
            )
        elif kind == "execute_reply" and msg.get("channel") == "shell":
            self.pending.pop(msg["parent_header"]["msg_id"], None)
            await self.send_json(
                {
                    "type": "done",
                    "cell_id": cell_id,
                    "status": content.get("status"),
                    "execution_count": content.get("execution_count"),
                }
            )

    async def _error(self, message: str) -> None:
        with contextlib.suppress(Exception):
            await self.send_json({"type": "error", "message": message})
