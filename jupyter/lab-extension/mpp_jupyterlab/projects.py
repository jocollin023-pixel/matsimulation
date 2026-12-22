"""Projects in the user's storage: ``<projects_root>/<slug>/{project.json, notebooks/,
data/, results/, envs/}``.

Runs inside the user's single-user server, as the user (no privileges). Slugs follow the
same rule as the platform's old Python Lab (backend/apps/pylab/notebook_service.py
``_slug``), so migrated projects keep their folder names.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

PROJECT_FILE = "project.json"
SUBDIRS = ("notebooks", "data", "results", "envs")
TEMPLATES = ("blank", "materials-analysis", "results-analysis")
NAME_MAX = 60


class ProjectError(ValueError):
    """A user-facing problem with a project request."""


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "project"


def clean_name(value) -> str:
    name = re.sub(r"\s+", " ", str(value or "").strip())[:NAME_MAX]
    if not name:
        raise ProjectError("Give the project a name.")
    return name


def project_dir(root: Path, project: str) -> Path:
    """The folder of an existing project (``project`` is a slug); refuses anything
    outside ``root``."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", project or ""):
        raise ProjectError("Unknown project.")
    path = (root / project).resolve()
    if path.parent != root.resolve() or not (path / PROJECT_FILE).is_file():
        raise ProjectError("Unknown project.")
    return path


def _starter(template: str) -> list[dict]:
    cells = [
        (
            "markdown",
            (
                "# New project\n\nData lives in `../data/`, results imported from the"
                " platform in `../results/`."
            ),
        )
    ]
    if template == "materials-analysis":
        cells += [
            (
                "code",
                (
                    "from pathlib import Path\nfrom pymatgen.core import Structure\n\n"
                    "structures = sorted(Path('../data').glob('*.cif'))\nstructures"
                ),
            )
        ]
    elif template == "results-analysis":
        cells += [
            (
                "code",
                (
                    "import pandas as pd\nimport matplotlib.pyplot as plt\nfrom pathlib"
                    " import Path\n\nsorted(p.name for p in"
                    " Path('../results').rglob('*.csv'))"
                ),
            )
        ]
    out = []
    for i, (kind, source) in enumerate(cells):
        cell = {"cell_type": kind, "id": f"start{i}", "metadata": {}, "source": source}
        if kind == "code":
            cell.update({"execution_count": None, "outputs": []})
        out.append(cell)
    return out


def list_projects(root: Path) -> list[dict]:
    root.mkdir(parents=True, exist_ok=True)
    projects = []
    for entry in sorted(root.iterdir()):
        meta = entry / PROJECT_FILE
        if entry.is_dir() and meta.is_file():
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            projects.append(
                {
                    "slug": entry.name,
                    "name": data.get("name", entry.name),
                    "template": data.get("template"),
                    "created": data.get("created"),
                    "path": entry.name,
                    "has_env": (entry / "envs" / "default").is_dir(),
                }
            )
    return projects


def create_project(root: Path, name, template: str = "blank") -> dict:
    name = clean_name(name)
    if template not in TEMPLATES:
        raise ProjectError(f"Template must be one of {', '.join(TEMPLATES)}.")
    root.mkdir(parents=True, exist_ok=True)
    path = root / slug(name)
    if path.exists():
        raise ProjectError("A project with this name already exists.")
    old = os.umask(0o077)  # private to the user, like their home
    try:
        path.mkdir()
        for sub in SUBDIRS:
            (path / sub).mkdir()
        meta = {
            "name": name,
            "template": template,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "connected_calculations": [],
        }
        (path / PROJECT_FILE).write_text(json.dumps(meta, indent=1), encoding="utf-8")
        notebook = {
            "nbformat": 4,
            "nbformat_minor": 5,
            "cells": _starter(template),
            "metadata": {
                "kernelspec": {
                    "name": "python3",
                    "display_name": "Python 3",
                    "language": "python",
                }
            },
        }
        (path / "notebooks" / "start.ipynb").write_text(
            json.dumps(notebook, indent=1), encoding="utf-8"
        )
    finally:
        os.umask(old)
    return {
        "slug": path.name,
        "name": name,
        "template": template,
        "path": path.name,
        "has_env": False,
    }


def update_meta(path: Path, **changes) -> dict:
    meta_path = path / PROJECT_FILE
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    data.update(changes)
    tmp = meta_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, meta_path)
    return data


def find_project(root: Path, project: str | None) -> Path:
    if not project:
        raise ProjectError("Choose a project.")
    return project_dir(root, project)
