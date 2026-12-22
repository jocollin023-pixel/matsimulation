#!/usr/bin/env python3
"""Build a local stand-in for the site's private PyPI from the downloaded wheel bundles.

The real server keeps one directory per package (several ``.whl``/``.tar.gz`` versions
each) and is served with ``python -m http.server``. This builds the same shape in
``requirements/virtual-pypi/`` from ``requirements/wheels/{linux,_built}``
(scripts/deploy/download_wheels.py), so the PEP 503 index generator
(jupyter/pypi_index/mpp_simple_index.py) and pip can be tested end to end without the
cluster.

    python hpc/dev/build_virtual_pypi.py                 # build (hard links: no extra
                                                         disk space)
    python hpc/dev/build_virtual_pypi.py --no-extra      # only the bundles (no download
                                                         of sdists/old versions)
    python jupyter/pypi_index/mpp_simple_index.py --root requirements/virtual-pypi
    python -m http.server 8765 --bind 127.0.0.1 --directory requirements/virtual-pypi
    pip install --index-url http://127.0.0.1:8765/simple/ <package>

Directories are named after each distribution's own ``Name`` (``PyYAML``,
``ruamel.yaml``, ``Django``...), so the index's name normalization is exercised as on a
real server. ``--extra`` (the default) also downloads a few source distributions and
older versions once (internet needed) into ``requirements/wheels/_extra``, so
directories hold several versions and both file kinds. Nothing here is used in
production.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jupyter" / "pypi_index"))
from mpp_simple_index import (  # noqa: E402
    DIST_SUFFIXES,
    parse_wheel_name,
    read_metadata,
    split_sdist_name,
)

BUNDLES = ROOT / "requirements" / "wheels"
DEFAULT_OUT = ROOT / "requirements" / "virtual-pypi"
EXTRA_DIR = BUNDLES / "_extra"
# Real repositories hold several versions and source archives too.
EXTRA_SDISTS = ["bibtexparser==1.4.4", "tabulate==0.9.0", "six==1.16.0"]
EXTRA_OLD_WHEELS = ["requests==2.32.3", "idna==3.6", "packaging==24.1"]
# pip builds source-only packages, so their build backends must be on the index too (the
# real index needs the same; the assessment of the PyPI host checks for them).
BUILD_BACKENDS = ["setuptools", "setuptools_scm", "wheel", "flit_core", "hatchling", "pdm-backend", "poetry-core"]


def distribution_name(path: Path) -> str:
    """The project's own spelling (METADATA Name), falling back to the file name."""
    kind = "wheel" if path.name.endswith(".whl") else "sdist"
    try:
        name = read_metadata(path, kind)["name"]
        if name:
            return name.strip()
    except Exception:  # noqa: BLE001 - fall back to the file name
        pass
    parsed = parse_wheel_name(path.name) if kind == "wheel" else split_sdist_name(path.name)
    return parsed[0] if parsed else path.name.split("-")[0]


def link_or_copy(source: Path, target: Path) -> str:
    if target.exists():
        if target.stat().st_size == source.stat().st_size:
            return "kept"
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
        return "linked"
    except OSError:
        shutil.copy2(source, target)
        return "copied"


def download_extras() -> None:
    EXTRA_DIR.mkdir(parents=True, exist_ok=True)
    base = [sys.executable, "-m", "pip", "download", "--disable-pip-version-check", "-d", str(EXTRA_DIR)]
    pip = [*base, "--no-deps"]
    for spec in EXTRA_SDISTS:
        subprocess.run([*pip, "--no-binary", ":all:", spec], check=True, capture_output=True)
    # build backends with their own dependencies (setuptools_scm needs vcs-versioning,
    # ...)
    subprocess.run([*base, "--only-binary", ":all:", *BUILD_BACKENDS], check=True, capture_output=True)
    for spec in EXTRA_OLD_WHEELS:
        subprocess.run([*pip, "--only-binary", ":all:", spec], check=True, capture_output=True)


def build(out: Path, *, extra: bool, clean: bool) -> dict:
    # windows: older two-folder layout
    sources = [BUNDLES / name for name in ("linux", "windows", "_built")]
    if extra:
        download_extras()
        sources.append(EXTRA_DIR)
    available = [s for s in sources if s.is_dir()]
    if not any(s.name in ("linux", "windows") for s in available):
        raise SystemExit("No wheel bundles found: run scripts/deploy/download_wheels.py first.")
    if clean and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    counts = {"linked": 0, "copied": 0, "kept": 0}
    projects = set()
    for source in available:
        for path in sorted(source.iterdir()):
            if not path.is_file() or not path.name.lower().endswith(DIST_SUFFIXES):
                continue
            name = distribution_name(path)
            projects.add(name)
            counts[link_or_copy(path, out / name / path.name)] += 1
    return {"projects": len(projects), "sources": [s.name for s in available], **counts}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--no-extra", dest="extra", action="store_false",
                        help="do not download extra sdists/old versions")
    parser.add_argument("--clean", action="store_true", help="remove the output directory first")
    args = parser.parse_args()
    summary = build(args.out.resolve(), extra=args.extra, clean=args.clean)
    print(f"virtual PyPI in {args.out}: {summary['projects']} package directories from {', '.join(summary['sources'])} "
          f"({summary['linked']} linked, {summary['copied']} copied, {summary['kept']} unchanged)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
