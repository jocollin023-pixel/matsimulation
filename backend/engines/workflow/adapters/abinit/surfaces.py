"""Surface energy, work function and adsorption energy with ABINIT (compute nodes).

``abinit_surface``
    One facet (``surface_miller``): a slab of at least ``slab_thickness`` with
    ``slab_vacuum`` of vacuum
    (pymatgen SlabGenerator, symmetric non-polar terminations preferred; the helpers are
    shared with the QE
    engine), positions relaxed with ABINIT. ::

        γ = (E_slab − N·ε_bulk) / 2A

    with ε_bulk the energy per atom of the oriented bulk cell at the same settings. Work
    function
    Φ = V_vacuum − E_F from the planar average of the electrostatic potential V_H +
    V_loc (ABINIT VHA and VPSP
    files, read with abipy) of the relaxed slab; the Kohn-Sham potential is used when
    VPSP is missing. With an
    ``adsorbate``: adsorption energies at the top, bridge and hollow sites, lower half
    of the slab fixed::

        E_ads = E(slab + adsorbate) − E(slab) − E(adsorbate reference)

    references: half the diatomic molecule for H, N, O, the free molecule for OH, CO,
    H2O. No dipole
    correction is applied, so use thick vacuum for polar adsorbates.
"""

from __future__ import annotations

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.electronic import FIELD_FLAGS, read_fields
from backend.engines.workflow.adapters.abinit.energetics import (
    molecule_energy,
    reference_energy,
)
from backend.engines.workflow.adapters.abinit.engine import (
    RUNNER,
    as_structure,
    base_document,
    ground_state,
    make_input,
    read_ground_state,
    relax,
)
from backend.engines.workflow.adapters.analysis.fields import planar_average
from backend.engines.workflow.adapters.analysis.structures import MOLECULES
from backend.engines.workflow.adapters.analysis.surfaces import (
    ADSORPTION_HEIGHT,
    ATOMIC_ADSORBATES,
    EV_PER_A2_TO_J_PER_M2,
    SITE_KINDS,
    make_slab,
    miller,
    surface_area,
)


def slab_options(slab, settings: dict) -> dict:
    """k-points of the slab: the request's density in the plane, a single point along
    the normal."""
    from pymatgen.io.abinit.abiobjects import KSampling

    ks = KSampling.automatic_density(
        as_structure(slab), settings["kppa"], chksymbreak=0
    )
    ngkpt = [int(x) for x in ks.abivars.get("ngkpt", [1, 1, 1])]
    ngkpt[2] = 1
    return {"extra": {"ngkpt": ngkpt, "nshiftk": 1, "shiftk": [[0.0, 0.0, 0.0]]}}


def work_function(slab, settings: dict, problems: list[str]) -> dict | None:
    """Φ from the planar average (along c, the slab normal) of the electrostatic
    potential."""
    try:
        options = slab_options(slab, settings)
        work = RUNNER.abinit(
            make_input(slab, settings, extra={**options["extra"], **FIELD_FLAGS}),
            "surf_fields",
        )
        efermi = read_ground_state(work)["efermi"]
        arrays = read_fields(work, slab, [])
    except Exception as exc:  # noqa: BLE001 - keep the surface energy
        problems.append(f"work function: {str(exc).splitlines()[0][:300]}")
        return None
    data = arrays.get("potential")
    source = "V_H + V_loc"
    if data is None:
        data, source = arrays.get("ks_potential"), "Kohn-Sham potential"
    if data is None:
        problems.append("work function: ABINIT wrote no potential file.")
        return None
    profile = planar_average(data, as_structure(slab).lattice.matrix, 2)
    vacuum = float(max(profile["value"]))
    return {
        "work_function_ev": round(vacuum - efermi, 4),
        "vacuum_level_ev": round(vacuum, 4),
        "fermi_ev": round(efermi, 4),
        "planar_potential": profile,
        "potential_used": source,
    }


def adsorbate_reference(name: str, settings: dict) -> tuple[float, str]:
    if name in MOLECULES:
        mu, description = reference_energy(name, settings)
        return mu, f"½ {description}"
    energy, _ = molecule_energy(name, settings)
    return energy, f"{name} molecule"


def adsorption(slab, e_slab: float, name: str, settings: dict) -> dict:
    from ase.build import molecule as ase_molecule
    from pymatgen.analysis.adsorption import AdsorbateSiteFinder
    from pymatgen.core import Molecule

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
        fixed = [
            i for i, site in enumerate(s) if i < len(slab) and site.coords[2] < center
        ]
        _, result, _ = relax(
            s, settings, f"ads_{kind}", fixed=fixed, **slab_options(s, settings)
        )
        rows.append(
            {
                "site": kind,
                "adsorption_energy_ev": round(result["energy"] - e_slab - e_ref, 4),
                "position_angstrom": [round(float(x), 3) for x in sites[kind][0]],
            }
        )
    if not rows:
        raise ValueError("No adsorption site was found on the slab.")
    best = min(rows, key=lambda r: r["adsorption_energy_ev"])
    return {
        "adsorbate": name,
        "reference": ref_text,
        "sites": rows,
        "preferred_site": best["site"],
        "adsorption_energy_ev": best["adsorption_energy_ev"],
    }


@job
def abinit_surface(structure: dict, settings: dict) -> dict:

    hkl = miller(settings["surface_miller"])
    slab, problems = make_slab(
        structure,
        hkl,
        float(settings["slab_thickness"]),
        float(settings["slab_vacuum"]),
    )
    bulk = ground_state(slab.oriented_unit_cell, settings, "surf_bulk")
    e_bulk = bulk["energy"] / bulk["n_atoms"]
    area = surface_area(slab)
    relaxed, result, history = relax(
        slab, settings, "surf_slab", **slab_options(slab, settings)
    )
    unrelaxed = history[0]["energy"] if history else result["energy"]
    gamma = (result["energy"] - len(slab) * e_bulk) / (2 * area)
    gamma_unrelaxed = (unrelaxed - len(slab) * e_bulk) / (2 * area)
    relaxed_slab = slab.copy()
    for i, site in enumerate(as_structure(relaxed)):
        relaxed_slab.replace(
            i, site.specie, coords=site.coords, coords_are_cartesian=True
        )
    wf = work_function(relaxed_slab, settings, problems)
    ads = None
    if settings.get("adsorbate"):
        ads = adsorption(
            relaxed_slab, result["energy"], settings["adsorbate"], settings
        )
    doc = base_document(
        relaxed,
        surface={
            "miller": list(hkl),
            "n_atoms": len(slab),
            "area_a2": round(area, 4),
            "thickness_angstrom": float(settings["slab_thickness"]),
            "vacuum_angstrom": float(settings["slab_vacuum"]),
            "surface_energy_j_per_m2": round(gamma * EV_PER_A2_TO_J_PER_M2, 4),
            "surface_energy_ev_per_a2": round(gamma, 6),
            "unrelaxed_surface_energy_j_per_m2": round(
                gamma_unrelaxed * EV_PER_A2_TO_J_PER_M2, 4
            ),
            "bulk_energy_per_atom_ev": round(e_bulk, 6),
            "slab_energy_ev": round(result["energy"], 6),
            "symmetric": bool(slab.is_symmetric()),
            "polar": bool(slab.is_polar()),
            **(wf or {}),
            "adsorption": ads,
            "warnings": problems,
        },
    )
    return doc
