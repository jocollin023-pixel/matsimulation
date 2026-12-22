"""Python Lab Package Manager: one environment per project from the private PyPI,
used by the project's kernels."""

import http.server
import json
import threading
import time
from functools import partial
from pathlib import Path

import pytest
from django.conf import settings

from backend.apps.pylab import packages
from backend.common.db import collection
from backend.engines.jupyter.server import KERNEL_NAME
from backend.integrations.mongodb.collections import AUDIT_LOGS, PYLAB_NOTEBOOKS

from .lab import LAB, execute, new_notebook, session, ticket

MIRROR = Path(settings.ROOT_DIR) / "requirements" / "virtual-pypi"


@pytest.fixture
def no_index(monkeypatch):
    monkeypatch.setattr(settings, "PYLAB", {**settings.PYLAB, "INDEX_URL": ""})


@pytest.fixture(scope="module")
def virtual_index():
    if not (MIRROR / "simple" / "packages.json").is_file():
        pytest.skip(
            "virtual PyPI not built (hpc/dev/build_virtual_pypi.py +"
            " mpp_simple_index.py)"
        )
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(MIRROR))
    handler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/simple/"
    server.shutdown()


@pytest.fixture
def with_index(virtual_index, monkeypatch):
    monkeypatch.setattr(
        settings, "PYLAB", {**settings.PYLAB, "INDEX_URL": virtual_index}
    )
    packages._indexes.clear()
    return virtual_index


def wait_for(client, nb_id, op_id, timeout=600) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.get(f"{LAB}/notebooks/{nb_id}/packages/ops/{op_id}/").json()
        if state["state"] != "running":
            return state
        assert 0 <= state["progress"]["percent"] < 100
        time.sleep(0.5)
    raise AssertionError("operation did not finish")


def run_op(client, nb_id, op, pkgs=()) -> dict:
    resp = client.post(
        f"{LAB}/notebooks/{nb_id}/packages/",
        {"op": op, "packages": list(pkgs)},
        format="json",
    )
    assert resp.status_code == 202, resp.json()
    return wait_for(client, nb_id, resp.json()["op_id"])


def test_without_an_index_nothing_can_be_installed(expert, no_index):
    client, _ = expert
    nb = new_notebook(client)
    status = client.get(f"{LAB}/notebooks/{nb['notebook_id']}/packages/").json()
    assert (
        status["index_configured"] is False and status["environment"]["exists"] is False
    )
    resp = client.post(
        f"{LAB}/notebooks/{nb['notebook_id']}/packages/",
        {"op": "create"},
        format="json",
    )
    assert resp.status_code == 503 and "MPP_INDEX_URL" in json.dumps(resp.json())
    assert client.get(f"{LAB}/packages/").status_code == 503


def test_pip_starts_without_the_backend_secrets(expert, no_index, monkeypatch):
    client, user = expert
    monkeypatch.setenv("MONGODB_URI", "mongodb://secret-host/")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "x" * 50)
    nb = new_notebook(client)
    doc = collection(PYLAB_NOTEBOOKS).find_one({"notebook_id": nb["notebook_id"]})
    env = packages._environment_for(doc, user.id)
    pip_env = env._pip_env()
    assert not [k for k in pip_env if "MONGO" in k or "SECRET" in k or "JWT" in k]
    assert pip_env["PIP_CONFIG_FILE"] and pip_env["PIP_CACHE_DIR"].startswith(
        str(Path(settings.PYLAB["ROOT"]))
    )
    # the environment lives outside the project folder (Files card, project size limit,
    # export)
    project = Path(settings.PYLAB["ROOT"]) / "projects"
    assert not env.env.resolve().is_relative_to(project.resolve())


def test_the_default_kernel_cannot_pip_install_into_the_backend(lab_root, jupyter):
    jupyter._write_kernelspec()
    spec = json.loads(
        (jupyter.home / "share" / "kernels" / KERNEL_NAME / "kernel.json").read_text(
            encoding="utf-8"
        )
    )
    assert spec["env"]["PIP_NO_INDEX"] == "1"


def test_project_environment_end_to_end(expert, with_index, jupyter):
    client, user = expert
    nb = new_notebook(client, name="env_test", project="Package study")
    nb_id = nb["notebook_id"]

    # browse and look up versions on the private index
    page = client.get(f"{LAB}/packages/", {"q": "", "offset": 0, "limit": 5}).json()
    assert page["total"] > 100 and len(page["results"]) == 5
    assert (
        client.get(f"{LAB}/packages/", {"q": "yaml"}).json()["results"][0]["name"]
        == "PyYAML"
    )
    assert client.get(f"{LAB}/packages/six/").json()["versions"][0]["version"]
    assert client.get(f"{LAB}/packages/not-on-the-index/").status_code == 400

    created = run_op(client, nb_id, "create")
    assert created["state"] == "done", created["log"][-3000:]
    assert created["progress"] == {"percent": 100, "phase": "Finished"}
    rel = packages.svc.project_rel(user.id, "Package study")
    kernel = packages.kernel_name(rel)
    assert jupyter.has_kernelspec(kernel)
    spec = json.loads(
        (jupyter.home / "share" / "kernels" / kernel / "kernel.json").read_text(
            encoding="utf-8"
        )
    )
    # same limits as the default
    assert spec["argv"][1] == "-I" and spec["argv"][2].endswith("launcher.py")
    assert (
        Path(spec["argv"][0])
        .resolve()
        .is_relative_to((Path(settings.PYLAB["ROOT"]) / "envs").resolve())
    )
    assert "PIP_NO_INDEX" not in spec["env"] and spec["env"]["PYLAB_MEMORY_BYTES"]

    installed = run_op(client, nb_id, "install", [{"name": "six", "version": "1.17.0"}])
    assert installed["state"] == "done", installed["log"][-3000:]
    assert with_index in installed["log"]  # the private index only
    status = client.get(f"{LAB}/notebooks/{nb_id}/packages/").json()
    assert any(
        p["name"] == "six" and p["version"] == "1.17.0" for p in status["installed"]
    )
    assert status["environment"]["requirements"] == ["six==1.17.0"]
    project_dir = Path(settings.PYLAB["ROOT"]) / "projects" / rel
    assert "six==1.17.0 --hash=sha256:" in (
        project_dir / "requirements.lock"
    ).read_text(encoding="utf-8")
    assert not (project_dir / "envs").exists()
    assert collection(AUDIT_LOGS).find_one(
        {"action": "pylab.package.install", "target_id": rel}
    )
    # not on the index
    assert (
        client.post(
            f"{LAB}/notebooks/{nb_id}/packages/",
            {"op": "install", "packages": [{"name": "requests", "version": "99.0"}]},
            format="json",
        ).status_code
        == 400
    )

    async def script(ws, opened):
        where = await execute(
            ws, "p1", "import sys, six\nprint(sys.prefix)\nprint(six.__version__)"
        )
        text = "".join(o.get("text", "") for o in where["outputs"])
        assert "envs" in text and "1.17.0" in text, where
        isolated = await execute(ws, "p2", "import pandas")  # not in this environment
        assert isolated["outputs"][0]["ename"] == "ModuleNotFoundError"
        return True

    assert session(nb_id, ticket(client, nb_id), script)

    deleted = run_op(client, nb_id, "delete")
    assert deleted["state"] == "done", deleted["log"][-3000:]
    assert not jupyter.has_kernelspec(kernel)
    doc = collection(PYLAB_NOTEBOOKS).find_one({"notebook_id": nb_id})
    assert packages.kernel_for(doc) == KERNEL_NAME
