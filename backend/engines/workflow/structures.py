"""Structure parsing and validation (webapp.md 4.3 step 1). Uploaded files are
untrusted.

Accepts CIF and POSCAR/CONTCAR text. Checks file type, size, readability, lattice,
species, ordering and interatomic distances. Produces a canonical pymatgen
structure, a summary of facts, and a content hash. The hash identifies the exact
structure: same lattice, species and positions (webapp.md 6.4 — never just the formula).
"""

from __future__ import annotations

import hashlib
import json
import warnings
from dataclasses import dataclass

import numpy as np
from pymatgen.core import Structure
from pymatgen.core.periodic_table import DummySpecies, Element
from pymatgen.io.cif import CifParser
from pymatgen.io.vasp import Poscar
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

from backend.engines.workflow.adapters.base import StructureFacts

CIF_EXTENSIONS = (".cif",)
POSCAR_NAMES = ("poscar", "contcar")
POSCAR_EXTENSIONS = (".vasp", ".poscar")


@dataclass(frozen=True)
class StructureLimits:
    max_bytes: int = 2 * 1024 * 1024
    max_sites: int = 500
    min_lattice_length: float = 1.0  # Å
    max_lattice_length: float = 100.0  # Å
    min_interatomic_distance: float = 0.5  # Å
    symprec: float = 0.1


class StructureError(ValueError):
    """The upload is not an acceptable periodic structure. The message is
    user-facing."""


@dataclass
class ParsedStructure:
    structure: Structure
    file_format: str
    facts: StructureFacts
    summary: dict
    content_hash: str


def detect_format(filename: str) -> str:
    name = filename.strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    if name.endswith(CIF_EXTENSIONS):
        return "cif"
    stem = name.split(".", 1)[0]
    if (
        stem in POSCAR_NAMES
        or name.endswith(POSCAR_EXTENSIONS)
        or name.startswith(POSCAR_NAMES)
    ):
        return "poscar"
    raise StructureError(
        "Unsupported file type. Upload a CIF file (.cif) or a VASP POSCAR/CONTCAR file."
    )


def _parse(text: str, fmt: str) -> Structure:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            if fmt == "cif":
                structures = CifParser.from_str(text).parse_structures(primitive=False)
                if not structures:
                    raise StructureError("The CIF file contains no readable structure.")
                if len(structures) > 1:
                    raise StructureError(
                        "The CIF file contains several structures; upload one structure"
                        " per file."
                    )
                return structures[0]
            return Poscar.from_str(text).structure
        except StructureError:
            raise
        except Exception as exc:  # noqa: BLE001 - any parser failure is a user error
            raise StructureError(
                f"The file could not be read as {fmt.upper()}."
            ) from exc


def _validate(structure: Structure, limits: StructureLimits) -> None:
    if len(structure) == 0:
        raise StructureError("The structure contains no atoms.")
    if len(structure) > limits.max_sites:
        raise StructureError(
            f"The structure has {len(structure)} atoms; the maximum is"
            f" {limits.max_sites}."
        )
    if not structure.is_ordered:
        raise StructureError(
            "The structure has partial occupancies (disorder). Upload an ordered"
            " structure."
        )
    for species in structure.composition.elements:
        if isinstance(species, DummySpecies) or not isinstance(
            Element(species.symbol), Element
        ):
            raise StructureError(f"Unknown or placeholder species: {species}.")
    lattice = structure.lattice
    if not np.isfinite(lattice.matrix).all() or lattice.volume <= 1e-3:
        raise StructureError("The lattice is invalid (zero or negative volume).")
    for length in lattice.abc:
        if not limits.min_lattice_length <= length <= limits.max_lattice_length:
            raise StructureError(
                f"Lattice lengths must be between {limits.min_lattice_length} and "
                f"{limits.max_lattice_length} Å (found {length:.3f} Å)."
            )
    for angle in lattice.angles:
        if not 10.0 <= angle <= 170.0:
            raise StructureError(f"Lattice angle {angle:.1f}° is not physical.")
    if len(structure) > 1:
        distances = structure.distance_matrix
        np.fill_diagonal(distances, np.inf)
        shortest = float(distances.min())
        if shortest < limits.min_interatomic_distance:
            raise StructureError(
                f"Two atoms are only {shortest:.3f} Å apart (minimum"
                f" {limits.min_interatomic_distance} Å). Check for overlapping or"
                " duplicated atoms."
            )
    elif min(structure.lattice.abc) < limits.min_interatomic_distance:
        raise StructureError("The atom overlaps with its periodic image.")


def content_hash(structure: Structure) -> str:
    """Stable hash of lattice, species and fractional positions (rounded),
    independent of site order."""
    lattice = [round(float(x), 5) for x in structure.lattice.matrix.flatten()]
    sites = sorted(
        (
            site.specie.symbol,
            *[round(float(c) % 1.0, 5) % 1.0 for c in site.frac_coords],
        )
        for site in structure
    )
    payload = json.dumps({"lattice": lattice, "sites": sites}, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def facts_and_summary(
    structure: Structure, symprec: float
) -> tuple[StructureFacts, dict]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            sga = SpacegroupAnalyzer(structure, symprec=symprec)
            sg_symbol, sg_number = (
                sga.get_space_group_symbol(),
                sga.get_space_group_number(),
            )
            crystal_system = sga.get_crystal_system()
            n_ineq = len(sga.get_symmetrized_structure().equivalent_indices)
        except Exception:  # noqa: BLE001 - symmetry detection can fail on odd cells
            sg_symbol, sg_number, crystal_system, n_ineq = (
                "P1",
                1,
                "triclinic",
                len(structure),
            )
    lattice = structure.lattice
    facts = StructureFacts(
        n_sites=len(structure),
        elements=tuple(sorted(e.symbol for e in structure.composition.elements)),
        abc=tuple(round(float(x), 6) for x in lattice.abc),
        angles=tuple(round(float(x), 4) for x in lattice.angles),
        reciprocal_abc=tuple(
            round(float(x), 6) for x in lattice.reciprocal_lattice.abc
        ),
        volume=round(float(lattice.volume), 6),
        spacegroup_number=int(sg_number),
        n_inequivalent_sites=int(n_ineq),
    )
    summary = {
        "formula": structure.composition.formula.replace(" ", ""),
        "reduced_formula": structure.composition.reduced_formula,
        "n_sites": facts.n_sites,
        "elements": list(facts.elements),
        "lattice": {
            "a": facts.abc[0],
            "b": facts.abc[1],
            "c": facts.abc[2],
            "alpha": facts.angles[0],
            "beta": facts.angles[1],
            "gamma": facts.angles[2],
            "volume": facts.volume,
        },
        "density": round(float(structure.density), 4),
        "spacegroup": {
            "symbol": sg_symbol,
            "number": int(sg_number),
            "crystal_system": crystal_system,
        },
    }
    return facts, summary


def facts_to_dict(facts: StructureFacts) -> dict:
    return {
        "n_sites": facts.n_sites,
        "elements": list(facts.elements),
        "abc": list(facts.abc),
        "angles": list(facts.angles),
        "reciprocal_abc": list(facts.reciprocal_abc),
        "volume": facts.volume,
        "spacegroup_number": facts.spacegroup_number,
        "n_inequivalent_sites": facts.n_inequivalent_sites,
    }


def parse_structure(
    filename: str, content: str, limits: StructureLimits | None = None
) -> ParsedStructure:
    limits = limits or StructureLimits()
    if len(content.encode("utf-8")) > limits.max_bytes:
        raise StructureError(f"The file is larger than {limits.max_bytes // 1024} KB.")
    if "\x00" in content:
        raise StructureError("The file is not a text structure file.")
    fmt = detect_format(filename)
    structure = _parse(content, fmt)
    _validate(structure, limits)
    structure = structure.copy()
    structure.remove_oxidation_states()
    facts, summary = facts_and_summary(structure, limits.symprec)
    return ParsedStructure(
        structure=structure,
        file_format=fmt,
        facts=facts,
        summary=summary,
        content_hash=content_hash(structure),
    )
