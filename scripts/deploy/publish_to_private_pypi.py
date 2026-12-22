#!/usr/bin/env python3
"""Add distribution files to the private PyPI's document root (one directory per
package), then re-index.

    python3 scripts/deploy/publish_to_private_pypi.py --root /srv/pypi dist/*.whl            # dry run (default)
    python3 scripts/deploy/publish_to_private_pypi.py --root /srv/pypi dist/*.whl --apply    # copy + re-index

Rules, so the existing repository is never damaged:
* copy only: source files are never moved; nothing in the repository is deleted or
  renamed;
* a file that already exists with the same name is skipped when identical and refused
  when different (a published version must never change: pip records its sha256);
* the target directory is an existing one whose name normalizes to the project (PEP
  503), so ``Foo_Bar`` and ``foo-bar`` never both appear; otherwise a new directory
  named after the distribution's own ``Name``;
* after an ``--apply`` that copied something, jupyter/pypi_index/mpp_simple_index.py
  updates ``simple/``.

Standard library only; run it as the account that owns the document root.
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / "jupyter" / "pypi_index" / "mpp_simple_index.py"
sys.path.insert(0, str(GENERATOR.parent))
from mpp_simple_index import (  # noqa: E402
    DIST_SUFFIXES,
    STATE_DIR,
    normalize,
    parse_wheel_name,
    read_metadata,
    split_sdist_name,
)


def project_name(path: Path) -> str:
    kind = "wheel" if path.name.lower().endswith(".whl") else "sdist"
    try:
        name = read_metadata(path, kind)["name"]
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"{path.name}: unreadable distribution ({exc})") from None
    if not name:
        parsed = (
            parse_wheel_name(path.name)
            if kind == "wheel"
            else split_sdist_name(path.name)
        )
        if not parsed:
            raise SystemExit(f"{path.name}: cannot determine the project name")
        name = parsed[0]
    return name.strip()


def target_dir(root: Path, name: str, index_dir: str) -> Path:
    wanted = normalize(name)
    for entry in sorted(root.iterdir()):
        if (
            entry.is_dir()
            and entry.name not in (index_dir, STATE_DIR)
            and normalize(entry.name) == wanted
        ):
            return entry
    return root / name


def plan(root: Path, files: list, index_dir: str) -> list:
    actions = []
    for source in files:
        if not source.is_file() or not source.name.lower().endswith(DIST_SUFFIXES):
            raise SystemExit(
                f"{source}: not a distribution file ({', '.join(DIST_SUFFIXES)})"
            )
        target = target_dir(root, project_name(source), index_dir) / source.name
        if target.exists():
            action = (
                "skip (identical)"
                if filecmp.cmp(source, target, shallow=False)
                else "REFUSE (different file)"
            )
        else:
            action = "copy"
        actions.append((action, source, target))
    return actions


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--root", required=True, type=Path, help="document root of the private PyPI"
    )
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--index-dir", default="simple")
    parser.add_argument(
        "--apply", action="store_true", help="really copy (default: dry run)"
    )
    parser.add_argument(
        "--no-reindex",
        action="store_true",
        help="do not run the index generator afterwards",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        raise SystemExit(f"{root} is not a directory")
    actions = plan(root, args.files, args.index_dir)
    for action, source, target in actions:
        print(f"{action:24s} {source.name} -> {target.relative_to(root)}")
    if any(a.startswith("REFUSE") for a, _, _ in actions):
        print(
            "Nothing copied: a file with the same name but different content exists."
            " Publish a new version instead of replacing a released file.",
            file=sys.stderr,
        )
        return 1
    if not args.apply:
        print("dry run: nothing copied (add --apply)")
        return 0
    copied = 0
    for action, source, target in actions:
        if action == "copy":
            target.parent.mkdir(exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            shutil.copy2(source, tmp)
            tmp.replace(target)
            copied += 1
    print(f"copied {copied} file(s)")
    if copied and not args.no_reindex:
        return subprocess.run(
            [
                sys.executable,
                str(GENERATOR),
                "--root",
                str(root),
                "--index-dir",
                args.index_dir,
            ]
        ).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
