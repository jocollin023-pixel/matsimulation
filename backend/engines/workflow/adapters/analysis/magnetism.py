"""Collinear magnetic orderings, exchange estimates from their energies, anisotropy
directions and the correlated (d/f) shells of DFT+U.
"""

from __future__ import annotations

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import as_structure
from backend.engines.workflow.adapters.staged import MAGNETIC_ELEMENTS

MAX_CELL_GROWTH = 4  # never build supercells more than 4x the input cell


def magnetic_indices(structure) -> list[int]:
    """Indices of the sites whose element can carry a moment (MAGNETIC_ELEMENTS)."""
    return [
        i for i, site in enumerate(structure) if site.specie.symbol in MAGNETIC_ELEMENTS
    ]


def _planes(structure, indices, axis: int) -> list[int]:
    coords = [
        round(float(structure[i].frac_coords[axis]) % 1.0, 3) % 1.0 for i in indices
    ]
    levels = sorted(set(coords))
    return [levels.index(c) for c in coords], len(levels)


def orderings(structure) -> list[dict]:
    """[{name, structure, signs}] of antiferromagnetic candidates (signs for every
    site, 0 = non-magnetic)."""
    out, seen = [], set()
    layered = []
    for axis in range(3):
        cell = structure.copy()
        idx = magnetic_indices(cell)
        planes, n = _planes(cell, idx, axis)
        if n % 2:  # an odd number of planes cannot alternate: double the axis
            scale = [1, 1, 1]
            scale[axis] = 2
            cell.make_supercell(scale)
            idx = magnetic_indices(cell)
            planes, n = _planes(cell, idx, axis)
        signs = [0] * len(cell)
        for i, p in zip(idx, planes):
            signs[i] = 1 if p % 2 == 0 else -1
        layered.append((axis, cell, signs))
        key = (len(cell), tuple(signs))
        flipped = (len(cell), tuple(-x for x in signs))
        if (
            key not in seen
            and flipped not in seen
            and len(cell) <= MAX_CELL_GROWTH * len(structure)
        ):
            seen.add(key)
            out.append(
                {
                    "name": f"AFM, alternating planes along {'abc'[axis]}",
                    "structure": cell,
                    "signs": signs,
                }
            )
    # checkerboard: alternate along all three axes (only when no axis had to be doubled)
    if all(len(cell) == len(structure) for _, cell, _ in layered):
        idx = magnetic_indices(structure)
        parity = np.zeros(len(idx), dtype=int)
        for axis in range(3):
            parity += np.asarray(_planes(structure, idx, axis)[0])
        signs = [0] * len(structure)
        for i, p in zip(idx, parity):
            signs[i] = 1 if p % 2 == 0 else -1
        key = (len(structure), tuple(signs))
        if (
            len({signs[i] for i in idx}) == 2
            and key not in seen
            and (len(structure), tuple(-x for x in signs)) not in seen
        ):
            out.append(
                {
                    "name": "AFM, checkerboard",
                    "structure": structure.copy(),
                    "signs": signs,
                }
            )
    return out


MAE_DIRECTIONS = {
    "[001]": (0, 0, 1),
    "[100]": (1, 0, 0),
    "[110]": (1, 1, 0),
    "[111]": (1, 1, 1),
}


NEIGHBOUR_TOLERANCE = 0.1  # Å: neighbours within d_min + tolerance are "nearest"


def magnetic_state(name: str, result: dict, n_magnetic: int) -> dict:
    """One row of the magnetism document: energy (total and per magnetic atom) and
    moments of a configuration."""
    mag = result.get("magnetization") or {}
    return {
        "name": name,
        "energy_ev": result["energy"],
        "n_atoms": result["n_atoms"],
        "n_magnetic": n_magnetic,
        "energy_per_magnetic_atom_ev": result["energy"] / max(1, n_magnetic),
        "total_magnetization_mu_b": mag.get("total_mu_b"),
        "absolute_magnetization_mu_b": mag.get("absolute_mu_b"),
        "site_moments_mu_b": mag.get("site_moments_mu_b"),
    }


def opposite_neighbours(structure, signs) -> float:
    """Mean number of nearest magnetic neighbours with opposite spin per magnetic
    atom (z_opp)."""
    s = as_structure(structure)
    idx = [i for i, x in enumerate(signs) if x]
    counts = []
    for i in idx:
        neighbours = [
            (n.nn_distance, n.index)
            for n in s.get_neighbors(s[i], 6.0)
            if signs[n.index]
        ]
        if not neighbours:
            continue
        d_min = min(d for d, _ in neighbours)
        counts.append(
            sum(
                1
                for d, j in neighbours
                if d < d_min + NEIGHBOUR_TOLERANCE and signs[j] != signs[i]
            )
        )
    return float(np.mean(counts)) if counts else 0.0


def exchange_estimates(
    configs: list[dict], fm: dict, cells: dict[str, tuple]
) -> list[dict]:
    """J₁ (meV) per AFM ordering from E_AFM − E_FM = N_mag z_opp J S² (S = m_FM/2)."""
    moments = [
        abs(m)
        for m in fm.get("site_moments_mu_b") or []
        if m is not None and abs(m) > 0.1
    ]
    if not moments:
        absolute = fm.get("absolute_magnetization_mu_b")
        moments = [absolute / fm["n_magnetic"]] if absolute else []
    if not moments:
        return []
    spin = float(np.mean(moments)) / 2.0
    out = []
    for c in configs:
        if not c["name"].startswith("AFM") or c["name"] not in cells:
            continue
        structure, signs = cells[c["name"]]
        z_opp = opposite_neighbours(structure, signs)
        if z_opp <= 0:
            continue
        # meV/atom
        delta = (
            c["energy_per_magnetic_atom_ev"] - fm["energy_per_magnetic_atom_ev"]
        ) * 1000.0
        out.append(
            {
                "ordering": c["name"],
                "z_opposite": round(z_opp, 3),
                "spin": round(spin, 3),
                "j1_mev": round(delta / (z_opp * spin**2), 4),
            }
        )
    return out


D_SHELL = set(
    "Sc Ti V Cr Mn Fe Co Ni Cu Zn Y Zr Nb Mo Tc Ru Rh Pd Ag Cd Hf Ta W Re Os Ir Pt"
    " Au Hg".split()
)


F_SHELL = set(
    "La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Ac Th Pa U Np Pu Am Cm Bk Cf".split()
)


def correlated_shells(structure) -> dict[str, int]:
    """{element: l} of the species that receive U (2 = d, 3 = f)."""
    out = {}
    for el in sorted({site.specie.symbol for site in as_structure(structure)}):
        if el in F_SHELL:
            out[el] = 3
        elif el in D_SHELL:
            out[el] = 2
    return out
