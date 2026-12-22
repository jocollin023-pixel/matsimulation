"""Total, cohesive and formation energies with ABINIT (compute nodes).

The material and every reference are computed in the same job with the same
pseudopotentials, cutoff and k-point density, so that errors cancel (same scheme as the
Quantum ESPRESSO engine):

* **Material**: one SCF of the (relaxed) structure: total energy, energy per atom and
  pressure.
* **Isolated atoms**: one atom in an orthorhombic box (``reference_box`` Å, slightly
  different edges to break the cubic symmetry), spin-polarized, Γ point, small Gaussian
  smearing. Cohesive energy per atom = (Σ nᵢ E_atom,i − E_material) / N  (positive =
  bound).
* **Elemental references** (chemical potentials μᵢ): the ground-state crystal of each
  element from ASE's reference states, cell and positions relaxed; H, N, O, F and Cl as
  relaxed diatomic molecules in a box (O₂ as a triplet). Formation energy per atom =
  (E_material − Σ nᵢ μᵢ) / N.

Plain DFT energies, no fitted corrections. Thermodynamic potentials at finite
temperature (F, G, H, S, Cp) come from the phonon and quasi-harmonic engines (dfpt.py).
"""

from __future__ import annotations

from collections import Counter

from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    as_structure,
    base_document,
    ground_state,
    isolated_options,
    relax,
)
from backend.engines.workflow.adapters.analysis.mechanics import pressure_gpa
from backend.engines.workflow.adapters.analysis.structures import (
    MOLECULES,
    box,
    from_ase,
)


def atom_energy(element: str, settings: dict) -> float:
    from ase import Atoms

    atom = from_ase(
        box(Atoms(element, positions=[[0, 0, 0]]), settings["reference_box"])
    )
    return ground_state(
        atom, settings, f"atom_{element}", **isolated_options(moments=[1.0])
    )["energy"]


def molecule_energy(
    name: str, settings: dict, moment: float = 0.0
) -> tuple[float, int]:
    """(energy, atoms) of a relaxed molecule in a box."""
    from ase.build import molecule

    mol = from_ase(box(molecule(name), settings["reference_box"]))
    options = isolated_options(moments=[moment] * len(mol) if moment else None)
    _, result, _ = relax(mol, settings, f"ref_{name}", **options)
    return result["energy"], len(mol)


def reference_energy(element: str, settings: dict) -> tuple[float, str]:
    """(μ in eV/atom, description) of the element's reference state."""
    if element in MOLECULES:
        name, moment = MOLECULES[element]
        energy, n = molecule_energy(name, settings, moment)
        return energy / n, f"{name} molecule"
    from ase.build import bulk
    from ase.data import atomic_numbers, reference_states

    state = reference_states[atomic_numbers[element]] or {}
    try:
        crystal = from_ase(bulk(element))
    # ASE has no simple crystal for some elements
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"no built-in reference crystal for {element}"
            f" ({state.get('symmetry', 'unknown')})"
        ) from exc
    relaxed, result, _ = relax(crystal, settings, f"ref_{element}", cell=True)
    return (
        result["energy"] / len(as_structure(relaxed)),
        f"{state.get('symmetry', 'bulk')} crystal",
    )


@job
def abinit_energetics(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    material = ground_state(s, settings, "material")
    energy, n = material["energy"], len(s)
    counts = Counter(site.specie.symbol for site in s)
    references, problems = [], []
    atoms_sum, mu_sum, mu_complete = 0.0, 0.0, True
    for element in sorted(counts):
        row = {
            "element": element,
            "count": counts[element],
            "atom_energy_ev": atom_energy(element, settings),
        }
        atoms_sum += counts[element] * row["atom_energy_ev"]
        try:
            row["mu_ev_per_atom"], row["reference"] = reference_energy(
                element, settings
            )
            mu_sum += counts[element] * row["mu_ev_per_atom"]
        except ValueError as exc:
            mu_complete = False
            row["mu_ev_per_atom"], row["reference"] = None, None
            problems.append(f"Formation energy not available: {exc}.")
        references.append(row)
    formation = (energy - mu_sum) / n if mu_complete else None
    stability = (
        None
        if formation is None
        else {
            "stable_vs_elements": formation < 0,
            "note": (
                "Compared with the elemental reference phases only; competing compounds"
                " are not included."
            ),
        }
    )
    return base_document(
        s,
        energetics={
            "total_energy_ev": energy,
            "energy_per_atom_ev": energy / n,
            "n_atoms": n,
            "formula": s.composition.reduced_formula,
            "pressure_gpa": pressure_gpa(material["stress"]),
            "fermi_level_ev": material.get("efermi"),
            "bandgap_ev": material.get("bandgap"),
            "cohesive_energy_ev_per_atom": (atoms_sum - energy) / n,
            "formation_energy_ev_per_atom": formation,
            "stability": stability,
            "references": references,
            "warnings": problems,
            "method": (
                "ABINIT; same pseudopotentials, cutoff and k-point density for the"
                " material and every reference; no empirical corrections."
            ),
        },
    )
