#!/usr/bin/env python3
"""Read-only assessment of the private PyPI host (a package directory served by ``python
-m http.server``).

Copy this file together with ``mpp_simple_index.py`` (jupyter/pypi_index/) to the PyPI
host and run it as the account that runs the server:

    python3 assess_pypi_host.py                       # finds the running http.server
                                                      and its document root
    python3 assess_pypi_host.py --root /srv/pypi --json pypi.json

It reports how the server is started (command line, document root, port, systemd unit or
cron), the shape of the repository (package directories, file kinds, names that need PEP
503 normalization, files under the "wrong" directory, anything that would clash with a
generated ``simple/`` index or hide a directory listing), free space and write access
for the index, and whether the packages the Python Lab needs are already there. Nothing
is written, nothing is hashed (that is what ``mpp_simple_index.py --dry-run`` is for).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for candidate in (HERE, HERE.parents[1] / "jupyter" / "pypi_index"):
    if (candidate / "mpp_simple_index.py").is_file():
        sys.path.insert(0, str(candidate))
        break
from mpp_simple_index import (  # noqa: E402
    DIST_SUFFIXES,
    IGNORED_SUFFIXES,
    NAME_RE,
    VERSION_RE,
    normalize,
    parse_wheel_name,
    split_sdist_name,
)

WANTED = ("jupyterlab", "jupyterhub", "batchspawner", "jupyterhub-idle-culler", "ipykernel", "jupyter-server",
          "notebook", "pip", "setuptools", "wheel", "hatchling", "flit-core", "setuptools-scm")


def processes() -> list[dict[str, str]]:
    """Running ``http.server`` processes: pid, user, command line, working directory
    (Linux /proc)."""
    found = []
    proc = Path("/proc")
    if proc.is_dir():
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                args = (entry / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            argv = [a.decode(errors="replace") for a in args if a]
            if "http.server" not in argv and not any(a.endswith("SimpleHTTPServer") for a in argv):
                continue
            try:
                cwd = os.readlink(entry / "cwd")
            except OSError:
                cwd = "(not readable: another user's process)"
            try:
                uid = (entry / "status").read_text().split("Uid:")[1].split()[0]
            except (OSError, IndexError):
                uid = "?"
            found.append({"pid": entry.name, "uid": uid, "argv": argv, "cwd": cwd, **server_args(argv)})
    return found


def server_args(argv: list[str]) -> dict[str, str | None]:
    """Port, bind address and --directory from an http.server command line."""
    out: dict[str, str | None] = {"port": "8000", "bind": None, "directory": None}
    try:
        rest = argv[argv.index("http.server") + 1:]
    except ValueError:
        rest = []
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg in ("-d", "--directory") and i + 1 < len(rest):
            out["directory"] = rest[i + 1]
            i += 1
        elif arg.startswith("--directory="):
            out["directory"] = arg.split("=", 1)[1]
        elif arg in ("-b", "--bind") and i + 1 < len(rest):
            out["bind"] = rest[i + 1]
            i += 1
        elif arg.startswith("--bind="):
            out["bind"] = arg.split("=", 1)[1]
        elif arg.isdigit():
            out["port"] = arg
        i += 1
    return out


def how_started() -> dict[str, list[str]]:
    """systemd units and crontab lines that mention http.server (file names and lines
    only)."""
    units = []
    for base in (Path("/etc/systemd/system"), Path("/lib/systemd/system"), Path.home() / ".config/systemd/user"):
        if base.is_dir():
            for unit in base.glob("*.service"):
                try:
                    if "http.server" in unit.read_text(errors="replace"):
                        units.append(str(unit))
                except OSError:
                    pass
    cron = []
    if shutil.which("crontab"):
        res = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
        cron = [l for l in res.stdout.splitlines() if "http.server" in l]
    return {"systemd_units": units, "crontab": cron}


def inspect_root(root: Path, index_dir: str = "simple") -> dict[str, object]:
    report: dict[str, object] = {"root": str(root)}
    dirs, files_by_kind, issues = [], {"wheel": 0, "sdist": 0, "other": 0, "ignored": 0}, []
    normalized: dict[str, list[str]] = {}
    versions: dict[str, set] = {}
    total = 0
    for entry in sorted(root.iterdir()):
        if entry.is_file():
            if entry.name == "index.html":
                issues.append("index.html in the document root: it replaces the root directory listing")
            elif entry.name.lower().endswith(DIST_SUFFIXES):
                issues.append(f"{entry.name}: distribution in the root, not in a package directory")
            continue
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        if entry.name == index_dir:
            marker = (entry / ".mpp-index").exists()
            report["index_dir"] = "made by mpp_simple_index" if marker else "EXISTS and was not made by the generator"
            if not marker:
                issues.append(f"a '{index_dir}' directory exists: use --index-dir with another name")
            continue
        dirs.append(entry.name)
        normalized.setdefault(normalize(entry.name), []).append(entry.name)
        if entry.is_symlink():
            issues.append(f"{entry.name}: symbolic link")
        if not os.access(entry, os.R_OK | os.X_OK):
            issues.append(f"{entry.name}: not readable by this account")
            continue
        for f in sorted(entry.iterdir()):
            if not f.is_file():
                continue
            lower = f.name.lower()
            if f.name == "index.html":
                issues.append(f"{entry.name}/index.html: hides this directory's listing from --find-links users")
                continue
            try:
                total += f.stat().st_size
            except OSError:
                issues.append(f"{entry.name}/{f.name}: unreadable")
                continue
            if lower.endswith(IGNORED_SUFFIXES):
                files_by_kind["ignored"] += 1
                continue
            if not lower.endswith(DIST_SUFFIXES):
                files_by_kind["other"] += 1
                continue
            kind = "wheel" if lower.endswith(".whl") else "sdist"
            files_by_kind[kind] += 1
            parsed = parse_wheel_name(f.name) if kind == "wheel" else split_sdist_name(f.name)
            if not parsed:
                issues.append(f"{entry.name}/{f.name}: file name does not parse")
                continue
            name, version = parsed[0], parsed[1]
            if kind == "sdist" and (not VERSION_RE.match(version) or not NAME_RE.match(name)):
                issues.append(f"{entry.name}/{f.name}: name/version ambiguous (generator will read PKG-INFO)")
            elif normalize(name) != normalize(entry.name):
                issues.append(f"{entry.name}/{f.name}: belongs to project '{name}'")
            versions.setdefault(normalize(name), set()).add(version)
    report["package_dirs"] = len(dirs)
    report["files"] = files_by_kind
    report["size_mb"] = round(total / 1024 / 1024, 1)
    report["not_normalized_dir_names"] = sum(1 for d in dirs if d != normalize(d))
    report["colliding_dirs"] = {k: sorted(v) for k, v in normalized.items() if len(v) > 1}
    report["issues"] = issues
    report["wanted_packages"] = {w: sorted(versions.get(w, ())) for w in WANTED}
    usage = shutil.disk_usage(root)
    report["free_gb"] = round(usage.free / 1024 ** 3, 1)
    report["writable"] = os.access(root, os.W_OK)
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, help="document root (default: found from the running http.server)")
    parser.add_argument("--index-dir", default="simple")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    result: dict[str, object] = {"python": sys.version.split()[0]}
    print("Materials platform: private PyPI host assessment (read-only)")
    procs = processes()
    result["servers"] = procs
    for p in procs:
        print(f"[INFO] http.server pid {p['pid']} uid {p['uid']}: port {p['port']} bind {p['bind'] or 'all'} "
              f"directory {p['directory'] or p['cwd']}")
    if not procs:
        print("[INFO] no running http.server found in /proc (other user, container, or not Linux)")
    result["started_by"] = how_started()
    for key, value in result["started_by"].items():
        print(f"[INFO] {key}: {', '.join(value) or 'none found'}")
    root = args.root
    if root is None and procs:
        p = procs[0]
        root = Path(p["directory"]) if p["directory"] and os.path.isabs(p["directory"]) else \
            Path(p["cwd"]) / (p["directory"] or "") if not p["cwd"].startswith("(") else None
    if root is None or not root.is_dir():
        print("[WARN] document root unknown: pass --root")
    else:
        report = inspect_root(root.resolve(), args.index_dir)
        result["repository"] = report
        print(f"[INFO] root {report['root']}: {report['package_dirs']} package directories, files {report['files']}, "
              f"{report['size_mb']} MB, {report['free_gb']} GB free, writable={report['writable']}")
        print(f"[INFO] directory names needing normalization: {report['not_normalized_dir_names']}; "
              f"colliding: {report['colliding_dirs'] or 'none'}")
        if report.get("index_dir"):
            print(f"[INFO] '{args.index_dir}' directory: {report['index_dir']}")
        for issue in report["issues"][:50]:
            print(f"[WARN] {issue}")
        if len(report["issues"]) > 50:
            print(f"[WARN] ... {len(report['issues']) - 50} more (see --json)")
        present = {k: v for k, v in report["wanted_packages"].items() if v}
        missing = [k for k, v in report["wanted_packages"].items() if not v]
        print(f"[INFO] Python Lab packages present: {present or 'none'}")
        print(f"[INFO] not on the repository yet: {', '.join(missing) or 'none'}")
    if args.json:
        args.json.write_text(json.dumps(result, indent=1, default=str))
        print(f"JSON written to {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
