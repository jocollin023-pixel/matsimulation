"""Dielectric response, Born charges, infrared modes, piezoelectricity and polarization with CP2K (compute nodes).

CP2K's Berry-phase dipole (``PRINT/MOMENTS PERIODIC``) and its finite periodic electric field
(``DFT/PERIODIC_EFIELD``) work at the Γ point only, so every calculation here uses a Γ-point supercell of the
standard primitive cell, at least ``gamma_min_length`` wide, without smearing. Insulators only (a probe SCF
checks the gap).

``cp2k_dielectric`` (finite differences, no DFPT):

* **ε∞** from the dipole change under fields ±E along x, y and z with clamped ions:
  ε∞_αβ = δ_αβ + 4π ΔP_α / ΔE_β (atomic units).
* **Born effective charges** from the forces under the same fields: Z*_κ,αβ = ∂F_κβ / ∂(eE_α), averaged over the
  periodic images of each atom, charge neutrality imposed.
* **Γ phonons** from finite displacements in the same supercell (phonopy): frequencies, mode effective charges
  and relative **infrared intensities**; the ionic dielectric contribution
  ε_ion = (e²/ε₀Ω) Σ_m S_m S_mᵀ / ω_m² and **ε₀** = ε∞ + ε_ion.
* **Piezoelectric tensor** (non-centrosymmetric structures): proper clamped-ion part from the Berry-phase
  dipole of ±strained cells, plus the internal-relaxation part Z*·K⁻¹·Λ (Λ = force-response internal strain
  tensor), e_iJ in C/m².

``cp2k_polarization``: Berry-phase polarization P = d/Ω of the Γ supercell and the polarization quantum eR/Ω.
"""

from __future__ import annotations

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.cp2k.engine import (
    BOHR_A,
    _merge,
    base_document,
    from_ase,
    gamma_supercell,
    ground_state,
)
from backend.engines.workflow.adapters.cp2k.vibrations import displaced_forces
from backend.engines.workflow.adapters.qe.phonons import (
    SYMPREC,
    THZ_TO_CM,
    _ase,
    primitive,
    supercell_matrix,
)

EFIELD_AU = 5e-4                       # Ha/(e·Bohr) = 0.026 V/Å
AU_FIELD_V_PER_A = 51.422067476
EA2_TO_C_M2 = 16.02176634              # e/Å² -> C/m²
E2_OVER_EPS0_A = 180.95128             # e²/(ε₀·Å·eV): ε_ion prefactor with K in eV/Å² and Ω in Å³
VASP_THZ = 15.633302                   # sqrt(eV/(Å²·amu)) -> THz
PIEZO_STRAIN = 0.005
INSULATOR_GAP_EV = 0.05
VOIGT = ((0, 0), (1, 1), (2, 2), (1, 2), (0, 2), (0, 1))

MOMENTS = {"FORCE_EVAL": {"DFT": {"PRINT": {"MOMENTS": {"PERIODIC": True}}}}}


def berry_options(overrides: dict | None = None) -> dict:
    """``ground_state`` options of a Berry-phase run: Γ point, no smearing, cell dipole printed."""
    return {"kpoints": "gamma", "extra": {"smearing": False}, "overrides": _merge(MOMENTS, overrides or {})}


def efield(direction: int, sign: int) -> dict:
    polarisation = ["0", "0", "0"]
    polarisation[direction] = "1" if sign > 0 else "-1"
    return {"FORCE_EVAL": {"DFT": {"PERIODIC_EFIELD": {"INTENSITY": EFIELD_AU,
                                                        "POLARISATION": " ".join(polarisation)}}}}


def wrapped_difference(d_plus, d_minus, lattice) -> np.ndarray:
    """d₊ − d₋ (e·Å) with the Berry-phase branch ambiguity e·Rᵢ removed (nearest branch)."""
    a = np.asarray(lattice, dtype=float)
    frac = (np.asarray(d_plus, dtype=float) - np.asarray(d_minus, dtype=float)) @ np.linalg.inv(a)
    return (frac - np.round(frac)) @ a


def fractional_dipole(d, lattice) -> np.ndarray:
    return np.asarray(d, dtype=float) @ np.linalg.inv(np.asarray(lattice, dtype=float))


def _dipole(result: dict, name: str) -> np.ndarray:
    if result.get("dipole") is None:
        raise RuntimeError(f"CP2K printed no Berry-phase dipole in {name} (MOMENTS section).")
    return np.asarray(result["dipole"], dtype=float)


def _insulating(probe: dict, what: str) -> None:
    gap = probe.get("bandgap")
    if gap is None or gap <= INSULATOR_GAP_EV:
        raise RuntimeError(f"{what} needs an insulator or semiconductor: the ground state of this structure is "
                           f"metallic (gap {gap if gap is not None else 'unknown'} eV).")


def polarization_quantum(structure) -> list[float]:
    """e·|Rᵢ|/Ω (C/m²) along each lattice vector of ``structure``."""
    return [round(float(np.linalg.norm(v)) / structure.volume * EA2_TO_C_M2, 5) for v in structure.lattice.matrix]


def _per_unit(values: np.ndarray, prim_index: list[int], n_prim: int) -> np.ndarray:
    """Average of per-supercell-atom rows over the periodic images of each primitive atom."""
    out = np.zeros((n_prim, *values.shape[1:]))
    counts = np.zeros(n_prim)
    for i, k in enumerate(prim_index):
        out[k] += values[i]
        counts[k] += 1
    return out / counts.reshape(-1, *([1] * (values.ndim - 1)))


def field_response(sc, settings: dict, prim_index: list[int], n_prim: int) -> tuple[np.ndarray, np.ndarray]:
    """(ε∞ 3x3, Born charges n_prim x 3 x 3 as Z[κ][α=field/polarization][β=displacement/force])."""
    volume = sc.volume
    eps = np.eye(3)
    born = np.zeros((n_prim, 3, 3))
    e_v_per_a = EFIELD_AU * AU_FIELD_V_PER_A
    for beta in range(3):
        runs = {}
        for sign in (1, -1):
            name = f"efield_{'xyz'[beta]}{'p' if sign > 0 else 'm'}"
            runs[sign] = ground_state(sc, settings, name, **berry_options(efield(beta, sign)))
        delta = wrapped_difference(_dipole(runs[1], "efield +"), _dipole(runs[-1], "efield -"), sc.lattice.matrix)
        eps[:, beta] += 4 * np.pi * delta * BOHR_A ** 2 / volume / (2 * EFIELD_AU)
        df = (np.asarray(runs[1]["forces"], dtype=float) - np.asarray(runs[-1]["forces"], dtype=float))
        born[:, beta, :] = _per_unit(df / (2 * e_v_per_a), prim_index, n_prim)
    born -= born.mean(axis=0)                                    # acoustic sum rule for the charges
    return (eps + eps.T) / 2, born


def gamma_modes(phonon, born: np.ndarray, masses) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(ω² in eV/(Å²·amu), mass-weighted eigenvectors as columns, mode effective charges S_m (3N x 3))."""
    dm = np.asarray(phonon.get_dynamical_matrix_at_q([0.0, 0.0, 0.0]))
    dm = np.real((dm + dm.conj().T) / 2)
    w2, vecs = np.linalg.eigh(dm)
    inv_sqrt_m = np.repeat(1.0 / np.sqrt(np.asarray(masses, dtype=float)), 3)
    z = born.transpose(0, 2, 1).reshape(-1, 3)                  # rows (κ, β), columns α
    s = (vecs * inv_sqrt_m[:, None]).T @ z                       # S_m,α = Σ_κβ Z_κ,αβ e_m(κβ)/√M_κ
    return w2, vecs, s


def optical_modes(w2: np.ndarray) -> list[int]:
    """Indices of the modes other than the three acoustic ones (smallest |ω²|)."""
    acoustic = set(np.argsort(np.abs(w2))[:3].tolist())
    return [m for m in range(len(w2)) if m not in acoustic]


def ionic_dielectric(w2, s, volume: float, problems: list[str]) -> np.ndarray:
    eps = np.zeros((3, 3))
    for m in optical_modes(w2):
        if w2[m] <= 1e-6:
            problems.append(f"Γ mode {m + 1} is unstable or soft (ω² = {w2[m]:.2e}); left out of ε_ion.")
            continue
        eps += np.outer(s[m], s[m]) / w2[m]
    return E2_OVER_EPS0_A * eps / volume


def frequencies_thz(w2) -> np.ndarray:
    return np.sign(w2) * np.sqrt(np.abs(w2)) * VASP_THZ


def ir_document(w2, s) -> dict:
    freqs = frequencies_thz(w2)
    raw = (s ** 2).sum(axis=1)
    optical = optical_modes(w2)
    top = max((raw[m] for m in optical), default=0.0)
    modes = []
    for m, f in enumerate(freqs):
        rel = float(raw[m] / top) if top > 0 and m in optical else 0.0
        modes.append({"mode": m + 1, "frequency_thz": round(float(f), 4),
                      "frequency_cm-1": round(float(f) * THZ_TO_CM, 2), "ir_intensity": round(rel, 5),
                      "ir_intensity_e2_per_amu": round(float(raw[m]), 6), "acoustic": m not in optical,
                      "ir_active": m in optical and rel > 0.01})
    return {"modes": modes, "raman": False, "ir_units": "relative",
            "notes": ["Γ frequencies from finite displacements (phonopy) with CP2K forces; infrared intensities "
                      "from the mode effective charges (Born charges from finite fields), normalized to the "
                      "strongest mode.",
                      "Raman activities need the polarizability derivatives; not computed."]}


def strained(structure, voigt: int, eta: float):
    """Copy of ``structure`` with fixed fractional coordinates under the engineering strain η along ``voigt``."""
    eps = np.zeros((3, 3))
    i, j = VOIGT[voigt]
    if i == j:
        eps[i, i] = eta
    else:
        eps[i, j] = eps[j, i] = eta / 2
    s = structure.copy()
    s.lattice = type(structure.lattice)(np.asarray(structure.lattice.matrix) @ (np.eye(3) + eps).T)
    return s


def piezo_tensor(sc, settings: dict, prim_index, n_prim: int, born, w2, vecs, masses, prim_volume: float,
                 problems: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """(total, clamped-ion) proper piezoelectric tensors e_iJ (3x6, C/m²)."""
    a0 = np.asarray(sc.lattice.matrix, dtype=float)
    clamped, ionic = np.zeros((3, 6)), np.zeros((3, 6))
    inv_sqrt_m = np.repeat(1.0 / np.sqrt(np.asarray(masses, dtype=float)), 3)
    optical = [m for m in optical_modes(w2) if w2[m] > 1e-6]
    for j in range(6):
        runs = {}
        for sign in (1, -1):
            cell = strained(sc, j, sign * PIEZO_STRAIN)
            runs[sign] = (cell, ground_state(cell, settings, f"piezo_{j + 1}{'p' if sign > 0 else 'm'}",
                                             **berry_options()))
        f_plus = fractional_dipole(_dipole(runs[1][1], "strain +"), runs[1][0].lattice.matrix)
        f_minus = fractional_dipole(_dipole(runs[-1][1], "strain -"), runs[-1][0].lattice.matrix)
        df = f_plus - f_minus
        df -= np.round(df)
        clamped[:, j] = (df @ a0) / sc.volume / (2 * PIEZO_STRAIN) * EA2_TO_C_M2
        lam = (np.asarray(runs[1][1]["forces"], dtype=float) - np.asarray(runs[-1][1]["forces"], dtype=float))
        lam = _per_unit(lam / (2 * PIEZO_STRAIN), prim_index, n_prim).reshape(-1)       # eV/Å per (κβ)
        u = np.zeros_like(lam)
        for m in optical:
            e = vecs[:, m] * inv_sqrt_m
            u += e * (e @ lam) / w2[m]                                                   # K⁻¹Λ, Å
        ionic[:, j] = np.einsum("kab,kb->a", born, u.reshape(n_prim, 3)) / prim_volume * EA2_TO_C_M2
    return clamped + ionic, clamped


def centrosymmetric(structure) -> bool:
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    try:
        return bool(SpacegroupAnalyzer(structure, symprec=SYMPREC).is_laue())
    except Exception:  # noqa: BLE001 - unknown symmetry: compute the tensor
        return False


def _round(a, digits: int = 4) -> list:
    return np.round(np.asarray(a, dtype=float), digits).tolist()


@job
def cp2k_dielectric(structure: dict, settings: dict) -> dict:
    from phonopy import Phonopy
    from pymatgen.io.phonopy import get_phonopy_structure

    prim = primitive(structure)
    matrix = supercell_matrix(prim, float(settings["gamma_min_length"]))
    phonon = Phonopy(get_phonopy_structure(prim), supercell_matrix=matrix, primitive_matrix=None, symprec=SYMPREC)
    sc = from_ase(_ase(phonon.supercell))
    prim_index = [int(phonon.supercell.u2u_map[k]) for k in phonon.supercell.s2u_map]
    n_prim, masses, problems = len(prim), phonon.primitive.masses, []

    probe = ground_state(sc, settings, "dielectric_probe", **berry_options())
    _insulating(probe, "The dielectric response")
    eps_inf, born = field_response(sc, settings, prim_index, n_prim)

    phonon.generate_displacements(distance=float(settings["phonon_displacement"]))
    phonon.forces = displaced_forces(phonon.supercells_with_displacements, settings, "dielectric_disp",
                                     **berry_options())
    phonon.produce_force_constants()
    phonon.symmetrize_force_constants()
    w2, vecs, s = gamma_modes(phonon, born, masses)
    eps_ion = ionic_dielectric(w2, s, prim.volume, problems)
    eps0 = eps_inf + eps_ion
    if min(np.diag(eps_inf)) < 1.0:
        problems.append("ε∞ has a diagonal element below 1: check the field direction convention of this CP2K "
                        "build and the SCF convergence.")
    dielectric = {
        "epsilon_electronic": _round(eps_inf), "epsilon_ionic": _round(eps_ion), "epsilon_total": _round(eps0),
        "epsilon_poly": round(float(np.trace(eps0) / 3), 4), "born_charges": _round(born),
        "supercell_matrix": matrix, "efield_au": EFIELD_AU,
    }
    if centrosymmetric(prim):
        dielectric["piezo_note"] = "Centrosymmetric structure: the piezoelectric tensor vanishes by symmetry."
    else:
        total, clamped = piezo_tensor(sc, settings, prim_index, n_prim, born, w2, vecs, masses, prim.volume,
                                      problems)
        dielectric["piezo_c_per_m2"] = _round(total)
        dielectric["piezo_clamped_c_per_m2"] = _round(clamped)
    dielectric["warnings"] = problems
    dielectric["method"] = ("Finite differences in a Γ-point supercell (CP2K): ε∞ and Born charges from finite "
                            "periodic electric fields (Berry phase), Γ phonons from finite displacements (phonopy), "
                            "ε_ion from the mode effective charges; proper piezoelectric tensor from strained "
                            "Berry-phase dipoles plus internal relaxation (relaxed ions).")
    return base_document(prim, dielectric=dielectric, vibrational_spectra=ir_document(w2, s))


@job
def cp2k_polarization(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    sc, n_cells = gamma_supercell(prim, float(settings["gamma_min_length"]))
    result = ground_state(sc, settings, "berry", **berry_options())
    _insulating(result, "The Berry-phase polarization")
    d = _dipole(result, "berry")
    frac = fractional_dipole(d, sc.lattice.matrix)
    frac -= np.round(frac)                                  # branch nearest to zero
    p = frac @ np.asarray(sc.lattice.matrix) / sc.volume * EA2_TO_C_M2
    return base_document(prim, dielectric={
        "polarization_c_per_m2": [round(float(v), 6) for v in p],
        "polarization_quantum_c_per_m2": polarization_quantum(sc),
        "polarization_reduced": [round(float(v), 6) for v in frac],
        "supercell_cells": n_cells, "bandgap_ev": result.get("bandgap"),
        "method": "Berry phase (CP2K MOMENTS PERIODIC) in a Γ-point supercell. The absolute value is defined modulo "
                  "the polarization quantum of the supercell (branch nearest to zero shown); the spontaneous "
                  "polarization is the difference to a centrosymmetric reference structure."})
