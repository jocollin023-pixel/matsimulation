"""Python Lab notebooks: storage, execution, project files, connected results and export.

Notebook document (``<prefix>pylab_notebooks``)::

    {notebook_id, owner_id, name, project,
     cells: [{cell_id, cell_type: "code"|"markdown", source, outputs: [...], execution_count}],
     connected: {calculation_id, title, material, program, status, band_gap_ev, files} | None,
     created_at, updated_at}

Notebooks belong to a *project*: a folder ``<PYLAB_ROOT>/projects/<owner_id>/<project slug>/`` that
is the kernel's working directory and holds the project's data files, so every notebook of a
project sees the same ``data/``. Cells run in the notebook's kernel (engine ``python_kernel``);
outputs are stored with the cell. Notebooks are private to their owner.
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
from rest_framework.exceptions import ValidationError

from backend.common.db import collection
from backend.common.exceptions import NotFound
from backend.common.timeutils import iso, utc_now
from backend.engines.python_kernel import ENGINE_ID, KernelError
from backend.engines.registry import get_engine
from backend.integrations.mongodb.collections import PYLAB_NOTEBOOKS

MAX_CELLS = 200
MAX_SOURCE = 100_000
MAX_OUTPUT_BYTES = 8_000_000        # per notebook document (MongoDB documents stop at 16 MB)
DEFAULT_PROJECT = "My notebooks"
CELL_TYPES = ("code", "markdown")
FILE_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,99}$")
CONNECTABLE = ("completed", "partially_completed")

STARTER_CELLS = [
    ("markdown", "# New notebook\n\nLoad your data from `data/` and explore it with Python."),
    ("code", "import numpy as np\nimport pandas as pd\nimport matplotlib.pyplot as plt\n\n"
             "sorted(p.name for p in __import__('pathlib').Path('data').glob('*'))"),
]


def _col():
    return collection(PYLAB_NOTEBOOKS)


def _engine():
    return get_engine(ENGINE_ID)


def _cfg() -> dict:
    return settings.PYLAB


def _cell(cell_type: str = "code", source: str = "") -> dict:
    return {"cell_id": "c" + uuid.uuid4().hex[:10], "cell_type": cell_type, "source": source, "outputs": [],
            "execution_count": None}


# --- projects and their folders -------------------------------------------------------------

def _project_name(value) -> str:
    name = re.sub(r"\s+", " ", str(value or "").strip())[:60]
    return name or DEFAULT_PROJECT


def _slug(project: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-")[:50] or "project"


def project_dir(owner_id: str, project: str) -> Path:
    path = Path(_cfg()["ROOT"]) / "projects" / re.sub(r"[^A-Za-z0-9_-]", "_", owner_id) / _slug(project)
    (path / "data").mkdir(parents=True, exist_ok=True)
    return path


def _safe_path(base: Path, relative: str) -> Path:
    parts = PurePosixPath(str(relative or "").replace("\\", "/")).parts
    if not parts or any(p in ("", ".", "..") or not FILE_PART.match(p) for p in parts) or len(parts) > 6:
        raise ValidationError({"path": ["Use a relative path of letters, digits, '.', '_', '-' and spaces "
                                         "(no '..', no hidden names)."]})
    path = base.joinpath(*parts)
    if base.resolve() not in path.resolve().parents:
        raise ValidationError({"path": ["The path must stay inside the project."]})
    return path


# --- notebooks ----------------------------------------------------------------------------

def public(doc: dict, *, full: bool = True) -> dict:
    body = {"notebook_id": doc["notebook_id"], "name": doc["name"], "project": doc["project"],
            "n_cells": len(doc["cells"]), "connected": doc.get("connected"),
            "created_at": iso(doc.get("created_at")), "updated_at": iso(doc.get("updated_at"))}
    if full:
        body["cells"] = doc["cells"]
    return body


def _name(value) -> str:
    name = str(value or "").strip()[:120]
    if not name:
        raise ValidationError({"name": ["Give the notebook a name."]})
    return name if name.endswith(".ipynb") else name + ".ipynb"


def get_owned(user, notebook_id: str) -> dict:
    doc = _col().find_one({"notebook_id": notebook_id, "owner_id": user.id}, {"_id": 0})
    if doc is None:
        raise NotFound("Notebook not found.")
    return doc


def list_for(user) -> list[dict]:
    docs = _col().find({"owner_id": user.id}, {"_id": 0}).sort("updated_at", -1).limit(500)
    return [public(d, full=False) for d in docs]


def create(user, data: dict) -> dict:
    now = utc_now()
    doc = {"notebook_id": "nb-" + uuid.uuid4().hex[:12], "owner_id": user.id, "name": _name(data.get("name")),
           "project": _project_name(data.get("project")),
           "cells": [_cell(t, s) for t, s in STARTER_CELLS], "connected": None, "created_at": now,
           "updated_at": now}
    project_dir(user.id, doc["project"])
    _col().insert_one(dict(doc))
    return doc


def _clean_cells(cells, existing: dict[str, dict]) -> list[dict]:
    if not isinstance(cells, list):
        raise ValidationError({"cells": ["Must be a list."]})
    if len(cells) > MAX_CELLS:
        raise ValidationError({"cells": [f"A notebook has at most {MAX_CELLS} cells."]})
    out = []
    for c in cells:
        if not isinstance(c, dict) or c.get("cell_type") not in CELL_TYPES or not isinstance(c.get("source", ""), str):
            raise ValidationError({"cells": ["Each cell needs a cell_type (code or markdown) and a text source."]})
        if len(c.get("source", "")) > MAX_SOURCE:
            raise ValidationError({"cells": [f"A cell holds at most {MAX_SOURCE // 1000} kB of text."]})
        old = existing.get(c.get("cell_id")) if isinstance(c.get("cell_id"), str) else None
        cell = old.copy() if old else _cell(c["cell_type"])
        cell["cell_type"], cell["source"] = c["cell_type"], c.get("source", "")
        if cell["cell_type"] == "markdown":
            cell["outputs"], cell["execution_count"] = [], None
        out.append(cell)
    return out


def save(user, notebook_id: str, data: dict) -> dict:
    """Rename, move to another project, or save the cells (sources and order; outputs are kept)."""
    doc = get_owned(user, notebook_id)
    changes: dict = {"updated_at": utc_now()}
    if "name" in data:
        changes["name"] = _name(data["name"])
    if "project" in data and _project_name(data["project"]) != doc["project"]:
        changes["project"] = _project_name(data["project"])
        project_dir(user.id, changes["project"])
        _engine().stop(notebook_id)                     # the kernel's working folder changes
    if "cells" in data:
        changes["cells"] = _clean_cells(data["cells"], {c["cell_id"]: c for c in doc["cells"]})
    _col().update_one({"notebook_id": notebook_id}, {"$set": changes})
    return {**doc, **changes}


def delete(user, notebook_id: str) -> None:
    get_owned(user, notebook_id)
    _engine().stop(notebook_id)
    _col().delete_one({"notebook_id": notebook_id})


# --- kernel ---------------------------------------------------------------------------------

def _fit_outputs(doc: dict, cell_id: str, outputs: list[dict]) -> list[dict]:
    others = sum(len(json.dumps(c.get("outputs") or [])) for c in doc["cells"] if c["cell_id"] != cell_id)
    if others + len(json.dumps(outputs)) <= MAX_OUTPUT_BYTES:
        return outputs
    kept = [o for o in outputs if o.get("type") != "image"]
    kept.append({"type": "stream", "name": "stderr",
                 "text": "Figures were not saved: the notebook's outputs are too large. Clear some outputs.\n"})
    return kept


def execute(user, notebook_id: str, cell_id: str, source: str | None = None) -> dict:
    doc = get_owned(user, notebook_id)
    cell = next((c for c in doc["cells"] if c["cell_id"] == cell_id), None)
    if cell is None:
        raise NotFound("Cell not found.")
    if source is not None:
        if not isinstance(source, str) or len(source) > MAX_SOURCE:
            raise ValidationError({"source": [f"Text of at most {MAX_SOURCE // 1000} kB."]})
        cell["source"] = source
    if cell["cell_type"] == "markdown":
        result = {"status": "ok", "execution_count": None, "outputs": []}
    else:
        try:
            result = _engine().execute(notebook_id, project_dir(user.id, doc["project"]), cell["source"])
        except KernelError as exc:
            result = {"status": "error", "execution_count": None,
                      "outputs": [{"type": "error", "ename": "KernelError", "evalue": str(exc), "traceback": ""}]}
    cell["outputs"] = _fit_outputs(doc, cell_id, result.get("outputs") or [])
    cell["execution_count"] = result.get("execution_count")
    _col().update_one({"notebook_id": notebook_id, "cells.cell_id": cell_id},
                      {"$set": {"cells.$.source": cell["source"], "cells.$.outputs": cell["outputs"],
                                "cells.$.execution_count": cell["execution_count"], "updated_at": utc_now()}})
    return {"cell": cell, "status": result.get("status", "ok"), "restarted": bool(result.get("restarted"))}


def restart(user, notebook_id: str) -> dict:
    get_owned(user, notebook_id)
    _engine().stop(notebook_id)
    return {"state": "stopped"}


def kernel_status(user, notebook_id: str) -> dict:
    get_owned(user, notebook_id)
    status = _engine().status(notebook_id)
    return {k: status.get(k) for k in ("state", "execution_count", "memory_bytes", "python")}


def environment() -> dict:
    return {**_engine().environment(), "max_upload_mb": _cfg()["MAX_UPLOAD_MB"]}


# --- project files --------------------------------------------------------------------------

def _csv_shape(path: Path) -> tuple[int, int] | None:
    if path.suffix.lower() not in (".csv", ".tsv") or path.stat().st_size > 5_000_000:
        return None
    try:
        with path.open(newline="", encoding="utf-8", errors="replace") as fh:
            rows = list(csv.reader(fh, delimiter="\t" if path.suffix.lower() == ".tsv" else ","))
    except OSError:
        return None
    return (max(len(rows) - 1, 0), len(rows[0]) if rows else 0)


def files(user, notebook_id: str) -> dict:
    doc = get_owned(user, notebook_id)
    base = project_dir(user.id, doc["project"])
    entries = []
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if not path.is_file() or any(p.startswith(".") for p in rel.parts):
            continue
        shape = _csv_shape(path)
        entries.append({"path": rel.as_posix(), "size": path.stat().st_size,
                        "rows": shape[0] if shape else None, "columns": shape[1] if shape else None})
    notebooks = [{"notebook_id": d["notebook_id"], "name": d["name"]}
                 for d in _col().find({"owner_id": user.id, "project": doc["project"]},
                                      {"_id": 0, "notebook_id": 1, "name": 1}).sort("name", 1)]
    return {"project": doc["project"], "notebooks": notebooks, "files": entries,
            "used_bytes": sum(e["size"] for e in entries)}


def upload(user, notebook_id: str, data: dict) -> dict:
    doc = get_owned(user, notebook_id)
    base = project_dir(user.id, doc["project"])
    rel = str(data.get("path") or "")
    if "/" not in rel.replace("\\", "/"):
        rel = f"data/{rel}"                             # bare file names go to data/
    path = _safe_path(base, rel)
    try:
        content = base64.b64decode(str(data.get("content_base64") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError({"content_base64": ["Not valid base64."]}) from None
    limit = _cfg()["MAX_UPLOAD_MB"] * 1024 * 1024
    if len(content) > limit:
        raise ValidationError({"content_base64": [f"Files are limited to {_cfg()['MAX_UPLOAD_MB']} MB."]})
    used = sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
    if used + len(content) > _cfg()["MAX_PROJECT_MB"] * 1024 * 1024:
        raise ValidationError({"content_base64": [f"The project would exceed {_cfg()['MAX_PROJECT_MB']} MB."]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return files(user, notebook_id)


def delete_file(user, notebook_id: str, relative: str) -> dict:
    doc = get_owned(user, notebook_id)
    path = _safe_path(project_dir(user.id, doc["project"]), relative)
    if not path.is_file():
        raise NotFound("File not found.")
    path.unlink()
    return files(user, notebook_id)


# --- connected calculation result ---------------------------------------------------------------

def _write_csv(path: Path, header: list[str], rows) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _export_results(doc: dict, base: Path) -> list[str]:
    """Write the calculation's plottable results into data/ (CSV/JSON); return the written paths."""
    from backend.apps.calculations import results_service

    calc_id = doc["calculation_id"]
    written = []
    overview = results_service.overview(doc)
    summary = {k: overview.get(k) for k in ("status", "energy_ev", "energy_per_atom_ev", "band_gap", "is_metal",
                                             "efermi_ev", "lattice", "available")}
    summary["calculation_id"], summary["material"] = calc_id, doc.get("material")
    (base / "data" / f"{calc_id}_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    written.append(f"data/{calc_id}_summary.json")
    dos = next((r["data"] for r in results_service.kind_results(doc, "dos") if r.get("data")), None)
    if dos:
        total = dos.get("total") or {}
        down = total.get("down")
        header = ["energy_ev", "dos"] + (["dos_down"] if down else [])
        rows = [[e, up] + ([down[i]] if down else []) for i, (e, up) in
                enumerate(zip(dos.get("energies_ev") or [], total.get("up") or []))]
        _write_csv(base / "data" / f"{calc_id}_dos.csv", header, rows)
        written.append(f"data/{calc_id}_dos.csv")
    bands = next((r["data"] for r in results_service.kind_results(doc, "band_structure") if r.get("data")), None)
    if bands:
        rows = []
        for s, seg in enumerate(bands.get("segments") or []):
            for spin, band_list in (seg.get("energies") or {}).items():
                for b, energies in enumerate(band_list):
                    rows.extend([s, d, b, spin, e] for d, e in zip(seg.get("distances") or [], energies))
        _write_csv(base / "data" / f"{calc_id}_bands.csv", ["segment", "distance", "band", "spin", "energy_ev"], rows)
        written.append(f"data/{calc_id}_bands.csv")
    return written


def connect(user, notebook_id: str, calculation_id) -> dict:
    """Connect a completed calculation (its results are copied into the project's data/), or disconnect."""
    from backend.apps.calculations.repository import CalculationRepository

    nb = get_owned(user, notebook_id)
    if calculation_id in (None, ""):
        _col().update_one({"notebook_id": notebook_id}, {"$set": {"connected": None, "updated_at": utc_now()}})
        return {**nb, "connected": None}
    calc = CalculationRepository().get_visible(user.id, str(calculation_id))
    if calc is None:
        raise NotFound("Calculation not found.")
    if calc.get("status") not in CONNECTABLE:
        raise ValidationError({"calculation_id": ["Only completed calculations can be connected."]})
    written = _export_results(calc, project_dir(user.id, nb["project"]))
    material = calc.get("material") or {}
    band_gap = ((calc.get("result_summary") or {}).get("band_gap") or {}).get("energy_ev")
    connected = {"calculation_id": calc["calculation_id"], "title": calc.get("method") or calc["calculation_id"],
                 "material": material.get("formula") or material.get("name"),
                 "material_id": material.get("material_id"), "program": calc.get("program_id"),
                 "status": calc.get("status"), "band_gap_ev": band_gap, "files": written}
    _col().update_one({"notebook_id": notebook_id}, {"$set": {"connected": connected, "updated_at": utc_now()}})
    return {**nb, "connected": connected}


# --- export as .ipynb ------------------------------------------------------------------------

def _nb_outputs(cell: dict) -> list[dict]:
    out = []
    for o in cell.get("outputs") or []:
        kind = o.get("type")
        if kind == "stream":
            out.append({"output_type": "stream", "name": o.get("name", "stdout"), "text": o.get("text", "")})
        elif kind == "text":
            out.append({"output_type": "execute_result", "execution_count": cell.get("execution_count"),
                        "metadata": {}, "data": {"text/plain": o.get("text", "")}})
        elif kind == "table":
            head = "".join(f"<th>{c}</th>" for c in [""] + o.get("columns", []))
            body = "".join("<tr>" + f"<th>{i}</th>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>"
                           for i, row in zip(o.get("index", []), o.get("rows", [])))
            text = "\n".join("  ".join(str(v) for v in [i] + row) for i, row in zip(o.get("index", []), o.get("rows", [])))
            out.append({"output_type": "execute_result", "execution_count": cell.get("execution_count"),
                        "metadata": {}, "data": {"text/html": f"<table><thead><tr>{head}</tr></thead>"
                                                              f"<tbody>{body}</tbody></table>",
                                                 "text/plain": text}})
        elif kind == "image":
            out.append({"output_type": "display_data", "metadata": {}, "data": {"image/png": o.get("data", "")}})
        elif kind == "error":
            out.append({"output_type": "error", "ename": o.get("ename", "Error"), "evalue": o.get("evalue", ""),
                        "traceback": (o.get("traceback") or "").splitlines()})
    return out


def export_ipynb(user, notebook_id: str) -> tuple[str, str]:
    doc = get_owned(user, notebook_id)
    env = _engine().environment()
    cells = []
    for c in doc["cells"]:
        base = {"cell_type": c["cell_type"], "id": c["cell_id"], "metadata": {}, "source": c["source"]}
        if c["cell_type"] == "code":
            base.update({"execution_count": c.get("execution_count"), "outputs": _nb_outputs(c)})
        cells.append(base)
    notebook = {"nbformat": 4, "nbformat_minor": 5, "cells": cells,
                "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                             "language_info": {"name": "python", "version": env.get("python")},
                             "materials_platform": {"project": doc["project"], "connected": doc.get("connected")}}}
    return doc["name"], json.dumps(notebook, indent=1)
