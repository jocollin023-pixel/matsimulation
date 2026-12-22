"""Point defects and migration barriers with FHI-aims (compute nodes).

The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
:func:`analysis.defects.vacancy_migration`): vacancies, self-interstitials, dopant
substitutions/interstitials and dopant-vacancy complexes in a supercell at least
``defect_min_length`` wide, relaxed at fixed lattice, spin-polarized; for insulators the
charge states −``defect_charges`` … +``defect_charges`` (FHI-aims ``charge`` with its
compensating background), point-charge image correction with ε = ``defect_dielectric``,
Hartree-potential alignment, transition and optical levels, Kohn-Sham levels, density
differences and complex binding energies; climbing-image NEB for vacancy hops.

FHI-aims specifics: k-points from the request's density (the grid shrinks with the
supercell); band edges from FHI-aims' VBM/CBM; the Hartree potential and density are
cube files on the same grid for the host and every defect cell (the grid follows the
lattice, which is fixed).
"""

from __future__ import annotations

from jobflow import job

from backend.engines.workflow.adapters.aims.basic import aims_ops
from backend.engines.workflow.adapters.aims.electronic import field_lines, read_cube
from backend.engines.workflow.adapters.aims.engine import (
    base_document,
    ground_state,
    relax,
)
from backend.engines.workflow.adapters.analysis.defects import (
    DefectBackend,
    defect_study,
    vacancy_migration,
)
from backend.engines.workflow.adapters.property_kit import reference_energy


def _cube(result: dict, key: str):
    if not result.get("dir_name"):
        return None
    try:
        return read_cube(result["dir_name"], key)
    except Exception:  # noqa: BLE001 - alignment is reported as missing by the analysis
        return None


def aims_backend(settings: dict) -> DefectBackend:
    from backend.engines.workflow.adapters.analysis.fields import field_entry

    ops = aims_ops(settings)

    def options(cell) -> dict:
        return {
            "spin": True,
            "raw": field_lines(cell, ["density", "hartree_potential"]),
        }

    def relaxed(cell, name, q):
        return relax(cell, settings, name, charge=q, **options(cell))

    return DefectBackend(
        program="FHI-aims",
        host=lambda cell: ground_state(cell, settings, "defect_host", **options(cell)),
        relax=relaxed,
        single=lambda cell, name, q: ground_state(
            cell, settings, name, charge=q, **options(cell)
        ),
        hartree=lambda result: _cube(result, "hartree_potential"),
        density=lambda result: _cube(result, "density"),
        field_entry=field_entry,
        reference=lambda el: reference_energy(ops, el, settings),
    )


@job
def aims_defects(structure: dict, settings: dict) -> dict:
    host, defects = defect_study(structure, settings, aims_backend(settings))
    defects["notes"].append(
        "FHI-aims all-electron supercells; band edges from FHI-aims' VBM and CBM of the"
        " host."
    )
    return base_document(host, defects=defects)


@job
def aims_migration(structure: dict, settings: dict) -> dict:
    host, migration = vacancy_migration(
        structure,
        settings,
        lambda s, name: relax(s, settings, name),
        lambda s, name: ground_state(s, settings, name),
        "FHI-aims",
    )
    return base_document(host, migration=migration)
