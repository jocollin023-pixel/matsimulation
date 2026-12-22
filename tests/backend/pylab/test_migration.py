"""Migration of the old Python Lab's notebooks to JupyterLab projects (migrate_pylab
+ import_pylab_bundle.py)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import (
    AUDIT_LOGS,
    LAB_HPC_ACCOUNTS,
    PYLAB_NOTEBOOKS,
)
from shared.enums import UserRole

ROOT = Path(__file__).resolve().parents[3]
IMPORTER = ROOT / "hpc" / "admin" / "import_pylab_bundle.py"


def tree_hash(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(path).as_posix().encode() + p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def old_lab(tmp_path, make_user, settings=None):
    root = tmp_path / "pylab"
    alice = make_user("alice", role=UserRole.EXPERT)
    make_user("bob", role=UserRole.EXPERT)
    collection(LAB_HPC_ACCOUNTS).insert_one(
        {
            "user_id": alice.id,
            "unix_username": "alice",
            "uid": 5001,
            "gid": 5001,
            "state": "active",
        }
    )
    proj = root / "projects" / alice.id / "silicon-study"
    (proj / "data" / "sub").mkdir(parents=True)
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"name": "pylab"}},
        "cells": [
            {
                "cell_type": "code",
                "id": "a1",
                "metadata": {},
                "execution_count": 1,
                "source": "import pandas as pd\npd.read_csv('data/bands.csv')",
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": "ok\n"}
                ],
            }
        ],
    }
    (proj / "dos_analysis.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    (proj / "data" / "bands.csv").write_text("k,E\n0,1.0\n", encoding="utf-8")
    (proj / "data" / "sub" / "si.cif").write_text("data_Si\n", encoding="utf-8")
    (proj / "data" / ".hidden").write_text("x", encoding="utf-8")
    now = utc_now()
    collection(PYLAB_NOTEBOOKS).insert_many(
        [
            {
                "notebook_id": "nb-1",
                "owner_id": alice.id,
                "name": "dos_analysis.ipynb",
                "project": "Silicon study",
                "path": f"{alice.id}/silicon-study/dos_analysis.ipynb",
                "connected": {"calculation_id": "calc-7"},
                "created_at": now,
                "updated_at": now,
            },
            {
                "notebook_id": "nb-2",
                "owner_id": alice.id,
                "name": "first.ipynb",
                "project": "Silicon study",
                "cells": [
                    {
                        "cell_type": "code",
                        "cell_id": "c1",
                        "source": "1+1",
                        "execution_count": 3,
                        "outputs": [{"type": "text", "text": "2"}],
                    }
                ],
                "created_at": now,
                "updated_at": now,
            },
            {
                "notebook_id": "nb-3",
                "owner_id": alice.id,
                "name": "gone.ipynb",
                "project": "Old",
                "path": f"{alice.id}/old/gone.ipynb",
                "created_at": now,
                "updated_at": now,
            },
        ]
    )
    with override_settings(PYLAB={"ROOT": str(root)}):
        yield root, alice


def run_command(*args) -> str:
    out = io.StringIO()
    call_command("migrate_pylab", *args, stdout=out)
    return out.getvalue()


def test_dry_run_writes_nothing(old_lab, tmp_path):
    root, _ = old_lab
    before = tree_hash(root)
    out = run_command()
    assert "alice (alice): 2 project(s), 2 notebook(s), 2 data file(s)" in out
    assert "gone.ipynb is missing" in out and "Dry run" in out
    assert tree_hash(root) == before and not (tmp_path / "export").exists()


def test_export_and_import(old_lab, tmp_path):
    root, alice = old_lab
    before = tree_hash(root)
    export_dir = tmp_path / "export"
    out = run_command("--user", "alice", "--export", str(export_dir))
    assert "Bundles written" in out
    assert tree_hash(root) == before  # sources untouched
    assert (
        collection(PYLAB_NOTEBOOKS).count_documents({"cells": {"$exists": True}}) == 1
    )
    assert collection(AUDIT_LOGS).find_one({"action": "pylab.exported"})

    bundle = export_dir / "alice"
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert (
        manifest["unix_username"] == "alice"
        and manifest["format"] == "mpp-pylab-bundle/1"
    )
    for entry in manifest["files"]:
        data = (bundle / entry["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]
    project = bundle / "projects" / "silicon-study"
    meta = json.loads((project / "project.json").read_text(encoding="utf-8"))
    assert meta["name"] == "Silicon study" and meta["connected_calculations"] == [
        "calc-7"
    ]
    nb = json.loads((project / "dos_analysis.ipynb").read_text(encoding="utf-8"))
    assert nb["metadata"]["kernelspec"]["name"] == "python3"
    # code unchanged
    assert nb["cells"][0]["source"].endswith("pd.read_csv('data/bands.csv')")
    assert nb["metadata"]["materials_platform"]["migrated_from"]["service"] == "pylab"
    legacy = json.loads((project / "first.ipynb").read_text(encoding="utf-8"))
    assert legacy["cells"][0]["outputs"][0]["data"]["text/plain"] == "2"
    assert (project / "data" / "sub" / "si.cif").is_file() and not (
        project / "data" / ".hidden"
    ).exists()

    # refuses to write into an existing bundle
    with pytest.raises(CommandError, match="already exists"):
        run_command("--user", "alice", "--export", str(export_dir))

    # import, as the user
    dest = tmp_path / "home" / "mpp" / "projects"
    env = {**os.environ, "USER": "alice", "USERNAME": "alice"}
    dry = subprocess.run(
        [sys.executable, str(IMPORTER), str(bundle), "--dest", str(dest)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert dry.returncode == 0 and "Dry run" in dry.stdout and not dest.exists()
    done = subprocess.run(
        [sys.executable, str(IMPORTER), str(bundle), "--dest", str(dest), "--apply"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert done.returncode == 0, done.stderr
    assert (dest / "silicon-study" / "dos_analysis.ipynb").is_file()
    assert (
        (dest / "silicon-study" / "data" / "bands.csv")
        .read_text(encoding="utf-8")
        .startswith("k,E")
    )
    assert (dest / "silicon-study" / "results").is_dir()
    # a second import never overwrites: it goes next to the first
    again = subprocess.run(
        [sys.executable, str(IMPORTER), str(bundle), "--dest", str(dest), "--apply"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert (
        again.returncode == 0
        and (dest / "silicon-study-migrated" / "dos_analysis.ipynb").is_file()
    )

    # another user cannot import it, and a damaged bundle is refused
    other = subprocess.run(
        [sys.executable, str(IMPORTER), str(bundle), "--dest", str(dest)],
        capture_output=True,
        text=True,
        env={**os.environ, "USER": "bob", "USERNAME": "bob"},
    )
    assert other.returncode == 2 and "belongs to alice" in other.stderr
    (project / "data" / "bands.csv").write_text("tampered", encoding="utf-8")
    broken = subprocess.run(
        [
            sys.executable,
            str(IMPORTER),
            str(bundle),
            "--dest",
            str(tmp_path / "d2"),
            "--apply",
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert (
        broken.returncode == 3
        and "damaged" in broken.stderr
        and not (tmp_path / "d2").exists()
    )


def test_nothing_to_migrate(tmp_path):
    with override_settings(PYLAB={"ROOT": str(tmp_path / "empty")}):
        assert "Nothing to migrate" in run_command()
