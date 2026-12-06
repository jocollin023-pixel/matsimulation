"""Surface energy, work function and adsorption energy with pw.x (compute nodes).

``qe_surface``
    One facet (``surface_miller``): a slab of at least ``slab_thickness`` with ``slab_vacuum`` of vacuum
    (pymatgen SlabGenerator; a symmetric, non-polar termination is preferred), positions relaxed. ::

        γ = (E_slab − N·ε_bulk) / 2A

    with ε_bulk the energy per atom of the oriented bulk cell at the same settings. Work function
    Φ = V_vacuum − E_F from the planar-averaged electrostatic potential (pp.x) of the relaxed slab. With an
    ``adsorbate``, adsorption energies at the top, bridge and hollow sites (pymatgen AdsorbateSiteFinder),
    the lower half of the slab fixed::

        E_ads = E(slab + adsorbate) − E(slab) − E(adsorbate reference)

    references: half the diatomic molecule for H, N, O (and the halogens), the free molecule for molecular
    adsorbates (OH, CO, H2O), computed in a box. Negative E_ads means binding. A one-sided adsorbate creates a
    dipole; no dipole correction is applied, so use thick vacuum for polar adsorbates.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.qe.engine import atoms_of, log_path, relax, single_point, structure_of

EV_PER_A2_TO_J_PER_M2 = 16.02176634
FACETS = ("1 0 0", "1 1 0", "1 1 1", "0 0 1", "1 0 1", "2 1 0", "2 1 1")
ADSORBATES = ("H", "O", "N", "OH", "CO", "H2O")
ATOMIC_ADSORBATES = {"H", "O", "N"}
ADSORPTION_HEIGHT = 1.8                # Å above the surface
SITE_KINDS = ("ontop", "bridge", "hollow")


def miller(text: str) -> tuple[int, int, int]:
    values = tuple(int(x) for x in text.replace(",", " ").split())
    if len(values) != 3 or not any(values):
        raise ValueError(f"Invalid Miller indices {text!r}.")
    return values


def make_slab(structure: dict, hkl, thickness: float, vacuum: float):
    """(slab, warnings) preferring symmetric, non-polar terminations."""
    from pymatgen.core import Structure
    from pymatgen.core.surface import SlabGenerator
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    bulk = SpacegroupAnalyzer(Structure.from_dict(structure)).get_conventional_standard_structure()
    slabs = SlabGenerator(bulk, hkl, min_slab_size=thickness, min_vacuum_size=vacuum, center_slab=True,
                          primitive=True, lll_reduce=True).get_slabs()
    if not slabs:
        raise ValueError(f"No slab could be built for ({' '.join(map(str, hkl))}).")
    ranked = sorted(slabs, key=lambda s: (s.is_polar(), not s.is_symmetric()))
    slab, problems = ranked[0], []
    if slab.is_polar():
        problems.append("Every termination of this facet is polar: the surface energy includes a dipole "
                        "contribution and converges slowly with thickness.")
    if not slab.is_symmetric():
        problems.append("The slab's two surfaces differ: the surface energy is their average.")
    return slab, problems


def surface_area(slab) -> float:
    m = slab.lattice.matrix
    return float(np.linalg.norm(np.cross(m[0], m[1])))


def work_function(efermi: float | None, problems: list[str]) -> dict | None:
    """Φ from pp.x's electrostatic potential (``potential.cube``) averaged over the surface planes."""
    from ase.io.cube import read_cube_data

    from backend.engines.workflow.adapters.qe.electronic import RY_TO_EV, planar_average, run_pp
    if efermi is None:
        problems.append("work function: the Fermi level of the slab was not found.")
        return None
    try:
        data, atoms = read_cube_data(str(run_pp("potential", 11)))
    except Exception as exc:  # noqa: BLE001 - pp.x missing or failed: keep the surface energy
        problems.append(f"work function: {str(exc).splitlines()[0][:300]}")
        return None
    profile = planar_average(data * RY_TO_EV, np.asarray(atoms.cell), 2)
    vacuum = float(max(profile["value"]))
    return {"work_function_ev": round(vacuum - efermi, 4), "vacuum_level_ev": round(vacuum, 4),
            "fermi_ev": round(efermi, 4), "planar_potential": profile}


def adsorbate_reference(name: str, settings: dict) -> tuple[float, str]:
    from ase.build import molecule

    from backend.engines.workflow.adapters.qe.energetics import GAMMA, MOLECULES, _box, _isolated, reference_energy
    if name in MOLECULES:
        mu, description = reference_energy(name, settings)
        return mu, f"½ {description}"
    mol = _box(molecule(name), settings["reference_box"])
    iso = _isolated(settings)
    relaxed, result, _ = relax(mol, iso, f"ref_{name}", kpts=GAMMA, extra=iso["extra"])
    return result["energy"], f"{name} molecule"


def adsorption(slab, e_slab: float, name: str, settings: dict) -> dict:
    from pymatgen.analysis.adsorption import AdsorbateSiteFinder
    from pymatgen.core import Molecule

    from ase.build import molecule as ase_molecule
    if name in ATOMIC_ADSORBATES:
        ads = Molecule([name], [[0, 0, 0]])
    else:
        m = ase_molecule(name)
        ads = Molecule(m.get_chemical_symbols(), m.positions - m.positions[0])
    e_ref, ref_text = adsorbate_reference(name, settings)
    finder = AdsorbateSiteFinder(slab)
    sites = finder.find_adsorption_sites(distance=ADSORPTION_HEIGHT)
    center = float(np.mean(slab.cart_coords[:, 2]))
    rows = []
    for kind in SITE_KINDS:
        if not sites.get(kind):
            continue
        s = finder.add_adsorbate(ads, sites[kind][0])
        fixed = [i for i, site in enumerate(s) if i < len(slab) and site.coords[2] < center]
        _, result, _ = relax(atoms_of(s.as_dict()), settings, f"ads_{kind}", fixed=fixed)
        rows.append({"site": kind, "adsorption_energy_ev": round(result["energy"] - e_slab - e_ref, 4),
                     "position_angstrom": [round(float(x), 3) for x in sites[kind][0]]})
    if not rows:
        raise ValueError("No adsorption site was found on the slab.")
    best = min(rows, key=lambda r: r["adsorption_energy_ev"])
    return {"adsorbate": name, "reference": ref_text, "sites": rows, "preferred_site": best["site"],
            "adsorption_energy_ev": best["adsorption_energy_ev"]}


@job
def qe_surface(structure: dict, settings: dict) -> dict:
    from pymatgen.core import Structure

    from backend.engines.workflow.adapters.qe.jobs import _efermi
    hkl = miller(settings["surface_miller"])
    slab, problems = make_slab(structure, hkl, float(settings["slab_thickness"]), float(settings["slab_vacuum"]))
    oriented = slab.oriented_unit_cell
    bulk = single_point(atoms_of(oriented.as_dict()), settings, "surf_bulk")
    e_bulk = bulk["energy"] / bulk["n_atoms"]
    area = surface_area(slab)
    relaxed, result, history = relax(atoms_of(slab.as_dict()), settings, "surf_slab")
    unrelaxed = history[0]["energy"] if history else result["energy"]
    gamma = (result["energy"] - len(slab) * e_bulk) / (2 * area)
    gamma_unrelaxed = (unrelaxed - len(slab) * e_bulk) / (2 * area)
    single_point(relaxed, settings, "surf_scf")
    wf = work_function(_efermi(log_path("surf_scf")), problems)
    relaxed_slab = slab.copy()
    for i, site in enumerate(Structure.from_dict(structure_of(relaxed))):
        relaxed_slab.replace(i, site.specie, coords=site.coords, coords_are_cartesian=True)
    ads = None
    if settings.get("adsorbate"):
        ads = adsorption(relaxed_slab, result["energy"], settings["adsorbate"], settings)
    return {"surface": {
        "miller": list(hkl), "n_atoms": len(slab), "area_a2": round(area, 4),
        "thickness_angstrom": float(settings["slab_thickness"]), "vacuum_angstrom": float(settings["slab_vacuum"]),
        "surface_energy_j_per_m2": round(gamma * EV_PER_A2_TO_J_PER_M2, 4),
        "surface_energy_ev_per_a2": round(gamma, 6),
        "unrelaxed_surface_energy_j_per_m2": round(gamma_unrelaxed * EV_PER_A2_TO_J_PER_M2, 4),
        "bulk_energy_per_atom_ev": round(e_bulk, 6), "slab_energy_ev": round(result["energy"], 6),
        "symmetric": bool(slab.is_symmetric()), "polar": bool(slab.is_polar()),
        **(wf or {}), "adsorption": ads, "warnings": problems},
        "structure": structure_of(relaxed), "program": "qe", "dir_name": str(Path.cwd())}
