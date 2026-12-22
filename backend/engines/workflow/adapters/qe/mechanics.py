"""Equation of state and elastic constants with pw.x (compute nodes).

``qe_eos``
    E(V) at ``eos_points`` volumes spanning ±``eos_strain`` of the relaxed volume
    (atomic positions relaxed
    at each fixed cell), fitted with four EOS forms (pymatgen). Reports the
    energy-volume curve, the pressure
    at every volume (from the pw.x stress), V0, E0, B0, B0' and the equilibrium
    structure (positions relaxed
    at the fitted V0). The document has the shape of atomate2's EOS output, so the
    platform's EOS
    normalizer and plot read it unchanged.

``qe_elastic``
    Second-order elastic constants from stress-strain: the six independent strains at
    four magnitudes
    (pymatgen ``DeformedStructureSet``), positions relaxed in every strained cell,
    stresses from pw.x, fit with
    ``ElasticTensor.from_independent_strains`` (residual stress of the unstrained cell
    subtracted). Derived:
    Voigt/Reuss/Hill bulk and shear moduli, Young's modulus, Poisson's ratio, universal
    anisotropy, and the
    mechanical (Born) stability test: all eigenvalues of the 6x6 stiffness matrix
    positive.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.mechanics import (
    EV_PER_A3_TO_GPA,
    elastic_summary,
    eos_fits,
    pressure_gpa,
    strain_set,
)
from backend.engines.workflow.adapters.analysis.structures import as_structure
from backend.engines.workflow.adapters.qe.engine import (
    atoms_of,
    relax,
    single_point,
    structure_of,
)


def _scaled(atoms, volume_factor: float):
    out = atoms.copy()
    out.set_cell(atoms.cell * volume_factor ** (1.0 / 3.0), scale_atoms=True)
    return out


@job
def qe_eos(structure: dict, settings: dict) -> dict:
    atoms0 = atoms_of(structure)
    n, span = int(settings["eos_points"]), float(settings["eos_strain"])
    volumes, energies, pressures = [], [], []
    for i, factor in enumerate(np.linspace(1.0 - span, 1.0 + span, n)):
        relaxed, result, _ = relax(
            _scaled(atoms0, float(factor)), settings, f"eos_{i + 1:02d}", cell=False
        )
        volumes.append(float(relaxed.get_volume()))
        energies.append(result["energy"])
        pressures.append(pressure_gpa(result["stress"]))
    fits = eos_fits(volumes, energies)
    best = fits.get("birch_murnaghan") or {}
    equilibrium = None
    if "v0" in best and min(volumes) <= best["v0"] <= max(volumes):
        relaxed, result, _ = relax(
            _scaled(atoms0, best["v0"] / atoms0.get_volume()),
            settings,
            "eos_v0",
            cell=False,
        )
        equilibrium = {
            "structure": structure_of(relaxed),
            "volume": float(relaxed.get_volume()),
            "energy": result["energy"],
            "pressure_gpa": pressure_gpa(result["stress"]),
        }
    warnings = []
    if "v0" in best and not min(volumes) <= best["v0"] <= max(volumes):
        warnings.append(
            "The fitted equilibrium volume lies outside the sampled range: relax the"
            " structure first or widen the volume range."
        )
    return {
        "relax": {"volume": volumes, "energy": energies, "EOS": fits},
        "pressure_gpa": pressures,
        "equilibrium": equilibrium,
        "n_atoms": len(atoms0),
        "warnings": warnings,
        "program": "qe",
        "dir_name": str(Path.cwd()),
    }


@job
def qe_elastic(structure: dict, settings: dict) -> dict:
    from pymatgen.analysis.elasticity import ElasticTensor, Stress

    s = as_structure(structure)
    reference = single_point(atoms_of(structure), settings, "elastic_ref")
    eq_stress = Stress(np.asarray(reference["stress"]) * EV_PER_A3_TO_GPA)
    dss = strain_set(s, float(settings["elastic_strain"]))
    strains, stresses = [], []
    for i, (deformation, deformed) in enumerate(zip(dss.deformations, dss)):
        _, result, _ = relax(
            atoms_of(deformed.as_dict()), settings, f"elastic_{i + 1:02d}", cell=False
        )
        strains.append(deformation.green_lagrange_strain)
        stresses.append(Stress(np.asarray(result["stress"]) * EV_PER_A3_TO_GPA))
    tensor = ElasticTensor.from_independent_strains(
        strains, stresses, eq_stress=eq_stress, vasp=False
    )
    summary = elastic_summary(tensor, s)
    warnings = []
    residual = float(np.abs(eq_stress).max())
    if residual > 1.0:
        warnings.append(
            f"The unstrained cell has a residual stress of {residual:.2f} GPa: relax"
            " the structure with tighter settings for accurate elastic constants."
        )
    return {
        **summary,
        "fitting_method": "independent strains, pw.x stresses",
        "order": 2,
        "n_deformations": len(strains),
        "residual_stress_gpa": residual,
        "warnings": warnings,
        "structure": structure,
        "program": "qe",
        "dir_name": str(Path.cwd()),
    }
