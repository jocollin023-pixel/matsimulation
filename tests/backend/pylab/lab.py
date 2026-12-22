"""Python Lab API and WebSocket helpers shared by the lab tests."""

import time

from asgiref.sync import async_to_sync
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator

from backend.apps.pylab.routing import websocket_urlpatterns

LAB = "/api/v1/pylab"
WS_APP = URLRouter(websocket_urlpatterns)


def new_notebook(client, name="silicon_dos_analysis", project="Silicon study") -> dict:
    resp = client.post(
        f"{LAB}/notebooks/", {"name": name, "project": project}, format="json"
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()["notebook"]


def ticket(client, nb_id) -> str:
    resp = client.post(f"{LAB}/notebooks/{nb_id}/ticket/")
    assert resp.status_code == 200, resp.json()
    return resp.json()["ticket"]


async def receive_until(ws, predicate, timeout=60):
    """Messages up to and including the first one matching ``predicate``."""
    seen, deadline = [], time.monotonic() + timeout
    while time.monotonic() < deadline:
        msg = await ws.receive_json_from(timeout=deadline - time.monotonic())
        seen.append(msg)
        if predicate(msg):
            return seen
    raise AssertionError(f"timed out; got {seen}")


def session(nb_id, tk, script):
    """Open the notebook's WebSocket, wait for the kernel, run ``script(ws, opened)``
    and close."""

    async def run():
        ws = WebsocketCommunicator(WS_APP, f"/ws/pylab/{nb_id}/?ticket={tk}")
        connected, code = await ws.connect(timeout=60)
        if not connected:
            return code
        opened = await receive_until(
            ws, lambda m: m["type"] == "kernel" and m["state"] in ("idle", "busy")
        )
        try:
            return await script(ws, opened)
        finally:
            await ws.disconnect()

    return async_to_sync(run)()


async def execute(ws, cell_id, code, timeout=60):
    await ws.send_json_to({"type": "execute", "cell_id": cell_id, "code": code})
    msgs = await receive_until(
        ws, lambda m: m["type"] == "done" and m["cell_id"] == cell_id, timeout
    )
    return {
        "outputs": [
            m["output"]
            for m in msgs
            if m["type"] == "output" and m["cell_id"] == cell_id
        ],
        "count": next(
            (m["execution_count"] for m in msgs if m["type"] == "execute_input"), None
        ),
        "status": msgs[-1]["status"],
        "messages": msgs,
    }
