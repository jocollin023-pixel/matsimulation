"""Export calculations and results as JSON, CIF or CSV (next.md C1).

* **JSON**: everything the API shows about a calculation: detail, results overview,
  every available normalized result kind and the structures.
* **CIF**: the final (calculated) structure, or the input structure when there is none
  yet.
* **CSV**: one row per calculation with the headline scalar values.

One calculation gives one file. Several give a ZIP of per-calculation files for JSON and
CIF, and a single CSV with one row each. Visibility is the same as for the calculation
itself.
"""

from __future__ import annotations

import csv
import io
import json
import warnings
import zipfile
from dataclasses import dataclass

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import results_service
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.serializers import calculation_detail
from backend.common.exceptions import NotFound

FORMATS = ("json", "cif", "csv")
MAX_BULK = 200
CSV_COLUMNS = [
    "calculation_id",
    "material",
    "formula",
    "elements",
    "program",
    "properties",
    "method",
    "profile",
    "status",
    "outcome",
    "submitted_at",
    "completed_at",
    "energy_ev",
    "energy_per_atom_ev",
    "band_gap_ev",
    "is_metal",
    "efermi_ev",
    "max_force_ev_per_angstrom",
]


@dataclass
class ExportFile:
    filename: str
    content: bytes
    content_type: str


def _check_format(fmt) -> str:
    if fmt not in FORMATS:
        raise ValidationError({"format": [f"Must be one of: {', '.join(FORMATS)}."]})
    return fmt


def _visible(user, calc_id: str) -> dict:
    repo = CalculationRepository()
    doc = repo.get(calc_id) if user.is_admin else repo.get_visible(user.id, calc_id)
    if doc is None:
        raise NotFound(f"Calculation not found: {calc_id}.")
    return doc


def _json_document(user, doc: dict) -> dict:
    overview = results_service.overview(doc)
    return {
        "calculation": calculation_detail(
            doc, viewer_id=user.id, viewer_is_admin=user.is_admin
        ),
        "results_overview": overview,
        "results": {
            kind: results_service.kind_results(doc, kind)
            for kind in overview["available"]
        },
        "structures": results_service.structures(doc),
    }


def _cif(doc: dict) -> str:
    from pymatgen.core import Structure
    from pymatgen.io.cif import CifWriter

    structures = results_service.structures(doc)
    data = structures.get("final") or structures.get("initial")
    if not data:
        raise NotFound(f"No structure is available for {doc['calculation_id']}.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return str(CifWriter(Structure.from_dict(data)))


def _csv_row(doc: dict) -> dict:
    material = doc.get("material") or {}
    summary = doc.get("result_summary") or {}
    if doc.get("status") in ("completed", "partially_completed"):
        # also refreshes the cached result_summary
        overview = results_service.overview(doc)
        summary = doc.get("result_summary") or results_service.result_summary(
            None, overview.get("band_gap"), overview.get("available", [])
        )
    return {
        "calculation_id": doc["calculation_id"],
        "material": material.get("name"),
        "formula": material.get("formula"),
        "elements": " ".join(material.get("elements") or []),
        "program": doc.get("program_id"),
        "properties": ";".join(doc.get("properties") or []),
        "method": doc.get("method"),
        "profile": doc.get("profile_id"),
        "status": doc.get("status"),
        "outcome": doc.get("outcome"),
        "submitted_at": (
            doc["submitted_at"].isoformat() if doc.get("submitted_at") else ""
        ),
        "completed_at": (
            doc["completed_at"].isoformat() if doc.get("completed_at") else ""
        ),
        **{
            k: summary.get(k)
            for k in (
                "energy_ev",
                "energy_per_atom_ev",
                "band_gap_ev",
                "is_metal",
                "efermi_ev",
                "max_force_ev_per_angstrom",
            )
        },
    }


def _csv(docs: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    for doc in docs:
        writer.writerow({k: "" if v is None else v for k, v in _csv_row(doc).items()})
    return buffer.getvalue().encode("utf-8")


def _one(user, doc: dict, fmt: str) -> ExportFile:
    calc_id = doc["calculation_id"]
    if fmt == "json":
        body = json.dumps(_json_document(user, doc), indent=2, default=str).encode(
            "utf-8"
        )
        return ExportFile(f"{calc_id}.json", body, "application/json")
    if fmt == "cif":
        return ExportFile(f"{calc_id}.cif", _cif(doc).encode("utf-8"), "chemical/x-cif")
    return ExportFile(f"{calc_id}.csv", _csv([doc]), "text/csv")


def export_one(user, calc_id: str, fmt) -> ExportFile:
    fmt = _check_format(fmt)
    result = _one(user, _visible(user, calc_id), fmt)
    AuditLog().record(
        "calculation.exported",
        actor_id=user.id,
        target_type="calculation",
        target_id=calc_id,
        details={"format": fmt},
    )
    return result


def export_many(user, ids, fmt) -> ExportFile:
    fmt = _check_format(fmt)
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise ValidationError({"ids": ["Give a non-empty list of calculation ids."]})
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_BULK:
        raise ValidationError(
            {"ids": [f"Export at most {MAX_BULK} calculations at once."]}
        )
    docs = [_visible(user, i) for i in ids]
    if fmt == "csv":
        result = ExportFile("calculations.csv", _csv(docs), "text/csv")
    else:
        buffer = io.BytesIO()
        skipped = []
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for doc in docs:
                try:
                    item = _one(user, doc, fmt)
                except (
                    NotFound
                    # e.g. no structure yet: note it instead of failing the export
                ) as exc:
                    skipped.append(f"{doc['calculation_id']}: {exc.detail}")
                    continue
                archive.writestr(item.filename, item.content)
            if skipped:
                archive.writestr("SKIPPED.txt", "\n".join(skipped) + "\n")
        result = ExportFile(
            f"calculations-{fmt}.zip", buffer.getvalue(), "application/zip"
        )
    AuditLog().record(
        "calculation.exported",
        actor_id=user.id,
        target_type="calculation",
        target_id=None,
        details={"format": fmt, "count": len(ids), "ids": ids[:50]},
    )
    return result
