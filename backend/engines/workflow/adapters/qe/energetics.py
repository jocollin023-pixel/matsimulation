"""Total, cohesive and formation energies with pw.x (compute nodes).

All references are computed in the same job with the same pseudopotentials, cutoffs and
smearing as the material, so that errors cancel:

* **Isolated atoms**: one atom in an orthorhombic box (``reference_box`` Å, slightly
  different edges to break the cubic symmetry), spin-polarized, Γ point, small Gaussian
  smearing. Cohesive energy per atom = (Σ nᵢ E_atom,i − E_material) / N  (positive =
  bound).
* **Elemental references** (chemical potentials μᵢ): the ground-state crystal of each
  element from ASE's reference states (``ase.build.bulk``), cell and positions relaxed;
  H, N, O, F and Cl as relaxed diatomic molecules in a box (O₂ as a triplet). Formation
  energy per atom = (E_material − Σ nᵢ μᵢ) / N.

These are plain DFT energies: no fitted corrections (for example for the O₂ overbinding
of GGA), so formation energies of oxides and nitrides are less accurate than those of
intermetallics. Stability is judged against the elements only; other competing phases
need their own calculations.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from jobflow import job

from backend.engines.workflow.adapters.analysis.mechanics import EV_PER_A3_TO_GPA
from backend.engines.workflow.adapters.analysis.structures import (
    MOLECULES,
    as_structure,
    box,
)
from backend.engines.workflow.adapters.qe.engine import atoms_of, relax, single_point

GAMMA = (1, 1, 1)


def _isolated(settings: dict) -> dict:
    """Spin-polarized, smeared, symmetry-free settings for atoms and molecules in a
    box."""
    return {
        **settings,
        "spin_polarized": True,
        "extra": {
            "system": {
                "occupations": "smearing",
                "smearing": "gaussian",
                "degauss": 0.005,
                "nosym": True,
                "nspin": 2,
            }
        },
    }


def atom_energy(element: str, settings: dict) -> float:
    from ase import Atoms

    atom = box(Atoms(element, positions=[[0, 0, 0]]), settings["reference_box"])
    atom.set_initial_magnetic_moments([1.0])  # pw.x: fraction of the valence charge
    iso = _isolated(settings)
    return single_point(atom, iso, f"atom_{element}", kpts=GAMMA, extra=iso["extra"])[
        "energy"
    ]


def reference_energy(element: str, settings: dict) -> tuple[float, str]:
    """(μ in eV/atom, description) of the element's reference state."""
    if element in MOLECULES:
        from ase.build import molecule

        name, moment = MOLECULES[element]
        mol = box(molecule(name), settings["reference_box"])
        mol.set_initial_magnetic_moments([moment] * len(mol))
        iso = _isolated(settings)
        relaxed, result, _ = relax(
            mol, iso, f"ref_{element}", cell=False, kpts=GAMMA, extra=iso["extra"]
        )
        return result["energy"] / len(relaxed), f"{name} molecule"
    from ase.build import bulk
    from ase.data import atomic_numbers, reference_states

    state = reference_states[atomic_numbers[element]] or {}
    try:
        crystal = bulk(element)
    # ASE has no simple crystal for some elements
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"no built-in reference crystal for {element}"
            f" ({state.get('symmetry', 'unknown')})"
        ) from exc
    relaxed, result, _ = relax(crystal, settings, f"ref_{element}", cell=True)
    return result["energy"] / len(relaxed), f"{state.get('symmetry', 'bulk')} crystal"


@job
def qe_energetics(structure: dict, energy: float, stress_kbar, settings: dict) -> dict:
    atoms = atoms_of(structure)
    counts = Counter(atoms.get_chemical_symbols())
    n = len(atoms)
    references, problems = [], []
    atoms_sum, mu_sum, mu_complete = 0.0, 0.0, True
    for element in sorted(counts):
        row = {"element": element, "count": counts[element]}
        row["atom_energy_ev"] = atom_energy(element, settings)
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
    pressure = None
    if stress_kbar is not None:  # the static job reports ASE stress x 1602.18 (kbar)
        pressure = (
            -sum(stress_kbar[i][i] for i in range(3))
            / 3.0
            / 1602.1766208
            * EV_PER_A3_TO_GPA
        )
    stability = None
    if formation is not None:
        stability = {
            "stable_vs_elements": formation < 0,
            "note": (
                "Compared with the elemental reference phases only; competing compounds"
                " are not included."
            ),
        }
    return {
        "energetics": {
            "total_energy_ev": energy,
            "energy_per_atom_ev": energy / n,
            "n_atoms": n,
            "formula": structure_formula(structure),
            "pressure_gpa": pressure,
            "cohesive_energy_ev_per_atom": (atoms_sum - energy) / n,
            "formation_energy_ev_per_atom": formation,
            "stability": stability,
            "references": references,
            "warnings": problems,
            "method": (
                "Same pseudopotentials, cutoffs and smearing for the material and every"
                " reference; no empirical corrections."
            ),
        },
        "program": "qe",
        "dir_name": str(Path.cwd()),
    }


def structure_formula(structure: dict) -> str:

    return as_structure(structure).composition.reduced_formula
