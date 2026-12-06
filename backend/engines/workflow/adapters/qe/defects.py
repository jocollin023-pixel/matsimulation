"""Point defects and migration barriers with pw.x (compute nodes).

``qe_defects``
    Neutral vacancies (every symmetry-inequivalent site), self-interstitials (host elements at the largest
    empty spaces of the cell) and, when a dopant is chosen, substitutions and dopant interstitials, in a
    supercell whose widths are at least ``defect_min_length``. Positions are relaxed at fixed cell. Formation
    energies::

        E_f = E(defect) − E(host) − Σᵢ nᵢ μᵢ        (nᵢ > 0 added, nᵢ < 0 removed)

    with each μᵢ the energy per atom of the element's reference phase (element-rich limit; the same
    references as the formation-energy property). Charged defects (and their finite-size corrections) are
    not computed.

``qe_migration``
    Vacancy migration barriers by the climbing-image nudged elastic band: for up to ``MAX_HOPS``
    inequivalent sites, a neighbour of the same element hops into the vacancy. End points are relaxed,
    ``neb_images`` intermediate images are optimized until the NEB forces fall below ``neb_fmax``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.qe.engine import atoms_of, relax, single_point

MAX_HOPS = 2
MIN_INTERSTITIAL_DISTANCE = 1.2     # Å: candidate sites closer than this to an atom are rejected
GRID_SPACING = 0.3                  # Å: search grid for empty space
NEB_STEPS = 200


def supercell(structure: dict, min_length: float):
    from pymatgen.core import Structure

    from backend.engines.workflow.adapters.qe.phonons import supercell_matrix
    s = Structure.from_dict(structure)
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
    return [{"index": g[0], "species": s[g[0]].specie.symbol, "wyckoff": letters[n], "multiplicity": len(g)}
            for n, g in enumerate(groups)]


def interstitial_sites(s, count: int) -> list[np.ndarray]:
    """Fractional positions of the ``count`` largest empty spaces (farthest from all atoms), mutually apart."""
    n = [max(4, min(40, int(round(length / GRID_SPACING)))) for length in s.lattice.abc]
    grid = np.stack(np.meshgrid(*[np.arange(k) / k for k in n], indexing="ij"), axis=-1).reshape(-1, 3)
    distance = s.lattice.get_all_distances(grid, s.frac_coords).min(axis=1)
    chosen: list[np.ndarray] = []
    for i in np.argsort(-distance):
        if distance[i] < MIN_INTERSTITIAL_DISTANCE or len(chosen) >= count:
            break
        if all(s.lattice.get_all_distances([grid[i]], [c])[0, 0] > 1.5 for c in chosen):
            chosen.append(grid[i])
    return chosen


def _chemical_potentials(elements, settings: dict) -> dict:
    from backend.engines.workflow.adapters.qe.energetics import reference_energy
    return {el: reference_energy(el, settings) for el in sorted(elements)}


def _relaxed_energy(s, settings: dict, name: str) -> tuple[float, float]:
    """(relaxed energy, relaxation energy = unrelaxed − relaxed)."""
    _, result, history = relax(atoms_of(s.as_dict()), settings, name)
    unrelaxed = history[0]["energy"] if history else result["energy"]
    return result["energy"], unrelaxed - result["energy"]


@job
def qe_defects(structure: dict, settings: dict) -> dict:
    host = supercell(structure, float(settings["defect_min_length"]))
    e_host = single_point(atoms_of(host.as_dict()), settings, "defect_host")["energy"]
    dopant = settings.get("defect_dopant") or None
    elements = {site.specie.symbol for site in host} | ({dopant} if dopant else set())
    mu = _chemical_potentials(elements, settings)
    candidates = []
    for site in inequivalent_sites(host):
        s = host.copy()
        s.remove_sites([site["index"]])
        candidates.append(({"type": "vacancy", "species": site["species"], "label": f"V_{site['species']}",
                            "wyckoff": site["wyckoff"]}, s, {site["species"]: -1}))
        if dopant and dopant != site["species"]:
            s = host.copy()
            s.replace(site["index"], dopant)
            candidates.append(({"type": "substitution", "species": dopant, "label": f"{dopant}_{site['species']}",
                                "wyckoff": site["wyckoff"]}, s, {dopant: 1, site["species"]: -1}))
    sites = interstitial_sites(host, int(settings["defect_max_interstitials"]))
    for k, frac in enumerate(sites, start=1):
        for el in sorted({site.specie.symbol for site in host} | ({dopant} if dopant else set())):
            s = host.copy()
            s.append(el, frac)
            candidates.append(({"type": "interstitial", "species": el, "label": f"{el}_i{k}",
                                "position_frac": [round(float(x), 4) for x in frac]}, s, {el: 1}))
    rows = []
    for n, (info, s, change) in enumerate(candidates, start=1):
        energy, relaxation = _relaxed_energy(s, settings, f"defect_{n:02d}")
        formation = energy - e_host - sum(count * mu[el][0] for el, count in change.items())
        rows.append({**info, "formation_energy_ev": round(formation, 4), "relaxation_energy_ev": round(relaxation, 4),
                     "n_atoms": len(s)})
    return {"defects": {
        "defects": rows, "supercell_atoms": len(host), "host_energy_ev": round(e_host, 6),
        "chemical_potentials": [{"element": el, "mu_ev_per_atom": round(v[0], 6), "reference": v[1]}
                                for el, v in mu.items()],
        "notes": ["Neutral defects; chemical potentials of the elemental reference phases (element-rich limit). "
                  "Charged defects need finite-size corrections and are not computed.",
                  "Positions relaxed at the host's cell; the supercell size limits defect-defect interactions."]},
        "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}


def one_shot_calculator(settings: dict, name: str):
    """ASE calculator running a fresh pw.x single point per evaluation (QEpy holds one instance per process,
    so the NEB images cannot keep calculators of their own)."""
    from ase.calculators.calculator import Calculator, all_changes

    class OneShot(Calculator):
        implemented_properties = ["energy", "forces"]

        def calculate(self, atoms=None, properties=("energy",), system_changes=all_changes):
            super().calculate(atoms, properties, system_changes)
            result = single_point(self.atoms, settings, name)
            self.results = {"energy": result["energy"], "forces": np.asarray(result["forces"])}

    return OneShot()


def hops(s) -> list[tuple[int, int]]:
    """(vacancy site, hopping neighbour) per inequivalent site: the nearest atom of the same element."""
    out = []
    for site in inequivalent_sites(s)[:MAX_HOPS]:
        i = site["index"]
        same = [j for j in range(len(s)) if j != i and s[j].specie.symbol == site["species"]]
        if same:
            out.append((i, min(same, key=lambda j: s.get_distance(i, j))))
    return out


@job
def qe_migration(structure: dict, settings: dict) -> dict:
    from ase.calculators.singlepoint import SinglePointCalculator
    from ase.mep import NEB
    from ase.optimize import FIRE

    host = supercell(structure, float(settings["defect_min_length"]))
    n_images = int(settings["neb_images"])
    paths = []
    for h, (i, j) in enumerate(hops(host), start=1):
        base = atoms_of(host.as_dict())
        disp = base.get_distance(j, i, mic=True, vector=True)
        initial = base.copy()
        del initial[i]
        jj = j - 1 if j > i else j
        final = initial.copy()
        final.positions[jj] = initial.positions[jj] + disp
        start, start_result, _ = relax(initial, settings, f"neb{h}_initial")
        end, end_result, _ = relax(final, settings, f"neb{h}_final")
        images = [start] + [start.copy() for _ in range(n_images)] + [end]
        for image, res in ((start, start_result), (end, end_result)):     # fixed end points: stored results
            image.calc = SinglePointCalculator(image, energy=res["energy"], forces=np.asarray(res["forces"]))
        neb = NEB(images, climb=True, allow_shared_calculator=False)
        neb.interpolate(method="idpp", mic=True)
        for k, image in enumerate(images[1:-1], start=1):
            image.calc = one_shot_calculator(settings, f"neb{h}_img{k}")
        converged = FIRE(neb, logfile=str(Path.cwd() / f"neb{h}.log")).run(fmax=float(settings["neb_fmax"]),
                                                                            steps=NEB_STEPS)
        energies = [start_result["energy"]] + [float(im.get_potential_energy()) for im in images[1:-1]] + \
            [end_result["energy"]]
        coordinate = np.concatenate([[0.0], np.cumsum([np.linalg.norm(
            images[k + 1].positions - images[k].positions) for k in range(len(images) - 1)])])
        rel = [e - energies[0] for e in energies]
        paths.append({"species": host[i].specie.symbol, "hop": f"{host[j].specie.symbol}{j + 1} → vacancy at "
                                                                f"site {i + 1}",
                      "distance_angstrom": round(float(np.linalg.norm(disp)), 4),
                      "barrier_ev": round(max(rel), 4), "reverse_barrier_ev": round(max(rel) - rel[-1], 4),
                      "reaction_coordinate_angstrom": [round(float(x), 4) for x in coordinate],
                      "energies_ev": [round(e, 5) for e in rel], "converged": bool(converged)})
    if not paths:
        raise ValueError("No vacancy hop found: every element has a single atom in the supercell.")
    return {"migration": {
        "paths": paths, "supercell_atoms": len(host), "images": n_images,
        "method": f"Climbing-image NEB ({n_images} images, IDPP interpolation, FIRE to "
                  f"{settings['neb_fmax']} eV/Å), vacancy mechanism, neutral cell."},
        "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}
