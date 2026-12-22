"""mpp-jupyterlab server extension (jupyter/lab-extension/mpp_jupyterlab).

Run in the JupyterLab environment (it needs jupyter_server and pytest-jupyter):
    .venv-lab/Scripts/python -m pytest tests/jupyter
The package-manager test builds a real project environment from the virtual PyPI
(hpc/dev/build_virtual_pypi.py) and is skipped when that is not built.
"""

import http.server
import json
import os
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jupyter" / "lab-extension"))

from mpp_jupyterlab import (  # noqa: E402
    hpc,
    projects,
    results,
    use_private_index,
)
from mpp_jupyterlab.envs import (  # noqa: E402
    EnvBusy,
    EnvError,
    ProjectEnv,
    estimate_progress,
)
from mpp_jupyterlab.package_index import (  # noqa: E402
    PackageIndex,
    pip_config_text,
    pip_environment,
)
from mpp_jupyterlab.platform_client import (  # noqa: E402
    PlatformClient,
    PlatformError,
    allowed,
    take_token,
)

pytest_plugins = ["pytest_jupyter.jupyter_server"]
MIRROR = ROOT / "requirements" / "virtual-pypi"


# --- pure modules ---------------------------------------------------------------------


def test_projects(tmp_path):
    created = projects.create_project(tmp_path, "Silicon study", "results-analysis")
    assert created["slug"] == "silicon-study"
    folder = tmp_path / "silicon-study"
    assert sorted(p.name for p in folder.iterdir()) == [
        "data",
        "envs",
        "notebooks",
        "project.json",
        "results",
    ]
    nb = json.loads((folder / "notebooks" / "start.ipynb").read_text())
    assert nb["nbformat"] == 4 and "pandas" in nb["cells"][1]["source"]
    assert [p["slug"] for p in projects.list_projects(tmp_path)] == ["silicon-study"]
    with pytest.raises(projects.ProjectError):
        projects.create_project(tmp_path, "Silicon study")
    with pytest.raises(projects.ProjectError):
        projects.create_project(tmp_path, "x", "unknown-template")
    for bad in ("../etc", "silicon-study/../..", "missing", ""):
        with pytest.raises(projects.ProjectError):
            projects.find_project(tmp_path, bad)


def test_platform_allow_list_and_token(monkeypatch):
    assert allowed("GET", "calculations/calc-1/results/dos/")
    assert allowed("POST", "calculations/submit/")
    for method, path in (
        ("GET", "auth/me/"),
        ("POST", "auth/change-password/"),
        ("GET", "admin/users/"),
        ("DELETE", "calculations/calc-1/"),
        ("GET", "calculations/../admin/users/"),
        ("POST", "calculations/calc-1/cancel/"),
    ):
        assert not allowed(method, path), path
    monkeypatch.setenv("MPP_PLATFORM_TOKEN", "mpp_st_secret")
    monkeypatch.setenv("MPP_PLATFORM_API_URL", "https://platform.example/api/v1/")
    url, token = take_token()
    assert url == "https://platform.example/api/v1" and token == "mpp_st_secret"
    import os

    assert "MPP_PLATFORM_TOKEN" not in os.environ  # kernels cannot inherit it


def test_squeue_parsing():
    jobs = hpc.parse_squeue(
        "101|jhub-alice|RUNNING|lab|1|4|16G|1:02:03|8:00:00|None|n03\n"
        "102|relax|PENDING|batch|2|32|28G|0:00|1-00:00:00|Priority|\n"
    )
    assert (
        [j["job_id"] for j in jobs] == ["101", "102"]
        and jobs[0]["interactive"]
        and not jobs[1]["interactive"]
    )


def test_results_bundle(tmp_path):
    files = results.bundle(
        "calc-1",
        {"status": "completed", "band_gap": {"energy_ev": 0.6}},
        [{"data": {"energies_ev": [-1, 0, 1], "total": {"up": [0.1, 0.2, 0.3]}}}],
        [
            {
                "data": {
                    "segments": [
                        {"distances": [0, 1], "energies": {"up": [[-1, -0.5]]}}
                    ]
                }
            }
        ],
    )
    assert files["dos.csv"].splitlines() == [
        "energy_ev,dos",
        "-1,0.1",
        "0,0.2",
        "1,0.3",
    ]
    assert files["bands.csv"].splitlines()[1] == "0,0,0,up,-1"
    assert json.loads(files["summary.json"])["band_gap"]["energy_ev"] == 0.6
    written = results.write_bundle(tmp_path, "calc-1", files)
    assert sorted(written) == [
        "results/calc-1/bands.csv",
        "results/calc-1/dos.csv",
        "results/calc-1/summary.json",
    ]
    with pytest.raises(ValueError):
        results.write_bundle(tmp_path, "../x", files)


def fake_feed():
    return {
        "projects": [
            {
                "name": "PyYAML",
                "normalized": "pyyaml",
                "summary": "YAML parser",
                "latest": "6.0.2",
                "versions": {
                    "6.0.2": [
                        {
                            "filename": "pyyaml-6.0.2-cp312-cp312-win_amd64.whl",
                            "sha256": "a" * 64,
                            "requires_python": ">=3.8",
                            "packagetype": "bdist_wheel",
                            "wheel_tags": ["cp312-cp312-win_amd64"],
                        },
                        {
                            "filename": "pyyaml-6.0.2.tar.gz",
                            "sha256": "b" * 64,
                            "requires_python": ">=3.8",
                            "packagetype": "sdist",
                            "wheel_tags": [],
                        },
                    ],
                    "7.0": [
                        {
                            "filename": "pyyaml-7.0-py3-none-any.whl",
                            "sha256": "c" * 64,
                            "requires_python": ">=3.14",
                            "packagetype": "bdist_wheel",
                            "wheel_tags": ["py3-none-any"],
                        }
                    ],
                },
            },
            {
                "name": "numpy",
                "normalized": "numpy",
                "summary": "Arrays",
                "latest": "2.0",
                "versions": {},
            },
        ]
    }


class FakeResponse:
    def __init__(self, data):
        self.data = json.dumps(data).encode()
        self.headers = {"Last-Modified": "x"}

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_package_index_search_versions_and_hashes():
    from packaging.tags import Tag

    index = PackageIndex(
        "http://pypi/simple/", opener=lambda req, timeout: FakeResponse(fake_feed())
    )
    assert [h["name"] for h in index.search("yaml")] == ["PyYAML"]
    assert index.search("arrays")[0]["name"] == "numpy"  # summary matches too
    everything = index.browse("", 0, 100)  # browsing: all projects A-Z
    names = [h["normalized"] for h in everything["results"]]
    assert everything["total"] == len(names) >= 2 and names == sorted(names)
    second = index.browse("", 1, 1)
    assert (
        second["total"] == everything["total"]
        and second["results"] == everything["results"][1:2]
    )
    assert index.browse("pyyaml")["results"][0]["versions"] == 2
    versions = index.versions("pyyaml", "3.12.4", [Tag("py3", "none", "any")])
    assert [v["version"] for v in versions] == ["7.0", "6.0.2"]
    assert versions[0]["installable"] is False  # requires Python 3.14
    # no matching wheel, sdist ok
    assert versions[1]["installable"] and versions[1]["kinds"] == ["sdist"]
    assert index.hashes("PyYAML", "6.0.2") == ["a" * 64, "b" * 64]
    assert index.check_requirement("pyyaml", "6.0.2") == "PyYAML==6.0.2"
    with pytest.raises(KeyError):
        index.check_requirement("pyyaml", "9.9")
    with pytest.raises(KeyError):
        index.project("requests")  # not on the private index
    with pytest.raises(ValueError):
        index.project("bad name; rm -rf /")


def test_env_validation_and_lock(tmp_path):
    projects.create_project(tmp_path, "P")
    index = PackageIndex(
        "http://pypi/simple/", opener=lambda req, timeout: FakeResponse(fake_feed())
    )
    env = ProjectEnv(tmp_path / "p", index)
    with pytest.raises(EnvError, match="Create the project environment first"):
        env.start("install", [{"name": "PyYAML", "version": "6.0.2"}])
    env.python.parent.mkdir(parents=True)
    env.python.write_text("")  # pretend the venv exists
    with pytest.raises(EnvError, match="not on the package index"):
        # dependency confusion: refused
        env.start("install", [{"name": "requests", "version": "2.0"}])
    with pytest.raises(EnvError, match="not on the package index"):
        env.start("install", [{"name": "PyYAML", "version": ">=1; os"}])
    with pytest.raises(EnvError, match="Invalid package name"):
        env.start("remove", [{"name": "x && y"}])
    env._acquire("op1", "install")
    with pytest.raises(EnvBusy):
        env._acquire("op2", "install")
    env._release()
    args = env._pip_args(["install", "PyYAML==6.0.2"])
    assert (
        args[args.index("--index-url") + 1] == "http://pypi/simple/"
        and "--trusted-host" in args
    )
    assert args[args.index("--trusted-host") + 1] == "pypi"
    pip_env = env._pip_env()
    assert (
        pip_env["PIP_CONFIG_FILE"]
        and "PIP_EXTRA_INDEX_URL" not in pip_env
        and "MPP_PLATFORM_TOKEN" not in pip_env
    )


def test_plain_pip_points_at_the_private_index():
    environ = {
        "PATH": "x",
        "PIP_EXTRA_INDEX_URL": "https://pypi.org/simple",
        "PIP_FIND_LINKS": "/tmp/w",
        "PIP_NO_INDEX": "1",
        "PIP_INDEX_URL": "https://pypi.org/simple",
    }
    use_private_index("http://pypi.lab:8080/simple", environ)
    assert environ == {
        "PATH": "x",
        "PIP_INDEX_URL": "http://pypi.lab:8080/simple/",
        "PIP_TRUSTED_HOST": "pypi.lab",
    }
    assert pip_environment("https://pypi.lab/simple/", {}) == {
        "PIP_INDEX_URL": "https://pypi.lab/simple/"
    }
    text = pip_config_text("http://pypi.lab:8080/simple/")
    assert "[global]" in text and "index-url = http://pypi.lab:8080/simple/" in text
    assert "trusted-host = pypi.lab" in text


def test_install_progress_estimate():
    head = (
        "$ python -m pip install --index-url http://pypi/simple/ numpy==2.5.5\n"
        "Looking in indexes: http://pypi/simple/\n"
    )
    start = estimate_progress("install", head, "running")
    assert start["percent"] < 5 and "Looking up" in start["phase"]
    collecting = head + (
        "Collecting numpy==2.5.5\n  Downloading"
        " http://pypi/numpy/numpy-2.5.5-cp312-cp312-win_amd64.whl (12.6 MB)\n"
    )
    half = estimate_progress(
        "install", collecting, "running", {"done": 6_300_000, "total": 12_600_000}
    )
    assert 40 <= half["percent"] <= 50
    assert (
        "numpy-2.5.5-cp312-cp312-win_amd64.whl" in half["phase"]
        and "6.3 MB of 12.6 MB" in half["phase"]
    )
    full = estimate_progress(
        "install", collecting, "running", {"done": 12_600_000, "total": 12_600_000}
    )
    assert full["percent"] > half["percent"]
    installing = collecting + "Installing collected packages: numpy\n"
    assert (
        estimate_progress("install", installing, "running")["phase"]
        == "Installing 1 package"
    )
    after = (
        installing
        + "Successfully installed numpy-2.5.5\n--- writing requirements.lock\n"
    )
    assert estimate_progress("install", after, "running")["percent"] == 92
    assert (
        estimate_progress("install", after + "--- pip check\n", "running")["percent"]
        == 96
    )
    assert estimate_progress("install", after, "done") == {
        "percent": 100,
        "phase": "Finished",
    }
    assert estimate_progress("install", head, "failed")["phase"] == "Failed"
    assert (
        estimate_progress("create", "$ python -m venv x\n", "running")["percent"] == 5
    )
    create = (
        "$ py -m venv x\n$ py -m pip install ipykernel\n$ py -m ipykernel install\n"
    )
    assert estimate_progress("create", create, "running")["phase"].startswith(
        "Registering"
    )
    assert (
        estimate_progress("remove", "$ pip uninstall -y six\n", "running")["phase"]
        == "Uninstalling"
    )


# --- a real environment from the virtual PyPI -----------------------------------------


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


def test_package_manager_end_to_end(virtual_index, tmp_path):
    projects.create_project(tmp_path, "Env test")
    events = []
    env = ProjectEnv(
        tmp_path / "env-test",
        PackageIndex(virtual_index),
        kernel_dir=tmp_path / "kernels",
        audit=lambda action, details: events.append((action, details["state"])),
    )
    created = env.run_sync("create")
    assert created["state"] == "done", created["log"][-2000:]
    assert (
        tmp_path
        / "kernels"
        / "share"
        / "jupyter"
        / "kernels"
        / "mpp-env-test"
        / "kernel.json"
    ).is_file()
    installed = env.run_sync("install", [{"name": "six", "version": "1.17.0"}])
    assert installed["progress"] == {"percent": 100, "phase": "Finished"}
    # raw lines kept out
    assert (
        "Progress " not in installed["log"] and "--progress-bar raw" in installed["log"]
    )
    assert not list(
        (tmp_path / "env-test" / "envs" / ".mpp" / "ops").glob("*.progress")
    )
    assert installed["state"] == "done", installed["log"][-2000:]
    assert not installed.get("message"), installed["log"][-2000:]  # pip check passed
    assert "--index-url" in installed["log"] and virtual_index in installed["log"]
    assert any(p["name"] == "six" and p["version"] == "1.17.0" for p in env.installed())
    # plain pip in the environment (terminal, %pip with its kernel) uses the private
    # index through <env>/pip.conf
    assert env.pip_config.read_text(encoding="utf-8") == pip_config_text(virtual_index)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("PIP_")}
    plain = subprocess.run(
        [
            str(env.python),
            "-m",
            "pip",
            "download",
            "--no-deps",
            "six==1.17.0",
            "-d",
            str(tmp_path / "dl"),
        ],
        capture_output=True,
        text=True,
        env=clean,
        timeout=300,
    )
    assert plain.returncode == 0, plain.stdout + plain.stderr
    assert f"Looking in indexes: {virtual_index}" in plain.stdout
    lock = (tmp_path / "env-test" / "requirements.lock").read_text()
    assert "six==1.17.0 --hash=sha256:" in lock
    assert "six==1.17.0" in (tmp_path / "env-test" / "requirements.in").read_text()
    removed = env.run_sync("remove", [{"name": "six"}])
    assert removed["state"] == "done" and not any(
        p["name"] == "six" for p in env.installed()
    )
    assert ("package.install", "done") in events
    assert env.run_sync("delete")["state"] == "done" and not env.env.exists()
    assert not (
        tmp_path / "kernels" / "share" / "jupyter" / "kernels" / "mpp-env-test"
    ).exists()


# --- HTTP handlers --------------------------------------------------------------------


@pytest.fixture
def jp_server_config(tmp_path):
    return {
        "ServerApp": {"jpserver_extensions": {"mpp_jupyterlab": True}},
        "MppLab": {
            "projects_root": str(tmp_path / "projects"),
            "index_url": "http://127.0.0.1:9/simple/",
        },
    }


async def test_handlers(jp_fetch, tmp_path):
    health = json.loads((await jp_fetch("mpp", "api", "health")).body)
    assert health["status"] == "ok" and health["platform_connected"] is False
    created = await jp_fetch(
        "mpp", "api", "projects", method="POST", body=json.dumps({"name": "Demo"})
    )
    assert created.code == 201 and json.loads(created.body)["project"]["slug"] == "demo"
    listed = json.loads((await jp_fetch("mpp", "api", "projects")).body)["projects"]
    assert [p["slug"] for p in listed] == ["demo"]
    env = json.loads((await jp_fetch("mpp", "api", "projects", "demo", "env")).body)
    assert env["exists"] is False and env["kernel"] == "mpp-demo"
    from tornado.httpclient import HTTPClientError

    with pytest.raises(HTTPClientError) as err:
        await jp_fetch(
            "mpp",
            "api",
            "projects",
            "demo",
            "env",
            method="POST",
            body=json.dumps(
                {"op": "install", "packages": [{"name": "x", "version": "1"}]}
            ),
        )
    assert err.value.code == 400
    with pytest.raises(HTTPClientError) as err:
        await jp_fetch("mpp", "api", "platform", "materials/")  # not connected
    assert err.value.code == 503
    with pytest.raises(HTTPClientError) as err:
        await jp_fetch("mpp", "api", "platform", "admin/users/")  # never forwarded
    assert err.value.code == 404
    with pytest.raises(HTTPClientError) as err:
        # index unreachable
        await jp_fetch("mpp", "api", "packages", "search", params={"q": "six"})
    assert err.value.code == 503
    jobs = json.loads((await jp_fetch("mpp", "api", "hpc", "jobs")).body)
    assert "available" in jobs


async def test_platform_client_refuses_unlisted_paths():
    client = PlatformClient("http://platform/api/v1", "tok")
    with pytest.raises(PlatformError) as err:
        await client.request("GET", "auth/me/")
    assert err.value.status == 404


def test_server_config_keeps_installs_on_the_private_index():
    """JupyterLab's own Extension Manager must not search or install from public
    pypi.org."""
    from traitlets.config import Config

    c = Config()
    source = (ROOT / "jupyter" / "config" / "jupyter_server_config.py").read_text(
        encoding="utf-8"
    )
    exec(compile(source, "jupyter_server_config.py", "exec"), {"get_config": lambda: c})
    assert c.LabApp.extension_manager == "readonly"
