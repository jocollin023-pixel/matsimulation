"""Phonons, harmonic and quasi-harmonic thermodynamics, lattice thermal conductivity
with pw.x (compute nodes).

All three engines use finite displacements: pw.x computes the forces of displaced
supercells, phonopy (or phono3py) builds the force constants. Calculations use the
standard primitive cell of the input structure so that the band path, the DOS and the
per-cell thermodynamics refer to one cell.

``qe_phonons``
    Supercell with every edge at least ``phonon_min_length`` (diagonal multiple of the
    primitive cell),
    displacements of ``phonon_displacement``; phonon dispersion along the high-symmetry
    path, phonon DOS,
    frequencies and modes at Γ, dynamical stability (imaginary frequencies), and the
    harmonic heat capacity,
    vibrational entropy and Helmholtz free energy up to ``thermal_t_max``. The document
    has the shape of
    atomate2's PhononBSDOSDoc, so the platform's phonon normalizer reads it unchanged.

``qe_qha``
    Quasi-harmonic approximation at zero pressure: ``qha_points`` volumes spanning
    ±``qha_strain`` of the
    relaxed volume, positions relaxed and phonons computed at each, combined by
    phonopy's QHA: Gibbs free
    energy G(T), equilibrium volume V(T), volumetric thermal expansion α(T), isothermal
    bulk modulus B(T) and
    the constant-pressure heat capacity Cp(T).

``qe_thermal_conductivity``
    Lattice thermal conductivity κ(T) from third-order force constants in the
    relaxation-time approximation
    (phono3py, an optional package that must be installed in the worker environment).
    Costly: hundreds of
    supercell calculations even for small cells.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.phonons import (
    T_STEP,
    force_constants,
    harmonic_thermo,
    phonon_document,
    qha_document,
    thermal_conductivity,
)
from backend.engines.workflow.adapters.analysis.structures import (
    as_structure,
    ase_atoms,
    primitive,
)
from backend.engines.workflow.adapters.qe.engine import (
    atoms_of,
    relax,
    single_point,
    structure_of,
)


def displaced_forces(cells, settings: dict, prefix: str) -> np.ndarray:
    """pw.x forces of every displaced supercell, drift (net force) removed."""
    out = []
    for i, cell in enumerate(cells, start=1):
        if cell is None:  # phono3py skips pairs beyond a cutoff
            out.append(None)
            continue
        forces = np.asarray(
            single_point(ase_atoms(cell), settings, f"{prefix}_{i:04d}")["forces"]
        )
        out.append(forces - forces.mean(axis=0))
    n_atoms = next(len(f) for f in out if f is not None)
    return np.asarray([np.zeros((n_atoms, 3)) if f is None else f for f in out])


@job
def qe_phonons(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    phonon, matrix, n_disp = force_constants(prim, settings, forces=displaced_forces)
    return phonon_document(
        prim, phonon, matrix, n_disp, float(settings["thermal_t_max"]), "qe"
    )


@job
def qe_qha(structure: dict, settings: dict) -> dict:

    prim = primitive(structure)
    n, span = int(settings["qha_points"]), float(settings["qha_strain"])
    t_max = float(settings["thermal_t_max"])
    volumes, energies, free, cv, entropy, temps = [], [], [], [], [], None
    for i, factor in enumerate(np.linspace(1 - span, 1 + span, n), start=1):
        atoms = atoms_of(prim.as_dict())
        atoms.set_cell(atoms.cell * factor ** (1.0 / 3.0), scale_atoms=True)
        relaxed, result, _ = relax(atoms, settings, f"qha_v{i}")
        cell = as_structure(structure_of(relaxed))
        phonon, _, _ = force_constants(
            cell, settings, prefix=f"qha_v{i}_ph", forces=displaced_forces
        )
        # one more temperature step than reported: phonopy's QHA drops the last one
        thermo = harmonic_thermo(phonon, t_max + 2 * T_STEP)
        volumes.append(float(relaxed.get_volume()))
        energies.append(result["energy"])
        free.append(thermo["free_energy"])
        cv.append(thermo["heat_capacity"])
        entropy.append(thermo["entropy"])
        temps = np.asarray(thermo["temperatures"], dtype=float)
    return qha_document(
        prim, volumes, energies, free, cv, entropy, temps, n, span, t_max, "qe"
    )


@job
def qe_thermal_conductivity(structure: dict, settings: dict) -> dict:
    from backend.engines.workflow.adapters.errors import ToolMissing

    missing = ToolMissing(
        "Lattice thermal conductivity needs phono3py, which is not installed in the"
        " worker environment (an administrator installs it; see docs/modeling"
        " program/qe-properties.md)."
    )
    doc = thermal_conductivity(
        structure, settings, forces=displaced_forces, source="pw.x", missing=missing
    )
    return {**doc, "program": "qe", "dir_name": str(Path.cwd())}
