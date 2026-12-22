"""Export the old Python Lab's notebooks (backend/apps/pylab) as bundles for JupyterLab
on the cluster.

Read-only on the sources: notebooks are read from
``<PYLAB_ROOT>/projects/<owner>/<project>/`` (or, for notebooks of the first Python Lab,
from their cells in MongoDB) and written to a **new** directory. Nothing in PYLAB_ROOT
or MongoDB is changed. The old Python Lab keeps working until its removal is approved.

Bundle layout (one folder per user, imported by that user with
hpc/admin/import_pylab_bundle.py)::

    <out>/<platform username>/
        manifest.json                     # files with sha256 and sizes, sources,
                                          notebook ids, problems
        projects/<project slug>/
            project.json                  # JupyterLab project (mpp-jupyterlab format),
                                          template "migrated"
            README-migrated.md
            <notebook>.ipynb              # at the project root, so relative paths such
                                          as data/x.csv still work
            data/...                      # the project's data files
            notebooks/ results/ envs/     # empty, as in new projects

Notebook changes: the kernel becomes the standard ``python3``, and
``metadata.materials_platform.migrated_from`` records where the notebook came from.
Cells and outputs are unchanged.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from backend.apps.pylab import notebook_service as nbs
from backend.common.db import collection
from backend.common.timeutils import iso, utc_now
from backend.integrations.mongodb.collections import (
    LAB_HPC_ACCOUNTS,
    PYLAB_NOTEBOOKS,
    USERS,
)

MAX_FILE_BYTES = 2 * 1024**3
SKIP_NAMES = re.compile(r"^(\..*|__pycache__|.*\.pyc)$")


class MigrationError(RuntimeError):
    pass


@dataclass
class FilePlan:
    target: str  # relative to the user's bundle folder
    source: str  # absolute source path, or "mongo:<notebook_id>"
    kind: str  # notebook | data | meta
    size: int = 0


@dataclass
class UserPlan:
    user_id: str
    username: str
    unix_username: str | None
    # slug -> project.json content
    projects: dict[str, dict] = field(default_factory=dict)
    files: list[FilePlan] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def notebooks(self) -> int:
        return sum(1 for f in self.files if f.kind == "notebook")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _projects_root() -> Path:
    return Path(nbs._cfg()["ROOT"]) / "projects"


def _users(usernames: Iterable[str] | None) -> dict[str, dict]:
    query = {"username": {"$in": list(usernames)}} if usernames else {}
    return {str(d["_id"]): d for d in collection(USERS).find(query, {"username": 1})}


def build_plan(usernames: Iterable[str] | None = None) -> list[UserPlan]:
    users = _users(usernames)
    root = _projects_root()
    accounts = {
        d["user_id"]: d["unix_username"]
        for d in collection(LAB_HPC_ACCOUNTS).find(
            {}, {"user_id": 1, "unix_username": 1}
        )
    }
    plans: dict[str, UserPlan] = {}
    for doc in (
        collection(PYLAB_NOTEBOOKS)
        .find({}, {"_id": 0})
        .sort([("owner_id", 1), ("created_at", 1)])
    ):
        owner = doc.get("owner_id")
        if owner not in users:
            continue
        plan = plans.setdefault(
            owner, UserPlan(owner, users[owner]["username"], accounts.get(owner))
        )
        project = nbs._project_name(doc.get("project"))
        slug = nbs._slug(project)
        meta = plan.projects.setdefault(
            slug,
            {
                "name": project,
                "template": "migrated",
                "created": iso(doc.get("created_at")),
                "connected_calculations": [],
                "migrated_from": {
                    "service": "pylab",
                    "project": project,
                    "notebooks": [],
                },
            },
        )
        meta["migrated_from"]["notebooks"].append(doc["notebook_id"])
        calc = (doc.get("connected") or {}).get("calculation_id")
        if calc and calc not in meta["connected_calculations"]:
            meta["connected_calculations"].append(calc)
        name = doc.get("name") or f"{doc['notebook_id']}.ipynb"
        target = f"projects/{slug}/{name}"
        if doc.get("path"):
            src = root / doc["path"]
            if not src.is_file():
                plan.problems.append(
                    f"{doc['notebook_id']}: file {doc['path']} is missing"
                )
                continue
            plan.files.append(
                FilePlan(target, str(src), "notebook", src.stat().st_size)
            )
        elif doc.get("cells") is not None:
            plan.files.append(
                FilePlan(target, f"mongo:{doc['notebook_id']}", "notebook")
            )
        else:
            plan.problems.append(
                f"{doc['notebook_id']}: neither a file nor stored cells"
            )

    # data files of every project folder of these users (also folders whose notebooks
    # were deleted)
    for owner, plan in plans.items():
        owner_dir = root / nbs._owner_dir(owner)
        if not owner_dir.is_dir():
            continue
        for project_dir in sorted(p for p in owner_dir.iterdir() if p.is_dir()):
            slug = project_dir.name
            data = project_dir / "data"
            if not data.is_dir():
                continue
            plan.projects.setdefault(
                slug,
                {
                    "name": slug,
                    "template": "migrated",
                    "created": None,
                    "connected_calculations": [],
                    "migrated_from": {
                        "service": "pylab",
                        "project": slug,
                        "notebooks": [],
                    },
                },
            )
            for path in sorted(data.rglob("*")):
                rel = path.relative_to(data)
                if (
                    any(SKIP_NAMES.match(part) for part in rel.parts)
                    or path.is_symlink()
                    or not path.is_file()
                ):
                    continue
                size = path.stat().st_size
                if size > MAX_FILE_BYTES:
                    plan.problems.append(
                        f"{slug}/data/{rel.as_posix()}: larger than 2 GB, not exported"
                    )
                    continue
                plan.files.append(
                    FilePlan(
                        f"projects/{slug}/data/{rel.as_posix()}",
                        str(path),
                        "data",
                        size,
                    )
                )
    return sorted(plans.values(), key=lambda p: p.username)


def _notebook_bytes(fp: FilePlan) -> bytes:
    if fp.source.startswith("mongo:"):
        doc = collection(PYLAB_NOTEBOOKS).find_one(
            {"notebook_id": fp.source[6:]}, {"_id": 0}
        )
        nb = nbs.new_notebook([])
        for c in doc.get("cells") or []:
            cell = {
                "cell_type": c.get("cell_type", "code"),
                "id": c.get("cell_id") or f"c{len(nb['cells'])}",
                "metadata": {},
                "source": c.get("source", ""),
            }
            if cell["cell_type"] == "code":
                cell.update(
                    {
                        "execution_count": c.get("execution_count"),
                        "outputs": nbs._legacy_outputs(c),
                    }
                )
            nb["cells"].append(cell)
        origin = {"notebook_id": doc["notebook_id"], "stored": "mongodb"}
    else:
        raw = Path(fp.source).read_bytes()
        try:
            nb = json.loads(raw)
        except ValueError:
            return raw  # copied unchanged; reported by the importer's checks
        origin = {"path": fp.source}
    meta = nb.setdefault("metadata", {})
    meta["kernelspec"] = {
        "name": "python3",
        "display_name": "Python 3 (ipykernel)",
        "language": "python",
    }
    meta.setdefault("materials_platform", {})["migrated_from"] = {
        **origin,
        "service": "pylab",
        "exported_at": iso(utc_now()),
    }
    return json.dumps(nb, indent=1, ensure_ascii=False).encode("utf-8")


def export(plans: list[UserPlan], out: Path) -> list[dict]:
    """Write the bundles. Refuses to write into an existing user folder (never
    overwrites)."""
    out.mkdir(parents=True, exist_ok=True)
    for plan in plans:
        if (out / plan.username).exists():
            raise MigrationError(
                f"{out / plan.username} already exists; choose a new output folder."
            )
    summaries = []
    for plan in plans:
        base = out / plan.username
        files = []
        for slug, meta in plan.projects.items():
            pdir = base / "projects" / slug
            for sub in ("data", "notebooks", "results", "envs"):
                (pdir / sub).mkdir(parents=True, exist_ok=True)
            for name, content in (
                ("project.json", json.dumps(meta, indent=1).encode()),
                (
                    "README-migrated.md",
                    (
                        f"# {meta['name']}\n\nMigrated from the platform's Python Lab"
                        f" on {iso(utc_now())[:10]}.\nNotebooks are at the project root"
                        " so that relative paths such as `data/...` keep working."
                        " Choose a kernel (for example this project's environment from"
                        " the Package Manager) when you open them.\n"
                    ).encode(),
                ),
            ):
                (pdir / name).write_bytes(content)
                files.append(
                    {
                        "path": f"projects/{slug}/{name}",
                        "kind": "meta",
                        "sha256": _sha256(content),
                        "bytes": len(content),
                        "source": None,
                    }
                )
        for fp in plan.files:
            target = base / fp.target
            target.parent.mkdir(parents=True, exist_ok=True)
            if fp.kind == "notebook":
                content = _notebook_bytes(fp)
                target.write_bytes(content)
                digest, size = _sha256(content), len(content)
            else:
                shutil.copyfile(fp.source, target)
                digest, size = _sha256(target.read_bytes()), target.stat().st_size
            files.append(
                {
                    "path": fp.target,
                    "kind": fp.kind,
                    "sha256": digest,
                    "bytes": size,
                    "source": fp.source,
                }
            )
        manifest = {
            "format": "mpp-pylab-bundle/1",
            "platform_user_id": plan.user_id,
            "username": plan.username,
            "unix_username": plan.unix_username,
            "exported_at": iso(utc_now()),
            "projects": sorted(plan.projects),
            "files": files,
            "problems": plan.problems,
        }
        (base / "manifest.json").write_text(
            json.dumps(manifest, indent=1), encoding="utf-8"
        )
        summaries.append(
            {
                "username": plan.username,
                "projects": len(plan.projects),
                "notebooks": plan.notebooks,
                "files": len(files),
                "problems": len(plan.problems),
            }
        )
    return summaries
