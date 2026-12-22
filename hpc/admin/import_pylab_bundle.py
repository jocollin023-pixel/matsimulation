#!/usr/bin/env python3
"""Import a Python Lab bundle (made by ``manage.py migrate_pylab --export``) into the
user's JupyterLab projects.

Run it **as the user** (their own Unix account), for example from a JupyterLab terminal,
or by an administrator with ``sudo -u <user>``. It never runs as root:

    python3 import_pylab_bundle.py /srv/mpp/pylab-export/alice                 # dry
    run: what would be copied
    python3 import_pylab_bundle.py /srv/mpp/pylab-export/alice --apply         # copy
    python3 import_pylab_bundle.py <bundle> --dest ~/mpp/projects --apply

* Every file's SHA-256 is checked against manifest.json, before and after copying.
* Nothing is overwritten. If ``<dest>/<project>`` exists, the project goes to
  ``<project>-migrated``, or to ``-migrated-2``, ``-3`` and so on.
* Files are created private to the user (umask 077). The bundle itself is not changed.

Standard library only (Python 3.8+).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path, PurePosixPath

FORMAT = "mpp-pylab-bundle/1"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_rel(rel: str) -> PurePosixPath:
    p = PurePosixPath(rel)
    if p.is_absolute() or any(part in ("", "..") for part in p.parts) or len(p.parts) < 3 or p.parts[0] != "projects":
        raise ValueError(f"unsafe path in manifest: {rel!r}")
    return p


def free_name(dest: Path, slug: str) -> str:
    if not (dest / slug).exists():
        return slug
    for n in range(1, 100):
        candidate = f"{slug}-migrated" if n == 1 else f"{slug}-migrated-{n}"
        if not (dest / candidate).exists():
            return candidate
    raise RuntimeError(f"no free folder name for {slug}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("bundle", type=Path, help="the user's bundle folder (contains manifest.json)")
    ap.add_argument("--dest", type=Path, default=Path(os.environ.get("MPP_PROJECTS_ROOT", "~/mpp/projects")),
                    help="projects folder (default: $MPP_PROJECTS_ROOT or ~/mpp/projects)")
    ap.add_argument("--apply", action="store_true", help="copy (default: dry run)")
    args = ap.parse_args(argv)

    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("Run this as the user who owns the notebooks, not as root (sudo -u <user> ...).", file=sys.stderr)
        return 2
    bundle = args.bundle.expanduser().resolve()
    dest = args.dest.expanduser()
    try:
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Cannot read {bundle / 'manifest.json'}: {exc}", file=sys.stderr)
        return 2
    if manifest.get("format") != FORMAT:
        print(f"Unknown bundle format {manifest.get('format')!r}", file=sys.stderr)
        return 2
    me = os.environ.get("USER") or os.environ.get("USERNAME") or ""
    expected = manifest.get("unix_username")
    if expected and me and me != expected:
        print(f"This bundle belongs to {expected}; you are {me}.", file=sys.stderr)
        return 2

    # verify the bundle first
    bad = []
    files = []
    for entry in manifest.get("files", []):
        try:
            rel = safe_rel(entry["path"])
        except ValueError as exc:
            bad.append(str(exc))
            continue
        src = bundle.joinpath(*rel.parts)
        if not src.is_file() or src.is_symlink() or sha256(src) != entry["sha256"]:
            bad.append(f"{entry['path']}: missing or changed since export")
            continue
        files.append((rel, src, entry))
    if bad:
        print("The bundle is damaged; nothing imported:\n  " + "\n  ".join(bad), file=sys.stderr)
        return 3

    projects = sorted({rel.parts[1] for rel, _, _ in files})
    names = {}
    for slug in projects:
        names[slug] = free_name(dest, slug)
    for slug in projects:
        count = sum(1 for rel, _, _ in files if rel.parts[1] == slug)
        note = "" if names[slug] == slug else f" (exists: importing as {names[slug]})"
        print(f"{'import' if args.apply else 'would import'} {slug} -> {dest / names[slug]}: {count} file(s){note}")
    for problem in manifest.get("problems", []):
        print(f"  note from the export: {problem}")
    if not args.apply:
        print("Dry run: nothing copied. Add --apply to import.")
        return 0

    os.umask(0o077)
    dest.mkdir(parents=True, exist_ok=True)
    for rel, src, entry in files:
        target = dest / names[rel.parts[1]] / Path(*rel.parts[2:])
        if target.exists():
            print(f"skipped (exists): {target}", file=sys.stderr)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        if sha256(target) != entry["sha256"]:
            print(f"copy check failed: {target}", file=sys.stderr)
            return 4
    for slug in projects:
        for sub in ("notebooks", "data", "results", "envs"):
            (dest / names[slug] / sub).mkdir(parents=True, exist_ok=True)
    print(f"Imported {len(files)} file(s) into {dest}. Open JupyterLab's Projects panel to see them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
