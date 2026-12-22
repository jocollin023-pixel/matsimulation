"""Band-structure analysis (any program): band edges, gaps, effective masses and band
dispersion.

* **Band edges**: valence-band maximum (VBM) and conduction-band minimum (CBM) with
  their k-points; the fundamental gap, whether it is direct, and the smallest direct gap
  with its k-point (the lowest optical transition in the independent-particle picture).
* **Effective masses**: parabolic fit E(k) = E₀ + ħ²k²/(2m*) to the band at each band
  edge, separately along every path segment leaving the extremum, using points within
  ``FIT_WINDOW`` Å⁻¹ (at least three points). m*/mₑ = (ħ²/2mₑ) / a with ħ²/2mₑ = 3.80998
  eV·Å². Holes are reported with a positive mass.
* **Dispersion**: width (max − min) of the top valence and the bottom conduction band
  along the path.

Masses from a band path are directional and only as good as the path's sampling near the
extremum: use a dense path (band path density) for quantitative values.
"""

from __future__ import annotations

import numpy as np

HBAR2_OVER_2ME = 3.80998  # eV·Å²
FIT_WINDOW = 0.10  # Å⁻¹ from the extremum
MIN_POINTS = 3


def _label(kpoint) -> str | None:
    label = getattr(kpoint, "label", None)
    if not label:
        return None
    return label.replace("\\Gamma", "Γ").replace("GAMMA", "Γ").replace("$", "")


def _kpoint_info(bs, index: int) -> dict:
    k = bs.kpoints[index]
    return {"label": _label(k), "frac": [round(float(x), 4) for x in k.frac_coords]}


def _branch_of(bs, index: int):
    return [b for b in bs.branches if b["start_index"] <= index <= b["end_index"]]


def _fit_mass(
    bs, energies: np.ndarray, index: int, branch: dict, direction: int, carrier: str
) -> dict | None:
    """Parabolic fit along one path segment from k-point ``index`` (direction +1
    forward, -1 backward)."""
    lo, hi = branch["start_index"], branch["end_index"]
    origin = bs.kpoints[index].cart_coords
    idx, dk = [index], [0.0]
    j = index + direction
    while lo <= j <= hi:
        d = float(np.linalg.norm(bs.kpoints[j].cart_coords - origin))
        if d > FIT_WINDOW and len(idx) >= MIN_POINTS:
            break
        idx.append(j)
        dk.append(d)
        j += direction
    if len(idx) < MIN_POINTS or dk[-1] <= 0:
        return None
    k = np.asarray(dk)
    e = energies[idx] - energies[index]
    a = float(np.linalg.lstsq((k**2)[:, None], e, rcond=None)[0][0])  # E - E0 = a k²
    if a == 0:
        return None
    mass = HBAR2_OVER_2ME / a
    if carrier == "hole":
        mass = -mass
    end = bs.kpoints[hi if direction > 0 else lo]
    start = _label(bs.kpoints[index]) or "edge"
    return {
        "direction": f"{start}→{_label(end) or 'path'}",
        "mass": round(mass, 4),
        "points": len(idx),
        "window_inv_angstrom": round(float(k[-1]), 4),
        "nonparabolic": mass < 0,
    }


def _masses(bs, edge: dict, carrier: str) -> list[dict]:
    from pymatgen.electronic_structure.core import Spin

    out, seen = [], set()
    for spin, bands in (edge.get("band_index") or {}).items():
        spin = spin if isinstance(spin, Spin) else Spin(int(spin))
        for band in bands[:1]:  # one band per spin (degenerate partners alike)
            energies = np.asarray(bs.bands[spin][band], dtype=float)
            for index in edge["kpoint_index"]:
                for branch in _branch_of(bs, index):
                    for direction in (1, -1):
                        fit = _fit_mass(bs, energies, index, branch, direction, carrier)
                        if fit is None or (fit["direction"], spin) in seen:
                            continue
                        seen.add((fit["direction"], spin))
                        out.append(
                            {**fit, "spin": "down" if spin == Spin.down else "up"}
                        )
    return out


def band_analysis(bs) -> dict:
    from pymatgen.electronic_structure.core import Spin

    if bs.is_metal():
        crossing = sum(
            int(np.any(np.asarray(b) < bs.efermi) and np.any(np.asarray(b) > bs.efermi))
            for spin in bs.bands
            for b in bs.bands[spin]
        )
        return {
            "is_metal": True,
            "efermi_ev": round(float(bs.efermi), 4),
            "bands_crossing_fermi": crossing,
        }
    gap = bs.get_band_gap()
    vbm, cbm = bs.get_vbm(), bs.get_cbm()
    direct = bs.get_direct_band_gap_dict()
    best_spin = min(direct, key=lambda sp: direct[sp]["value"])
    d = direct[best_spin]
    widths = {}
    for name, edge in (("valence", vbm), ("conduction", cbm)):
        spin, bands = next(iter(edge["band_index"].items()))
        spin = spin if isinstance(spin, Spin) else Spin(int(spin))
        band = np.asarray(bs.bands[spin][bands[0]], dtype=float)
        widths[f"{name}_band_width_ev"] = round(float(band.max() - band.min()), 4)
    return {
        "is_metal": False,
        "band_gap_ev": round(float(gap["energy"]), 4),
        "direct": bool(gap["direct"]),
        "transition": gap.get("transition"),
        "direct_gap_ev": round(float(d["value"]), 4),
        "direct_gap_kpoint": _kpoint_info(bs, d["kpoint_index"]),
        "vbm": {
            "energy_ev": round(float(vbm["energy"]), 4),
            **_kpoint_info(bs, vbm["kpoint_index"][0]),
        },
        "cbm": {
            "energy_ev": round(float(cbm["energy"]), 4),
            **_kpoint_info(bs, cbm["kpoint_index"][0]),
        },
        "effective_masses": {
            "electron": _masses(bs, cbm, "electron"),
            "hole": _masses(bs, vbm, "hole"),
        },
        "dispersion": widths,
        "notes": [
            "Effective masses are parabolic fits along the band path near each band"
            " edge; use a dense path for quantitative values."
        ],
    }
