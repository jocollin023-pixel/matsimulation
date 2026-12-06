"""Magnetic moments, collinear orderings and magnetic anisotropy with pw.x (compute nodes).

``qe_magnetic``
    Total energies of the non-magnetic state, the ferromagnetic state and antiferromagnetic orderings at fixed
    geometry. The orderings alternate the moments of the magnetic atoms (transition metals, lanthanides,
    actinides) plane by plane along a, b and c (doubling the cell along that axis when it holds a single
    magnetic plane), plus the checkerboard pattern of all three when the cell allows it. Reported per
    configuration: energy per magnetic atom relative to the ferromagnetic state, total and absolute
    magnetization, and site moments; the ground state among those tried. Orderings with longer periods or
    non-collinear spins are not searched.

``qe_magnetic_anisotropy``
    Non-collinear, spin-orbit-coupled SCF runs with the moments constrained along [001], [100], [110] and
    [111] (``constrained_magnetization = 'atomic direction'``). Needs fully relativistic pseudopotentials,
    configured by an administrator as ``fr_pseudo_family`` in the method's program settings. The magnetic
    anisotropy energy is a small difference of large numbers: use tight convergence and dense k-points.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.qe.engine import MAGNETIC_START, atoms_of, single_point
from backend.engines.workflow.adapters.staged import MAGNETIC_ELEMENTS

DIRECTIONS = {"[001]": (0.0, 0.0), "[100]": (90.0, 0.0), "[110]": (90.0, 45.0), "[111]": (54.7356, 45.0)}
CONSTRAINT_LAMBDA = 0.5          # Ry; penalty strength of the direction constraint
MAX_CELL_GROWTH = 4              # never build supercells more than 4x the input cell


def magnetic_indices(structure) -> list[int]:
    return [i for i, site in enumerate(structure) if site.specie.symbol in MAGNETIC_ELEMENTS]


def _planes(structure, indices, axis: int) -> list[int]:
    coords = [round(float(structure[i].frac_coords[axis]) % 1.0, 3) % 1.0 for i in indices]
    levels = sorted(set(coords))
    return [levels.index(c) for c in coords], len(levels)


def orderings(structure) -> list[dict]:
    """[{name, structure, signs}] of antiferromagnetic candidates (signs for every site, 0 = non-magnetic)."""
    out, seen = [], set()
    layered = []
    for axis in range(3):
        cell = structure.copy()
        idx = magnetic_indices(cell)
        planes, n = _planes(cell, idx, axis)
        if n % 2:                                     # an odd number of planes cannot alternate: double the axis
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
        if key not in seen and flipped not in seen and len(cell) <= MAX_CELL_GROWTH * len(structure):
            seen.add(key)
            out.append({"name": f"AFM, alternating planes along {'abc'[axis]}", "structure": cell, "signs": signs})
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
        if len(set(signs[i] for i in idx)) == 2 and key not in seen and \
                (len(structure), tuple(-x for x in signs)) not in seen:
            out.append({"name": "AFM, checkerboard", "structure": structure.copy(), "signs": signs})
    return out


def _state(result: dict, n_magnetic: int) -> dict:
    mag = result.get("magnetization") or {}
    sites = mag.get("site_moments_mu_b")
    return {"energy_ev": result["energy"], "n_atoms": result["n_atoms"], "n_magnetic": n_magnetic,
            "energy_per_magnetic_atom_ev": result["energy"] / max(1, n_magnetic),
            "total_magnetization_mu_b": mag.get("total_mu_b"), "absolute_magnetization_mu_b": mag.get("absolute_mu_b"),
            "site_moments_mu_b": sites}


@job
def qe_magnetic(structure: dict, settings: dict) -> dict:
    from pymatgen.core import Structure

    s = Structure.from_dict(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError("The structure has no magnetic elements (transition metals, lanthanides or actinides); "
                         "there are no magnetic orderings to compare.")
    spin = {**settings, "spin_polarized": True}
    configs = []
    nm = single_point(atoms_of(structure), {**settings, "spin_polarized": False}, "mag_nm")
    configs.append({"name": "Non-magnetic", **_state(nm, len(idx))})
    fm_atoms = atoms_of(structure)
    fm_atoms.set_initial_magnetic_moments([MAGNETIC_START if i in idx else 0.0 for i in range(len(s))])
    fm = single_point(fm_atoms, spin, "mag_fm")
    configs.append({"name": "Ferromagnetic", **_state(fm, len(idx))})
    for n, cand in enumerate(orderings(s), start=1):
        atoms = atoms_of(cand["structure"].as_dict())
        atoms.set_initial_magnetic_moments([MAGNETIC_START * x for x in cand["signs"]])
        result = single_point(atoms, spin, f"mag_afm{n}")
        configs.append({"name": cand["name"], **_state(result, sum(1 for x in cand["signs"] if x))})
    ref = configs[1]["energy_per_magnetic_atom_ev"]
    for c in configs:
        c["relative_mev_per_magnetic_atom"] = (c["energy_per_magnetic_atom_ev"] - ref) * 1000.0
        total, absolute = c.get("total_magnetization_mu_b"), c.get("absolute_magnetization_mu_b")
        if c["name"].startswith("AFM") and total is not None and absolute and abs(total) > 0.5 * absolute:
            c["note"] = "converged to a ferrimagnetic or ferromagnetic state"
        if c["name"] == "Ferromagnetic" and absolute is not None and absolute < 0.05 * len(idx):
            c["note"] = "moments vanished: the ferromagnetic start converged to the non-magnetic state"
    ground = min(configs, key=lambda c: c["energy_per_magnetic_atom_ev"])
    afm = [c for c in configs if c["name"].startswith("AFM")]
    best_afm = min(afm, key=lambda c: c["energy_per_magnetic_atom_ev"]) if afm else None
    return {"magnetism": {
        "configurations": configs, "ground_state": ground["name"],
        "afm_minus_fm_mev_per_magnetic_atom": best_afm["relative_mev_per_magnetic_atom"] if best_afm else None,
        "magnetic_species": sorted({s[i].specie.symbol for i in idx}),
        "notes": ["Collinear configurations at fixed geometry; longer-period or non-collinear orderings are not "
                  "searched."]},
        "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}


def _species_count(atoms) -> int:
    """Number of pw.x species ASE writes: one per (element, starting moment) pair."""
    return len({(a.symbol, m) for a, m in zip(atoms, atoms.get_initial_magnetic_moments())})


@job
def qe_magnetic_anisotropy(structure: dict, settings: dict) -> dict:
    family = settings.get("fr_pseudo_family")
    if not family:
        raise ValueError("Magnetic anisotropy needs fully relativistic pseudopotentials: an administrator must set "
                         "'fr_pseudo_family' in the method's program settings (a library in $QE_PSEUDO_DIR).")
    from pymatgen.core import Structure
    s = Structure.from_dict(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError("The structure has no magnetic elements; there is no magnetic anisotropy to compute.")
    rows = []
    for label, (theta, phi) in DIRECTIONS.items():
        atoms = atoms_of(structure)
        atoms.set_initial_magnetic_moments([MAGNETIC_START if i in idx else 0.0 for i in range(len(s))])
        n_species = _species_count(atoms)
        system = {"noncolin": True, "lspinorb": True, "nspin": None,
                  "constrained_magnetization": "atomic direction", "lambda": CONSTRAINT_LAMBDA}
        for i in range(1, n_species + 1):
            system[f"angle1({i})"] = theta
            system[f"angle2({i})"] = phi
        result = single_point(atoms, {**settings, "spin_polarized": False}, f"mae_{label.strip('[]')}",
                              family=family, extra={"system": system})
        rows.append({"direction": label, "theta_deg": theta, "phi_deg": phi, "energy_ev": result["energy"],
                     "total_magnetization_mu_b": (result.get("magnetization") or {}).get("total_mu_b")})
    low = min(r["energy_ev"] for r in rows)
    for r in rows:
        r["relative_mev_per_magnetic_atom"] = (r["energy_ev"] - low) * 1000.0 / len(idx)
    easy = min(rows, key=lambda r: r["energy_ev"])
    hard = max(rows, key=lambda r: r["energy_ev"])
    return {"magnetism": {
        "anisotropy": {"directions": rows, "easy_axis": easy["direction"], "hard_axis": hard["direction"],
                       "mae_mev_per_magnetic_atom": hard["relative_mev_per_magnetic_atom"],
                       "pseudo_family": family,
                       "method": "Self-consistent non-collinear runs with spin-orbit coupling, moments constrained "
                                 "along each direction (penalty λ = 0.5 Ry)."}},
        "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}
