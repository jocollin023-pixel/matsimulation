"""Python Lab: notebooks, real kernels, project files, connected results and export (design: Python Lab.png)."""

import base64
import json

import pytest
from django.conf import settings

from backend.engines.python_kernel import ENGINE_ID, KernelLimits, PythonKernelEngine
from backend.engines.registry import override_engine
from shared.enums import UserRole

from . import structures as st
from .test_catalog_and_requests import req
from .test_results import _complete, vasp_task
from .test_submission import detail, gateway, no_sync_throttle, setup, submitted  # noqa: F401  (fixtures)

LAB = "/api/v1/pylab"


@pytest.fixture
def lab_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PYLAB", {**settings.PYLAB, "ROOT": str(tmp_path), "MAX_UPLOAD_MB": 1})
    engine = PythonKernelEngine(tmp_path, KernelLimits(cell_timeout_seconds=3, idle_seconds=120))
    override_engine(ENGINE_ID, engine)
    yield tmp_path
    for info in (tmp_path / "kernels").glob("*.json"):
        engine.stop(info.stem, force=True)
    override_engine(ENGINE_ID, None)


@pytest.fixture
def expert(auth_client, lab_root):
    client, user = auth_client("erin", role=UserRole.EXPERT)
    return client, user


def new_notebook(client, name="silicon_dos_analysis", project="Silicon study") -> dict:
    resp = client.post(f"{LAB}/notebooks/", {"name": name, "project": project}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()["notebook"]


def run(client, nb_id, cell_id, source=None) -> dict:
    body = {"cell_id": cell_id} if source is None else {"cell_id": cell_id, "source": source}
    resp = client.post(f"{LAB}/notebooks/{nb_id}/execute/", body, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def test_experts_and_admins_only(auth_client, lab_root):
    researcher, _ = auth_client("rita")
    assert researcher.get(f"{LAB}/notebooks/").status_code == 403
    assert researcher.post(f"{LAB}/notebooks/", {"name": "x"}, format="json").status_code == 403
    nav = [n["path"] for s in researcher.get("/api/v1/services/").json()["services"] for n in s["nav"]]
    assert "/lab" not in nav
    for role in (UserRole.EXPERT, UserRole.ADMIN):
        client, _ = auth_client(f"u_{role}", role=role)
        assert client.get(f"{LAB}/notebooks/").status_code == 200
        nav = [n["path"] for s in client.get("/api/v1/services/").json()["services"] for n in s["nav"]]
        assert "/lab" in nav


def test_create_save_and_privacy(expert, auth_client):
    client, _ = expert
    nb = new_notebook(client)
    assert nb["name"] == "silicon_dos_analysis.ipynb" and nb["project"] == "Silicon study"
    assert [c["cell_type"] for c in nb["cells"]] == ["markdown", "code"]
    cells = [{"cell_type": "code", "source": "1 + 1"}] + [{**c} for c in reversed(nb["cells"])]
    saved = client.put(f"{LAB}/notebooks/{nb['notebook_id']}/", {"cells": cells, "name": "renamed"},
                       format="json").json()["notebook"]
    assert saved["name"] == "renamed.ipynb" and [c["cell_type"] for c in saved["cells"]] == ["code", "code", "markdown"]
    assert saved["cells"][1]["cell_id"] == nb["cells"][1]["cell_id"]          # existing cells keep their id
    bad = client.put(f"{LAB}/notebooks/{nb['notebook_id']}/", {"cells": [{"cell_type": "sql", "source": ""}]},
                     format="json")
    assert bad.status_code == 400
    listed = client.get(f"{LAB}/notebooks/").json()["results"]
    assert [n["notebook_id"] for n in listed] == [nb["notebook_id"]] and "cells" not in listed[0]
    other, _ = auth_client("otto", role=UserRole.EXPERT)
    assert other.get(f"{LAB}/notebooks/{nb['notebook_id']}/").status_code == 404     # private to the owner
    assert client.delete(f"{LAB}/notebooks/{nb['notebook_id']}/").status_code == 204


def test_cells_run_in_a_persistent_kernel(expert):
    client, _ = expert
    nb = new_notebook(client)
    md, code = nb["cells"]
    nb_id = nb["notebook_id"]
    assert run(client, nb_id, md["cell_id"])["cell"]["outputs"] == []            # markdown is not executed
    first = run(client, nb_id, code["cell_id"], "x = 21\nprint('hi')\nx * 2")
    assert first["status"] == "ok" and first["cell"]["execution_count"] == 1
    assert [o["type"] for o in first["cell"]["outputs"]] == ["stream", "text"]
    assert first["cell"]["outputs"][1]["text"] == "42"
    table = run(client, nb_id, code["cell_id"],
                "import pandas as pd\npd.DataFrame({'energy_ev': [-6.0, -5.5], 'dos': [0.2, 0.7]})")
    out = table["cell"]["outputs"][0]
    assert out["type"] == "table" and out["columns"] == ["energy_ev", "dos"] and out["rows"][1] == [-5.5, 0.7]
    fig = run(client, nb_id, code["cell_id"], "import matplotlib.pyplot as plt\nplt.plot([x, 2 * x])\nplt.show()")
    assert [o["type"] for o in fig["cell"]["outputs"]] == ["image"]
    err = run(client, nb_id, code["cell_id"], "undefined_name")
    assert err["status"] == "error" and err["cell"]["outputs"][0]["ename"] == "NameError"
    stored = client.get(f"{LAB}/notebooks/{nb_id}/").json()["notebook"]["cells"][1]
    assert stored["source"] == "undefined_name" and stored["outputs"][0]["ename"] == "NameError"
    leak = run(client, nb_id, code["cell_id"], "import os; [k for k in os.environ if 'MONGO' in k or 'SECRET' in k]")
    assert leak["cell"]["outputs"][0]["text"] == "[]"                            # no backend secrets
    kernel = client.get(f"{LAB}/notebooks/{nb_id}/kernel/").json()["kernel"]
    assert kernel["state"] == "ready" and kernel["execution_count"] == 5
    assert client.post(f"{LAB}/notebooks/{nb_id}/restart/").json()["kernel"]["state"] == "stopped"
    after = run(client, nb_id, code["cell_id"], "x")
    assert after["cell"]["outputs"][0]["ename"] == "NameError" and after["cell"]["execution_count"] == 1
    slow = run(client, nb_id, code["cell_id"], "import time\ntime.sleep(30)")
    assert slow["status"] == "timeout" and slow["restarted"] and "longer than 3 s" in slow["cell"]["outputs"][0]["evalue"]


def test_project_files(expert, lab_root):
    client, user = expert
    nb = new_notebook(client)
    url = f"{LAB}/notebooks/{nb['notebook_id']}/files/"
    content = base64.b64encode(b"energy_ev,dos\n-6.0,0.2\n-5.5,0.7\n").decode()
    listing = client.post(url, {"path": "silicon_dos.csv", "content_base64": content}, format="json").json()
    entry = next(f for f in listing["files"] if f["path"] == "data/silicon_dos.csv")
    assert (entry["rows"], entry["columns"]) == (2, 2) and listing["project"] == "Silicon study"
    assert [n["name"] for n in listing["notebooks"]] == ["silicon_dos_analysis.ipynb"]
    # the kernel runs in the project folder, so data/ is readable from cells
    code = nb["cells"][1]["cell_id"]
    shape = run(client, nb["notebook_id"], code, "import pandas as pd\npd.read_csv('data/silicon_dos.csv').shape")
    assert shape["cell"]["outputs"][0]["text"] == "(2, 2)"
    # a second notebook of the same project sees the same files
    other = new_notebook(client, "second")
    assert any(f["path"] == "data/silicon_dos.csv" for f in client.get(
        f"{LAB}/notebooks/{other['notebook_id']}/files/").json()["files"])
    for bad in ("../escape.csv", "data/../../x", ".hidden", "/abs.csv"):
        resp = client.post(url, {"path": bad, "content_base64": content}, format="json")
        assert resp.status_code == 400, bad
    too_big = base64.b64encode(b"x" * (1024 * 1024 + 1)).decode()
    assert client.post(url, {"path": "big.bin", "content_base64": too_big}, format="json").status_code == 400
    assert client.post(url, {"path": "x.csv", "content_base64": "%%%"}, format="json").status_code == 400
    removed = client.delete(f"{url}?path=data/silicon_dos.csv").json()
    assert not any(f["path"] == "data/silicon_dos.csv" for f in removed["files"])
    assert client.delete(f"{url}?path=data/missing.csv").status_code == 404
    assert not list(lab_root.glob("**/escape.csv"))


def test_connect_a_completed_calculation(setup, gateway, lab_root):
    client, _, mid = setup                                     # an expert with a material
    calc = submitted(client, req(mid, ["band_structure", "dos"]))
    nb = new_notebook(client)
    url = f"{LAB}/notebooks/{nb['notebook_id']}/connect/"
    assert client.post(url, {"calculation_id": calc["calculation_id"]}, format="json").status_code == 400
    _complete(gateway, {"relax": vasp_task(st.silicon()), "static": vasp_task(st.silicon()),
                        "nscf_line": vasp_task(st.silicon()), "nscf_uniform": vasp_task(st.silicon())})
    assert detail(client, calc["calculation_id"])["status"] == "completed"
    client.get(f"/api/v1/calculations/{calc['calculation_id']}/results/")
    connected = client.post(url, {"calculation_id": calc["calculation_id"]}, format="json").json()["notebook"]["connected"]
    cid = calc["calculation_id"]
    assert connected["calculation_id"] == cid and connected["status"] == "completed"
    assert set(connected["files"]) == {f"data/{cid}_summary.json", f"data/{cid}_dos.csv", f"data/{cid}_bands.csv"}
    files = {f["path"]: f for f in client.get(f"{LAB}/notebooks/{nb['notebook_id']}/files/").json()["files"]}
    assert files[f"data/{cid}_dos.csv"]["columns"] >= 2 and files[f"data/{cid}_dos.csv"]["rows"] > 10
    code = nb["cells"][1]["cell_id"]
    head = run(client, nb["notebook_id"], code, f"import pandas as pd\nlist(pd.read_csv('data/{cid}_dos.csv').columns)")
    assert head["cell"]["outputs"][0]["text"].startswith("['energy_ev', 'dos'")
    assert client.post(url, {"calculation_id": "calc-nope"}, format="json").status_code == 404
    assert client.post(url, {"calculation_id": None}, format="json").json()["notebook"]["connected"] is None


def test_export_ipynb(expert):
    client, _ = expert
    nb = new_notebook(client)
    run(client, nb["notebook_id"], nb["cells"][1]["cell_id"], "print('hello')\n{'a': 1}")
    body = client.get(f"{LAB}/notebooks/{nb['notebook_id']}/export/").json()
    notebook = json.loads(body["content"])
    assert body["filename"] == "silicon_dos_analysis.ipynb" and notebook["nbformat"] == 4
    md, code = notebook["cells"]
    assert md["cell_type"] == "markdown" and "outputs" not in md
    assert [o["output_type"] for o in code["outputs"]] == ["stream", "execute_result"]
    assert code["outputs"][1]["data"]["text/plain"] == "{'a': 1}" and code["execution_count"] == 1


def test_environment(expert):
    client, _ = expert
    env = client.get(f"{LAB}/environment/").json()["environment"]
    assert env["python"].startswith("3.") and "pandas" in env["packages"] and env["cell_timeout_seconds"] == 3
