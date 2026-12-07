"""Magnetism with ABINIT: orderings, exchange couplings, anisotropy and spin-orbit bands (compute nodes).

``abinit_magnetic``
    Collinear configurations at fixed geometry (orderings shared with the Quantum ESPRESSO engine): non-magnetic,
    ferromagnetic and antiferromagnetic (alternating planes along a, b, c; checkerboard), starting moments
    through ``spinat``; moments read from DEN.nc with abipy (sphere integration). Energies per magnetic atom
    relative to FM, the ground state, the spin density of the ground state (cube file) and the nearest-neighbour
    exchange constant J₁ by energy mapping onto a Heisenberg model H = −Σ_<ij> J Sᵢ·Sⱼ (each pair once)::

        E_AFM − E_FM = N_mag · z_opp · J · S²

    with z_opp the nearest magnetic neighbours of opposite spin per magnetic atom in the AFM cell and S = m/2
    from the FM moment; one estimate per ordering (they differ when longer-range couplings matter).

``abinit_magnetic_anisotropy``
    Non-collinear runs with spin-orbit coupling (``nspinor 2``, ``nspden 4``, fully relativistic
    pseudopotentials ``fr_pseudos``), moments started along [001], [100], [110] and [111] (crystal directions):
    energies, easy and hard axes and the magnetic anisotropy energy (MAE).

``abinit_soc_bands``
    Spin-orbit-coupled band structure along the high-symmetry path (SCF + non-SCF with ``nspinor 2``) next to
    the scalar-relativistic one at the same settings: SOC-split bands, gaps with and without SOC.
"""

from __future__ import annotations

import warnings

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.electronic import field_entry
from backend.engines.workflow.adapters.abinit.engine import (
    MAGNETIC_SPINAT,
    RUNNER,
    abiopen,
    as_structure,
    base_document,
    find_output,
    ground_state,
    make_input,
    read_ground_state,
)
from backend.engines.workflow.adapters.qe.magnetism import magnetic_indices, orderings

MAE_DIRECTIONS = {"[001]": (0, 0, 1), "[100]": (1, 0, 0), "[110]": (1, 1, 0), "[111]": (1, 1, 1)}
NEIGHBOUR_TOLERANCE = 0.1           # Å: neighbours within d_min + tolerance are "nearest"
SOC_TOLVRS = 1e-12


def _state(name: str, result: dict, n_magnetic: int) -> dict:
    mag = result.get("magnetization") or {}
    return {"name": name, "energy_ev": result["energy"], "n_atoms": result["n_atoms"], "n_magnetic": n_magnetic,
            "energy_per_magnetic_atom_ev": result["energy"] / max(1, n_magnetic),
            "total_magnetization_mu_b": mag.get("total_mu_b"), "absolute_magnetization_mu_b": mag.get("absolute_mu_b"),
            "site_moments_mu_b": mag.get("site_moments_mu_b")}


def opposite_neighbours(structure, signs) -> float:
    """Mean number of nearest magnetic neighbours with opposite spin per magnetic atom (z_opp)."""
    s = as_structure(structure)
    idx = [i for i, x in enumerate(signs) if x]
    counts = []
    for i in idx:
        neighbours = [(n.nn_distance, n.index) for n in s.get_neighbors(s[i], 6.0) if signs[n.index]]
        if not neighbours:
            continue
        d_min = min(d for d, _ in neighbours)
        counts.append(sum(1 for d, j in neighbours if d < d_min + NEIGHBOUR_TOLERANCE and signs[j] != signs[i]))
    return float(np.mean(counts)) if counts else 0.0


def exchange_estimates(configs: list[dict], fm: dict, cells: dict[str, tuple]) -> list[dict]:
    """J₁ (meV) per AFM ordering from E_AFM − E_FM = N_mag z_opp J S² (S = m_FM/2)."""
    moments = [abs(m) for m in fm.get("site_moments_mu_b") or [] if m is not None and abs(m) > 0.1]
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
        delta = (c["energy_per_magnetic_atom_ev"] - fm["energy_per_magnetic_atom_ev"]) * 1000.0     # meV/atom
        out.append({"ordering": c["name"], "z_opposite": round(z_opp, 3), "spin": round(spin, 3),
                    "j1_mev": round(delta / (z_opp * spin ** 2), 4)})
    return out


@job
def abinit_magnetic(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError("The structure has no magnetic elements (transition metals, lanthanides or actinides); "
                         "there are no magnetic orderings to compare.")
    configs, cells, works = [], {}, {}
    nm = ground_state(s, settings, "mag_nm", spin_mode="unpolarized")
    configs.append(_state("Non-magnetic", nm, len(idx)))
    fm_moments = [MAGNETIC_SPINAT if i in idx else 0.0 for i in range(len(s))]
    fm = ground_state(s, settings, "mag_fm", moments=fm_moments)
    configs.append(_state("Ferromagnetic", fm, len(idx)))
    works["Ferromagnetic"] = fm
    for n, cand in enumerate(orderings(s), start=1):
        result = ground_state(cand["structure"], settings, f"mag_afm{n}",
                              moments=[MAGNETIC_SPINAT * x for x in cand["signs"]])
        configs.append(_state(cand["name"], result, sum(1 for x in cand["signs"] if x)))
        cells[cand["name"]] = (cand["structure"], cand["signs"])
        works[cand["name"]] = result
    ref = configs[1]["energy_per_magnetic_atom_ev"]
    for c in configs:
        c["relative_mev_per_magnetic_atom"] = (c["energy_per_magnetic_atom_ev"] - ref) * 1000.0
        total, absolute = c.get("total_magnetization_mu_b"), c.get("absolute_magnetization_mu_b")
        if c["name"].startswith("AFM") and total is not None and absolute and abs(total) > 0.5 * absolute:
            c["note"] = "converged to a ferrimagnetic or ferromagnetic state"
        if c["name"] == "Ferromagnetic" and absolute is not None and absolute < 0.05 * len(idx):
            c["note"] = "moments vanished: the ferromagnetic start converged to the non-magnetic state"
    ground = min(configs, key=lambda c: c["energy_per_magnetic_atom_ev"])
    afm = [c for c in configs if c["name"].startswith("AFM") and not c.get("note")]
    best_afm = min(afm, key=lambda c: c["energy_per_magnetic_atom_ev"]) if afm else None
    exchange = exchange_estimates([c for c in configs if not c.get("note")], configs[1], cells)
    spin_density, problems = None, []
    if ground["name"] in works:
        spin_density = _spin_density(works[ground["name"]], problems)
    return base_document(s, magnetism={
        "configurations": configs, "ground_state": ground["name"],
        "afm_minus_fm_mev_per_magnetic_atom": best_afm["relative_mev_per_magnetic_atom"] if best_afm else None,
        "magnetic_species": sorted({s[i].specie.symbol for i in idx}),
        "exchange": exchange or None, "spin_density": spin_density, "warnings": problems,
        "notes": ["Collinear configurations at fixed geometry; longer-period or non-collinear orderings are not "
                  "searched.",
                  "J₁ by energy mapping onto H = −Σ_<ij> J Sᵢ·Sⱼ (pairs counted once, S = m/2): J > 0 favours "
                  "ferromagnetism. Different orderings give different estimates when further neighbours "
                  "couple."]})


def _spin_density(result: dict, problems: list[str]) -> dict | None:
    """Planar averages and cube file of ρ↑ − ρ↓ of a finished spin-polarized run (abipy)."""
    den = find_output(result.get("dir_name") or ".", "_DEN.nc", required=False) if result.get("dir_name") else None
    if den is None:
        return None
    try:
        with abiopen(den) as nc:
            d = np.asarray(nc.density.datar, dtype=float)
            structure = nc.structure
        if d.shape[0] != 2:
            return None
        entry = field_entry("spin_density", d[0] - d[1], structure, "e/Å³")
        return {k: entry[k] for k in ("unit", "min", "max", "cube", "planar")}
    except Exception as exc:  # noqa: BLE001 - informative only
        problems.append(f"spin density: {str(exc).splitlines()[0][:300]}")
        return None


# --- spin-orbit coupling -------------------------------------------------------------------------------

def soc_options(structure, settings: dict, direction=None) -> dict:
    """make_input options of a non-collinear spin-orbit run (fully relativistic pseudopotentials)."""
    s = as_structure(structure)
    idx = set(magnetic_indices(s))
    extra = {"nspinor": 2, "nsppol": 1, "so_psp": [1] * len({site.specie.symbol for site in s}),
             "tolvrs": SOC_TOLVRS}
    if direction is not None:
        cart = np.asarray(direction, dtype=float) @ s.lattice.matrix
        cart = cart / np.linalg.norm(cart)
        extra.update({"nspden": 4, "spinat": [(cart * (MAGNETIC_SPINAT if i in idx else 0.0)).round(6).tolist()
                                              for i in range(len(s))]})
    else:
        extra.update({"nspden": 1})
    return {"pseudo_key": "fr_pseudos", "spin_mode": "unpolarized", "extra": extra}


@job
def abinit_magnetic_anisotropy(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError("The structure has no magnetic elements; there is no magnetic anisotropy to compute.")
    from backend.engines.workflow.adapters.abinit.engine import pseudos_for
    pseudos_for(settings, "fr_pseudos", "Magnetic anisotropy (spin-orbit coupling)")
    rows = []
    for label, direction in MAE_DIRECTIONS.items():
        result = ground_state(s, settings, f"mae_{label.strip('[]')}", **soc_options(s, settings, direction))
        rows.append({"direction": label, "energy_ev": result["energy"],
                     "total_magnetization_mu_b": (result.get("magnetization") or {}).get("total_mu_b")})
    low = min(r["energy_ev"] for r in rows)
    for r in rows:
        r["relative_mev_per_magnetic_atom"] = (r["energy_ev"] - low) * 1000.0 / len(idx)
    easy = min(rows, key=lambda r: r["energy_ev"])
    hard = max(rows, key=lambda r: r["energy_ev"])
    return base_document(s, magnetism={"anisotropy": {
        "directions": rows, "easy_axis": easy["direction"], "hard_axis": hard["direction"],
        "mae_mev_per_magnetic_atom": hard["relative_mev_per_magnetic_atom"],
        "method": "Self-consistent non-collinear ABINIT runs with spin-orbit coupling (fully relativistic "
                  "pseudopotentials), moments started along each crystal direction. The MAE is a small difference "
                  "of large energies: use dense k-points and tight convergence."}})


def soc_bands_input(structure, settings: dict, soc: bool):
    """SCF + band-path non-SCF (abipy ``ebands_input``) with or without spin-orbit coupling."""
    from abipy.abio.factories import ebands_input

    from backend.engines.workflow.adapters.abinit.engine import PREFIXES, pseudos_for

    s = as_structure(structure).copy()
    key = "fr_pseudos" if soc else "pseudos"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        multi = ebands_input(s, pseudos_for(settings, key, "Spin-orbit band structure"), kppa=settings["kppa"],
                             ecut=settings["ecut"], ndivsm=settings["band_ndivsm"], spin_mode="unpolarized",
                             smearing=settings["smearing"], dos_kppa=None)
    multi.set_vars(iomode=3, **PREFIXES)
    if soc:
        multi.set_vars(nspinor=2, nspden=1, so_psp=[1] * len({site.specie.symbol for site in s}))
        for dataset in multi:                    # spinors: every band holds one electron
            if dataset.get("nband"):
                dataset["nband"] = 2 * int(dataset["nband"])
    return multi


def read_bands(work, index: int):
    """(pymatgen BandStructureSymmLine dict, gap) of the band-path dataset ``index`` (abipy GSR)."""
    from backend.engines.workflow.adapters.abinit.engine import gap_of

    with abiopen(find_output(work, f"_DS{index}_GSR.nc")) as g:
        ebands = g.ebands
        return ebands.to_pymatgen().as_dict(), gap_of(ebands), float(ebands.fermie)


@job
def abinit_soc_bands(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    soc_work = RUNNER.abinit(soc_bands_input(s, settings, True), "soc_bands")
    bands, gap_soc, efermi = read_bands(soc_work, 2)
    gap_sr, problems = None, []
    try:
        sr_work = RUNNER.abinit(soc_bands_input(s, settings, False), "sr_bands")
        _, gap_sr, _ = read_bands(sr_work, 2)
    except Exception as exc:  # noqa: BLE001 - the SOC bands are the result; the comparison is extra
        problems.append(f"scalar-relativistic comparison: {str(exc).splitlines()[0][:300]}")
    gs = read_ground_state(soc_work)
    return base_document(s, objects={"bandstructure": bands}, output={"energy": gs["energy"], "efermi": efermi,
                                                                      "bandgap": gap_soc, "structure": s.as_dict()},
                         spin_orbit={"bandgap_soc_ev": gap_soc, "bandgap_scalar_relativistic_ev": gap_sr,
                                     "gap_change_ev": None if gap_sr is None or gap_soc is None
                                     else round(gap_soc - gap_sr, 4),
                                     "warnings": problems,
                                     "method": "Non-collinear spinors (nspinor 2) with fully relativistic "
                                               "pseudopotentials; same cutoff, k-points and path as the "
                                               "scalar-relativistic comparison."})
