"""Point defects and migration barriers with CP2K (compute nodes).

The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
:func:`analysis.defects.vacancy_migration`): vacancies, self-interstitials, dopant
substitutions/interstitials and dopant-vacancy complexes in a supercell at least
``defect_min_length`` wide, relaxed at fixed lattice, spin-polarized; for insulators the
charge states −``defect_charges`` … +``defect_charges`` (CP2K ``CHARGE`` with a
neutralizing background), point-charge image correction with ε = ``defect_dielectric``,
Hartree-potential alignment, transition and optical levels, Kohn-Sham levels, density
differences and complex binding energies; climbing-image NEB for vacancy hops.

CP2K specifics: every defect cell runs at the Γ point (supercells); the band edges (VBM,
CBM) come from the Γ-point eigenvalues and occupations of the ``.pdos`` files (``NLUMO``
empty states), the alignment from the Hartree-potential cube and the density difference
from the electron-density cubes.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.defects import (
    DefectBackend,
    defect_study,
    vacancy_migration,
)
from backend.engines.workflow.adapters.analysis.fields import field_entry
from backend.engines.workflow.adapters.cp2k.electronic import CUBES, read_pdos_file
from backend.engines.workflow.adapters.cp2k.energetics import reference_energy
from backend.engines.workflow.adapters.cp2k.engine import (
    base_document,
    ground_state,
    relax,
)

EDGE_NLUMO = 8
DEFECT_EXTRA = {"print_pdos": True, "print_v_hartree": True, "print_e_density": True}
DEFECT_OVERRIDES = {
    "FORCE_EVAL": {
        "DFT": {
            "PRINT": {
                "PDOS": {"NLUMO": EDGE_NLUMO},
                "V_HARTREE_CUBE": {"STRIDE": "1 1 1"},
                "E_DENSITY_CUBE": {"STRIDE": "1 1 1"},
            }
        }
    }
}


def edges_from_pdos(files: list[Path]) -> dict:
    """{vbm, cbm, bandgap} (eV) from the eigenvalues and occupations of CP2K
    ``.pdos`` files (all kinds, spins)."""
    occupied, empty = [], []
    for path in files:
        data = read_pdos_file(path)
        occ = np.asarray(data["occupations"], dtype=float)
        if occ.size == 0:
            continue
        full = max(float(occ.max()), 1e-12)
        e = np.asarray(data["energies"], dtype=float)
        occupied += e[occ > 0.5 * full].tolist()
        empty += e[occ <= 0.5 * full].tolist()
    vbm = max(occupied) if occupied else None
    cbm = min(empty) if empty else None
    gap = None if vbm is None or cbm is None else max(0.0, cbm - vbm)
    return {"vbm": vbm, "cbm": cbm, "bandgap": gap}


def with_edges(result: dict) -> dict:
    """``result`` with VBM, CBM and gap from the run's ``.pdos`` files (kept if
    already known)."""
    if result.get("vbm") is not None or not result.get("dir_name"):
        return result
    files = sorted(Path(result["dir_name"]).glob("*.pdos"))
    if not files:
        return result
    edges = edges_from_pdos(files)
    return {**result, **{k: v for k, v in edges.items() if v is not None}}


def _cube(result: dict, key: str):
    from ase.io.cube import read_cube_data

    pattern, factor, _ = CUBES[key]
    path = (
        next(Path(result["dir_name"]).glob(pattern), None)
        if result.get("dir_name")
        else None
    )
    if path is None:
        return None
    data, _ = read_cube_data(str(path))
    return np.asarray(data, dtype=float) * factor


def cp2k_backend(settings: dict) -> DefectBackend:
    options = {"kpoints": "gamma", "extra": DEFECT_EXTRA, "overrides": DEFECT_OVERRIDES}

    def relaxed(cell, name, q):
        structure, result, history = relax(cell, settings, name, charge=q, **options)
        return structure, with_edges(result), history

    return DefectBackend(
        program="CP2K",
        host=lambda cell: with_edges(
            ground_state(cell, settings, "defect_host", **options)
        ),
        relax=relaxed,
        single=lambda cell, name, q: with_edges(
            ground_state(cell, settings, name, charge=q, **options)
        ),
        hartree=lambda result: _cube(result, "hartree_potential"),
        density=lambda result: _cube(result, "density"),
        field_entry=field_entry,
        reference=lambda el: reference_energy(el, settings),
    )


@job
def cp2k_defects(structure: dict, settings: dict) -> dict:
    host, defects = defect_study(structure, settings, cp2k_backend(settings))
    defects["notes"].append(
        "CP2K at the Γ point of the supercell; band edges from the Γ-point eigenvalues."
    )
    return base_document(host, defects=defects)


@job
def cp2k_migration(structure: dict, settings: dict) -> dict:
    host, migration = vacancy_migration(
        structure,
        settings,
        lambda s, name: relax(s, settings, name, kpoints="gamma"),
        lambda s, name: ground_state(s, settings, name, kpoints="gamma"),
        "CP2K",
    )
    return base_document(host, migration=migration)
