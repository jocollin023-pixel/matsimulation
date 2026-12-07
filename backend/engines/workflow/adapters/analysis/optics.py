"""Optical constants from ε(ω), interband transitions and absorption peaks."""

from __future__ import annotations

import numpy as np

HBAR_EV_S = 6.582119569e-16


EPSILON0 = 8.8541878128e-12               # F/m


HC_EV_CM = 1.23984198e-4                  # h·c in eV·cm


ENERGY_STEP_EV = 0.02


ONSET_FRACTION = 0.01                     # ε₂ above 1 % of its maximum


PEAK_FRACTION = 0.1                       # transitions: local maxima of ε₂ above 10 % of the maximum


MAX_PEAKS = 8


def optical_constants(energy, eps1, eps2) -> dict:
    """n, k, R, α (cm⁻¹) and σ₁ (S/cm) from the dielectric function."""
    energy, eps1, eps2 = (np.asarray(x, dtype=float) for x in (energy, eps1, eps2))
    modulus = np.sqrt(eps1 ** 2 + eps2 ** 2)
    n = np.sqrt(np.maximum((modulus + eps1) / 2, 0.0))
    k = np.sqrt(np.maximum((modulus - eps1) / 2, 0.0))
    reflectivity = ((n - 1) ** 2 + k ** 2) / ((n + 1) ** 2 + k ** 2)
    absorption = 4 * np.pi * k * energy / HC_EV_CM
    conductivity = EPSILON0 * (energy / HBAR_EV_S) * eps2 / 100.0            # S/m -> S/cm
    return {"refractive_index": n, "extinction_coefficient": k, "reflectivity": reflectivity,
            "absorption_cm-1": absorption, "conductivity_s_per_cm": conductivity}


def transitions(energy, eps2) -> dict:
    """Absorption onset (ε₂ above ONSET_FRACTION of its maximum) and the strongest interband peaks of ε₂."""
    energy, eps2 = np.asarray(energy, dtype=float), np.asarray(eps2, dtype=float)
    top = float(eps2.max()) if eps2.size else 0.0
    if top <= 0:
        return {"onset_ev": None, "peaks": []}
    above = np.where(eps2 > ONSET_FRACTION * top)[0]
    interior = np.arange(1, len(eps2) - 1)
    maxima = interior[(eps2[interior] >= eps2[interior - 1]) & (eps2[interior] > eps2[interior + 1])
                      & (eps2[interior] > PEAK_FRACTION * top)]
    best = sorted(maxima, key=lambda i: -eps2[i])[:MAX_PEAKS]
    return {"onset_ev": round(float(energy[above[0]]), 3) if above.size else None,
            "peaks": [{"energy_ev": round(float(energy[i]), 3), "eps2": round(float(eps2[i]), 3)}
                      for i in sorted(best)]}


ABSORPTION_PEAK_FRACTION = 0.3                # absorption peaks: local maxima above this fraction of the highest one


def absorption_peaks(energy: np.ndarray, eps2: np.ndarray) -> list[float]:
    """Energies of the local maxima of ε₂ above ABSORPTION_PEAK_FRACTION of the highest one."""
    if eps2.size < 3 or eps2.max() <= 0:
        return []
    floor = ABSORPTION_PEAK_FRACTION * float(eps2.max())
    return [float(energy[i]) for i in range(1, eps2.size - 1)
            if eps2[i] >= eps2[i - 1] and eps2[i] > eps2[i + 1] and eps2[i] >= floor]


def first_peak(energy: np.ndarray, eps: np.ndarray) -> float | None:
    """Energy of the first absorption peak of ε(ω) (complex), or None."""
    keep = energy > 1e-8
    found = absorption_peaks(energy[keep], np.imag(eps)[keep])
    return found[0] if found else None
