"""Structural, mechanical, vibrational and surface properties with LAMMPS (compute
nodes).

Every analysis is shared with the DFT engines (:mod:`property_kit`, the same fits,
phonopy calls and documents); LAMMPS only supplies energies, forces and stresses of the
method's interatomic potential (:func:`lammps_ops`).

``lammps_relax``     cell and positions minimized (``fix box/relax tri`` cycles, then
                     conjugate gradients).
``lammps_static``    energy, forces and stress of the (relaxed) structure.
``lammps_eos``       E(V) with positions relaxed at ``eos_points`` volumes, four EOS
                     fits, H = E + PV.
``lammps_elastic``   Cij from stress-strain (relaxed ions), moduli, Born stability.
``lammps_phonons``   finite displacements (phonopy) in a supercell at least
                     ``phonon_min_length`` wide.
``lammps_qha``       phonons at ``qha_points`` volumes, phonopy's quasi-harmonic G(T),
                     V(T), α, B(T), Cp.
``lammps_energetics`` cohesive energy (free atoms in a box) and formation energy against
the elemental crystals
                     relaxed with the same potential.
``lammps_surface``   surface energy (relaxed and unrelaxed) of a slab; no work function
                     (no electrons).
"""

from __future__ import annotations

from jobflow import job

from backend.engines.workflow.adapters import property_kit as kit
from backend.engines.workflow.adapters.lammps.engine import (
    as_structure,
    base_document,
    ground_state,
    isolated,
    relax,
    task_document,
)


def lammps_ops(settings: dict) -> kit.Ops:
    def isolated_atom(element: str) -> float:
        return ground_state(isolated(element, settings), settings, f"atom_{element}")[
            "energy"
        ]

    def molecule(name: str, moment: float) -> tuple[float, int]:
        from ase.build import molecule as ase_molecule

        mol = ase_molecule(name)
        _, result, _ = relax(isolated(mol, settings), settings, f"ref_{name}")
        return result["energy"], len(mol)

    return kit.Ops(
        program="lammps",
        label="LAMMPS",
        ground_state=lambda s, name, **o: ground_state(s, settings, name),
        relax=lambda s, name, **o: relax(
            s, settings, name, cell=o.get("cell", False), fixed=o.get("fixed")
        ),
        document=base_document,
        isolated_atom=isolated_atom,
        molecule=molecule,
    )


def potential_note(settings: dict) -> str:
    return (
        f"LAMMPS with {settings['pair_style']} potential {settings['potential_file']}"
    )


@job
def lammps_relax(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    relaxed, result, history = relax(
        s, settings, "relax", cell=bool(settings.get("relax_cell", True))
    )
    return task_document(relaxed, result, history, method=potential_note(settings))


@job
def lammps_static(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    return task_document(
        s, ground_state(s, settings, "static"), method=potential_note(settings)
    )


@job
def lammps_eos(structure: dict, settings: dict) -> dict:
    return kit.eos_document(lammps_ops(settings), structure, settings)


@job
def lammps_elastic(structure: dict, settings: dict) -> dict:
    return kit.elastic_document(lammps_ops(settings), structure, settings)


@job
def lammps_phonons(structure: dict, settings: dict) -> dict:
    return kit.phonon_document(lammps_ops(settings), structure, settings)


@job
def lammps_qha(structure: dict, settings: dict) -> dict:
    return kit.qha_document(lammps_ops(settings), structure, settings)


@job
def lammps_energetics(structure: dict, settings: dict) -> dict:
    return kit.energetics_document(
        lammps_ops(settings),
        structure,
        settings,
        method=(
            f"{potential_note(settings)}: the material, free atoms (in a"
            f" {settings['reference_box']:g} Å box) and the elemental crystals relaxed"
            " with the same potential. Formation energies are only as good as the"
            " potential's description of every phase."
        ),
    )


@job
def lammps_surface(structure: dict, settings: dict) -> dict:
    doc = kit.surface_document(lammps_ops(settings), structure, settings)
    doc["surface"]["warnings"].append(
        "Interatomic potentials have no electrons: no work function."
    )
    return doc
