"""Cell construction shared by the property engines: primitive cells, supercells at
least a given width, inequivalent and interstitial sites, vacancy hops, molecules in a
box.
"""

from __future__ import annotations

import math

import numpy as np

SYMPREC = 0.01


def as_structure(structure):
    """A pymatgen Structure (a Molecule for a dict without a lattice); pymatgen
    objects pass through. Job inputs arrive as dicts or objects depending on how
    jobflow resolved them."""
    from pymatgen.core import Molecule, Structure

    if hasattr(structure, "sites"):
        return structure
    return (
        Molecule.from_dict(structure)
        if "lattice" not in structure
        else Structure.from_dict(structure)
    )


def structure_dict(structure) -> dict:
    """The structure as a dict, whether a job input arrives as a dict or as a
    pymatgen object."""
    return as_structure(structure).as_dict()


def from_ase(atoms):
    """pymatgen Structure of ASE atoms."""
    from pymatgen.io.ase import AseAtomsAdaptor

    return AseAtomsAdaptor.get_structure(atoms)


def primitive(structure: dict):
    """Standard primitive cell (the cell the band path is defined for)."""
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    s = as_structure(structure)
    try:
        return SpacegroupAnalyzer(s, symprec=SYMPREC).get_primitive_standard_structure()
    except Exception:  # noqa: BLE001 - symmetry search failure: use the cell as given
        return s


def supercell_matrix(structure, min_length: float) -> list[list[int]]:
    """Diagonal multiples so that every perpendicular width of the supercell is at
    least ``min_length``."""
    m = structure.lattice.matrix
    volume = abs(np.linalg.det(m))
    widths = [
        volume / np.linalg.norm(np.cross(m[(i + 1) % 3], m[(i + 2) % 3]))
        for i in range(3)
    ]
    n = [max(1, math.ceil(min_length / w - 1e-6)) for w in widths]
    return [[n[0], 0, 0], [0, n[1], 0], [0, 0, n[2]]]


def ase_atoms(cell):
    """Periodic ASE Atoms of a phonopy/phono3py cell."""
    from ase import Atoms

    return Atoms(
        symbols=list(cell.symbols),
        cell=np.asarray(cell.cell),
        scaled_positions=cell.scaled_positions,
        pbc=True,
    )


def supercell_multiple(reciprocal_abc, min_length: float) -> int:
    """Cells in the diagonal supercell whose widths (2π/|b*ᵢ|) all reach ``min_length``
    (estimates use the reciprocal lattice lengths of the structure facts; the engines
    build the same cell with :func:`supercell`).
    """
    import math

    return math.prod(
        max(1, math.ceil(min_length * r / (2 * math.pi) - 1e-6)) for r in reciprocal_abc
    )


MAX_HOPS = 2


MIN_INTERSTITIAL_DISTANCE = (
    1.2  # Å: candidate sites closer than this to an atom are rejected
)


GRID_SPACING = 0.3  # Å: search grid for empty space


NEB_STEPS = 200


def supercell(structure: dict, min_length: float):
    """Diagonal supercell of a structure dict with every lattice vector at least
    ``min_length`` Å."""

    s = as_structure(structure)
    sc = s.copy()
    sc.make_supercell(supercell_matrix(s, min_length))
    return sc


def inequivalent_sites(s) -> list[dict]:
    """[{index, species, wyckoff, multiplicity}] one per symmetry-equivalent group."""
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    try:
        sym = SpacegroupAnalyzer(s, symprec=0.01).get_symmetrized_structure()
        groups = sym.equivalent_indices
        letters = sym.wyckoff_symbols
    except Exception:  # noqa: BLE001
        groups, letters = [[i] for i in range(len(s))], ["—"] * len(s)
    return [
        {
            "index": g[0],
            "species": s[g[0]].specie.symbol,
            "wyckoff": letters[n],
            "multiplicity": len(g),
        }
        for n, g in enumerate(groups)
    ]


def interstitial_sites(s, count: int) -> list[np.ndarray]:
    """Fractional positions of the ``count`` largest empty spaces (farthest from all
    atoms), mutually apart."""
    n = [max(4, min(40, int(round(length / GRID_SPACING)))) for length in s.lattice.abc]
    grid = np.stack(
        np.meshgrid(*[np.arange(k) / k for k in n], indexing="ij"), axis=-1
    ).reshape(-1, 3)
    distance = s.lattice.get_all_distances(grid, s.frac_coords).min(axis=1)
    chosen: list[np.ndarray] = []
    for i in np.argsort(-distance):
        if distance[i] < MIN_INTERSTITIAL_DISTANCE or len(chosen) >= count:
            break
        if all(s.lattice.get_all_distances([grid[i]], [c])[0, 0] > 1.5 for c in chosen):
            chosen.append(grid[i])
    return chosen


def hops(s) -> list[tuple[int, int]]:
    """(vacancy site, hopping neighbour) per inequivalent site: the nearest atom of
    the same element."""
    out = []
    for site in inequivalent_sites(s)[:MAX_HOPS]:
        i = site["index"]
        same = [
            j for j in range(len(s)) if j != i and s[j].specie.symbol == site["species"]
        ]
        if same:
            out.append((i, min(same, key=lambda j: s.get_distance(i, j))))
    return out


MOLECULES = {
    "H": ("H2", 0.0),
    "N": ("N2", 0.0),
    "O": ("O2", 1.0),
    "F": ("F2", 0.0),
    "Cl": ("Cl2", 0.0),
}


def box(atoms, size: float):
    """Periodic copy of ``atoms`` centred in a slightly orthorhombic box (size, size
    + 0.5, size + 1.0 Å) so that molecules keep no artificial cubic symmetry."""
    atoms = atoms.copy()
    atoms.set_cell([size, size + 0.5, size + 1.0])
    atoms.center()
    atoms.pbc = True
    return atoms


def supercell_with_count(structure, min_length: float):
    """(supercell, number of cells): the diagonal supercell whose widths all reach
    ``min_length``."""
    import numpy as np

    s = as_structure(structure)
    matrix = supercell_matrix(s, min_length)
    sc = s.copy()
    sc.make_supercell(matrix)
    return sc, int(round(abs(np.linalg.det(np.array(matrix)))))
