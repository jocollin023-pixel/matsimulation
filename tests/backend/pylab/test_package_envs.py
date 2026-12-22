"""The Package Manager's environment and index modules (backend/engines/jupyter/envs.py
and package_index.py), without a network: the private PyPI's feed is faked.

The end-to-end test that builds a real environment is in test_packages.py.
"""

import json

import pytest

from backend.engines.jupyter.envs import (
    EnvBusy,
    EnvError,
    ProjectEnv,
    estimate_progress,
)
from backend.engines.jupyter.package_index import (
    PackageIndex,
    pip_config_text,
    pip_environment,
)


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
    (tmp_path / "p").mkdir()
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


def test_pip_points_at_the_private_index():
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
