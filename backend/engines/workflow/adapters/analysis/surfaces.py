"""Slab construction (Miller indices, terminations, adsorption sites) shared by the
surface engines."""

from __future__ import annotations

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import as_structure

EV_PER_A2_TO_J_PER_M2 = 16.02176634


ATOMIC_ADSORBATES = {"H", "O", "N"}


ADSORPTION_HEIGHT = 1.8  # Å above the surface


SITE_KINDS = ("ontop", "bridge", "hollow")


def miller(text: str) -> tuple[int, int, int]:
    """Miller indices from text such as "1 1 0" or "1,1,0"."""
    values = tuple(int(x) for x in text.replace(",", " ").split())
    if len(values) != 3 or not any(values):
        raise ValueError(f"Invalid Miller indices {text!r}.")
    return values


def make_slab(structure: dict, hkl, thickness: float, vacuum: float):
    """(slab, warnings) preferring symmetric, non-polar terminations."""
    from pymatgen.core.surface import SlabGenerator
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    bulk = SpacegroupAnalyzer(
        as_structure(structure)
    ).get_conventional_standard_structure()
    slabs = SlabGenerator(
        bulk,
        hkl,
        min_slab_size=thickness,
        min_vacuum_size=vacuum,
        center_slab=True,
        primitive=True,
        lll_reduce=True,
    ).get_slabs()
    if not slabs:
        raise ValueError(f"No slab could be built for ({' '.join(map(str, hkl))}).")
    ranked = sorted(slabs, key=lambda s: (s.is_polar(), not s.is_symmetric()))
    slab, problems = ranked[0], []
    if slab.is_polar():
        problems.append(
            "Every termination of this facet is polar: the surface energy includes a"
            " dipole contribution and converges slowly with thickness."
        )
    if not slab.is_symmetric():
        problems.append(
            "The slab's two surfaces differ: the surface energy is their average."
        )
    return slab, problems


def surface_area(slab) -> float:
    """Area (Å²) spanned by the slab's first two lattice vectors."""
    m = slab.lattice.matrix
    return float(np.linalg.norm(np.cross(m[0], m[1])))
