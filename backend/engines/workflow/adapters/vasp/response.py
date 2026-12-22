"""Infrared and Raman spectra, dielectric tensors and Berry-phase polarization with VASP
(compute nodes).

``vasp_dfpt`` (the raman_ir property; primitive cell, insulators, LDA/GGA functionals):

* one density-functional perturbation run (``IBRION = 8``, ``LEPSILON``): the Γ-point
  force constants (the mass-weighted Hessian of vasprun.xml), the Born effective charges
  and ε∞ (OUTCAR), and VASP's ionic dielectric tensor;
* Γ frequencies and eigenvectors from the force constants (acoustic sum rule imposed),
  mode effective charges and infrared intensities (:mod:`analysis.dielectric`), ε₀ = ε∞
  + ε_ion;
* Raman activities (``dfpt_raman``): ε∞ from ``LEPSILON`` in cells displaced by
  ±``phonon_displacement`` Å along every optical mode; Raman tensor α = Ω/4π ∂ε∞/∂Q,
  activity 45ā² + 7γ², depolarization ratio 3γ²/(45ā² + 4γ²) (the finite-difference
  scheme of Porezag and Pederson, as in vasp_raman.py).

``vasp_polarization``: Berry-phase polarization (``LCALCPOL``) of the cell: electronic +
ionic dipole, the branch nearest to zero and the polarization quantum.
"""

from __future__ import annotations

import contextlib
import math
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.dielectric import (
    EA2_TO_C_M2,
    activity,
    dielectric_gamma_modes,
    fractional_dipole,
    ionic_dielectric,
    ir_document,
    optical_modes,
    polarization_quantum,
    require_insulator,
    rounded,
)
from backend.engines.workflow.adapters.analysis.structures import (
    primitive,
    structure_dict,
)
from backend.engines.workflow.adapters.vasp.engine import (
    RUNNER,
    base_document,
    hybrid,
    make_input,
    meta_gga,
    outcar,
    read_berry,
    read_result,
    vasprun,
)

DFPT_EDIFF = 1e-7


def read_dfpt(work: Path, n_atoms: int) -> dict:
    """{hessian (3n x 3n, eV/Å²/amu, VASP's sign), eps_inf, eps_ion, born (n x 3 x
    3)} of an IBRION = 8 run."""
    vr = vasprun(work, parse_eigen=False)
    out = outcar(work)
    if out is None:
        raise RuntimeError("OUTCAR of the DFPT run is missing.")
    out.read_lepsilon()
    # the ionic tensor is recomputed from the modes anyway
    with contextlib.suppress(Exception):
        out.read_lepsilon_ionic()
    fc = getattr(vr, "force_constants", None)
    if fc is None:
        raise RuntimeError("vasprun.xml has no Hessian (IBRION = 8 with LEPSILON).")
    hessian = np.asarray(fc, dtype=float)
    if hessian.ndim == 4:  # (n, n, 3, 3) -> (3n, 3n)
        hessian = hessian.transpose(0, 2, 1, 3).reshape(3 * n_atoms, 3 * n_atoms)
    return {
        "hessian": hessian,
        "eps_inf": np.asarray(out.dielectric_tensor, dtype=float),
        "eps_ion": (
            None
            if not getattr(out, "dielectric_ionic_tensor", None)
            else np.asarray(out.dielectric_ionic_tensor, dtype=float)
        ),
        "born": np.asarray(out.born, dtype=float),
    }


def read_epsilon(work: Path) -> np.ndarray:
    """ε∞ (3x3) of a static LEPSILON run."""
    out = outcar(work)
    if out is None:
        raise RuntimeError("OUTCAR of the LEPSILON run is missing.")
    out.read_lepsilon()
    return np.asarray(out.dielectric_tensor, dtype=float)


def raman_tensor_activity(alpha: np.ndarray) -> tuple[float, float]:
    """(activity 45ā² + 7γ², depolarization ratio) of a Raman tensor."""
    a = float(np.trace(alpha)) / 3.0
    g2 = (
        (alpha[0, 0] - alpha[1, 1]) ** 2
        + (alpha[0, 0] - alpha[2, 2]) ** 2
        + (alpha[1, 1] - alpha[2, 2]) ** 2
        + 6.0 * (alpha[0, 1] ** 2 + alpha[0, 2] ** 2 + alpha[1, 2] ** 2)
    ) / 2.0
    activity_value = 45.0 * a**2 + 7.0 * g2
    denominator = 45.0 * a**2 + 4.0 * g2
    return float(activity_value), (
        float(3.0 * g2 / denominator) if denominator > 1e-14 else 0.0
    )


def raman_activities(
    prim, settings: dict, w2, vecs, masses, step: float
) -> dict[int, tuple[float, float]]:
    """{mode index: (activity Å⁴/amu, depolarization)} from ε∞ of cells displaced
    along every optical mode."""
    inv_sqrt_m = np.repeat(1.0 / np.sqrt(np.asarray(masses, dtype=float)), 3)
    out = {}
    for m in optical_modes(w2):
        # Cartesian displacement per unit Q
        e = (vecs[:, m] * inv_sqrt_m).reshape(-1, 3)
        norm = float(np.linalg.norm(e))
        eps = {}
        for sign in (1, -1):
            cell = prim.copy()
            for k in range(len(cell)):
                cell.translate_sites(
                    [k],
                    sign * step * e[k] / norm,
                    frac_coords=False,
                    to_unit_cell=False,
                )
            inp = make_input(
                cell,
                settings,
                spin=False,
                smearing=(0, 0.01),
                extra={
                    "LEPSILON": True,
                    "EDIFF": min(float(settings["ediff"]), DFPT_EDIFF),
                },
            )
            eps[sign] = read_epsilon(
                RUNNER.vasp(inp, f"raman_{m + 1:03d}{'p' if sign > 0 else 'm'}")
            )
        d_eps = (eps[1] - eps[-1]) / (2.0 * step / norm)  # ∂ε/∂Q, Q in Å·√amu
        alpha = prim.volume / (4.0 * math.pi) * (d_eps + d_eps.T) / 2.0
        out[m] = raman_tensor_activity(alpha)
    return out


@job
def vasp_dfpt(structure: dict, settings: dict) -> dict:
    if hybrid(settings) or meta_gga(settings):
        raise ValueError(
            "VASP's linear response (IBRION = 8, LEPSILON) is implemented for LDA and"
            " GGA functionals; choose PBE or PBEsol for infrared and Raman spectra."
        )
    prim = primitive(structure_dict(structure))
    inp = make_input(
        prim,
        settings,
        spin=False,
        smearing=(0, 0.01),
        extra={
            "IBRION": 8,
            "NSW": 1,
            "LEPSILON": True,
            "EDIFF": min(float(settings["ediff"]), DFPT_EDIFF),
        },
    )
    work = RUNNER.vasp(inp, "dfpt")
    probe = read_result(work, prim)
    require_insulator(probe, "Infrared and Raman spectra (linear response)")
    data = read_dfpt(work, len(prim))
    masses = [site.specie.atomic_mass for site in prim]
    sqrt_m = np.repeat(np.sqrt(np.asarray(masses, dtype=float)), 3)
    phi = -data["hessian"] * np.outer(sqrt_m, sqrt_m)  # force constants, eV/Å²
    phi = (phi + phi.T) / 2
    n = len(prim)
    for k in range(n):  # acoustic sum rule
        block = sum(phi[3 * k : 3 * k + 3, 3 * j : 3 * j + 3] for j in range(n))
        phi[3 * k : 3 * k + 3, 3 * k : 3 * k + 3] -= block
    born = data["born"] - data["born"].mean(axis=0)  # charge neutrality
    w2, vecs, s = dielectric_gamma_modes(phi, born, masses)
    problems: list[str] = []
    eps_inf = (data["eps_inf"] + data["eps_inf"].T) / 2
    eps_ion = ionic_dielectric(w2, s, prim.volume, problems)
    spectra = ir_document(w2, s)
    raman = bool(settings.get("dfpt_raman", True))
    if raman:
        activities = raman_activities(
            prim, settings, w2, vecs, masses, float(settings["phonon_displacement"])
        )
        for i, mode in enumerate(spectra["modes"]):
            value, depol = activities.get(i, (0.0, None))
            mode["raman_activity"] = round(value, 6)
            mode["depolarization"] = None if depol is None else round(depol, 4)
    spectra["modes"] = activity(spectra["modes"])
    spectra.update(
        {
            "raman": raman,
            "raman_units": "Å⁴/amu" if raman else None,
            "notes": [
                (
                    "Γ frequencies from VASP's linear-response force constants (IBRION = 8)"
                    " with the acoustic sum rule; infrared intensities from the mode"
                    " effective charges (DFPT Born charges), normalized to the strongest"
                    " mode."
                ),
                (
                    "Raman activities from ε∞ (LEPSILON) of cells displaced by ±"
                    f"{float(settings['phonon_displacement']):g} Å along each optical mode."
                    if raman
                    else "Raman activities were not requested (dfpt_raman)."
                ),
            ],
        }
    )
    dielectric = {
        "epsilon_electronic": rounded(eps_inf),
        "epsilon_ionic": rounded(eps_ion),
        "epsilon_total": rounded(eps_inf + eps_ion),
        "epsilon_poly": round(float(np.trace(eps_inf + eps_ion) / 3), 4),
        "born_charges": rounded(born),
        "warnings": problems,
        "method": (
            "VASP density-functional perturbation theory (IBRION = 8, LEPSILON): ε∞ and"
            " Born charges; ε_ion from the Γ modes."
        ),
    }
    if data["eps_ion"] is not None:
        dielectric["epsilon_ionic_vasp"] = rounded(data["eps_ion"])
    return base_document(prim, vibrational_spectra=spectra, dielectric=dielectric)


@job
def vasp_polarization(structure: dict, settings: dict) -> dict:
    prim = primitive(structure_dict(structure))
    inp = make_input(
        prim, settings, spin=False, smearing=(0, 0.01), extra={"LCALCPOL": True}
    )
    work = RUNNER.vasp(inp, "berry")
    result = read_result(work, prim)
    require_insulator(result, "The Berry-phase polarization")
    p_elec, p_ion = read_berry((Path(work) / "OUTCAR").read_text(errors="replace"))
    d = p_elec + p_ion  # e·Å
    frac = fractional_dipole(d, prim.lattice.matrix)
    frac -= np.round(frac)  # branch nearest to zero
    p = frac @ np.asarray(prim.lattice.matrix) / prim.volume * EA2_TO_C_M2
    return base_document(
        prim,
        dielectric={
            "polarization_c_per_m2": [round(float(v), 6) for v in p],
            "polarization_quantum_c_per_m2": polarization_quantum(prim),
            "polarization_reduced": [round(float(v), 6) for v in frac],
            "electronic_dipole_e_angstrom": [round(float(v), 6) for v in p_elec],
            "ionic_dipole_e_angstrom": [round(float(v), 6) for v in p_ion],
            "bandgap_ev": result.get("bandgap"),
            "method": (
                "Berry phase (VASP LCALCPOL: electronic + ionic dipole). The absolute"
                " value is defined modulo the polarization quantum (branch nearest to"
                " zero shown); the spontaneous polarization is the difference to a"
                " centrosymmetric reference structure."
            ),
        },
    )
