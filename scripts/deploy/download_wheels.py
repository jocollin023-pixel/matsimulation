"""Download every pinned package as wheels, for offline installs on Linux and on
Windows.

    python scripts/deploy/download_wheels.py            # both platforms
    python scripts/deploy/download_wheels.py linux      # one platform

Writes both platforms into one folder, ``requirements/wheels/linux/`` (see
requirements/wheels/README.md): pure-Python wheels are shared, and each compiled package
has its manylinux and its win_amd64 wheel side by side, so pip picks the right one on
each machine. Contents per platform:

* linux   - head node and HPC workers (x86_64, glibc >= 2.28: RHEL/Rocky 8+, Ubuntu
  20.04+): backend.lock, frontend.lock, worker.txt, dev.txt, jupyter-singleuser.txt,
  jupyter-hub.txt, plus gunicorn (the Linux WSGI server, not in the Windows-made locks)
* windows - Windows backend/frontend (win_amd64): backend.lock, frontend.lock, dev.txt,
  jupyter-singleuser.txt, jupyter-hub.txt, plus waitress

mpp-jupyterlab and mpp-jupyterhub are this repository's own packages: pip takes them
from the bundle folder (the committed copies) or from requirements/wheels/_built after a
rebuild (docs/project overview/jupyterlab-extensions.md, jupyter/hub/README.md).

All for CPython 3.12 (the version of the environments and the cluster). Packages
published only as source are built here once as wheels (pure-Python ones work on every
platform) and offered to pip with --find-links; a source-only package with compiled code
is reported, because a Linux build cannot be made on Windows (and the other way round).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQ = ROOT / "requirements"
OUT = REQ / "wheels"
BUNDLE = OUT / "linux"  # one folder for both platforms (the name predates the merge)
BUILT = OUT / "_built"  # wheels built here from source-only packages
PYTHON = ("--python-version", "3.12", "--implementation", "cp", "--abi", "cp312")
# pip download judges markers by the machine it runs on; evaluate them for the target
MARKER_ENV = {
    "linux": {
        "sys_platform": "linux",
        "platform_system": "Linux",
        "os_name": "posix",
        "platform_machine": "x86_64",
    },
    "windows": {
        "sys_platform": "win32",
        "platform_system": "Windows",
        "os_name": "nt",
        "platform_machine": "AMD64",
    },
}
PLATFORMS = {
    # glibc 2.28 at most: RHEL/Rocky 8 (common on HPC clusters, where the workers run),
    # Ubuntu 20.04+
    "linux": {
        "tags": [
            "manylinux_2_28_x86_64",
            "manylinux_2_27_x86_64",
            "manylinux_2_24_x86_64",
            "manylinux_2_17_x86_64",
            "manylinux2014_x86_64",
            "manylinux2010_x86_64",
            "manylinux1_x86_64",
            "linux_x86_64",
        ],
        "files": [
            "backend.lock",
            "frontend.lock",
            "worker.txt",
            "dev.txt",
            "jupyter-singleuser.txt",
            "jupyter-hub.txt",
        ],
        "extra": ["gunicorn>=23"],
    },
    "windows": {
        "tags": ["win_amd64"],
        "files": [
            "backend.lock",
            "frontend.lock",
            "dev.txt",
            "jupyter-singleuser.txt",
            "jupyter-hub.txt",
        ],
        "extra": ["waitress>=3"],
    },
}
MISSING = re.compile(
    r"No matching distribution found for ([A-Za-z0-9_.\-\[\]]+==[^\s;]+)"
)


def _pip(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pip", "--disable-pip-version-check", *args],
        capture_output=True,
        text=True,
    )


def _build(requirement: str) -> Path:
    """A wheel built from the package's source distribution (no dependencies; those
    come from pip)."""
    BUILT.mkdir(parents=True, exist_ok=True)
    result = _pip(
        "wheel", "--no-deps", "--no-binary", ":all:", "-w", str(BUILT), requirement
    )
    if result.returncode:
        raise SystemExit(
            "Could not build"
            f" {requirement}:\n{result.stdout[-2000:]}{result.stderr[-2000:]}"
        )
    name = re.split(r"[=<>\[]", requirement)[0].lower().replace("-", "_")
    wheel = max(
        (w for w in BUILT.glob("*.whl") if w.name.lower().startswith(name)),
        key=lambda w: w.stat().st_mtime,
    )
    if not wheel.name.endswith("-none-any.whl"):
        raise SystemExit(
            f"{requirement} has no wheel on PyPI and contains compiled code"
            f" ({wheel.name}); build it on the target platform and put the wheel into"
            " requirements/wheels/linux/."
        )
    return wheel


def requirements_for(platform: str) -> Path:
    """The platform's requirement files merged into one, with environment markers
    evaluated for it."""
    from packaging.markers import Marker

    env = {
        "python_version": "3.12",
        "python_full_version": "3.12.0",
        "implementation_name": "cpython",
        "platform_python_implementation": "CPython",
        **MARKER_ENV[platform],
    }
    lines = []
    for name in PLATFORMS[platform]["files"]:
        for raw in (REQ / name).read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            requirement, _, marker = line.partition(";")
            if marker.strip() and not Marker(marker.strip()).evaluate(env):
                continue  # e.g. pywinpty (win32 only) for Linux
            lines.append(requirement.strip())
    lines += PLATFORMS[platform]["extra"]
    path = OUT / f"_{platform}-requirements.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _fetch(platform: str, requirements: list[str], dest: Path) -> None:
    """pip download without dependencies (see download()); source-only packages are
    built first."""
    args = [
        "download",
        "--no-deps",
        "--only-binary=:all:",
        *PYTHON,
        "--find-links",
        str(BUILT),
        "--find-links",
        str(dest),
        "-d",
        str(dest),
    ]
    for tag in PLATFORMS[platform]["tags"] + ["any"]:
        args += ["--platform", tag]
    listing = OUT / f"_{platform}-batch.txt"
    listing.write_text("\n".join(requirements) + "\n", encoding="utf-8")
    for _ in range(30):  # one source-only package per round
        result = _pip(*args, "-r", str(listing))
        with open(OUT / f"{platform}-download.log", "a", encoding="utf-8") as log:
            log.write(result.stdout + result.stderr)
        if result.returncode == 0:
            break
        missing = MISSING.search(result.stdout + result.stderr)
        if not missing:
            raise SystemExit(
                f"pip download failed for {platform}; see"
                f" {OUT / (platform + '-download.log')}"
            )
        print(
            f"[{platform}] {missing.group(1)} is published only as source: building a"
            " wheel"
        )
        _build(missing.group(1))
    else:
        raise SystemExit("Too many source-only packages.")
    # the pure-Python wheels built here belong to the bundle
    for wheel in BUILT.glob("*-none-any.whl"):
        shutil.copy2(wheel, dest / wheel.name)


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def wheel_fits(filename: str, platform: str) -> bool:
    """Whether a wheel (by its file name tags) installs on the platform: pure-Python
    or built for it."""
    tags = filename[: -len(".whl")].split("-")[-1].split(".")
    return any(t == "any" or t in PLATFORMS[platform]["tags"] for t in tags)


def _wheel_requirements(wheel: Path) -> tuple[str, list[str]]:
    """(distribution name, its Requires-Dist lines) from a wheel's METADATA."""
    import zipfile
    from email.parser import Parser

    with zipfile.ZipFile(wheel) as zf:
        meta = next(n for n in zf.namelist() if n.endswith(".dist-info/METADATA"))
        msg = Parser().parsestr(zf.read(meta).decode("utf-8", errors="replace"))
    return msg["Name"], msg.get_all("Requires-Dist") or []


def download(platform: str) -> None:
    """Pinned packages exactly as pinned, then every dependency the target platform
    needs.

    pip resolves environment markers for the machine it runs on, even with --platform,
    so it would drop Linux-only dependencies (pexpect, ptyprocess...) on Windows and ask
    for Windows-only ones on Linux. Instead, the pins are fetched without dependencies
    and the dependency closure is completed here, with markers evaluated for the target
    platform.
    """
    # (imported for clarity: used via Requirement)
    from packaging.requirements import Requirement

    dest = BUNDLE
    dest.mkdir(parents=True, exist_ok=True)
    (OUT / f"{platform}-download.log").write_text("", encoding="utf-8")
    pins = [
        line
        for line in requirements_for(platform).read_text(encoding="utf-8").splitlines()
        if line
    ]
    _fetch(platform, pins, dest)
    env = {
        "python_version": "3.12",
        "python_full_version": "3.12.0",
        "implementation_name": "cpython",
        "platform_python_implementation": "CPython",
        **MARKER_ENV[platform],
    }
    extras: dict[str, set[str]] = {}
    for pin in pins:
        req = Requirement(pin)
        extras.setdefault(_norm(req.name), set()).update(req.extras)
    for _round in range(20):
        present, missing = {}, {}
        for wheel in dest.glob("*.whl"):
            # the other platform's build does not count
            if not wheel_fits(wheel.name, platform):
                continue
            name, requires = _wheel_requirements(wheel)
            present[_norm(name)] = requires
        for name, requires in present.items():
            for line in requires:
                req = Requirement(line)
                wanted = {""} | extras.get(name, set())
                if req.marker and not any(
                    req.marker.evaluate({**env, "extra": e}) for e in wanted
                ):
                    continue
                dep = _norm(req.name)
                if req.extras:
                    extras.setdefault(dep, set()).update(req.extras)
                if dep not in present and dep not in missing:
                    missing[dep] = f"{req.name}{req.specifier}"
        if not missing:
            break
        print(
            f"[{platform}] adding {len(missing)} dependencies:"
            f" {', '.join(sorted(missing))}"
        )
        _fetch(platform, sorted(missing.values()), dest)
    else:
        raise SystemExit("The dependency closure did not settle.")
    wheels = sorted(w for w in dest.glob("*.whl") if wheel_fits(w.name, platform))
    size = sum(w.stat().st_size for w in wheels) / 1024 / 1024
    print(
        f"[{platform}] {len(wheels)} wheels ({size:.0f} MB) for {platform} in"
        f" {dest.relative_to(ROOT)}"
    )


if __name__ == "__main__":
    for name in sys.argv[1:] or list(PLATFORMS):
        download(name)
