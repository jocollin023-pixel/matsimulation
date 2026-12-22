"""Lattice dielectric response: Γ modes from force constants and Born charges, infrared
intensities, ionic dielectric tensor, Raman activity flags and Berry-phase polarization
helpers.
"""

from __future__ import annotations

import numpy as np

from backend.engines.workflow.adapters.analysis.phonons import THZ_TO_CM
from backend.engines.workflow.adapters.analysis.structures import SYMPREC

EA2_TO_C_M2 = 16.02176634  # e/Å² -> C/m²


E2_OVER_EPS0_A = 180.95128  # e²/(ε₀·Å·eV): ε_ion prefactor with K in eV/Å² and Ω in Å³


VASP_THZ = 15.633302  # sqrt(eV/(Å²·amu)) -> THz


INSULATOR_GAP_EV = 0.05


VOIGT = ((0, 0), (1, 1), (2, 2), (1, 2), (0, 2), (0, 1))


def wrapped_difference(d_plus, d_minus, lattice) -> np.ndarray:
    """d₊ − d₋ (e·Å) with the Berry-phase branch ambiguity e·Rᵢ removed (nearest
    branch)."""
    a = np.asarray(lattice, dtype=float)
    frac = (
        np.asarray(d_plus, dtype=float) - np.asarray(d_minus, dtype=float)
    ) @ np.linalg.inv(a)
    return (frac - np.round(frac)) @ a


def fractional_dipole(d, lattice) -> np.ndarray:
    """Dipole d (e·Å, Cartesian) in fractional coordinates of the lattice vectors."""
    return np.asarray(d, dtype=float) @ np.linalg.inv(np.asarray(lattice, dtype=float))


def require_insulator(probe: dict, what: str) -> None:
    """Stop with a clear message unless ``probe`` (a ground-state result) has a gap
    above INSULATOR_GAP_EV."""
    gap = probe.get("bandgap")
    if gap is None or gap <= INSULATOR_GAP_EV:
        raise RuntimeError(
            f"{what} needs an insulator or semiconductor: the ground state of this"
            f" structure is metallic (gap {gap if gap is not None else 'unknown'} eV)."
        )


def polarization_quantum(structure) -> list[float]:
    """e·|Rᵢ|/Ω (C/m²) along each lattice vector of ``structure``."""
    return [
        round(float(np.linalg.norm(v)) / structure.volume * EA2_TO_C_M2, 5)
        for v in structure.lattice.matrix
    ]


def optical_modes(w2: np.ndarray) -> list[int]:
    """Indices of the modes other than the three acoustic ones (smallest |ω²|)."""
    acoustic = set(np.argsort(np.abs(w2))[:3].tolist())
    return [m for m in range(len(w2)) if m not in acoustic]


def ionic_dielectric(w2, s, volume: float, problems: list[str]) -> np.ndarray:
    """ε_ion (3x3) = e²/(ε₀Ω) Σ_m s_m s_mᵀ / ω_m² over the optical modes; soft or
    unstable modes are left out and reported in ``problems``."""
    eps = np.zeros((3, 3))
    for m in optical_modes(w2):
        if w2[m] <= 1e-6:
            problems.append(
                f"Γ mode {m + 1} is unstable or soft (ω² = {w2[m]:.2e}); left out of"
                " ε_ion."
            )
            continue
        eps += np.outer(s[m], s[m]) / w2[m]
    return E2_OVER_EPS0_A * eps / volume


def frequencies_thz(w2) -> np.ndarray:
    """Frequencies (THz) of eigenvalues ω² in eV/(Å²·amu); imaginary modes come out
    negative."""
    return np.sign(w2) * np.sqrt(np.abs(w2)) * VASP_THZ


def ir_document(w2, s) -> dict:
    """Γ modes with frequencies and infrared intensities |s_m|² (mode effective
    charges s), relative to the strongest optical mode."""
    freqs = frequencies_thz(w2)
    raw = (s**2).sum(axis=1)
    optical = optical_modes(w2)
    top = max((raw[m] for m in optical), default=0.0)
    modes = []
    for m, f in enumerate(freqs):
        rel = float(raw[m] / top) if top > 0 and m in optical else 0.0
        modes.append(
            {
                "mode": m + 1,
                "frequency_thz": round(float(f), 4),
                "frequency_cm-1": round(float(f) * THZ_TO_CM, 2),
                "ir_intensity": round(rel, 5),
                "ir_intensity_e2_per_amu": round(float(raw[m]), 6),
                "acoustic": m not in optical,
                "ir_active": m in optical and rel > 0.01,
            }
        )
    return {
        "modes": modes,
        "raman": False,
        "ir_units": "relative",
        "notes": [
            (
                "Γ frequencies from finite displacements (phonopy) with CP2K forces;"
                " infrared intensities from the mode effective charges (Born charges"
                " from finite fields), normalized to the strongest mode."
            ),
            "Raman activities need the polarizability derivatives; not computed.",
        ],
    }


def strained(structure, voigt: int, eta: float):
    """Copy of ``structure`` with fixed fractional coordinates under the engineering
    strain η along ``voigt``."""
    eps = np.zeros((3, 3))
    i, j = VOIGT[voigt]
    if i == j:
        eps[i, i] = eta
    else:
        eps[i, j] = eps[j, i] = eta / 2
    s = structure.copy()
    s.lattice = type(structure.lattice)(
        np.asarray(structure.lattice.matrix) @ (np.eye(3) + eps).T
    )
    return s


def centrosymmetric(structure) -> bool:
    """True if the structure has inversion symmetry (Laue class); False when symmetry
    is undetermined."""
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    try:
        return bool(SpacegroupAnalyzer(structure, symprec=SYMPREC).is_laue())
    except Exception:  # noqa: BLE001 - unknown symmetry: compute the tensor
        return False


def rounded(a, digits: int = 4) -> list:
    """Nested list of ``a`` rounded to ``digits`` (for JSON documents)."""
    return np.round(np.asarray(a, dtype=float), digits).tolist()


def dielectric_gamma_modes(
    phi: np.ndarray, born: np.ndarray, masses
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(ω² in eV/(Å²·amu), mass-weighted eigenvectors as columns, mode effective
    charges S_m (3N x 3))."""
    inv_sqrt_m = np.repeat(1.0 / np.sqrt(np.asarray(masses, dtype=float)), 3)
    dm = phi * np.outer(inv_sqrt_m, inv_sqrt_m)
    w2, vecs = np.linalg.eigh((dm + dm.T) / 2)
    z = born.transpose(0, 2, 1).reshape(-1, 3)
    return w2, vecs, (vecs * inv_sqrt_m[:, None]).T @ z


ACTIVE_FRACTION = 1e-3  # a mode is IR/Raman active above 0.1 % of the strongest one


def activity(modes: list[dict]) -> list[dict]:
    """Mark IR/Raman-active modes; the three acoustic modes (|ω| smallest) are never
    active."""
    acoustic = set(
        sorted(range(len(modes)), key=lambda i: abs(modes[i]["frequency_cm-1"]))[:3]
    )
    for i, m in enumerate(modes):
        m["acoustic"] = i in acoustic
    for key, flag in (
        ("ir_intensity", "ir_active"),
        ("raman_activity", "raman_active"),
    ):
        values = [m.get(key) or 0.0 for m in modes]
        top = max(values, default=0.0)
        for i, m in enumerate(modes):
            if m.get(key) is not None:
                m[flag] = (
                    i not in acoustic and top > 0 and values[i] > ACTIVE_FRACTION * top
                )
    return modes
