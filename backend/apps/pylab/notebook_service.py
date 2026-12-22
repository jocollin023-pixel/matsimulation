"""Python Lab notebooks: metadata, files on the Jupyter Server, project files, connected
results, export.

Notebook document (``<prefix>pylab_notebooks``)::

    {notebook_id, owner_id, name, project, path,
     connected: {calculation_id, title, material, program, status, band_gap_ev, files} |
     None,
     created_at, updated_at}

The notebook itself is a Jupyter ``.ipynb`` file at ``path`` (relative to
``<PYLAB_ROOT>/projects``), read and written through the Jupyter Server's contents API
(engine ``jupyter``). It runs in an IPython kernel of that server, reached over
WebSocket (backend/apps/pylab/consumers.py); users save it explicitly. Notebooks belong
to a *project*: a folder ``<PYLAB_ROOT>/projects/<owner>/<project slug>/`` holding the
notebooks and their ``data/``, which is also the kernels' working directory. Notebooks
are private to their owner.

Notebooks created before the Jupyter Server (cells stored in MongoDB) are written to
``.ipynb`` files the first time they are opened.
"""

from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import re
import uuid
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core import signing
from rest_framework.exceptions import ValidationError

from backend.common.db import collection
from backend.common.exceptions import NotFound
from backend.common.timeutils import iso, utc_now
from backend.engines.jupyter import ENGINE_ID, JupyterError
from backend.engines.registry import get_engine
from backend.integrations.mongodb.collections import PYLAB_NOTEBOOKS

DEFAULT_PROJECT = "My notebooks"
FILE_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,99}$")
CONNECTABLE = ("completed", "partially_completed")
TICKET_SALT = "pylab-websocket"
TICKET_SECONDS = 60
MAX_NOTEBOOK_BYTES = 16 * 1024 * 1024

STARTER_CELLS = [
    (
        "markdown",
        "# New notebook\n\nLoad your data from `data/` and explore it with Python.",
    ),
    (
        "code",
        (
            "import numpy as np\nimport pandas as pd\nimport matplotlib.pyplot as"
            " plt\n\nsorted(p.name for p in"
            " __import__('pathlib').Path('data').glob('*'))"
        ),
    ),
]


def _col():
    return collection(PYLAB_NOTEBOOKS)


def _engine():
    return get_engine(ENGINE_ID)


def _cfg() -> dict:
    return settings.PYLAB


def new_notebook(cells: list[tuple[str, str]] | None = None) -> dict:
    """An nbformat 4 notebook with the given (cell_type, source) cells."""
    out = []
    for cell_type, source in cells if cells is not None else STARTER_CELLS:
        cell = {
            "cell_type": cell_type,
            "id": uuid.uuid4().hex[:12],
            "metadata": {},
            "source": source,
        }
        if cell_type == "code":
            cell.update({"execution_count": None, "outputs": []})
        out.append(cell)
    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "cells": out,
        "metadata": {
            "kernelspec": {
                "name": "pylab",
                "display_name": "Python 3 (Python Lab)",
                "language": "python",
            },
            "language_info": {"name": "python"},
        },
    }


def _jupyter(fn):
    """Run an engine call; a notebook-server failure becomes a 503 the client can
    show."""
    try:
        return fn()
    except JupyterError as exc:
        from rest_framework.exceptions import APIException

        error = APIException(str(exc))
        error.status_code = 503
        raise error from exc


# --- projects and their folders -------------------------------------------------------


def _project_name(value) -> str:
    name = re.sub(r"\s+", " ", str(value or "").strip())[:60]
    return name or DEFAULT_PROJECT


def _slug(project: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-")[:50] or "project"


def _owner_dir(owner_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", owner_id)


def project_rel(owner_id: str, project: str) -> str:
    """The project folder relative to <PYLAB_ROOT>/projects (the Jupyter Server's
    root)."""
    return f"{_owner_dir(owner_id)}/{_slug(project)}"


def project_dir(owner_id: str, project: str) -> Path:
    path = Path(_cfg()["ROOT"]) / "projects" / project_rel(owner_id, project)
    (path / "data").mkdir(parents=True, exist_ok=True)
    return path


def _safe_path(base: Path, relative: str) -> Path:
    parts = PurePosixPath(str(relative or "").replace("\\", "/")).parts
    if (
        not parts
        or any(p in ("", ".", "..") or not FILE_PART.match(p) for p in parts)
        or len(parts) > 6
    ):
        raise ValidationError(
            {
                "path": [
                    "Use a relative path of letters, digits, '.', '_', '-' and spaces "
                    "(no '..', no hidden names)."
                ]
            }
        )
    path = base.joinpath(*parts)
    if base.resolve() not in path.resolve().parents:
        raise ValidationError({"path": ["The path must stay inside the project."]})
    return path


# --- notebooks ------------------------------------------------------------------------


def public(doc: dict) -> dict:
    return {
        "notebook_id": doc["notebook_id"],
        "name": doc["name"],
        "project": doc["project"],
        "path": doc.get("path"),
        "connected": doc.get("connected"),
        "created_at": iso(doc.get("created_at")),
        "updated_at": iso(doc.get("updated_at")),
    }


def _name(value) -> str:
    name = str(value or "").strip()[:120]
    if name.endswith(".ipynb"):
        name = name[:-6]
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip().lstrip("._- ")
    if not name:
        raise ValidationError(
            {
                "name": [
                    "Give the notebook a name (letters, digits, '.', '_', '-', spaces)."
                ]
            }
        )
    return name + ".ipynb"


def _path(owner_id: str, project: str, name: str) -> str:
    return f"{project_rel(owner_id, project)}/{name}"


def get_owned(user, notebook_id: str) -> dict:
    doc = _col().find_one({"notebook_id": notebook_id, "owner_id": user.id}, {"_id": 0})
    if doc is None:
        raise NotFound("Notebook not found.")
    if not doc.get("path"):
        doc = _migrate(doc)
    return doc


def _migrate(doc: dict) -> dict:
    """Write a notebook of the first Python Lab (cells in MongoDB) to an .ipynb file."""
    nb = new_notebook([])
    for c in doc.get("cells") or []:
        cell = {
            "cell_type": c.get("cell_type", "code"),
            "id": c.get("cell_id") or uuid.uuid4().hex[:12],
            "metadata": {},
            "source": c.get("source", ""),
        }
        if cell["cell_type"] == "code":
            cell.update(
                {
                    "execution_count": c.get("execution_count"),
                    "outputs": _legacy_outputs(c),
                }
            )
        nb["cells"].append(cell)
    path = _path(doc["owner_id"], doc["project"], doc["name"])
    project_dir(doc["owner_id"], doc["project"])
    _jupyter(lambda: _engine().save_notebook(path, nb))
    _col().update_one(
        {"notebook_id": doc["notebook_id"]},
        {"$set": {"path": path}, "$unset": {"cells": ""}},
    )
    doc = {**doc, "path": path}
    doc.pop("cells", None)
    return doc


def list_for(user) -> list[dict]:
    docs = (
        _col()
        .find({"owner_id": user.id}, {"_id": 0, "cells": 0})
        .sort("updated_at", -1)
        .limit(500)
    )
    return [public(d) for d in docs]


def create(user, data: dict) -> dict:
    project, name = _project_name(data.get("project")), _name(data.get("name"))
    path = _path(user.id, project, name)
    if _col().find_one({"owner_id": user.id, "path": path}) or _jupyter(
        lambda: _engine().exists(path)
    ):
        raise ValidationError(
            {"name": ["The project already has a notebook with this name."]}
        )
    project_dir(user.id, project)
    _jupyter(lambda: _engine().save_notebook(path, new_notebook()))
    now = utc_now()
    doc = {
        "notebook_id": "nb-" + uuid.uuid4().hex[:12],
        "owner_id": user.id,
        "name": name,
        "project": project,
        "path": path,
        "connected": None,
        "created_at": now,
        "updated_at": now,
    }
    _col().insert_one(dict(doc))
    return doc


def save(user, notebook_id: str, data: dict) -> dict:
    """Rename the notebook or move it to another project (its kernel is stopped: the
    path changes)."""
    doc = get_owned(user, notebook_id)
    name = _name(data["name"]) if "name" in data else doc["name"]
    project = _project_name(data["project"]) if "project" in data else doc["project"]
    changes: dict = {"updated_at": utc_now()}
    path = _path(user.id, project, name)
    if path != doc["path"]:
        if _col().find_one({"owner_id": user.id, "path": path}) or _jupyter(
            lambda: _engine().exists(path)
        ):
            raise ValidationError(
                {"name": ["The project already has a notebook with this name."]}
            )
        project_dir(user.id, project)
        _jupyter(lambda: _engine().stop_session(doc["path"]))
        _jupyter(lambda: _engine().rename(doc["path"], path))
        changes.update({"name": name, "project": project, "path": path})
    _col().update_one({"notebook_id": notebook_id}, {"$set": changes})
    return {**doc, **changes}


def delete(user, notebook_id: str) -> None:
    doc = get_owned(user, notebook_id)
    engine = _engine()
    _jupyter(lambda: engine.stop_session(doc["path"]))
    _jupyter(lambda: engine.delete(doc["path"]))
    _col().delete_one({"notebook_id": notebook_id})


def touch(notebook_id: str) -> None:
    _col().update_one({"notebook_id": notebook_id}, {"$set": {"updated_at": utc_now()}})


# --- kernel access for the WebSocket consumer -----------------------------------------


def ticket(user, notebook_id: str) -> dict:
    """A short-lived, signed ticket that opens the notebook's WebSocket (the browser
    never holds the JWT)."""
    get_owned(user, notebook_id)
    value = signing.dumps({"u": user.id, "n": notebook_id}, salt=TICKET_SALT)
    return {"ticket": value, "expires_in": TICKET_SECONDS}


def read_ticket(value: str) -> tuple[str, str]:
    """(user id, notebook id) of a valid ticket; raises signing.BadSignature
    otherwise."""
    data = signing.loads(value, salt=TICKET_SALT, max_age=TICKET_SECONDS)
    return data["u"], data["n"]


def kernel_status(user, notebook_id: str) -> dict:
    doc = get_owned(user, notebook_id)
    return {"state": _engine().kernel_state(doc["path"])}


def restart(user, notebook_id: str) -> dict:
    """Stop the notebook's kernel (a new one starts when the notebook is opened or
    run again)."""
    doc = get_owned(user, notebook_id)
    _jupyter(lambda: _engine().stop_session(doc["path"]))
    return {"state": "stopped"}


def environment() -> dict:
    return {**_engine().environment(), "max_upload_mb": _cfg()["MAX_UPLOAD_MB"]}


# --- project files --------------------------------------------------------------------


def _csv_shape(path: Path) -> tuple[int, int] | None:
    if path.suffix.lower() not in (".csv", ".tsv") or path.stat().st_size > 5_000_000:
        return None
    try:
        with path.open(newline="", encoding="utf-8", errors="replace") as fh:
            rows = list(
                csv.reader(fh, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
            )
    except OSError:
        return None
    return (max(len(rows) - 1, 0), len(rows[0]) if rows else 0)


def _project_notebooks(user, project: str) -> list[dict]:
    return list(
        _col()
        .find(
            {"owner_id": user.id, "project": project},
            {"_id": 0, "notebook_id": 1, "name": 1, "path": 1},
        )
        .sort("name", 1)
    )


def _notebook_files(user, project: str) -> set[str]:
    """The project's notebook files, relative to the project folder (listed as
    notebooks, not as files)."""
    names = {d["name"] for d in _project_notebooks(user, project)}
    return names | {n.lower() for n in names}


def files(user, notebook_id: str) -> dict:
    doc = get_owned(user, notebook_id)
    base = project_dir(user.id, doc["project"])
    notebook_files = _notebook_files(user, doc["project"])
    entries = []
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if (
            not path.is_file()
            or any(p.startswith(".") for p in rel.parts)
            or rel.as_posix() in notebook_files
        ):
            continue
        shape = _csv_shape(path)
        entries.append(
            {
                "path": rel.as_posix(),
                "size": path.stat().st_size,
                "rows": shape[0] if shape else None,
                "columns": shape[1] if shape else None,
            }
        )
    notebooks = [
        {"notebook_id": d["notebook_id"], "name": d["name"]}
        for d in _project_notebooks(user, doc["project"])
    ]
    return {
        "project": doc["project"],
        "notebooks": notebooks,
        "files": entries,
        "used_bytes": sum(e["size"] for e in entries),
    }


def upload(user, notebook_id: str, data: dict) -> dict:
    """Write a file into the project. Large files arrive in several requests: the first
    with ``append`` false, the rest with ``append`` true (each request stays under the
    API's body limit).
    """
    doc = get_owned(user, notebook_id)
    base = project_dir(user.id, doc["project"])
    rel = str(data.get("path") or "")
    if "/" not in rel.replace("\\", "/"):
        rel = f"data/{rel}"  # bare file names go to data/
    path = _safe_path(base, rel)
    if path.relative_to(base).as_posix() in _notebook_files(user, doc["project"]):
        raise ValidationError({"path": ["A notebook of this project has that name."]})
    append = bool(data.get("append"))
    try:
        content = base64.b64decode(str(data.get("content_base64") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError({"content_base64": ["Not valid base64."]}) from None
    if append and not path.is_file():
        raise ValidationError(
            {"append": ["Nothing to append to: send the first part without append."]}
        )
    existing = path.stat().st_size if append else 0
    limit = _cfg()["MAX_UPLOAD_MB"] * 1024 * 1024
    if existing + len(content) > limit:
        if append:
            path.unlink(missing_ok=True)  # do not keep a truncated file
        raise ValidationError(
            {"content_base64": [f"Files are limited to {_cfg()['MAX_UPLOAD_MB']} MB."]}
        )
    used = (
        sum(p.stat().st_size for p in base.rglob("*") if p.is_file() and p != path)
        + existing
    )
    if used + len(content) > _cfg()["MAX_PROJECT_MB"] * 1024 * 1024:
        if append:
            path.unlink(missing_ok=True)
        raise ValidationError(
            {
                "content_base64": [
                    f"The project would exceed {_cfg()['MAX_PROJECT_MB']} MB."
                ]
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab" if append else "wb") as fh:
        fh.write(content)
    return files(user, notebook_id)


def delete_file(user, notebook_id: str, relative: str) -> dict:
    doc = get_owned(user, notebook_id)
    base = project_dir(user.id, doc["project"])
    path = _safe_path(base, relative)
    if path.relative_to(base).as_posix() in _notebook_files(user, doc["project"]):
        raise ValidationError({"path": ["This is a notebook: delete it from its tab."]})
    if not path.is_file():
        raise NotFound("File not found.")
    path.unlink()
    return files(user, notebook_id)


# --- connected calculation result -----------------------------------------------------


def _write_csv(path: Path, header: list[str], rows) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _export_results(doc: dict, base: Path) -> list[str]:
    """Write the calculation's plottable results into data/ (CSV/JSON); return the
    written paths."""
    from backend.apps.calculations import results_service

    calc_id = doc["calculation_id"]
    written = []
    overview = results_service.overview(doc)
    summary = {
        k: overview.get(k)
        for k in (
            "status",
            "energy_ev",
            "energy_per_atom_ev",
            "band_gap",
            "is_metal",
            "efermi_ev",
            "lattice",
            "available",
        )
    }
    summary["calculation_id"], summary["material"] = calc_id, doc.get("material")
    (base / "data" / f"{calc_id}_summary.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )
    written.append(f"data/{calc_id}_summary.json")
    dos = next(
        (r["data"] for r in results_service.kind_results(doc, "dos") if r.get("data")),
        None,
    )
    if dos:
        total = dos.get("total") or {}
        down = total.get("down")
        header = ["energy_ev", "dos"] + (["dos_down"] if down else [])
        rows = [
            [e, up] + ([down[i]] if down else [])
            for i, (e, up) in enumerate(
                zip(dos.get("energies_ev") or [], total.get("up") or [])
            )
        ]
        _write_csv(base / "data" / f"{calc_id}_dos.csv", header, rows)
        written.append(f"data/{calc_id}_dos.csv")
    bands = next(
        (
            r["data"]
            for r in results_service.kind_results(doc, "band_structure")
            if r.get("data")
        ),
        None,
    )
    if bands:
        rows = []
        for s, seg in enumerate(bands.get("segments") or []):
            for spin, band_list in (seg.get("energies") or {}).items():
                for b, energies in enumerate(band_list):
                    rows.extend(
                        [s, d, b, spin, e]
                        for d, e in zip(seg.get("distances") or [], energies)
                    )
        _write_csv(
            base / "data" / f"{calc_id}_bands.csv",
            ["segment", "distance", "band", "spin", "energy_ev"],
            rows,
        )
        written.append(f"data/{calc_id}_bands.csv")
    return written


def connect(user, notebook_id: str, calculation_id) -> dict:
    """Connect a completed calculation (its results are copied into the project's
    data/), or disconnect."""
    from backend.apps.calculations.repository import CalculationRepository

    nb = get_owned(user, notebook_id)
    if calculation_id in (None, ""):
        _col().update_one(
            {"notebook_id": notebook_id},
            {"$set": {"connected": None, "updated_at": utc_now()}},
        )
        return {**nb, "connected": None}
    calc = CalculationRepository().get_visible(user.id, str(calculation_id))
    if calc is None:
        raise NotFound("Calculation not found.")
    if calc.get("status") not in CONNECTABLE:
        raise ValidationError(
            {"calculation_id": ["Only completed calculations can be connected."]}
        )
    written = _export_results(calc, project_dir(user.id, nb["project"]))
    material = calc.get("material") or {}
    band_gap = ((calc.get("result_summary") or {}).get("band_gap") or {}).get(
        "energy_ev"
    )
    connected = {
        "calculation_id": calc["calculation_id"],
        "title": calc.get("method") or calc["calculation_id"],
        "material": material.get("formula") or material.get("name"),
        "material_id": material.get("material_id"),
        "program": calc.get("program_id"),
        "status": calc.get("status"),
        "band_gap_ev": band_gap,
        "files": written,
    }
    _col().update_one(
        {"notebook_id": notebook_id},
        {"$set": {"connected": connected, "updated_at": utc_now()}},
    )
    return {**nb, "connected": connected}


# --- export, and outputs of notebooks of the first Python Lab -------------------------


def _legacy_outputs(cell: dict) -> list[dict]:
    """nbformat outputs from the first Python Lab's output records (used when
    migrating)."""
    out = []
    for o in cell.get("outputs") or []:
        kind = o.get("type")
        if kind == "stream":
            out.append(
                {
                    "output_type": "stream",
                    "name": o.get("name", "stdout"),
                    "text": o.get("text", ""),
                }
            )
        elif kind == "text":
            out.append(
                {
                    "output_type": "execute_result",
                    "execution_count": cell.get("execution_count"),
                    "metadata": {},
                    "data": {"text/plain": o.get("text", "")},
                }
            )
        elif kind == "table":
            head = "".join(f"<th>{c}</th>" for c in ["", *o.get("columns", [])])
            rows = list(zip(o.get("index", []), o.get("rows", [])))
            body = "".join(
                "<tr>"
                + f"<th>{i}</th>"
                + "".join(f"<td>{v}</td>" for v in row)
                + "</tr>"
                for i, row in rows
            )
            text = "\n".join("  ".join(str(v) for v in [i, *row]) for i, row in rows)
            out.append(
                {
                    "output_type": "execute_result",
                    "execution_count": cell.get("execution_count"),
                    "metadata": {},
                    "data": {
                        "text/html": (
                            f"<table><thead><tr>{head}</tr></thead>"
                            f"<tbody>{body}</tbody></table>"
                        ),
                        "text/plain": text,
                    },
                }
            )
        elif kind == "image":
            out.append(
                {
                    "output_type": "display_data",
                    "metadata": {},
                    "data": {"image/png": o.get("data", "")},
                }
            )
        elif kind == "error":
            out.append(
                {
                    "output_type": "error",
                    "ename": o.get("ename", "Error"),
                    "evalue": o.get("evalue", ""),
                    "traceback": (o.get("traceback") or "").splitlines(),
                }
            )
    return out


def export_ipynb(user, notebook_id: str) -> tuple[str, str]:
    """The notebook as last saved, as Jupyter .ipynb JSON."""
    doc = get_owned(user, notebook_id)
    notebook = _jupyter(lambda: _engine().get_notebook(doc["path"]))
    notebook.setdefault("metadata", {})["materials_platform"] = {
        "project": doc["project"],
        "connected": doc.get("connected"),
    }
    return doc["name"], json.dumps(notebook, indent=1)


def validate_notebook(notebook) -> dict:
    """A notebook sent by the browser for saving, checked against nbformat 4."""
    import nbformat

    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
        raise ValueError("Not a notebook.")
    if len(json.dumps(notebook)) > MAX_NOTEBOOK_BYTES:
        raise ValueError(
            f"The notebook is larger than {MAX_NOTEBOOK_BYTES // (1024 * 1024)} MB;"
            " clear some outputs."
        )
    notebook = {
        "nbformat": 4,
        "nbformat_minor": max(int(notebook.get("nbformat_minor") or 5), 5),
        "metadata": notebook.get("metadata") or {},
        "cells": notebook["cells"],
    }
    node = nbformat.from_dict(notebook)
    try:
        nbformat.validate(node, version=4)
    except nbformat.ValidationError as exc:
        raise ValueError(
            f"Invalid notebook: {str(exc).splitlines()[0][:200]}"
        ) from None
    return notebook
