"""Real-space fields on an FFT grid: planar averages, cube files and the
charge-density document entries."""

from __future__ import annotations

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import as_structure

PLANAR_POINTS = 200


def planar_average(data: np.ndarray, cell, axis: int) -> dict:
    """Average of a 3-D grid over the planes normal to lattice vector ``axis``, at
    most PLANAR_POINTS points."""
    other = tuple(i for i in range(3) if i != axis)
    profile = data.mean(axis=other)
    length = float(np.linalg.norm(cell[axis]))
    x = np.arange(profile.size) * length / profile.size
    step = max(1, profile.size // PLANAR_POINTS)
    return {
        "position_angstrom": [round(float(v), 4) for v in x[::step]],
        "value": [round(float(v), 6) for v in profile[::step]],
    }


def _write_cube(name: str, structure, data: np.ndarray) -> str:
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    with open(name, "w") as fd:
        write_cube(fd, AseAtomsAdaptor.get_atoms(as_structure(structure)), data=data)
    return name


def field_entry(name: str, data: np.ndarray, structure, unit: str) -> dict:
    """Charge-density document entry of one field: unit, range, planar averages along
    a, b, c and a cube file."""
    cell = as_structure(structure).lattice.matrix
    return {
        "unit": unit,
        "min": float(data.min()),
        "max": float(data.max()),
        "planar": {"abc"[ax]: planar_average(data, cell, ax) for ax in range(3)},
        "cube": _write_cube(f"{name}.cube", structure, data),
    }


def moment_rows(mag: dict, structure) -> dict:
    """Total, absolute and per-site magnetic moments (μB) of a result's
    ``magnetization``."""
    s = as_structure(structure)
    moments = mag.get("site_moments_mu_b") or []
    return {
        "total_mu_b": mag["total_mu_b"],
        "absolute_mu_b": mag.get("absolute_mu_b"),
        "sites": [
            {"site": i + 1, "species": s[i].specie.symbol, "moment_mu_b": round(m, 4)}
            for i, m in enumerate(moments)
            if i < len(s)
        ],
    }
