"""Structure editor and plotter (next.md E).

**Structure editor.** Operations on a pymatgen structure, applied in order:

* ``substitute``: replace an element with another, for all sites or a fraction of them
  (``fraction``; the first ``round(fraction * n)`` sites of that element, so the result
  is reproducible). This changes the composition.
* ``supercell``: ``[a, b, c]`` multiples or a 3x3 matrix.
* ``vacancy``: remove the site at ``site`` (0-based index).
* ``substitution_defect``: replace the species of one site.
* ``interstitial``: add a species at fractional coordinates.

Every result goes through the same checks as an upload (written as CIF and parsed with
``parse_structure``), so the editor can never produce a structure a calculation would
refuse. Results are previewed, exported (CIF/POSCAR/JSON) or saved as a material for a
calculation.

**Plotter.** An uploaded JSON file of a pymatgen ``BandStructure(SymmLine)``, ``Dos``/
``CompleteDos``, ``PhononBandStructureSymmLine`` or ``PhononDos`` is decoded and
normalized with the same code as calculation results, so the frontend draws it with the
same plots.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.materials.repository import MaterialRepository, to_public
from backend.engines.workflow.results.normalize import NormalizationError, normalize
from backend.engines.workflow.structures import StructureError, parse_structure

MAX_OPS = 20
MAX_PLOT_BYTES = 20 * 1024 * 1024
EXPORT_FORMATS = ("cif", "poscar", "json")


@dataclass
class ExportFile:
    filename: str
    content: bytes
    content_type: str


def _structure(data):
    from pymatgen.core import Structure

    if (
        not isinstance(data, dict)
        or data.get("@class") not in (None, "Structure")
        or "lattice" not in data
    ):
        raise ValidationError(
            {"structure": ["Must be a pymatgen Structure (as a dict)."]}
        )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return Structure.from_dict(data)
    except Exception:  # noqa: BLE001
        raise ValidationError(
            {"structure": ["The structure could not be read."]}
        ) from None


def _cif(structure) -> str:
    from pymatgen.io.cif import CifWriter

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return str(CifWriter(structure))


def checked(structure, limits):
    """The structure re-read through the upload checks (raises ValidationError with
    the reason)."""
    if len(structure) > limits.max_sites:
        raise ValidationError(
            {
                "structure": [
                    f"The structure has {len(structure)} sites; the limit is "
                    f"{limits.max_sites}."
                ]
            }
        )
    if len(structure) > 1:
        # Checked before writing CIF: CIF readers merge (near-)coincident atoms and then
        # fail obscurely.
        import numpy as np

        distances = structure.distance_matrix + np.eye(len(structure)) * 1e9
        shortest = float(distances.min())
        if shortest < limits.min_interatomic_distance:
            raise ValidationError(
                {
                    "structure": [
                        f"Two atoms are only {shortest:.3f} Å apart (minimum "
                        f"{limits.min_interatomic_distance} Å). Move the added atom."
                    ]
                }
            )
    try:
        return parse_structure("edited.cif", _cif(structure), limits)
    except StructureError as exc:
        raise ValidationError({"structure": [str(exc)]}) from exc


def _element(value, field: str) -> str:
    from pymatgen.core import Element

    try:
        return Element(str(value).strip().capitalize()).symbol
    except (ValueError, KeyError):
        raise ValidationError({field: [f"'{value}' is not an element."]}) from None


def _site(structure, value, field: str) -> int:
    try:
        index = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: ["Must be a site number."]}) from None
    if not 0 <= index < len(structure):
        raise ValidationError(
            {field: [f"Site {index} does not exist (0-{len(structure) - 1})."]}
        )
    return index


def apply(structure, op: dict, i: int):
    kind = op.get("type") if isinstance(op, dict) else None
    f = f"ops[{i}]"
    if kind == "substitute":
        old, new = _element(op.get("from"), f + ".from"), _element(
            op.get("to"), f + ".to"
        )
        sites = [k for k, s in enumerate(structure) if s.specie.symbol == old]
        if not sites:
            raise ValidationError({f + ".from": [f"The structure has no {old}."]})
        fraction = float(op.get("fraction", 1.0))
        if not 0 < fraction <= 1:
            raise ValidationError({f + ".fraction": ["Must be in (0, 1]."]})
        count = max(1, round(fraction * len(sites)))
        for k in sites[:count]:
            structure.replace(k, new)
    elif kind == "supercell":
        matrix = op.get("matrix")
        try:
            if (
                isinstance(matrix, list)
                and len(matrix) == 3
                and all(isinstance(x, (int, float)) for x in matrix)
            ):
                scaling = [int(x) for x in matrix]
                if any(x < 1 or x > 10 for x in scaling):
                    raise ValueError
            else:
                scaling = [[int(x) for x in row] for row in matrix]
                if len(scaling) != 3 or any(len(r) != 3 for r in scaling):
                    raise ValueError
        except (TypeError, ValueError):
            raise ValidationError(
                {f + ".matrix": ["Use [na, nb, nc] (1-10) or a 3x3 integer matrix."]}
            ) from None
        structure.make_supercell(scaling)
    elif kind == "vacancy":
        structure.remove_sites([_site(structure, op.get("site"), f + ".site")])
    elif kind == "substitution_defect":
        structure.replace(
            _site(structure, op.get("site"), f + ".site"),
            _element(op.get("species"), f + ".species"),
        )
    elif kind == "interstitial":
        coords = op.get("frac_coords")
        if not (
            isinstance(coords, list)
            and len(coords) == 3
            and all(isinstance(c, (int, float)) for c in coords)
        ):
            raise ValidationError(
                {f + ".frac_coords": ["Give three fractional coordinates."]}
            )
        structure.append(
            _element(op.get("species"), f + ".species"),
            coords,
            coords_are_cartesian=False,
            validate_proximity=False,
        )
    else:
        raise ValidationError(
            {
                f
                + ".type": [
                    "Use substitute, supercell, vacancy, substitution_defect or "
                    "interstitial."
                ]
            }
        )
    return structure


def parse_file(filename, content, *, limits) -> dict:
    """A CIF/POSCAR text as a structure to edit (not saved to the user's materials)."""
    if not isinstance(filename, str) or not isinstance(content, str):
        raise ValidationError({"file": ["Give a file name and its text."]})
    try:
        parsed = parse_structure(filename, content, limits)
    except StructureError as exc:
        raise ValidationError({"file": [str(exc)]}) from exc
    return {"structure": parsed.structure.as_dict(), "summary": parsed.summary}


def transform(structure_data, ops, *, limits) -> dict:
    if not isinstance(ops, list) or len(ops) > MAX_OPS:
        raise ValidationError(
            {"ops": [f"Give a list of at most {MAX_OPS} operations."]}
        )
    structure = _structure(structure_data)
    for i, op in enumerate(ops):
        structure = apply(structure, op, i)
    parsed = checked(structure, limits)
    return {"structure": parsed.structure.as_dict(), "summary": parsed.summary}


def export(structure_data, fmt, *, limits) -> ExportFile:
    if fmt not in EXPORT_FORMATS:
        raise ValidationError(
            {"format": [f"Must be one of: {', '.join(EXPORT_FORMATS)}."]}
        )
    parsed = checked(_structure(structure_data), limits)
    s, name = parsed.structure, parsed.summary["reduced_formula"]
    if fmt == "cif":
        return ExportFile(f"{name}.cif", _cif(s).encode(), "chemical/x-cif")
    if fmt == "poscar":
        from pymatgen.io.vasp import Poscar

        return ExportFile("POSCAR", Poscar(s).get_str().encode(), "text/plain")
    return ExportFile(
        f"{name}.json", json.dumps(s.as_dict(), indent=1).encode(), "application/json"
    )


def save_material(user, structure_data, name, *, limits) -> dict:
    parsed = checked(_structure(structure_data), limits)
    repo = MaterialRepository()
    existing = repo.find_duplicate(user.id, parsed.content_hash)
    if existing:
        return {"material": to_public(existing), "duplicate": True}
    doc = repo.create(
        user.id,
        parsed,
        name=(str(name or "").strip() or parsed.summary["reduced_formula"])[:200],
        filename="structure-editor.cif",
        source={"type": "editor", "filename": "structure-editor.cif", "format": "cif"},
    )
    AuditLog().record(
        "material.uploaded",
        actor_id=user.id,
        target_type="material",
        target_id=doc["material_id"],
        details={"formula": doc["formula"], "via": "structure editor"},
    )
    return {"material": to_public(doc), "duplicate": False}


# --- plotter --------------------------------------------------------------------------


def parse_plot(content) -> dict:
    """Normalized plot data for an uploaded pymatgen JSON object."""
    if not isinstance(content, str) or not content.strip():
        raise ValidationError({"content": ["Upload a JSON file."]})
    if len(content.encode()) > MAX_PLOT_BYTES:
        raise ValidationError(
            {"content": [f"Files are limited to {MAX_PLOT_BYTES // (1024 * 1024)} MB."]}
        )
    try:
        raw = json.loads(content)
    except ValueError:
        raise ValidationError({"content": ["The file is not valid JSON."]}) from None
    cls = raw.get("@class") if isinstance(raw, dict) else None
    try:
        if cls in (
            "BandStructureSymmLine",
            "BandStructure",
            "LobsterBandStructureSymmLine",
        ):
            if cls == "BandStructure":
                raise ValidationError(
                    {
                        "content": [
                            "Only band structures along a k-path (BandStructureSymmLine) "
                            "can be plotted."
                        ]
                    }
                )
            return {
                "kind": "band_structure",
                "data": normalize(
                    "band_structure", {"tool_objects": {"bandstructure": raw}}
                ),
            }
        if cls in ("Dos", "CompleteDos", "LobsterCompleteDos"):
            return {
                "kind": "dos",
                "data": normalize("dos", {"tool_objects": {"dos": raw}}),
            }
        if cls == "PhononBandStructureSymmLine":
            return {
                "kind": "phonons",
                "data": normalize("phonons", {"phonon_bandstructure": raw}),
            }
        if cls in ("PhononDos", "CompletePhononDos"):
            return {
                "kind": "phonons",
                "data": normalize("phonons", {"phonon_dos": raw}),
            }
        # atomate2 doc
        if isinstance(raw, dict) and (
            "phonon_bandstructure" in raw or "phonon_dos" in raw
        ):
            return {"kind": "phonons", "data": normalize("phonons", raw)}
    except NormalizationError as exc:
        raise ValidationError({"content": [str(exc)]}) from exc
    except ValidationError:
        raise
    except Exception:  # noqa: BLE001 - a malformed object must not break the page
        raise ValidationError(
            {"content": [f"The {cls or 'file'} could not be read."]}
        ) from None
    raise ValidationError(
        {
            "content": [
                "Expected a pymatgen BandStructureSymmLine, Dos/CompleteDos, "
                "PhononBandStructureSymmLine or PhononDos JSON file."
            ]
        }
    )
