"""Turn QE results into task documents the result normalizers already understand
(next.md C5).

``backend/engines/workflow/results/normalize.py`` is layout-generic: it reads
``output.energy``, ``output.structure``, ``output.forces``, ``output.ionic_steps``,
``calcs_reversed[0].output`` (efermi, bandgap, is_metal) and ``<program>_objects``
(bandstructure, dos). QE jobs emit exactly that shape with ``qe_objects``, so the plots,
the search fields and the export work unchanged. Pure Python + pymatgen: testable
without QE.
"""

from __future__ import annotations

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import (
    as_structure,
    structure_dict,
)

DOS_POINTS = 2001
DOS_WINDOW_EV = 12.0


def task_document(
    *,
    structure,
    energy: float | None,
    forces,
    stress,
    efermi: float | None,
    ionic_steps: list[dict] | None = None,
    dir_name: str | None = None,
    objects: dict | None = None,
    bandgap: float | None = None,
    magnetization: dict | None = None,
) -> dict:
    """The task document of one QE job. ``structure`` may be a dict or a pymatgen
    Structure: a job's input arrives as either, depending on how jobflow resolved the
    upstream output."""
    structure = structure_dict(structure)
    n = len(structure.get("sites") or []) or None
    is_metal = None if bandgap is None else bandgap <= 0.0
    return {
        "output": {
            "energy": energy,
            "energy_per_atom": (energy / n) if (energy is not None and n) else None,
            "structure": structure,
            "forces": _plain(forces),
            "stress": _plain(stress),
            "efermi": efermi,
            "bandgap": bandgap,
            "ionic_steps": ionic_steps or [],
            "magnetization": magnetization,
        },
        "calcs_reversed": [
            {"output": {"efermi": efermi, "bandgap": bandgap, "is_metal": is_metal}}
        ],
        "qe_objects": objects or {},
        "dir_name": dir_name,
        "program": "qe",
    }


def _plain(value):
    if value is None:
        return None
    return np.asarray(value, dtype=float).tolist()


def eigenvalue_array(calc, n_kpoints: int, n_spins: int) -> np.ndarray:
    """(spins, k-points, bands) eigenvalues in eV from an ASE single-point
    calculator."""
    return np.array(
        [
            [calc.get_eigenvalues(kpt=k, spin=s) for k in range(n_kpoints)]
            for s in range(n_spins)
        ],
        dtype=float,
    )


def band_gap(eigenvalues: np.ndarray, efermi: float) -> float:
    """Gap between the highest level below and the lowest above the Fermi level (0
    for metals)."""
    flat = eigenvalues.ravel()
    below, above = flat[flat <= efermi], flat[flat > efermi]
    if below.size == 0 or above.size == 0:
        return 0.0
    # A band crossing the Fermi level (occupied at some k, empty at others) means a
    # metal.
    per_band = eigenvalues.reshape(-1, eigenvalues.shape[-1])
    crosses = np.any((per_band.min(axis=0) < efermi) & (per_band.max(axis=0) > efermi))
    return 0.0 if crosses else float(above.min() - below.max())


def band_structure(
    structure: dict,
    kpoints_frac: list,
    labels: dict[str, list[float]],
    eigenvalues: np.ndarray,
    efermi: float,
) -> dict:
    """pymatgen ``BandStructureSymmLine`` (as a dict) from eigenvalues along an
    explicit path."""
    from pymatgen.electronic_structure.bandstructure import BandStructureSymmLine
    from pymatgen.electronic_structure.core import Spin

    lattice = as_structure(structure).lattice.reciprocal_lattice
    spins = [Spin.up, Spin.down][: eigenvalues.shape[0]]
    # (bands, k-points)
    eigen = {spin: eigenvalues[i].T for i, spin in enumerate(spins)}
    bs = BandStructureSymmLine(
        kpoints_frac,
        eigen,
        lattice,
        efermi,
        labels,
        coords_are_cartesian=False,
        structure=as_structure(structure),
    )
    return bs.as_dict()


def kpath(structure: dict, line_density: int) -> tuple[list, dict]:
    """(fractional k-points, {label: fractional coordinate}) along the standard
    high-symmetry path."""
    from pymatgen.symmetry.bandstructure import HighSymmKpath

    path = HighSymmKpath(as_structure(structure), path_type="setyawan_curtarolo")
    points, labels = path.get_kpoints(
        line_density=line_density, coords_are_cartesian=False
    )
    kpts = [list(map(float, p)) for p in points]
    marks: dict[str, list[float]] = {}
    for p, label in zip(kpts, labels):
        if label:
            marks[label] = p
    return kpts, marks


def density_of_states(
    eigenvalues: np.ndarray, weights, efermi: float, sigma: float = 0.05
) -> dict:
    """Gaussian-broadened total DOS (pymatgen ``Dos`` dict) from uniform-mesh
    eigenvalues."""
    from pymatgen.electronic_structure.core import Spin
    from pymatgen.electronic_structure.dos import Dos

    w = np.asarray(weights, dtype=float)
    w = w / w.sum()
    energies = np.linspace(efermi - DOS_WINDOW_EV, efermi + DOS_WINDOW_EV, DOS_POINTS)
    spin_factor = 2.0 if eigenvalues.shape[0] == 1 else 1.0
    densities = {}
    for i, spin in enumerate([Spin.up, Spin.down][: eigenvalues.shape[0]]):
        e = eigenvalues[i]  # (k-points, bands)
        diff = energies[:, None, None] - e[None, :, :]
        gauss = np.exp(-0.5 * (diff / sigma) ** 2) / (sigma * np.sqrt(2 * np.pi))
        densities[spin] = spin_factor * np.einsum("ekb,k->e", gauss, w)
    return Dos(efermi, energies, densities).as_dict()
