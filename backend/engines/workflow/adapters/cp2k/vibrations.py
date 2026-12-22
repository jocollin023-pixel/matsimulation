"""Phonons and quasi-harmonic thermodynamics with CP2K (compute nodes).

Finite displacements, exactly as the Quantum ESPRESSO engines: CP2K computes the forces
of the displaced supercells, phonopy builds the force constants
(:mod:`analysis.phonons`). Calculations use the standard primitive cell of the input
structure.

``cp2k_phonons``
    Supercell with every width at least ``phonon_min_length``, displacements of
    ``phonon_displacement``: phonon
    dispersion along the high-symmetry path, phonon DOS, Γ frequencies, dynamical
    stability and the harmonic
    F, S, Cv and U up to ``thermal_t_max`` (atomate2 PhononBSDOSDoc shape). No
    non-analytical (LO-TO) correction:
    the dielectric property gives the Born charges and ε∞ of polar insulators.
``cp2k_qha``
    ``qha_points`` volumes within ±``qha_strain`` of the relaxed volume, positions
    relaxed (GEO_OPT) and phonons
    at each, combined by phonopy's QHA at P = 0: G(T), V(T), α(T), B(T) and Cp(T).
"""

from __future__ import annotations

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.phonons import (
    T_STEP,
    force_constants,
    harmonic_thermo,
    phonon_document,
    qha_document,
)
from backend.engines.workflow.adapters.analysis.structures import (
    ase_atoms,
    from_ase,
    primitive,
)
from backend.engines.workflow.adapters.cp2k.engine import (
    as_structure,
    ground_state,
    relax,
)


def displaced_forces(cells, settings: dict, prefix: str, **options) -> np.ndarray:
    """CP2K forces (eV/Å) of every displaced supercell, net force removed
    (``ground_state`` options)."""
    out = []
    for i, cell in enumerate(cells, start=1):
        result = ground_state(
            from_ase(ase_atoms(cell)), settings, f"{prefix}_{i:04d}", **options
        )
        forces = np.asarray(result["forces"], dtype=float)
        out.append(forces - forces.mean(axis=0))
    return np.asarray(out)


@job
def cp2k_phonons(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    phonon, matrix, n_disp = force_constants(prim, settings, forces=displaced_forces)
    doc = phonon_document(
        prim, phonon, matrix, n_disp, float(settings["thermal_t_max"]), "cp2k"
    )
    doc["method"] = (
        "Finite displacements (phonopy) with CP2K forces; no LO-TO (non-analytical)"
        f" correction. Supercell {np.diag(matrix).tolist()} of the primitive cell,"
        f" {n_disp} displacement(s)."
    )
    return doc


@job
def cp2k_qha(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    n, span = int(settings["qha_points"]), float(settings["qha_strain"])
    t_max = float(settings["thermal_t_max"])
    volumes, energies, free, cv, entropy, temps = [], [], [], [], [], None
    for i, factor in enumerate(np.linspace(1 - span, 1 + span, n), start=1):
        cell = prim.copy()
        cell.scale_lattice(prim.volume * factor)
        relaxed, result, _ = relax(cell, settings, f"qha_v{i}")
        relaxed = as_structure(relaxed)
        phonon, _, _ = force_constants(
            relaxed, settings, prefix=f"qha_v{i}_ph", forces=displaced_forces
        )
        # phonopy's QHA drops the last temperature
        thermo = harmonic_thermo(phonon, t_max + 2 * T_STEP)
        volumes.append(float(relaxed.volume))
        energies.append(result["energy"])
        free.append(thermo["free_energy"])
        cv.append(thermo["heat_capacity"])
        entropy.append(thermo["entropy"])
        temps = np.asarray(thermo["temperatures"], dtype=float)
    return qha_document(
        prim, volumes, energies, free, cv, entropy, temps, n, span, t_max, "cp2k"
    )
