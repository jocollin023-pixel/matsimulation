"""Build scene JSON for ``dash_mp_components.CrystalToolkitScene`` without the crystal-toolkit package.

The ``crystal-toolkit`` package pins dash<4, so the backend draws the scene
itself. The primitives follow Crystal Toolkit's scene format: ``spheres``
(positions, color, radius), ``cylinders`` (positionPairs, color, radius) and
``lines`` (pairs of positions).
"""

from __future__ import annotations

import itertools
from functools import lru_cache
from pathlib import Path

import numpy as np
import pymatgen.core as pmg_core
from monty.serialization import loadfn
from pymatgen.core import Structure
from pymatgen.core.molecule_structure_comparator import CovalentRadius

EDGE_TOL = 1e-3
BOND_TOLERANCE = 1.15
MAX_BONDS = 4000
DEFAULT_COLOR = "#a0a0a0"
DEFAULT_COVALENT = 1.5


@lru_cache(maxsize=1)
def _colors() -> dict[str, list[int]]:
    path = Path(pmg_core.__file__).parent / "ElementColorSchemes.yaml"
    return loadfn(str(path)).get("VESTA", {})


def element_color(symbol: str) -> str:
    rgb = _colors().get(symbol)
    return "#{:02x}{:02x}{:02x}".format(*rgb) if rgb else DEFAULT_COLOR


def covalent_radius(symbol: str) -> float:
    return float(CovalentRadius.radius.get(symbol, DEFAULT_COVALENT))


def display_radius(symbol: str) -> float:
    return round(max(0.3, min(1.2, 0.5 * covalent_radius(symbol) + 0.15)), 3)


def _cell_images(frac: np.ndarray) -> list[np.ndarray]:
    """The site plus copies on opposite faces/edges/corners when it sits on the cell boundary."""
    shifts = []
    for axis_value in frac:
        options = [0.0]
        if abs(axis_value) < EDGE_TOL:
            options.append(1.0)
        elif abs(axis_value - 1.0) < EDGE_TOL:
            options.append(-1.0)
        shifts.append(options)
    return [frac + np.array(s) for s in itertools.product(*shifts)]


def build_scene(structure: Structure, name: str = "structure", draw_bonds: bool = True) -> dict:
    lattice = structure.lattice
    by_element: dict[str, list[list[float]]] = {}
    for site in structure:
        frac = np.mod(site.frac_coords, 1.0)
        frac[np.isclose(frac, 1.0, atol=EDGE_TOL)] = 0.0
        for image in _cell_images(frac):
            cart = lattice.get_cartesian_coords(image)
            by_element.setdefault(site.specie.symbol, []).append([round(float(x), 4) for x in cart])

    atoms = [
        {"type": "spheres", "positions": positions, "color": element_color(el), "radius": display_radius(el),
         "tooltip": el, "clickable": True}
        for el, positions in sorted(by_element.items())
    ]

    corners = [lattice.get_cartesian_coords(c) for c in itertools.product((0, 1), repeat=3)]
    fracs = list(itertools.product((0, 1), repeat=3))
    edges: list[list[float]] = []
    for (i, fi), (j, fj) in itertools.combinations(enumerate(fracs), 2):
        if sum(a != b for a, b in zip(fi, fj)) == 1:
            edges.extend([[round(float(x), 4) for x in corners[i]], [round(float(x), 4) for x in corners[j]]])

    contents = [
        {"name": "atoms", "contents": atoms},
        {"name": "unit_cell", "contents": [{"type": "lines", "positions": edges, "color": "#333333"}]},
    ]

    if draw_bonds and len(structure) <= 200:
        symbols = {s.specie.symbol for s in structure}
        cutoff = max(covalent_radius(s) for s in symbols) * 2 * BOND_TOLERANCE
        pairs: list[list[list[float]]] = []
        for i, neighbors in enumerate(structure.get_all_neighbors(cutoff)):
            a = structure[i]
            for nb in neighbors:
                limit = (covalent_radius(a.specie.symbol) + covalent_radius(nb.specie.symbol)) * BOND_TOLERANCE
                if nb.nn_distance <= limit:
                    mid = (a.coords + nb.coords) / 2  # half-bond per atom, coloured by element
                    pairs.append([[round(float(x), 4) for x in a.coords], [round(float(x), 4) for x in mid]])
                if len(pairs) >= MAX_BONDS:
                    break
        if pairs:
            contents.append({"name": "bonds", "contents": [
                {"type": "cylinders", "positionPairs": pairs, "color": "#888888", "radius": 0.12}]})

    center = lattice.get_cartesian_coords([0.5, 0.5, 0.5])
    return {"name": name, "origin": [round(-float(x), 4) for x in center], "contents": contents}
