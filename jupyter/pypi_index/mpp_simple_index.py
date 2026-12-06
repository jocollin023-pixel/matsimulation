#!/usr/bin/env python3
"""Generate a PEP 503 "simple" package index for a package directory served by ``python -m http.server``.

The private PyPI this is written for keeps one directory per package under its document root, each holding
several ``.whl`` and ``.tar.gz`` versions, and is served by Python's built-in HTTP server. That server sends
``<dir>/index.html`` when a directory URL is requested, so a PEP 503 index can be added **without touching the
server**: this script writes static pages under ``<root>/simple/`` whose links point back to the existing
files. Package files are only ever read (never copied, moved, renamed or modified), and the existing
directory listings keep working for anyone using ``--find-links``.

    python3 mpp_simple_index.py --root /srv/pypi --dry-run     # show what would change, write nothing
    python3 mpp_simple_index.py --root /srv/pypi               # build or update <root>/simple/
    python3 mpp_simple_index.py --root /srv/pypi --check       # exit 0 up to date, 1 stale, 2 error
    pip install --index-url http://<host>:<port>/simple/ --trusted-host <host> <package>

Written into the document root: ``simple/`` (the index; with ``--mode symlink-swap`` a symbolic link to the
current build) and ``.mpp-simple/`` (builds, cache, lock). Pages carry ``#sha256=`` fragments, which pip
verifies, and ``data-requires-python`` from the package metadata, which pip uses to choose versions.
``simple/packages.json`` lists every project, version and file for tools such as the JupyterLab Package
Manager. ``--json`` also writes PEP 691 JSON pages (``index.json``); http.server cannot negotiate content
types, so pip keeps using the HTML pages.

Standard library only (Python 3.8+), so it runs with the server host's own ``python3``; ``packaging`` is used
for version ordering when it is installed.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import tarfile
import time
import zipfile
from dataclasses import dataclass, field
from email.parser import HeaderParser
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

GENERATOR = "mpp-simple-index/1.0"
DIST_SUFFIXES = (".whl", ".tar.gz", ".zip", ".tar.bz2", ".tgz")
IGNORED_SUFFIXES = (".egg", ".exe", ".msi", ".rpm", ".deb")
STATE_DIR = ".mpp-simple"            # builds, cache and lock (inside the document root, not served as index)
MAX_METADATA_BYTES = 1024 * 1024
NAME_RE = re.compile(r"^([A-Z0-9]|[A-Z0-9][A-Z0-9._-]*[A-Z0-9])$", re.IGNORECASE)
VERSION_RE = re.compile(  # PEP 440 (as in packaging.version.VERSION_PATTERN), case-insensitive
    r"^v?(?:(?:[0-9]+)!)?[0-9]+(?:\.[0-9]+)*(?:[-_.]?(?:a|b|c|rc|alpha|beta|pre|preview)[-_.]?[0-9]*)?"
    r"(?:-[0-9]+|[-_.]?(?:post|rev|r)[-_.]?[0-9]*)?(?:[-_.]?dev[-_.]?[0-9]*)?(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?$",
    re.IGNORECASE)

try:  # optional: proper PEP 440 ordering
    from packaging.version import InvalidVersion, Version
except ImportError:  # pragma: no cover - exercised on hosts without packaging
    Version = None
    InvalidVersion = ValueError


def normalize(name: str) -> str:
    """PEP 503 project name normalization."""
    return re.sub(r"[-_.]+", "-", name).lower()


# --- file names ---------------------------------------------------------------------------------------

@dataclass
class DistFile:
    path: Path                     # absolute
    rel: str                       # relative to the document root, with forward slashes
    filename: str
    kind: str                      # "wheel" or "sdist"
    name: str                      # project name as written in the file name (or metadata)
    version: str
    tags: List[str] = field(default_factory=list)
    size: int = 0
    mtime_ns: int = 0
    sha256: str = ""
    requires_python: Optional[str] = None
    summary: Optional[str] = None
    meta_name: Optional[str] = None


def parse_wheel_name(filename: str) -> Optional[Tuple[str, str, List[str]]]:
    """(name, version, [py-abi-platform tags]) of a wheel file name (PEP 427/491), or None."""
    parts = filename[:-4].split("-")
    if len(parts) not in (5, 6):
        return None
    name, version, pys, abis, plats = parts[0], parts[1], parts[-3], parts[-2], parts[-1]
    if not NAME_RE.match(name) or not VERSION_RE.match(version):
        return None
    tags = [f"{p}-{a}-{pl}" for p in pys.split(".") for a in abis.split(".") for pl in plats.split(".")]
    return name, version, tags


def split_sdist_name(filename: str) -> Optional[Tuple[str, str, str]]:
    """(name, version, suffix) of an sdist file name; the version is what follows the last '-'."""
    for suffix in (".tar.gz", ".tar.bz2", ".tgz", ".zip"):
        if filename.lower().endswith(suffix):
            stem = filename[: -len(suffix)]
            if "-" not in stem:
                return None
            name, version = stem.rsplit("-", 1)
            return name, version, suffix
    return None


# --- metadata ---------------------------------------------------------------------------------------------

def _headers(raw: bytes) -> Dict[str, Optional[str]]:
    msg = HeaderParser().parsestr(raw.decode("utf-8", errors="replace"))
    return {"name": msg.get("Name"), "version": msg.get("Version"), "summary": msg.get("Summary"),
            "requires_python": msg.get("Requires-Python")}


def read_metadata(path: Path, kind: str) -> Dict[str, Optional[str]]:
    """Name/Version/Summary/Requires-Python from a wheel's METADATA or an sdist's PKG-INFO.

    Only that one member is read (size-capped); nothing is extracted to disk.
    """
    lower = path.name.lower()
    if kind == "wheel" or lower.endswith(".zip"):
        with zipfile.ZipFile(path) as zf:
            wanted = None
            for info in zf.infolist():
                parts = info.filename.split("/")
                if kind == "wheel" and len(parts) == 2 and parts[0].endswith(".dist-info") and parts[1] == "METADATA":
                    wanted = info
                    break
                if kind == "sdist" and len(parts) == 2 and parts[1] == "PKG-INFO":
                    wanted = info
                    break
            if wanted is None:
                raise ValueError("no METADATA/PKG-INFO in the archive")
            if wanted.file_size > MAX_METADATA_BYTES:
                raise ValueError("metadata file too large")
            return _headers(zf.read(wanted))
    with tarfile.open(path, "r:*") as tf:
        for member in tf:
            parts = member.name.split("/")
            if len(parts) == 2 and parts[1] == "PKG-INFO" and member.isfile():
                if member.size > MAX_METADATA_BYTES:
                    raise ValueError("metadata file too large")
                handle = tf.extractfile(member)
                if handle is None:
                    break
                return _headers(handle.read(MAX_METADATA_BYTES))
    raise ValueError("no PKG-INFO in the archive")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- scanning ----------------------------------------------------------------------------------------------

@dataclass
class Report:
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def warn(self, text: str) -> None:
        self.warnings.append(text)

    def error(self, text: str) -> None:
        self.errors.append(text)


def fingerprint(root: Path, index_dir: str, exclude: Iterable[str] = ()) -> Dict[str, Tuple[int, int]]:
    """(size, mtime_ns) of every file in the package directories (to prove nothing was touched)."""
    prints = {}
    for directory in _package_dirs(root, index_dir, exclude):
        for entry in sorted(directory.iterdir()):
            if entry.is_file():
                st = entry.stat()
                prints[entry.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return prints


def _package_dirs(root: Path, index_dir: str, exclude: Iterable[str]) -> List[Path]:
    """First-level package directories (the index, our state and hidden directories excluded)."""
    skip = {index_dir, STATE_DIR, *exclude}
    dirs = []
    for entry in sorted(root.iterdir()):
        if entry.name in skip or entry.name.startswith("."):
            continue
        if entry.is_dir():
            dirs.append(entry)
    return dirs


def scan(root: Path, index_dir: str, cache: Dict[str, dict], report: Report, *, exclude: Iterable[str] = (),
         strict: bool = False) -> Dict[str, List[DistFile]]:
    """All distributions under ``root``, grouped by normalized project name."""
    projects: Dict[str, List[DistFile]] = {}
    seen_files: Dict[str, str] = {}
    dir_names: Dict[str, List[str]] = {}
    for top in [p for p in sorted(root.iterdir()) if p.is_file()]:
        if top.name.lower().endswith(DIST_SUFFIXES):
            report.warn(f"{top.name}: distribution in the document root, not in a package directory (not indexed)")
    for directory in _package_dirs(root, index_dir, exclude):
        dir_names.setdefault(normalize(directory.name), []).append(directory.name)
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if not entry.is_file():
                continue
            lower = entry.name.lower()
            if lower.endswith(IGNORED_SUFFIXES):
                report.warn(f"{directory.name}/{entry.name}: {lower.rsplit('.', 1)[-1]} files are not indexed")
                continue
            if not lower.endswith(DIST_SUFFIXES):
                continue
            dist = _describe(root, entry, cache, report, strict)
            if dist is None:
                continue
            if entry.name in seen_files:
                text = f"{entry.name} is in both {seen_files[entry.name]} and {directory.name}; keeping the first"
                (report.error if strict else report.warn)(text)
                continue
            seen_files[entry.name] = directory.name
            project = normalize(dist.name)
            if project != normalize(directory.name):
                report.warn(f"{directory.name}/{entry.name}: belongs to project '{dist.name}', indexed under "
                            f"'{project}'")
            projects.setdefault(project, []).append(dist)
    for norm, names in dir_names.items():
        if len(names) > 1:
            report.warn(f"directories {', '.join(sorted(names))} are the same project '{norm}'; merged")
    return projects


def _describe(root: Path, path: Path, cache: Dict[str, dict], report: Report, strict: bool) -> Optional[DistFile]:
    rel = path.relative_to(root).as_posix()
    st = path.stat()
    if path.name.lower().endswith(".whl"):
        parsed = parse_wheel_name(path.name)
        if parsed is None:
            (report.error if strict else report.warn)(f"{rel}: not a valid wheel file name (not indexed)")
            return None
        dist = DistFile(path, rel, path.name, "wheel", parsed[0], parsed[1], parsed[2])
    else:
        parsed_sdist = split_sdist_name(path.name)
        if parsed_sdist is None:
            (report.error if strict else report.warn)(f"{rel}: cannot read a name and version (not indexed)")
            return None
        dist = DistFile(path, rel, path.name, "sdist", parsed_sdist[0], parsed_sdist[1])
    dist.size, dist.mtime_ns = st.st_size, st.st_mtime_ns
    key = f"{rel}|{dist.size}|{dist.mtime_ns}"
    cached = cache.get(key)
    if cached:
        dist.sha256 = cached["sha256"]
        dist.requires_python, dist.summary, dist.meta_name = (cached.get("requires_python"), cached.get("summary"),
                                                               cached.get("meta_name"))
        meta_version, meta_error = cached.get("meta_version"), cached.get("meta_error")
    else:
        dist.sha256 = sha256_of(path)
        meta_version = meta_error = None
        try:
            meta = read_metadata(path, dist.kind)
            dist.requires_python, dist.summary = meta["requires_python"], meta["summary"]
            dist.meta_name, meta_version = meta["name"], meta["version"]
        except Exception as exc:  # noqa: BLE001 - corrupt or unusual archives are reported, not fatal
            meta_error = str(exc)[:200]
        cache[key] = {"sha256": dist.sha256, "requires_python": dist.requires_python, "summary": dist.summary,
                      "meta_name": dist.meta_name, "meta_version": meta_version, "meta_error": meta_error}
    if meta_error:                      # reported on every run, also when the result comes from the cache
        (report.error if strict else report.warn)(f"{rel}: metadata unreadable ({meta_error}); listed without it")
    if dist.kind == "sdist" and (not VERSION_RE.match(dist.version) or not NAME_RE.match(dist.name)):
        # The file name does not split into name + PEP 440 version (e.g. "foo-1.0-beta.tar.gz"): use PKG-INFO.
        if dist.meta_name and meta_version and VERSION_RE.match(meta_version) and NAME_RE.match(dist.meta_name):
            report.warn(f"{rel}: name/version taken from PKG-INFO ({dist.meta_name} {meta_version})")
            dist.name, dist.version = dist.meta_name, meta_version
        else:
            (report.error if strict else report.warn)(f"{rel}: version '{dist.version}' is not PEP 440 (not indexed)")
            return None
    return dist


# --- rendering ---------------------------------------------------------------------------------------------

def _version_key(version: str):
    if Version is not None:
        try:
            return (0, Version(version))
        except InvalidVersion:
            pass
    return (1, tuple(int(p) if p.isdigit() else p for p in re.split(r"[.+-]", version)))


def _sort_files(files: List[DistFile]) -> List[DistFile]:
    def key(f: DistFile):
        k = _version_key(f.version)
        return (k[0], k[1], f.filename) if k[0] == 0 else (1, str(k[1]), f.filename)
    try:
        return sorted(files, key=key)
    except TypeError:  # mixed version kinds: fall back to file names
        return sorted(files, key=lambda f: f.filename)


def _href(rel: str, depth: int) -> str:
    return "../" * depth + "/".join(quote(part, safe="") for part in rel.split("/"))


def _display_name(files: List[DistFile]) -> str:
    for f in reversed(files):
        if f.meta_name:
            return f.meta_name
    return files[-1].name


PAGE_HEAD = ('<!DOCTYPE html>\n<html>\n<head>\n<meta name="pypi:repository-version" content="1.0">\n'
             '<meta name="generator" content="' + GENERATOR + '">\n<title>{title}</title>\n</head>\n<body>\n'
             '<h1>{title}</h1>\n')
PAGE_TAIL = "</body>\n</html>\n"


def render(projects: Dict[str, List[DistFile]], *, pep691: bool = False) -> Dict[str, bytes]:
    """Every file of the index, relative to the index directory, as bytes."""
    out: Dict[str, bytes] = {}
    links, feed = [], []
    for norm in sorted(projects):
        files = _sort_files(projects[norm])
        display = _display_name(files)
        rows, json_files, versions = [], [], {}
        for f in files:
            url = _href(f.rel, 2) + f"#sha256={f.sha256}"
            attr = f' data-requires-python="{html.escape(f.requires_python, quote=True)}"' if f.requires_python else ""
            rows.append(f'<a href="{html.escape(url, quote=True)}"{attr}>{html.escape(f.filename)}</a><br>')
            entry = {"filename": f.filename, "url": _href(f.rel, 2), "hashes": {"sha256": f.sha256},
                     "requires-python": f.requires_python, "size": f.size}
            json_files.append(entry)
            versions.setdefault(f.version, []).append({
                "filename": f.filename, "url": "/" + "/".join(quote(p, safe="") for p in f.rel.split("/")),
                "sha256": f.sha256, "requires_python": f.requires_python, "packagetype":
                    "bdist_wheel" if f.kind == "wheel" else "sdist", "wheel_tags": f.tags, "size": f.size})
        title = f"Links for {html.escape(display)}"
        out[f"{norm}/index.html"] = (PAGE_HEAD.format(title=title) + "\n".join(rows) + "\n" + PAGE_TAIL).encode()
        if pep691:
            out[f"{norm}/index.json"] = json.dumps({"meta": {"api-version": "1.0"}, "name": norm,
                                                    "files": json_files}, indent=1).encode()
        links.append(f'<a href="{quote(norm)}/">{html.escape(display)}</a><br>')
        summary = next((f.summary for f in reversed(files) if f.summary), None)
        feed.append({"name": display, "normalized": norm, "summary": summary,
                     "latest": files[-1].version if files else None, "versions": versions})
    out["index.html"] = (PAGE_HEAD.format(title="Simple index") + "\n".join(links) + "\n" + PAGE_TAIL).encode()
    if pep691:
        out["index.json"] = json.dumps({"meta": {"api-version": "1.0"},
                                        "projects": [{"name": p["name"]} for p in feed]}, indent=1).encode()
    out["packages.json"] = json.dumps({"generator": GENERATOR, "projects": feed}, indent=1, sort_keys=False).encode()
    return out


# --- writing ------------------------------------------------------------------------------------------------

def read_tree(directory: Path) -> Dict[str, bytes]:
    if not directory.exists():
        return {}
    files = {}
    for path in directory.rglob("*"):
        if path.is_file() and not path.name.startswith("."):
            files[path.relative_to(directory).as_posix()] = path.read_bytes()
    return files


def diff(old: Dict[str, bytes], new: Dict[str, bytes]) -> Dict[str, List[str]]:
    return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
            "changed": sorted(k for k in set(old) & set(new) if old[k] != new[k])}


class Lock:
    """One generator run at a time (flock on POSIX, msvcrt on Windows)."""

    def __init__(self, path: Path):
        self.path = path
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            raise SystemExit("Another index generation is running (lock held); try again later.") from None
        return self

    def __exit__(self, *exc):
        self.handle.close()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-mpp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _owned_by_us(index: Path) -> bool:
    return (index / ".mpp-index").is_file() or not index.exists()


def write_in_place(index: Path, files: Dict[str, bytes]) -> None:
    """Replace changed pages one by one (each atomically) and drop pages of vanished projects."""
    index.mkdir(parents=True, exist_ok=True)
    current = read_tree(index)
    for rel, data in files.items():
        if current.get(rel) != data:
            _atomic_write(index / rel, data)
    for rel in set(current) - set(files):
        (index / rel).unlink()
        parent = (index / rel).parent
        if parent != index and not any(parent.iterdir()):
            parent.rmdir()
    _atomic_write(index / ".mpp-index", f"{GENERATOR}\n".encode())


def write_symlink_swap(root: Path, index: Path, files: Dict[str, bytes], keep: int) -> None:
    """Build the whole index in a new directory, then point ``index`` at it with one atomic rename."""
    builds = root / STATE_DIR / "builds"
    build = builds / f"{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}"
    for rel, data in files.items():
        target = build / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (build / ".mpp-index").write_text(f"{GENERATOR}\n")
    if index.exists() and not index.is_symlink():      # a previous in-place index of ours: move it aside
        shutil.move(str(index), str(builds / f"in-place-{int(time.time())}"))
    tmp_link = root / f".{index.name}.tmp-mpp"
    if tmp_link.is_symlink() or tmp_link.exists():
        tmp_link.unlink()
    os.symlink(os.path.relpath(build, root), tmp_link, target_is_directory=True)
    os.replace(tmp_link, index)
    old = sorted((p for p in builds.iterdir() if p.is_dir() and p.resolve() != build.resolve()),
                 key=lambda p: p.stat().st_mtime)
    for stale in old[: max(0, len(old) - (keep - 1))]:
        shutil.rmtree(stale, ignore_errors=True)


# --- main -------------------------------------------------------------------------------------------------

def load_cache(path: Path) -> Dict[str, dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def build(root: Path, index_dir: str = "simple", *, exclude: Iterable[str] = (), strict: bool = False,
          pep691: bool = False, cache: Optional[Dict[str, dict]] = None) -> Tuple[Dict[str, bytes], Report]:
    report = Report()
    index = root / index_dir
    if index.exists() and not index.is_symlink() and not _owned_by_us(index):
        report.error(f"'{index_dir}' exists in the document root and was not made by this tool "
                     f"(a package called '{index_dir}'?); choose another --index-dir")
        return {}, report
    projects = scan(root, index_dir, cache if cache is not None else {}, report, exclude=exclude, strict=strict)
    return render(projects, pep691=pep691), report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", required=True, type=Path, help="document root served by http.server")
    parser.add_argument("--index-dir", default="simple", help="index directory name inside the root (default simple)")
    parser.add_argument("--exclude", action="append", default=[], help="top-level directory to skip (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="print what would change; write nothing")
    parser.add_argument("--check", action="store_true", help="exit 0 if the index is current, 1 if stale, 2 on error")
    parser.add_argument("--strict", action="store_true", help="treat problems with files as errors")
    parser.add_argument("--json", action="store_true", help="also write PEP 691 JSON pages (index.json)")
    parser.add_argument("--mode", choices=("auto", "symlink-swap", "in-place"), default="auto",
                        help="symlink-swap: atomic switch to a new build (POSIX); in-place: per-file atomic writes")
    parser.add_argument("--keep", type=int, default=3, help="builds to keep with symlink-swap (default 3)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 2
    if args.index_dir in ("", ".", "..") or "/" in args.index_dir or "\\" in args.index_dir:
        print("error: --index-dir must be a plain directory name", file=sys.stderr)
        return 2
    mode = args.mode if args.mode != "auto" else ("symlink-swap" if os.name == "posix" else "in-place")
    index = root / args.index_dir
    state = root / STATE_DIR
    cache_path = state / "cache.json"
    readonly = args.dry_run or args.check
    log = (lambda *a: None) if args.quiet else (lambda *a: print(*a))

    def run() -> int:
        cache = load_cache(cache_path)
        before = fingerprint(root, args.index_dir, args.exclude)
        files, report = build(root, args.index_dir, exclude=args.exclude, strict=args.strict, pep691=args.json,
                              cache=cache)
        for text in report.warnings:
            log(f"[WARN] {text}")
        for text in report.errors:
            print(f"[ERROR] {text}", file=sys.stderr)
        if report.errors:
            return 2
        changes = diff(read_tree(index), files)
        n_projects = sum(1 for k in files if k.endswith("/index.html"))
        changed = any(changes.values())
        if args.check:
            log(f"{'stale' if changed else 'up to date'}: {n_projects} projects "
                f"({len(changes['added'])} added, {len(changes['removed'])} removed, {len(changes['changed'])} changed)")
            return 1 if changed else 0
        if args.dry_run:
            for kind in ("added", "removed", "changed"):
                for rel in changes[kind]:
                    log(f"  {kind:8s} {args.index_dir}/{rel}")
            log(f"dry run: {n_projects} projects; {sum(len(v) for v in changes.values())} pages would change; "
                "nothing written")
            return 0
        if changed or not (index / ".mpp-index").exists():
            if mode == "symlink-swap":
                write_symlink_swap(root, index, files, max(1, args.keep))
            else:
                write_in_place(index, files)
            log(f"index updated: {n_projects} projects in {index}")
        else:
            log(f"no changes: {n_projects} projects")
        state.mkdir(parents=True, exist_ok=True)
        live = {k: v for k, v in cache.items() if (root / k.split("|", 1)[0]).exists()}
        _atomic_write(cache_path, json.dumps(live).encode())
        after = fingerprint(root, args.index_dir, args.exclude)
        if after != before:
            print("[WARN] package files changed while the index was built (an upload?); run again", file=sys.stderr)
            return 1
        return 0

    if readonly:
        return run()
    with Lock(state / "lock"):
        return run()


if __name__ == "__main__":
    sys.exit(main())
