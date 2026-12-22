"""Every pinned package resolves through the virtual PyPI's generated index
(hpc/dev/build_virtual_pypi.py).

Skipped unless the mirror and its index exist:
    python hpc/dev/build_virtual_pypi.py
    python jupyter/pypi_index/mpp_simple_index.py --root requirements/virtual-pypi
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIRROR = ROOT / "requirements" / "virtual-pypi"
FEED = MIRROR / "simple" / "packages.json"
PIN_FILES = ["backend.lock", "frontend.lock", "worker.txt"]

pytestmark = [
    pytest.mark.virtualpypi,
    pytest.mark.skipif(
        not FEED.is_file(), reason="virtual PyPI not built (see module docstring)"
    ),
]


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pins(filename: str):
    for raw in (
        (ROOT / "requirements" / filename).read_text(encoding="utf-8").splitlines()
    ):
        line = raw.split("#", 1)[0].split(";", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            yield normalize(re.sub(r"\[.*\]", "", name)), version.strip()


@pytest.fixture(scope="module")
def feed():
    data = json.loads(FEED.read_text(encoding="utf-8"))
    return {p["normalized"]: p for p in data["projects"]}


@pytest.mark.parametrize("filename", PIN_FILES)
def test_every_pin_is_on_the_index(feed, filename):
    missing = [
        f"{name}=={version}"
        for name, version in pins(filename)
        if name not in feed or version not in feed[name]["versions"]
    ]
    assert not missing, f"{filename}: not on the index: {missing}"


def test_linux_and_windows_wheels_for_compiled_packages(feed):
    tags = {
        t
        for f in feed["numpy"]["versions"][
            next(iter(sorted(feed["numpy"]["versions"])))
        ]
        for t in f["wheel_tags"]
    }
    assert any("manylinux" in t for t in tags) and any("win_amd64" in t for t in tags)


def test_index_is_current():
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "jupyter" / "pypi_index" / "mpp_simple_index.py"),
            "--root",
            str(MIRROR),
            "--check",
            "--quiet",
        ],
        capture_output=True,
        text=True,
    )
    assert (
        result.returncode == 0
    ), "index is stale: rerun mpp_simple_index.py --root requirements/virtual-pypi"
