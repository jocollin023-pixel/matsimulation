"""Crystal geometry of a structure: lattice, atomic positions, bond lengths, bond angles
and coordination.

Program independent (pymatgen only), used for the "structure analysis" result of every
relaxation and static calculation. Bonds are the nearest-neighbour shell of each site:
neighbours closer than ``BOND_TOLERANCE`` x the site's shortest distance. Only
symmetry-inequivalent sites are analysed, so large cells stay cheap; positions are
listed for at most ``MAX_SITES`` atoms.
"""

from __future__ import annotations

import itertools
from collections import defaultdict

import numpy as np

BOND_TOLERANCE = (
    1.15  # neighbours within 15 % of the shortest distance belong to the first shell
)
BOND_SLACK = 0.1  # Å, added to the tolerance for nearly equal shells
SEARCH_RADIUS = 4.5  # Å, enough for the first shell of all common solids
MAX_SITES = 200
MAX_ANGLES_PER_TRIPLET = 6


def _label(*species: str) -> str:
    return "–".join(species)


def analyze(structure) -> dict:
    from pymatgen.core import Structure
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    s = (
        structure
        if isinstance(structure, Structure)
        else Structure.from_dict(structure)
    )
    lat = s.lattice
    try:
        sga = SpacegroupAnalyzer(s, symprec=0.1)
        sym = sga.get_symmetrized_structure()
        groups = sym.equivalent_indices
        wyckoff = {i: w for idx, w in zip(groups, sym.wyckoff_symbols) for i in idx}
        spacegroup = {
            "symbol": sga.get_space_group_symbol(),
            "number": sga.get_space_group_number(),
            "crystal_system": sga.get_crystal_system(),
        }
    except Exception:  # noqa: BLE001 - symmetry is informative only
        groups, wyckoff, spacegroup = [[i] for i in range(len(s))], {}, None
    neighbors = s.get_all_neighbors(SEARCH_RADIUS)

    shells: dict[int, list] = {}
    for idx in (g[0] for g in groups):
        near = sorted(neighbors[idx], key=lambda n: n.nn_distance)
        if not near:
            shells[idx] = []
            continue
        cutoff = near[0].nn_distance * BOND_TOLERANCE + BOND_SLACK
        shells[idx] = [n for n in near if n.nn_distance <= cutoff]

    bonds: dict[str, list[float]] = defaultdict(list)
    angles: dict[str, list[float]] = defaultdict(list)
    coordination = []
    for group in groups:
        idx = group[0]
        center = s[idx].specie.symbol
        shell = shells[idx]
        counts = defaultdict(int)
        for n in shell:
            counts[n.specie.symbol] += 1
            pair = sorted([center, n.specie.symbol])
            bonds[_label(*pair)].extend([n.nn_distance] * len(group))
        coordination.append(
            {
                "site": idx + 1,
                "species": center,
                "multiplicity": len(group),
                "wyckoff": wyckoff.get(idx),
                "cn": len(shell),
                "neighbors": ", ".join(f"{n} {el}" for el, n in sorted(counts.items())),
            }
        )
        origin = s[idx].coords
        for a, b in itertools.combinations(shell, 2):
            u, v = a.coords - origin, b.coords - origin
            cos = float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v)))
            ends = sorted([a.specie.symbol, b.specie.symbol])
            angles[_label(ends[0], center, ends[1])].append(
                float(np.degrees(np.arccos(np.clip(cos, -1, 1))))
            )

    # every bond is seen from both of its atoms, so the per-cell count is half the
    # entries
    bond_rows = [
        {
            "pair": pair,
            "count": max(1, len(d) // 2),
            "min": round(min(d), 4),
            "mean": round(float(np.mean(d)), 4),
            "max": round(max(d), 4),
        }
        for pair, d in sorted(bonds.items())
    ]
    angle_rows = []
    for triplet, values in sorted(angles.items()):
        distinct = sorted({round(v, 1) for v in values})
        angle_rows.append(
            {
                "triplet": triplet,
                "count": len(values),
                "values": distinct[:MAX_ANGLES_PER_TRIPLET],
                "more": max(0, len(distinct) - MAX_ANGLES_PER_TRIPLET),
            }
        )
    sites = [
        {
            "index": i + 1,
            "species": site.specie.symbol,
            "wyckoff": wyckoff.get(i),
            "frac": [round(float(x), 6) for x in site.frac_coords],
            "cart": [round(float(x), 5) for x in site.coords],
        }
        for i, site in enumerate(s)
    ][:MAX_SITES]
    return {
        "formula": s.composition.reduced_formula,
        "spacegroup": spacegroup,
        "lattice": {
            "a": round(lat.a, 5),
            "b": round(lat.b, 5),
            "c": round(lat.c, 5),
            "alpha": round(lat.alpha, 3),
            "beta": round(lat.beta, 3),
            "gamma": round(lat.gamma, 3),
            "volume": round(lat.volume, 4),
            "volume_per_atom": round(lat.volume / len(s), 4),
            "density": round(float(s.density), 5),
        },
        "sites": sites,
        "n_sites": len(s),
        "sites_truncated": len(s) > MAX_SITES,
        "bonds": bond_rows,
        "angles": angle_rows,
        "coordination": coordination,
    }
