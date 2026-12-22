"""Equation-of-state fits and the elastic tensor from strain-stress data."""

from __future__ import annotations

import numpy as np

from backend.engines.workflow.adapters.analysis.units import (
    EV_PER_A3_TO_GPA,
    GPA_A3_TO_EV,
)

EOS_FORMS = ("birch_murnaghan", "murnaghan", "vinet", "pourier_tarantola")


def eos_fits(volumes, energies) -> dict:
    """Fits of E(V) with pymatgen's equations of state; a form that fails reports its
    exception."""
    from pymatgen.analysis.eos import EOS

    fits = {}
    for name in EOS_FORMS:
        try:
            fit = EOS(eos_name=name).fit(list(volumes), list(energies))
            fits[name] = {
                "b0 GPa": float(fit.b0_GPa),
                "v0": float(fit.v0),
                "e0": float(fit.e0),
                "b1": float(fit.b1),
            }
        except Exception as exc:  # noqa: BLE001 - one bad form must not lose the others
            fits[name] = {"exception": str(exc)}
    return fits


def strain_set(structure, magnitude: float):
    """Normal strains ±``magnitude``, ±``magnitude``/2 and shear strains six times
    larger (pymatgen's ratio)."""
    from pymatgen.analysis.elasticity import DeformedStructureSet

    norm = [-magnitude, -magnitude / 2, magnitude / 2, magnitude]
    shear = [6 * x for x in norm]  # pymatgen's default ratio (0.01 normal, 0.06 shear)
    return DeformedStructureSet(
        structure, symmetry=False, norm_strains=norm, shear_strains=shear
    )


def elastic_summary(tensor, structure) -> dict:
    """IEEE-oriented Voigt matrix (GPa), derived moduli and the Born stability test."""
    ieee = tensor.convert_to_ieee(structure)
    voigt = np.asarray(ieee.voigt, dtype=float)
    eig = np.linalg.eigvalsh(0.5 * (voigt + voigt.T))
    k, g = float(ieee.k_vrh), float(ieee.g_vrh)
    derived = {
        "k_voigt": float(ieee.k_voigt),
        "k_reuss": float(ieee.k_reuss),
        "k_vrh": k,
        "g_voigt": float(ieee.g_voigt),
        "g_reuss": float(ieee.g_reuss),
        "g_vrh": g,
        "y_mod": 9.0 * k * g / (3.0 * k + g) if (3.0 * k + g) else None,
        "homogeneous_poisson": float(ieee.homogeneous_poisson),
        "universal_anisotropy": float(ieee.universal_anisotropy),
    }
    return {
        "elastic_tensor": {"ieee_format": voigt.tolist()},
        "derived_properties": {
            k_: v for k_, v in derived.items() if v is not None and np.isfinite(v)
        },
        "mechanical_stability": {
            "stable": bool(np.all(eig > 0)),
            "eigenvalues_gpa": eig.tolist(),
            "criterion": (
                "Born: every eigenvalue of the 6x6 stiffness matrix is positive."
            ),
        },
    }


def pressure_gpa(stress) -> float | None:
    """Hydrostatic pressure (GPa, positive = compressed) from a stress tensor in
    eV/Å³ (physical sign)."""
    if stress is None:
        return None
    return -float(sum(stress[i][i] for i in range(3)) / 3.0) * EV_PER_A3_TO_GPA


def scaled_cell(structure, volume_factor: float):
    """Copy of the structure with the volume scaled by ``volume_factor`` (fractional
    positions kept)."""
    from backend.engines.workflow.adapters.analysis.structures import as_structure

    s = as_structure(structure).copy()
    s.scale_lattice(s.volume * volume_factor)
    return s


def enthalpy_curve(volumes, energies, pressures) -> dict:
    """H = E + PV (eV) at the pressure of every sampled cell, ordered by pressure."""
    rows = sorted(
        (p, e + p * GPA_A3_TO_EV * v, v)
        for v, e, p in zip(volumes, energies, pressures)
        if p is not None
    )
    return {
        "pressure_gpa": [round(r[0], 4) for r in rows],
        "enthalpy_ev": [round(r[1], 6) for r in rows],
        "volume": [round(r[2], 4) for r in rows],
    }
