"""Point defects and migration barriers with ABINIT (compute nodes).

``abinit_defects``
    Vacancies (every symmetry-inequivalent site), self-interstitials (largest empty spaces) and, with a dopant,
    substitutions, dopant interstitials and dopant-vacancy complexes, in a supercell whose widths are at least
    ``defect_min_length`` (candidate generation shared with the Quantum ESPRESSO engine). Every cell is relaxed
    at fixed lattice, spin-polarized (defect moments). Formation energy of charge state q::

        E_f(q, E_F) = E(q) − E(host) − Σᵢ nᵢ μᵢ + q (E_VBM + ΔV + E_F) + E_corr(q)

    μᵢ: elemental reference phases (element-rich limit). For insulators (host gap > 0.05 eV) the charge states
    −``defect_charges`` … +``defect_charges`` are computed (ABINIT ``charge``); E_corr is the point-charge
    image correction −q² E_Madelung/ε (pymatgen Ewald sum of a point charge in a neutralizing background,
    ε = ``defect_dielectric``) and ΔV the potential alignment (planar-averaged Hartree potentials of the defect and
    host cells far from the defect, abipy). Reported: E_f of every charge state at E_F = VBM, the lowest E_f
    versus E_F across the gap, thermodynamic charge-transition levels ε(q/q′), vertical (optical) transition
    levels at fixed geometry with the Franck-Condon shift, Kohn-Sham defect levels in the gap, magnetic moments,
    the density difference ρ(defect) − ρ(host) of neutral defects (cube files) and binding energies of
    dopant-vacancy complexes E_b = E_f(A) + E_f(B) − E_f(AB) (positive: bound).

``abinit_migration``
    Vacancy migration by the climbing-image nudged elastic band (ASE NEB, every image an ABINIT ground state),
    end points relaxed with ABINIT.

The analysis is program-independent: :func:`defect_study` and :func:`vacancy_migration` take a
:class:`DefectBackend` (how to run and read one program), so the CP2K engines reuse them unchanged.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.energetics import reference_energy
from backend.engines.workflow.adapters.abinit.engine import (
    abiopen,
    as_structure,
    base_document,
    find_output,
    from_ase,
    ground_state,
    relax,
)
from backend.engines.workflow.adapters.qe.defects import NEB_STEPS, hops, inequivalent_sites, interstitial_sites
from backend.engines.workflow.adapters.qe.defects import supercell as make_supercell

INSULATOR_GAP_EV = 0.05
FERMI_POINTS = 61
ALIGNMENT_WINDOW = 0.1               # fraction of the cell averaged around the plane farthest from the defect
COULOMB_EV_A = 14.399645             # e²/(4πε₀) in eV·Å


# --- corrections -------------------------------------------------------------------------------------

def madelung_energy(lattice) -> float:
    """Energy (eV) of a lattice of unit point charges in a neutralizing background (pymatgen Ewald sum)."""
    from pymatgen.analysis.ewald import EwaldSummation
    from pymatgen.core import Species, Structure

    point = Structure(lattice, [Species("H", 1)], [[0.0, 0.0, 0.0]])
    return float(EwaldSummation(point).total_energy)


def image_correction(structure, q: int, epsilon: float) -> float:
    """Makov-Payne point-charge correction −q² E_Madelung / ε (eV); 0 for neutral defects."""
    if q == 0:
        return 0.0
    return -q * q * madelung_energy(as_structure(structure).lattice) / float(epsilon)


def potential_alignment(vd, vh, center_frac, problems: list[str], label: str) -> float:
    """ΔV (eV): defect − host planar-averaged Hartree potential (electron potential energy, arrays on the same
    grid) far from the defect, averaged over a, b, c."""
    if vd is None or vh is None or vd.shape != vh.shape:
        problems.append(f"{label}: no potential alignment (Hartree potentials missing or on different grids).")
        return 0.0
    shifts = []
    for axis in range(3):
        other = tuple(i for i in range(3) if i != axis)
        diff = vd.mean(axis=other) - vh.mean(axis=other)
        n = diff.size
        far = int(round(((float(center_frac[axis]) + 0.5) % 1.0) * n)) % n
        half = max(1, int(ALIGNMENT_WINDOW * n / 2))
        shifts.append(float(np.mean([diff[(far + k) % n] for k in range(-half, half + 1)])))
    return float(np.mean(shifts))


# --- formation energies versus the Fermi level --------------------------------------------------------

def envelope(states: list[dict], gap: float) -> dict:
    """Lowest formation energy versus E_F ∈ [0, gap] and the thermodynamic transition levels."""
    fermi = np.linspace(0.0, max(gap, 1e-6), FERMI_POINTS)
    lines = np.array([[s["formation_energy_vbm_ev"] + s["charge"] * e for e in fermi] for s in states])
    stable = [states[i]["charge"] for i in np.argmin(lines, axis=0)]
    levels = []
    by_q = {s["charge"]: s["formation_energy_vbm_ev"] for s in states}
    for a, b in itertools.pairwise(stable):
        if a != b and not any(lv["charges"] == [a, b] for lv in levels):
            levels.append({"charges": [a, b], "label": f"ε({a:+d}/{b:+d})",
                           "level_ev": round((by_q[a] - by_q[b]) / (b - a), 4)})
    return {"fermi_ev": [round(float(e), 4) for e in fermi], "formation_energy_ev": lines.min(axis=0).round(4).tolist(),
            "stable_charge": stable, "transition_levels": levels}


# --- defect cells -----------------------------------------------------------------------------------

def candidates(host, settings: dict) -> list[tuple[dict, object, dict, list[float]]]:
    """(info, defect cell, {element: added count}, defect position (fractional)) for every defect."""
    dopant = settings.get("defect_dopant") or None
    out = []
    for site in inequivalent_sites(host):
        frac = [float(x) for x in host[site["index"]].frac_coords]
        s = host.copy()
        s.remove_sites([site["index"]])
        out.append(({"type": "vacancy", "species": site["species"], "label": f"V_{site['species']}",
                     "wyckoff": site["wyckoff"]}, s, {site["species"]: -1}, frac))
        if dopant and dopant != site["species"]:
            s = host.copy()
            s.replace(site["index"], dopant)
            out.append(({"type": "substitution", "species": dopant, "label": f"{dopant}_{site['species']}",
                         "wyckoff": site["wyckoff"], "site_index": site["index"]}, s,
                        {dopant: 1, site["species"]: -1}, frac))
    for k, frac in enumerate(interstitial_sites(host, int(settings["defect_max_interstitials"])), start=1):
        for el in sorted({site.specie.symbol for site in host} | ({dopant} if dopant else set())):
            s = host.copy()
            s.append(el, frac)
            out.append(({"type": "interstitial", "species": el, "label": f"{el}_i{k}",
                         "position_frac": [round(float(x), 4) for x in frac]}, s, {el: 1}, [float(x) for x in frac]))
    return out


def complexes(host, rows: list[dict], settings: dict):
    """Dopant-vacancy pairs: each substitution next to the vacancy of its nearest host neighbour."""
    dopant = settings.get("defect_dopant") or None
    if not dopant:
        return []
    out = []
    for row in rows:
        if row["type"] != "substitution" or row.get("site_index") is None:
            continue
        i = row["site_index"]
        j = min((k for k in range(len(host)) if k != i), key=lambda k: host.get_distance(i, k))
        partner = host[j].specie.symbol
        s = host.copy()
        s.replace(i, dopant)
        s.remove_sites([j])
        center = (host[i].frac_coords + host[j].frac_coords) / 2
        change = {dopant: 1}
        for el in (host[i].specie.symbol, partner):
            change[el] = change.get(el, 0) - 1
        out.append(({"type": "complex", "species": dopant, "label": f"{row['label']}+V_{partner}",
                     "parts": [row["label"], f"V_{partner}"]}, s, change, [float(x) for x in center]))
    return out


def density_difference(backend: DefectBackend, defect: dict, host: dict, name: str, structure,
                       problems: list[str]) -> dict | None:
    """ρ(defect) − ρ(host) on the common grid (cube file); None when the grids differ."""
    try:
        arrays = [backend.density(defect), backend.density(host)]
        if any(a is None for a in arrays) or arrays[0].shape != arrays[1].shape:
            return None
        entry = backend.field_entry(name, arrays[0] - arrays[1], structure, "e/Å³")
        return {k: entry[k] for k in ("unit", "min", "max", "cube")}
    except Exception as exc:  # noqa: BLE001 - informative only
        problems.append(f"{name}: {str(exc).splitlines()[0][:200]}")
        return None


@dataclass
class DefectBackend:
    """How one program runs and reads the defect cells (all energies in eV, structures as pymatgen)."""
    program: str
    host: Callable                 # (cell) -> result with energy, bandgap, vbm, cbm, dir_name
    relax: Callable                # (cell, name, charge) -> (relaxed, result, history)
    single: Callable               # (cell, name, charge) -> result
    hartree: Callable              # (result) -> Hartree potential (eV) on the FFT grid, or None
    density: Callable              # (result) -> total electron density (e/Å³), or None
    field_entry: Callable          # (name, data, structure, unit) -> {unit, min, max, cube, ...}
    reference: Callable            # (element) -> (μ eV/atom, description)


def _abinit_array(result: dict, suffix: str, attribute: str, total: bool = False):
    path = find_output(result["dir_name"], suffix, required=False) if result.get("dir_name") else None
    if path is None:
        return None
    with abiopen(path) as nc:
        data = np.asarray(getattr(nc, attribute).datar, dtype=float)
    return data.sum(axis=0) if total else data[0]


def abinit_backend(settings: dict) -> DefectBackend:
    from backend.engines.workflow.adapters.abinit.electronic import field_entry

    spin = {**settings, "spin_mode": "polarized"}
    return DefectBackend(
        program="ABINIT",
        host=lambda cell: ground_state(cell, spin, "defect_host", extra={"prtvha": 1}),
        relax=lambda cell, name, q: relax(cell, spin, name, charge=q, extra={"prtvha": 1}),
        single=lambda cell, name, q: ground_state(cell, spin, name, charge=q),
        hartree=lambda result: _abinit_array(result, "_VHA.nc", "vh"),
        density=lambda result: _abinit_array(result, "_DEN.nc", "density", total=True),
        field_entry=field_entry,
        reference=lambda el: reference_energy(el, settings))


@job
def abinit_defects(structure: dict, settings: dict) -> dict:
    host, defects = defect_study(structure, settings, abinit_backend(settings))
    return base_document(host, defects=defects)


def defect_study(structure, settings: dict, backend: DefectBackend) -> tuple[object, dict]:
    """(host supercell, ``defects`` result section) for the defects described in the module docstring."""
    host = make_supercell(structure, float(settings["defect_min_length"]))
    host_gs = backend.host(host)
    e_host, vbm, cbm = host_gs["energy"], host_gs.get("vbm"), host_gs.get("cbm")
    gap = host_gs.get("bandgap") or 0.0
    insulator = gap > INSULATOR_GAP_EV and vbm is not None
    max_q = int(settings.get("defect_charges") or 0) if insulator else 0
    charges = sorted(range(-max_q, max_q + 1), key=abs)            # neutral first
    epsilon = float(settings.get("defect_dielectric") or 10.0)
    dopant = settings.get("defect_dopant") or None
    elements = {site.specie.symbol for site in host} | ({dopant} if dopant else set())
    mu = {el: backend.reference(el) for el in sorted(elements)}
    problems: list[str] = []

    def compute(n: int, info: dict, cell, change: dict, center, qs) -> dict:
        reference = e_host + sum(count * mu[el][0] for el, count in change.items())
        states, relaxed_cells = [], {}
        for q in qs:
            name = f"defect_{n:02d}_q{q:+d}"
            relaxed, result, history = backend.relax(cell, name, q)
            unrelaxed = history[0]["energy"] if history else result["energy"]
            corr = image_correction(cell, q, epsilon)
            align = potential_alignment(backend.hartree(result), backend.hartree(host_gs), center, problems,
                                        f"{info['label']} q={q:+d}") if q else 0.0
            ef = result["energy"] - reference + q * ((vbm or 0.0) + align) + corr
            mag = result.get("magnetization") or {}
            state = {"charge": q, "formation_energy_vbm_ev": round(ef, 4), "correction_ev": round(corr, 4),
                     "alignment_ev": round(align, 4), "relaxation_energy_ev": round(unrelaxed - result["energy"], 4),
                     "total_magnetization_mu_b": mag.get("total_mu_b"),
                     "absolute_magnetization_mu_b": mag.get("absolute_mu_b")}
            if vbm is not None and result.get("vbm") is not None:
                state["kohn_sham_levels_ev"] = {"highest_occupied": round(result["vbm"] - align - vbm, 4),
                                                "lowest_empty": None if result.get("cbm") is None else
                                                round(result["cbm"] - align - vbm, 4)}
                above_vbm = result["vbm"] - align > vbm + 0.1
                below_cbm = cbm is not None and result.get("cbm") is not None and result["cbm"] - align < cbm - 0.1
                state["levels_in_gap"] = bool(insulator and (above_vbm or below_cbm))
            if q == 0:
                state["density_difference"] = density_difference(backend, result, host_gs,
                                                                 f"defect_{n:02d}_density_difference", cell, problems)
            states.append(state)
            relaxed_cells[q] = (relaxed, result, corr, align)
        neutral = next(s for s in states if s["charge"] == 0)
        row = {**info, "formation_energy_ev": neutral["formation_energy_vbm_ev"],
               "relaxation_energy_ev": neutral["relaxation_energy_ev"], "n_atoms": len(cell),
               "magnetic_moment_mu_b": neutral["total_magnetization_mu_b"], "charge_states": states}
        if len(states) > 1:
            env = envelope(states, gap)
            row["vs_fermi"] = env
            row["transition_levels"] = env["transition_levels"]
            row["optical_transitions"] = optical(n, states, relaxed_cells, reference, vbm or 0.0, epsilon, cell,
                                                 env["transition_levels"])
        return row

    def optical(n, states, cells, reference, vbm_, eps, cell, levels) -> list[dict]:
        """Vertical levels: charge q′ at the relaxed geometry of q, for each thermodynamic level ε(q/q′)."""
        out = []
        by_q = {s["charge"]: s for s in states}
        for level in levels:
            q, q2 = level["charges"]
            relaxed, _, _, align = cells[q]
            single = backend.single(relaxed, f"defect_{n:02d}_q{q2:+d}_at_q{q:+d}", q2)
            ef2 = single["energy"] - reference + q2 * (vbm_ + align) + image_correction(cell, q2, eps)
            vertical = (by_q[q]["formation_energy_vbm_ev"] - ef2) / (q2 - q)
            out.append({"from_charge": q, "to_charge": q2, "optical_level_ev": round(vertical, 4),
                        "thermodynamic_level_ev": level["level_ev"],
                        "franck_condon_shift_ev": round(abs(vertical - level["level_ev"]), 4)})
        return out

    rows = []
    for n, (info, cell, change, center) in enumerate(candidates(host, settings), start=1):
        qs = charges if info["type"] in ("vacancy", "substitution", "interstitial") else [0]
        rows.append(compute(n, info, cell, change, center, qs))
    offset = len(rows)
    by_label = {r["label"]: r for r in rows}
    for k, (info, cell, change, center) in enumerate(complexes(host, rows, settings), start=offset + 1):
        row = compute(k, info, cell, change, center, [0])
        parts = [by_label.get(p) for p in info["parts"]]
        if all(parts):
            row["binding_energy_ev"] = round(sum(p["formation_energy_ev"] for p in parts) - row["formation_energy_ev"],
                                             4)
        rows.append(row)
    for r in rows:
        r.pop("site_index", None)
    notes = ["Element-rich chemical potentials (elemental reference phases).",
             "Positions relaxed at the host's cell, spin-polarized; the supercell size limits defect-defect "
             "interactions."]
    if insulator and max_q:
        notes.append(f"Charged defects: point-charge image correction with ε = {epsilon:g} and Hartree-potential "
                     "alignment; formation energies are given at E_F = VBM and versus E_F across the gap.")
    elif settings.get("defect_charges"):
        notes.append("The host is metallic: only neutral defects are meaningful.")
    return host, {
        "defects": rows, "supercell_atoms": len(host), "host_energy_ev": round(e_host, 6),
        "host_gap_ev": round(gap, 4), "vbm_ev": vbm, "dielectric_constant": epsilon if max_q else None,
        "chemical_potentials": [{"element": el, "mu_ev_per_atom": round(v[0], 6), "reference": v[1]}
                                for el, v in mu.items()],
        "warnings": problems, "notes": notes}


# --- migration ------------------------------------------------------------------------------------

def one_shot_calculator(single_fn, name: str):
    """ASE calculator running a fresh ground state per evaluation (the NEB images)."""
    from ase.calculators.calculator import Calculator, all_changes

    class OneShot(Calculator):
        implemented_properties = ["energy", "forces"]

        def calculate(self, atoms=None, properties=("energy",), system_changes=all_changes):
            super().calculate(atoms, properties, system_changes)
            result = single_fn(from_ase(self.atoms), name)
            self.results = {"energy": result["energy"], "forces": np.asarray(result["forces"])}

    return OneShot()


@job
def abinit_migration(structure: dict, settings: dict) -> dict:
    host, migration = vacancy_migration(
        structure, settings, lambda s, name: relax(s, settings, name),
        lambda s, name: ground_state(s, settings, name), "ABINIT")
    return base_document(host, migration=migration)


def vacancy_migration(structure, settings: dict, relax_fn, single_fn, program: str) -> tuple[object, dict]:
    """(host supercell, ``migration`` section): CI-NEB vacancy hops; ``relax_fn(structure, name)`` relaxes the end
    points, ``single_fn(structure, name)`` gives the energy and forces of an image."""
    from ase.calculators.singlepoint import SinglePointCalculator
    from ase.mep import NEB
    from ase.optimize import FIRE
    from pymatgen.io.ase import AseAtomsAdaptor

    host = make_supercell(structure, float(settings["defect_min_length"]))
    n_images = int(settings["neb_images"])
    paths = []
    for h, (i, j) in enumerate(hops(host), start=1):
        base = AseAtomsAdaptor.get_atoms(host)
        disp = base.get_distance(j, i, mic=True, vector=True)
        initial = base.copy()
        del initial[i]
        jj = j - 1 if j > i else j
        final = initial.copy()
        final.positions[jj] = initial.positions[jj] + disp
        start_s, start_result, _ = relax_fn(from_ase(initial), f"neb{h}_initial")
        end_s, end_result, _ = relax_fn(from_ase(final), f"neb{h}_final")
        start = AseAtomsAdaptor.get_atoms(as_structure(start_s))
        end = AseAtomsAdaptor.get_atoms(as_structure(end_s))
        images = [start] + [start.copy() for _ in range(n_images)] + [end]
        for image, res in ((start, start_result), (end, end_result)):
            image.calc = SinglePointCalculator(image, energy=res["energy"], forces=np.asarray(res["forces"]))
        neb = NEB(images, climb=True, method="improvedtangent", allow_shared_calculator=False)
        neb.interpolate(method="idpp", mic=True)
        for k, image in enumerate(images[1:-1], start=1):
            image.calc = one_shot_calculator(single_fn, f"neb{h}_img{k}")
        converged = FIRE(neb, logfile=str(Path.cwd() / f"neb{h}.log")).run(fmax=float(settings["neb_fmax"]),
                                                                            steps=NEB_STEPS)
        energies = [start_result["energy"]] + [float(im.get_potential_energy()) for im in images[1:-1]] + \
            [end_result["energy"]]
        coordinate = np.concatenate([[0.0], np.cumsum([np.linalg.norm(
            images[k + 1].positions - images[k].positions) for k in range(len(images) - 1)])])
        rel = [e - energies[0] for e in energies]
        paths.append({"species": host[i].specie.symbol,
                      "hop": f"{host[j].specie.symbol}{j + 1} → vacancy at site {i + 1}",
                      "distance_angstrom": round(float(np.linalg.norm(disp)), 4),
                      "barrier_ev": round(max(rel), 4), "reverse_barrier_ev": round(max(rel) - rel[-1], 4),
                      "reaction_coordinate_angstrom": [round(float(x), 4) for x in coordinate],
                      "energies_ev": [round(e, 5) for e in rel], "converged": bool(converged)})
    if not paths:
        raise ValueError("No vacancy hop found: every element has a single atom in the supercell.")
    return host, {
        "paths": paths, "supercell_atoms": len(host), "images": n_images,
        "method": f"Climbing-image NEB ({n_images} images, IDPP interpolation, FIRE to {settings['neb_fmax']} eV/Å) "
                  f"with {program} energies and forces, vacancy mechanism, neutral cell."}
