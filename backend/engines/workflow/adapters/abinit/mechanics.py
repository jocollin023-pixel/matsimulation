"""Equation of state, enthalpy and elastic constants with ABINIT (compute nodes).

``abinit_eos``
    E(V) at ``eos_points`` volumes spanning ±``eos_strain`` of the relaxed volume, atomic positions relaxed at
    every fixed cell (ABINIT ``ionmov 22``, ``optcell 0``); energies and stresses read from GSR.nc with abipy.
    Fitted with four EOS forms (pymatgen, the same helper as Quantum ESPRESSO): V0, E0, bulk modulus B0 and
    B0'. The equilibrium structure (positions relaxed at the fitted V0) gives the lattice parameters. The
    enthalpy H = E + PV at the pressure of every sampled cell (P from the ABINIT stress) is reported as well,
    so phases can be compared at a given pressure. The document has atomate2's EOS shape (``relax`` → volume,
    energy, EOS), read by the platform's EOS normalizer and plot.

``abinit_elastic``
    Second-order elastic constants from stress-strain: the six independent strains at four magnitudes
    (pymatgen ``DeformedStructureSet``), positions relaxed in every strained cell, stresses from ABINIT,
    ``ElasticTensor.from_independent_strains`` with the residual stress of the unstrained cell subtracted.
    Derived: Voigt/Reuss/Hill K and G, Young's modulus E, Poisson's ratio ν, the universal anisotropy index and
    the Born stability test (all eigenvalues of the 6x6 stiffness matrix positive). The stress-strain points
    are part of the document.
"""

from __future__ import annotations

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    EV_PER_A3_TO_GPA,
    as_structure,
    base_document,
    ground_state,
    pressure_gpa,
    relax,
)
from backend.engines.workflow.adapters.analysis.mechanics import elastic_summary, eos_fits, strain_set

GPA_A3_TO_EV = 1.0 / EV_PER_A3_TO_GPA


def _scaled(structure, volume_factor: float):
    s = as_structure(structure).copy()
    s.scale_lattice(s.volume * volume_factor)
    return s


def enthalpy_curve(volumes, energies, pressures) -> dict:
    """H = E + PV (eV) at the pressure of every sampled cell, ordered by pressure."""
    rows = sorted((p, e + p * GPA_A3_TO_EV * v, v) for v, e, p in zip(volumes, energies, pressures) if p is not None)
    return {"pressure_gpa": [round(r[0], 4) for r in rows], "enthalpy_ev": [round(r[1], 6) for r in rows],
            "volume": [round(r[2], 4) for r in rows]}


@job
def abinit_eos(structure: dict, settings: dict) -> dict:
    s0 = as_structure(structure)
    n, span = int(settings["eos_points"]), float(settings["eos_strain"])
    volumes, energies, pressures = [], [], []
    for i, factor in enumerate(np.linspace(1.0 - span, 1.0 + span, n)):
        relaxed, result, _ = relax(_scaled(s0, float(factor)), settings, f"eos_{i + 1:02d}")
        volumes.append(float(as_structure(relaxed).volume))
        energies.append(result["energy"])
        pressures.append(pressure_gpa(result["stress"]))
    fits = eos_fits(volumes, energies)
    best = fits.get("birch_murnaghan") or {}
    equilibrium, problems = None, []
    if "v0" in best and min(volumes) <= best["v0"] <= max(volumes):
        relaxed, result, _ = relax(_scaled(s0, best["v0"] / s0.volume), settings, "eos_v0")
        equilibrium = {"structure": relaxed, "volume": float(as_structure(relaxed).volume),
                       "energy": result["energy"], "pressure_gpa": pressure_gpa(result["stress"])}
    elif "v0" in best:
        problems.append("The fitted equilibrium volume lies outside the sampled range: relax the structure "
                        "first or widen the volume range.")
    return base_document(s0, relax={"volume": volumes, "energy": energies, "EOS": fits}, pressure_gpa=pressures,
                         enthalpy=enthalpy_curve(volumes, energies, pressures), equilibrium=equilibrium,
                         n_atoms=len(s0), warnings=problems)


@job
def abinit_elastic(structure: dict, settings: dict) -> dict:
    from pymatgen.analysis.elasticity import ElasticTensor, Stress

    s = as_structure(structure)
    reference = ground_state(s, settings, "elastic_ref")
    eq_stress = Stress(np.asarray(reference["stress"]) * EV_PER_A3_TO_GPA)
    dss = strain_set(s, float(settings.get("elastic_strain") or 0.01))
    strains, stresses, points = [], [], []
    for i, (deformation, deformed) in enumerate(zip(dss.deformations, dss)):
        _, result, _ = relax(deformed, settings, f"elastic_{i + 1:02d}")
        strain = deformation.green_lagrange_strain
        stress = Stress(np.asarray(result["stress"]) * EV_PER_A3_TO_GPA)
        strains.append(strain)
        stresses.append(stress)
        points.append({"strain_voigt": [round(float(x), 6) for x in strain.voigt],
                       "stress_voigt_gpa": [round(float(x), 4) for x in stress.voigt]})
    tensor = ElasticTensor.from_independent_strains(strains, stresses, eq_stress=eq_stress, vasp=False)
    summary = elastic_summary(tensor, s)
    problems = []
    residual = float(np.abs(eq_stress).max())
    if residual > 1.0:
        problems.append(f"The unstrained cell has a residual stress of {residual:.2f} GPa: relax the structure "
                        "with tighter settings for accurate elastic constants.")
    return base_document(s, **summary, fitting_method="independent strains, ABINIT stresses (relaxed ions)",
                         order=2, n_deformations=len(strains), residual_stress_gpa=residual,
                         stress_strain=points, warnings=problems)
