"""Point defects and migration barriers with LAMMPS (compute nodes).

The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
:func:`analysis.defects.vacancy_migration`): vacancies, self-interstitials, dopant
substitutions/interstitials and dopant-vacancy complexes in a supercell at least
``defect_min_length`` wide, relaxed at fixed lattice; climbing-image NEB for vacancy
hops.

Interatomic potentials have no electrons, so every defect is neutral: no charge states,
transition levels, Kohn-Sham levels, image corrections or density differences. Chemical
potentials are the elemental crystals relaxed with the same potential (a dopant must be
one of the potential's elements).
"""

from __future__ import annotations

from jobflow import job

from backend.engines.workflow.adapters.analysis.defects import (
    DefectBackend,
    defect_study,
    vacancy_migration,
)
from backend.engines.workflow.adapters.lammps.basic import lammps_ops, potential_note
from backend.engines.workflow.adapters.lammps.engine import (
    base_document,
    ground_state,
    relax,
)
from backend.engines.workflow.adapters.property_kit import reference_energy

NEUTRAL_NOTE = (
    "Classical interatomic potential: neutral defects only (no electrons, so no charge"
    " states, defect levels or density differences)."
)


def lammps_backend(settings: dict) -> DefectBackend:
    from backend.engines.workflow.adapters.analysis.fields import field_entry

    ops = lammps_ops(settings)
    return DefectBackend(
        program="LAMMPS",
        host=lambda cell: ground_state(cell, settings, "defect_host"),
        relax=lambda cell, name, q: relax(cell, settings, name),
        single=lambda cell, name, q: ground_state(cell, settings, name),
        hartree=lambda result: None,
        density=lambda result: None,
        field_entry=field_entry,
        reference=lambda el: reference_energy(ops, el, settings),
    )


@job
def lammps_defects(structure: dict, settings: dict) -> dict:
    neutral = {**settings, "defect_charges": 0}
    host, defects = defect_study(structure, neutral, lammps_backend(neutral))
    defects["notes"] = [n.replace(", spin-polarized", "") for n in defects["notes"]]
    defects["notes"] += [NEUTRAL_NOTE, f"{potential_note(settings)}."]
    for row in defects["defects"]:
        for state in row.get("charge_states", []):
            state.pop("density_difference", None)
    return base_document(host, defects=defects)


@job
def lammps_migration(structure: dict, settings: dict) -> dict:
    host, migration = vacancy_migration(
        structure,
        settings,
        lambda s, name: relax(s, settings, name),
        lambda s, name: ground_state(s, settings, name),
        "LAMMPS",
    )
    migration["method"] += f" {potential_note(settings)}."
    return base_document(host, migration=migration)
