"""Python Lab: notebooks on a real Jupyter Server, IPython kernels over the WebSocket (Django Channels),
saving, project files, connected results and export (design: Python Lab.png)."""

import asyncio
import base64
import json
import time

import pytest
from asgiref.sync import async_to_sync
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.core import signing

from backend.apps.pylab import notebook_service as svc
from backend.apps.pylab.routing import websocket_urlpatterns
from backend.common.db import collection
from backend.engines.jupyter import ENGINE_ID, JupyterEngine, KernelLimits
from backend.engines.registry import override_engine
from backend.integrations.mongodb.collections import PYLAB_NOTEBOOKS
from shared.enums import UserRole

from . import structures as st
from .test_catalog_and_requests import req
from .test_results import _complete, vasp_task
from .test_submission import detail, gateway, no_sync_throttle, setup, submitted  # noqa: F401  (fixtures)

LAB = "/api/v1/pylab"
WS_APP = URLRouter(websocket_urlpatterns)


@pytest.fixture(scope="module")
def jupyter(tmp_path_factory):
    """One real Jupyter Server for the module (starting one takes a few seconds)."""
    root = tmp_path_factory.mktemp("pylab")
    engine = JupyterEngine(root, KernelLimits(idle_seconds=300))
    yield engine
    engine.stop_server()


@pytest.fixture
def lab_root(jupyter, monkeypatch):
    monkeypatch.setattr(settings, "PYLAB", {**settings.PYLAB, "ROOT": str(jupyter.root), "MAX_UPLOAD_MB": 1})
    override_engine(ENGINE_ID, jupyter)
    yield jupyter.root
    override_engine(ENGINE_ID, None)


@pytest.fixture
def expert(auth_client, lab_root):
    return auth_client("erin", role=UserRole.EXPERT)


def new_notebook(client, name="silicon_dos_analysis", project="Silicon study") -> dict:
    resp = client.post(f"{LAB}/notebooks/", {"name": name, "project": project}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()["notebook"]


def ticket(client, nb_id) -> str:
    resp = client.post(f"{LAB}/notebooks/{nb_id}/ticket/")
    assert resp.status_code == 200, resp.json()
    return resp.json()["ticket"]


# --- WebSocket helpers -------------------------------------------------------------------------

async def _receive_until(ws, predicate, timeout=60):
    """Messages up to and including the first one matching ``predicate``."""
    seen, deadline = [], time.monotonic() + timeout
    while time.monotonic() < deadline:
        msg = await ws.receive_json_from(timeout=deadline - time.monotonic())
        seen.append(msg)
        if predicate(msg):
            return seen
    raise AssertionError(f"timed out; got {seen}")


def session(nb_id, tk, script):
    """Open the notebook's WebSocket, wait for the kernel, run ``script(ws, opened)`` and close."""
    async def run():
        ws = WebsocketCommunicator(WS_APP, f"/ws/pylab/{nb_id}/?ticket={tk}")
        connected, code = await ws.connect(timeout=60)
        if not connected:
            return code
        opened = await _receive_until(ws, lambda m: m["type"] == "kernel" and m["state"] in ("idle", "busy"))
        try:
            return await script(ws, opened)
        finally:
            await ws.disconnect()
    return async_to_sync(run)()


async def execute(ws, cell_id, code, timeout=60):
    await ws.send_json_to({"type": "execute", "cell_id": cell_id, "code": code})
    msgs = await _receive_until(ws, lambda m: m["type"] == "done" and m["cell_id"] == cell_id, timeout)
    return {"outputs": [m["output"] for m in msgs if m["type"] == "output" and m["cell_id"] == cell_id],
            "count": next((m["execution_count"] for m in msgs if m["type"] == "execute_input"), None),
            "status": msgs[-1]["status"], "messages": msgs}


# --- tests -----------------------------------------------------------------------------------

def test_experts_and_admins_only(auth_client, lab_root):
    researcher, _ = auth_client("rita")
    assert researcher.get(f"{LAB}/notebooks/").status_code == 403
    assert researcher.post(f"{LAB}/notebooks/nb-x/ticket/").status_code == 403
    nav = [n["path"] for s in researcher.get("/api/v1/services/").json()["services"] for n in s["nav"]]
    assert "/lab" not in nav
    client, _ = auth_client("adam", role=UserRole.ADMIN)
    assert client.get(f"{LAB}/notebooks/").status_code == 200


def test_notebooks_are_ipynb_files_on_the_jupyter_server(expert, lab_root, auth_client):
    client, user = expert
    nb = new_notebook(client)
    assert nb["name"] == "silicon_dos_analysis.ipynb" and nb["path"].endswith("/silicon-study/silicon_dos_analysis.ipynb")
    on_disk = json.loads((lab_root / "projects" / nb["path"]).read_text(encoding="utf-8"))
    assert on_disk["nbformat"] == 4 and [c["cell_type"] for c in on_disk["cells"]] == ["markdown", "code"]
    dup = client.post(f"{LAB}/notebooks/", {"name": "silicon_dos_analysis.ipynb", "project": "Silicon study"},
                      format="json")
    assert dup.status_code == 400
    moved = client.put(f"{LAB}/notebooks/{nb['notebook_id']}/", {"name": "si", "project": "Other"},
                       format="json").json()["notebook"]
    assert moved["path"].endswith("/other/si.ipynb") and (lab_root / "projects" / moved["path"]).is_file()
    assert not (lab_root / "projects" / nb["path"]).exists()
    other, _ = auth_client("otto", role=UserRole.EXPERT)
    assert other.get(f"{LAB}/notebooks/{nb['notebook_id']}/").status_code == 404     # private to the owner
    assert other.post(f"{LAB}/notebooks/{nb['notebook_id']}/ticket/").status_code == 404
    assert client.delete(f"{LAB}/notebooks/{nb['notebook_id']}/").status_code == 204
    assert not (lab_root / "projects" / moved["path"]).exists()


def test_notebooks_of_the_first_python_lab_are_migrated(expert, lab_root):
    client, user = expert
    collection(PYLAB_NOTEBOOKS).insert_one({
        "notebook_id": "nb-legacy1", "owner_id": user.id, "name": "old.ipynb", "project": "Silicon study",
        "connected": None, "cells": [{"cell_id": "c1", "cell_type": "code", "source": "1 + 1", "execution_count": 3,
                                       "outputs": [{"type": "text", "text": "2"}]}]})
    body = client.get(f"{LAB}/notebooks/nb-legacy1/").json()["notebook"]
    saved = json.loads((lab_root / "projects" / body["path"]).read_text(encoding="utf-8"))
    assert "".join(saved["cells"][0]["source"]) == "1 + 1"                   # .ipynb stores lists of lines
    assert "".join(saved["cells"][0]["outputs"][0]["data"]["text/plain"]) == "2"
    assert "cells" not in collection(PYLAB_NOTEBOOKS).find_one({"notebook_id": "nb-legacy1"})


def test_websocket_runs_cells_in_an_ipython_kernel_and_saves(expert, lab_root):
    client, _ = expert
    nb = new_notebook(client)

    async def script(ws, opened):
        assert opened[0]["type"] == "notebook" and len(opened[0]["notebook"]["cells"]) == 2
        first = await execute(ws, "c1", "x = 21\nprint('hi')\nx * 2")
        assert first["status"] == "ok" and first["count"] == 1
        assert first["outputs"][0] == {"output_type": "stream", "name": "stdout", "text": "hi\n"}
        assert first["outputs"][1]["output_type"] == "execute_result"
        assert first["outputs"][1]["data"]["text/plain"] == "42"
        table = await execute(ws, "c2", "import pandas as pd\npd.DataFrame({'energy_ev': [-6.0], 'dos': [0.2]})")
        assert "text/html" in table["outputs"][0]["data"] and "energy_ev" in table["outputs"][0]["data"]["text/html"]
        figure = await execute(ws, "c3", "import matplotlib.pyplot as plt\nplt.plot([x, 2 * x])\nplt.show()")
        assert any("image/png" in o.get("data", {}) for o in figure["outputs"])
        err = await execute(ws, "c4", "undefined_name")
        assert err["status"] == "error" and err["outputs"][0]["ename"] == "NameError"
        env = await execute(ws, "c5", "import os\nsorted(k for k in os.environ if 'MONGO' in k or 'SECRET' in k "
                                      "or 'JWT' in k)")
        assert env["outputs"][0]["data"]["text/plain"] == "[]"                      # no backend secrets
        # interrupt a long-running cell
        # (a Python loop: on Windows an interrupt cannot cut a time.sleep() short; on Linux it can)
        await ws.send_json_to({"type": "execute", "cell_id": "c6", "code": "while True:\n    pass"})
        await _receive_until(ws, lambda m: m["type"] == "execute_input" and m["cell_id"] == "c6")
        await ws.send_json_to({"type": "interrupt"})
        stopped = await _receive_until(ws, lambda m: m["type"] == "done" and m["cell_id"] == "c6")
        assert stopped[-1]["status"] == "error"
        assert any(m["type"] == "output" and m["output"].get("ename") == "KeyboardInterrupt" for m in stopped)
        # save: the browser sends the notebook back, nbformat-checked
        notebook = opened[0]["notebook"]
        notebook["cells"][1]["source"] = "x * 2"
        notebook["cells"][1]["outputs"] = [first["outputs"][1]]
        notebook["cells"][1]["execution_count"] = 1
        await ws.send_json_to({"type": "save", "notebook": notebook})
        assert (await _receive_until(ws, lambda m: m["type"] in ("saved", "error")))[-1]["type"] == "saved"
        await ws.send_json_to({"type": "save", "notebook": {"cells": [{"cell_type": "nonsense"}]}})
        bad = (await _receive_until(ws, lambda m: m["type"] in ("saved", "error")))[-1]
        assert bad["type"] == "error" and bad["context"] == "save"
        # restart clears the variables
        await ws.send_json_to({"type": "restart"})
        await _receive_until(ws, lambda m: m["type"] == "kernel" and m["state"] == "restarting")
        await asyncio.sleep(1)
        after = await execute(ws, "c7", "x")
        assert after["outputs"][0]["ename"] == "NameError"
        return True

    assert session(nb["notebook_id"], ticket(client, nb["notebook_id"]), script)
    saved = json.loads(client.get(f"{LAB}/notebooks/{nb['notebook_id']}/export/").json()["content"])
    assert saved["cells"][1]["source"] == "x * 2" and saved["cells"][1]["outputs"][0]["data"]["text/plain"] == "42"
    assert saved["metadata"]["materials_platform"]["project"] == "Silicon study"


def test_the_kernel_keeps_its_variables_between_connections(expert):
    client, _ = expert
    nb = new_notebook(client)

    async def define(ws, _opened):
        return (await execute(ws, "a", "kept = 'yes'"))["status"]

    async def read(ws, _opened):
        return (await execute(ws, "b", "kept"))["outputs"][0]["data"]["text/plain"]

    assert session(nb["notebook_id"], ticket(client, nb["notebook_id"]), define) == "ok"
    assert session(nb["notebook_id"], ticket(client, nb["notebook_id"]), read) == "'yes'"
    assert client.get(f"{LAB}/notebooks/{nb['notebook_id']}/kernel/").json()["kernel"]["state"] in ("idle", "busy")
    assert client.post(f"{LAB}/notebooks/{nb['notebook_id']}/restart/").json()["kernel"]["state"] == "stopped"


def test_websocket_tickets(expert, auth_client):
    client, user = expert
    nb = new_notebook(client)
    other = new_notebook(client, "second")

    async def nothing(ws, opened):
        return "open"

    assert session(nb["notebook_id"], "forged", nothing) == 4401
    expired = signing.dumps({"u": user.id, "n": nb["notebook_id"]}, salt=svc.TICKET_SALT)
    import backend.apps.pylab.notebook_service as module
    original = module.TICKET_SECONDS
    try:
        module.TICKET_SECONDS = -1
        assert session(nb["notebook_id"], expired, nothing) == 4401
    finally:
        module.TICKET_SECONDS = original
    assert session(nb["notebook_id"], ticket(client, other["notebook_id"]), nothing) == 4403   # wrong notebook
    researcher, r_user = auth_client("rita")
    forged_for_researcher = signing.dumps({"u": r_user.id, "n": nb["notebook_id"]}, salt=svc.TICKET_SALT)
    assert session(nb["notebook_id"], forged_for_researcher, nothing) == 4403                # role re-checked


def test_project_files(expert, lab_root):
    client, _ = expert
    nb = new_notebook(client)
    url = f"{LAB}/notebooks/{nb['notebook_id']}/files/"
    content = base64.b64encode(b"energy_ev,dos\n-6.0,0.2\n-5.5,0.7\n").decode()
    listing = client.post(url, {"path": "silicon_dos.csv", "content_base64": content}, format="json").json()
    entry = next(f for f in listing["files"] if f["path"] == "data/silicon_dos.csv")
    assert (entry["rows"], entry["columns"]) == (2, 2)
    assert [n["name"] for n in listing["notebooks"]] == ["silicon_dos_analysis.ipynb"]
    assert not any(f["path"].endswith(".ipynb") for f in listing["files"])        # notebooks listed apart
    for bad in ("../escape.csv", "data/../../x", ".hidden", "/abs.csv"):
        assert client.post(url, {"path": bad, "content_base64": content}, format="json").status_code == 400, bad
    clash = client.post(url, {"path": "x/../silicon_dos_analysis.ipynb", "content_base64": content}, format="json")
    assert clash.status_code == 400
    assert client.delete(f"{url}?path=silicon_dos_analysis.ipynb").status_code == 400  # not via the files list
    too_big = base64.b64encode(b"x" * (1024 * 1024 + 1)).decode()
    assert client.post(url, {"path": "big.bin", "content_base64": too_big}, format="json").status_code == 400
    small = base64.b64encode(b"z" * 1000).decode()
    client.post(url, {"path": "two.bin", "content_base64": small}, format="json")
    joined = client.post(url, {"path": "two.bin", "content_base64": small, "append": True}, format="json").json()
    assert next(f for f in joined["files"] if f["path"] == "data/two.bin")["size"] == 2000
    removed = client.delete(f"{url}?path=data/silicon_dos.csv").json()
    assert not any(f["path"] == "data/silicon_dos.csv" for f in removed["files"])

    async def read_csv(ws, _opened):                     # kernels run in the project folder
        listing = await execute(ws, "r", "import os\nsorted(os.listdir('data'))")
        return listing["outputs"][0]["data"]["text/plain"]

    assert session(nb["notebook_id"], ticket(client, nb["notebook_id"]), read_csv) == "['two.bin']"


def test_connect_a_completed_calculation(setup, gateway, lab_root):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["band_structure", "dos"]))
    nb = new_notebook(client)
    url = f"{LAB}/notebooks/{nb['notebook_id']}/connect/"
    assert client.post(url, {"calculation_id": calc["calculation_id"]}, format="json").status_code == 400
    _complete(gateway, {"relax": vasp_task(st.silicon()), "static": vasp_task(st.silicon()),
                        "nscf_line": vasp_task(st.silicon()), "nscf_uniform": vasp_task(st.silicon())})
    assert detail(client, calc["calculation_id"])["status"] == "completed"
    client.get(f"/api/v1/calculations/{calc['calculation_id']}/results/")
    cid = calc["calculation_id"]
    connected = client.post(url, {"calculation_id": cid}, format="json").json()["notebook"]["connected"]
    assert set(connected["files"]) == {f"data/{cid}_summary.json", f"data/{cid}_dos.csv", f"data/{cid}_bands.csv"}
    files = {f["path"]: f for f in client.get(f"{LAB}/notebooks/{nb['notebook_id']}/files/").json()["files"]}
    assert files[f"data/{cid}_dos.csv"]["rows"] > 10
    assert client.post(url, {"calculation_id": None}, format="json").json()["notebook"]["connected"] is None


def test_environment(expert):
    client, _ = expert
    env = client.get(f"{LAB}/environment/").json()["environment"]
    assert env["python"].startswith("3.") and env["kernel"].startswith("IPython")
    assert {"ipykernel", "jupyter_server", "pandas"} <= set(env["packages"])
