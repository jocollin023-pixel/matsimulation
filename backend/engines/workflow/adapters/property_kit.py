"""Program-independent property analyses shared by the FHI-aims, LAMMPS and VASP engines (compute nodes).

The analyses are those of the Quantum ESPRESSO, ABINIT and CP2K engines (same fits, same documents, same
platform normalizers); only *how one calculation runs* changes between programs. An :class:`Ops` bundles that:

* ``ground_state(structure, name, **options) -> result`` (energy eV, forces eV/Å, stress eV/Å³ physical sign,
  optional band edges, charges, moments);
* ``relax(structure, name, *, cell=False, fixed=None, **options) -> (structure dict, result, history)``;
* ``document(structure, **sections) -> dict`` (the program's task document);
* ``isolated_atom(element) -> eV`` and ``molecule(name, moment) -> (eV, atoms)`` for free atoms and molecules;
* ``slab_options(slab, dipole) -> options`` and ``work_function(slab, dipole, problems) -> dict | None``.

Functions here never start a program themselves; every calculation goes through the ``Ops``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

EV_PER_A3_TO_GPA = 160.21766208
GPA_A3_TO_EV = 1.0 / EV_PER_A3_TO_GPA


@dataclass
class Ops:
    program: str                                    # program id in the documents ("aims", "lammps")
    label: str                                      # name in messages and method notes ("FHI-aims")
    ground_state: Callable
    relax: Callable
    document: Callable
    isolated_atom: Callable | None = None
    molecule: Callable | None = None
    slab_options: Callable = field(default=lambda slab, dipole: {})
    work_function: Callable | None = None
    notes: str = ""


def as_structure(structure):
    from pymatgen.core import Structure
    return structure if hasattr(structure, "lattice") else Structure.from_dict(structure)


def pressure_gpa(stress) -> float | None:
    if stress is None:
        return None
    return -float(sum(stress[i][i] for i in range(3)) / 3.0) * EV_PER_A3_TO_GPA


# --- equation of state and elastic constants ----------------------------------------------------------

def _scaled(structure, volume_factor: float):
    s = as_structure(structure).copy()
    s.scale_lattice(s.volume * volume_factor)
    return s


def enthalpy_curve(volumes, energies, pressures) -> dict:
    """H = E + PV (eV) at the pressure of every sampled cell, ordered by pressure."""
    rows = sorted((p, e + p * GPA_A3_TO_EV * v, v) for v, e, p in zip(volumes, energies, pressures) if p is not None)
    return {"pressure_gpa": [round(r[0], 4) for r in rows], "enthalpy_ev": [round(r[1], 6) for r in rows],
            "volume": [round(r[2], 4) for r in rows]}


def eos_document(ops: Ops, structure, settings: dict) -> dict:
    """E(V) with positions relaxed at every volume, four EOS fits, the equilibrium structure and H = E + PV."""
    from backend.engines.workflow.adapters.qe.mechanics import eos_fits

    s0 = as_structure(structure)
    n, span = int(settings["eos_points"]), float(settings["eos_strain"])
    volumes, energies, pressures = [], [], []
    for i, factor in enumerate(np.linspace(1.0 - span, 1.0 + span, n)):
        relaxed, result, _ = ops.relax(_scaled(s0, float(factor)), f"eos_{i + 1:02d}")
        volumes.append(float(as_structure(relaxed).volume))
        energies.append(result["energy"])
        pressures.append(pressure_gpa(result["stress"]))
    fits = eos_fits(volumes, energies)
    best = fits.get("birch_murnaghan") or {}
    equilibrium, problems = None, []
    if "v0" in best and min(volumes) <= best["v0"] <= max(volumes):
        relaxed, result, _ = ops.relax(_scaled(s0, best["v0"] / s0.volume), "eos_v0")
        equilibrium = {"structure": relaxed, "volume": float(as_structure(relaxed).volume),
                       "energy": result["energy"], "pressure_gpa": pressure_gpa(result["stress"])}
    elif "v0" in best:
        problems.append("The fitted equilibrium volume lies outside the sampled range: relax the structure "
                        "first or widen the volume range.")
    return ops.document(s0, relax={"volume": volumes, "energy": energies, "EOS": fits}, pressure_gpa=pressures,
                        enthalpy=enthalpy_curve(volumes, energies, pressures), equilibrium=equilibrium,
                        n_atoms=len(s0), warnings=problems)


def elastic_document(ops: Ops, structure, settings: dict) -> dict:
    """Cij from stress-strain (six independent strains at four magnitudes, relaxed ions)."""
    from pymatgen.analysis.elasticity import ElasticTensor, Stress

    from backend.engines.workflow.adapters.qe.mechanics import _strain_set, elastic_summary

    s = as_structure(structure)
    reference = ops.ground_state(s, "elastic_ref")
    eq_stress = Stress(np.asarray(reference["stress"]) * EV_PER_A3_TO_GPA)
    dss = _strain_set(s, float(settings.get("elastic_strain") or 0.01))
    strains, stresses, points = [], [], []
    for i, (deformation, deformed) in enumerate(zip(dss.deformations, dss)):
        _, result, _ = ops.relax(deformed, f"elastic_{i + 1:02d}")
        strain = deformation.green_lagrange_strain
        stress = Stress(np.asarray(result["stress"]) * EV_PER_A3_TO_GPA)
        strains.append(strain)
        stresses.append(stress)
        points.append({"strain_voigt": [round(float(x), 6) for x in strain.voigt],
                       "stress_voigt_gpa": [round(float(x), 4) for x in stress.voigt]})
    tensor = ElasticTensor.from_independent_strains(strains, stresses, eq_stress=eq_stress, vasp=False)
    summary = elastic_summary(tensor, s)
    problems = []
    residual = float(np.abs(eq_stress).max())
    if residual > 1.0:
        problems.append(f"The unstrained cell has a residual stress of {residual:.2f} GPa: relax the structure "
                        "with tighter settings for accurate elastic constants.")
    return ops.document(s, **summary, fitting_method=f"independent strains, {ops.label} stresses (relaxed ions)",
                        order=2, n_deformations=len(strains), residual_stress_gpa=residual,
                        stress_strain=points, warnings=problems)


# --- energetics --------------------------------------------------------------------------------------

def reference_energy(ops: Ops, element: str, settings: dict) -> tuple[float, str]:
    """(μ in eV/atom, description): relaxed diatomic molecule for H, N, O, F, Cl; else the relaxed ASE crystal."""
    from backend.engines.workflow.adapters.qe.energetics import MOLECULES

    if element in MOLECULES and ops.molecule is not None:
        name, moment = MOLECULES[element]
        energy, n = ops.molecule(name, moment)
        return energy / n, f"{name} molecule"
    from ase.build import bulk
    from ase.data import atomic_numbers, reference_states
    from pymatgen.io.ase import AseAtomsAdaptor

    state = reference_states[atomic_numbers[element]] or {}
    try:
        crystal = AseAtomsAdaptor.get_structure(bulk(element))
    except Exception as exc:  # noqa: BLE001 - ASE has no simple crystal for some elements
        raise ValueError(f"no built-in reference crystal for {element} ({state.get('symmetry', 'unknown')})") \
            from exc
    relaxed, result, _ = ops.relax(crystal, f"ref_{element}", cell=True)
    return result["energy"] / len(as_structure(relaxed)), f"{state.get('symmetry', 'bulk')} crystal"


def energetics_document(ops: Ops, structure, settings: dict, *, method: str) -> dict:
    """Total, cohesive (needs ``ops.isolated_atom``) and formation energy against the elemental references."""
    s = as_structure(structure)
    material = ops.ground_state(s, "material")
    energy, n = material["energy"], len(s)
    counts = Counter(site.specie.symbol for site in s)
    references, problems = [], []
    atoms_sum, mu_sum, mu_complete, atoms_complete = 0.0, 0.0, True, ops.isolated_atom is not None
    for element in sorted(counts):
        row = {"element": element, "count": counts[element]}
        if ops.isolated_atom is not None:
            row["atom_energy_ev"] = ops.isolated_atom(element)
            atoms_sum += counts[element] * row["atom_energy_ev"]
        try:
            row["mu_ev_per_atom"], row["reference"] = reference_energy(ops, element, settings)
            mu_sum += counts[element] * row["mu_ev_per_atom"]
        except ValueError as exc:
            mu_complete = False
            row["mu_ev_per_atom"], row["reference"] = None, None
            problems.append(f"Formation energy not available: {exc}.")
        references.append(row)
    formation = (energy - mu_sum) / n if mu_complete else None
    stability = None if formation is None else {
        "stable_vs_elements": formation < 0,
        "note": "Compared with the elemental reference phases only; competing compounds are not included."}
    return ops.document(s, energetics={
        "total_energy_ev": energy, "energy_per_atom_ev": energy / n, "n_atoms": n,
        "formula": s.composition.reduced_formula, "pressure_gpa": pressure_gpa(material["stress"]),
        "fermi_level_ev": material.get("efermi"), "bandgap_ev": material.get("bandgap"),
        "cohesive_energy_ev_per_atom": (atoms_sum - energy) / n if atoms_complete else None,
        "formation_energy_ev_per_atom": formation, "stability": stability,
        "references": references, "warnings": problems, "method": method})


# --- phonons and quasi-harmonic thermodynamics ------------------------------------------------------

def displaced_forces_fn(ops: Ops, **options):
    """phonopy ``forces`` hook of ``qe.phonons.force_constants`` running ``ops.ground_state``."""
    from pymatgen.io.ase import AseAtomsAdaptor

    from backend.engines.workflow.adapters.qe.phonons import _ase

    def forces(cells, settings: dict, prefix: str) -> np.ndarray:
        out = []
        for i, cell in enumerate(cells, start=1):
            result = ops.ground_state(AseAtomsAdaptor.get_structure(_ase(cell)), f"{prefix}_{i:04d}", **options)
            f = np.asarray(result["forces"], dtype=float)
            out.append(f - f.mean(axis=0))
        return np.asarray(out)

    return forces


def phonon_document(ops: Ops, structure, settings: dict, **options) -> dict:
    from backend.engines.workflow.adapters.qe.phonons import force_constants, primitive
    from backend.engines.workflow.adapters.qe.phonons import phonon_document as document

    prim = primitive(structure)
    phonon, matrix, n_disp = force_constants(prim, settings, forces=displaced_forces_fn(ops, **options))
    doc = document(prim, phonon, matrix, n_disp, float(settings["thermal_t_max"]), ops.program)
    doc["method"] = (f"Finite displacements (phonopy) with {ops.label} forces; no LO-TO (non-analytical) "
                     f"correction. Supercell {np.diag(matrix).tolist()} of the primitive cell, {n_disp} "
                     "displacement(s).")
    return doc


def qha_document(ops: Ops, structure, settings: dict, **options) -> dict:
    from backend.engines.workflow.adapters.qe.phonons import (
        T_STEP,
        force_constants,
        harmonic_thermo,
        primitive,
    )
    from backend.engines.workflow.adapters.qe.phonons import (
        qha_document as document,
    )

    prim = primitive(structure)
    n, span = int(settings["qha_points"]), float(settings["qha_strain"])
    t_max = float(settings["thermal_t_max"])
    volumes, energies, free, cv, entropy, temps = [], [], [], [], [], None
    for i, factor in enumerate(np.linspace(1 - span, 1 + span, n), start=1):
        cell = prim.copy()
        cell.scale_lattice(prim.volume * factor)
        relaxed, result, _ = ops.relax(cell, f"qha_v{i}")
        relaxed = as_structure(relaxed)
        phonon, _, _ = force_constants(relaxed, settings, prefix=f"qha_v{i}_ph",
                                       forces=displaced_forces_fn(ops, **options))
        thermo = harmonic_thermo(phonon, t_max + 2 * T_STEP)   # phonopy's QHA drops the last temperature
        volumes.append(float(relaxed.volume))
        energies.append(result["energy"])
        free.append(thermo["free_energy"])
        cv.append(thermo["heat_capacity"])
        entropy.append(thermo["entropy"])
        temps = np.asarray(thermo["temperatures"], dtype=float)
    return document(prim, volumes, energies, free, cv, entropy, temps, n, span, t_max, ops.program)


def bte_document(ops: Ops, structure, settings: dict, missing: Exception) -> dict:
    """κ(T) from the phonon Boltzmann equation (phono3py, relaxation-time approximation) with second- and
    third-order force constants from ``ops.ground_state`` forces. ``missing`` is raised without phono3py."""
    from pymatgen.io.phonopy import get_phonopy_structure

    from backend.engines.workflow.adapters.qe.phonons import SYMPREC, _phono3py, primitive, supercell_matrix

    try:
        Phono3py = _phono3py()
    except Exception as exc:  # noqa: BLE001 - the QE helper's ToolMissing, named for the calling program
        raise missing from exc
    prim = primitive(as_structure(structure).as_dict())
    matrix = supercell_matrix(prim, float(settings["kappa_min_length"]))
    ph3 = Phono3py(get_phonopy_structure(prim), supercell_matrix=matrix, primitive_matrix="P", symprec=SYMPREC)
    ph3.generate_displacements(distance=float(settings["phonon_displacement"]) * 3)
    cells = ph3.supercells_with_displacements
    ph3.forces = displaced_forces_fn(ops)(cells, settings, "ph3")
    ph3.produce_fc3()
    ph3.produce_fc2()
    mesh = int(settings["kappa_mesh"])
    ph3.mesh_numbers = [mesh, mesh, mesh]
    ph3.init_phph_interaction()
    temps = np.arange(100.0, float(settings["thermal_t_max"]) + 1e-6, 50.0)
    ph3.run_thermal_conductivity(temperatures=temps)
    kappa = np.asarray(ph3.thermal_conductivity.kappa, dtype=float)[0]      # (temperatures, 6), W/(m·K)
    return {"thermal_conductivity": {
        "temperature_k": temps.tolist(),
        "kappa_w_per_mk": [[round(float(x), 4) for x in row] for row in kappa],
        "kappa_average_w_per_mk": [round(float(row[:3].mean()), 4) for row in kappa],
        "components": ["xx", "yy", "zz", "yz", "xz", "xy"],
        "supercell_matrix": matrix, "q_mesh": [mesh] * 3, "n_displacements": len(cells),
        "method": "Phonon Boltzmann equation in the relaxation-time approximation (phono3py) with second- and "
                  f"third-order force constants from {ops.label} forces."},
        "structure": prim.as_dict()}


# --- surfaces ---------------------------------------------------------------------------------------

def adsorbate_reference(ops: Ops, name: str, settings: dict) -> tuple[float, str]:
    from backend.engines.workflow.adapters.qe.energetics import MOLECULES

    if name in MOLECULES:
        mu, description = reference_energy(ops, name, settings)
        return mu, f"½ {description}"
    if ops.molecule is None:
        raise ValueError(f"{ops.label} has no free-molecule reference for {name}.")
    energy, _ = ops.molecule(name, 0.0)
    return energy, f"{name} molecule"


def adsorption(ops: Ops, slab, e_slab: float, name: str, settings: dict) -> dict:
    from ase.build import molecule as ase_molecule
    from pymatgen.analysis.adsorption import AdsorbateSiteFinder
    from pymatgen.core import Molecule

    from backend.engines.workflow.adapters.qe.surfaces import ADSORPTION_HEIGHT, ATOMIC_ADSORBATES, SITE_KINDS

    if name in ATOMIC_ADSORBATES:
        ads = Molecule([name], [[0, 0, 0]])
    else:
        m = ase_molecule(name)
        ads = Molecule(m.get_chemical_symbols(), m.positions - m.positions[0])
    e_ref, ref_text = adsorbate_reference(ops, name, settings)
    finder = AdsorbateSiteFinder(slab)
    sites = finder.find_adsorption_sites(distance=ADSORPTION_HEIGHT)
    center = float(np.mean(slab.cart_coords[:, 2]))
    rows = []
    for kind in SITE_KINDS:
        if not sites.get(kind):
            continue
        s = finder.add_adsorbate(ads, sites[kind][0])
        fixed = [i for i, site in enumerate(s) if i < len(slab) and site.coords[2] < center]
        _, result, _ = ops.relax(s, f"ads_{kind}", fixed=fixed, **ops.slab_options(s, True))
        rows.append({"site": kind, "adsorption_energy_ev": round(result["energy"] - e_slab - e_ref, 4),
                     "position_angstrom": [round(float(x), 3) for x in sites[kind][0]]})
    if not rows:
        raise ValueError("No adsorption site was found on the slab.")
    best = min(rows, key=lambda r: r["adsorption_energy_ev"])
    return {"adsorbate": name, "reference": ref_text, "sites": rows, "preferred_site": best["site"],
            "adsorption_energy_ev": best["adsorption_energy_ev"]}


def surface_document(ops: Ops, structure, settings: dict) -> dict:
    """γ = (E_slab − N ε_bulk)/2A of a relaxed slab, the program's work function and adsorption energies."""
    from pymatgen.core import Structure

    from backend.engines.workflow.adapters.qe.surfaces import EV_PER_A2_TO_J_PER_M2, make_slab, miller, surface_area

    hkl = miller(settings["surface_miller"])
    slab, problems = make_slab(structure, hkl, float(settings["slab_thickness"]), float(settings["slab_vacuum"]))
    bulk = ops.ground_state(slab.oriented_unit_cell, "surf_bulk")
    e_bulk = bulk["energy"] / bulk["n_atoms"]
    area = surface_area(slab)
    dipole = not slab.is_symmetric()
    relaxed, result, history = ops.relax(slab, "surf_slab", **ops.slab_options(slab, dipole))
    unrelaxed = history[0]["energy"] if history else result["energy"]
    gamma = (result["energy"] - len(slab) * e_bulk) / (2 * area)
    gamma_unrelaxed = (unrelaxed - len(slab) * e_bulk) / (2 * area)
    relaxed_slab = slab.copy()
    for i, site in enumerate(Structure.from_dict(relaxed)):
        relaxed_slab.replace(i, site.specie, coords=site.coords, coords_are_cartesian=True)
    wf = ops.work_function(relaxed_slab, dipole, problems) if ops.work_function else None
    ads = None
    if settings.get("adsorbate"):
        ads = adsorption(ops, relaxed_slab, result["energy"], settings["adsorbate"], settings)
    return ops.document(relaxed, surface={
        "miller": list(hkl), "n_atoms": len(slab), "area_a2": round(area, 4),
        "thickness_angstrom": float(settings["slab_thickness"]), "vacuum_angstrom": float(settings["slab_vacuum"]),
        "surface_energy_j_per_m2": round(gamma * EV_PER_A2_TO_J_PER_M2, 4),
        "surface_energy_ev_per_a2": round(gamma, 6),
        "unrelaxed_surface_energy_j_per_m2": round(gamma_unrelaxed * EV_PER_A2_TO_J_PER_M2, 4),
        "bulk_energy_per_atom_ev": round(e_bulk, 6), "slab_energy_ev": round(result["energy"], 6),
        "symmetric": bool(slab.is_symmetric()), "polar": bool(slab.is_polar()),
        **(wf or {}), "adsorption": ads, "warnings": problems})
