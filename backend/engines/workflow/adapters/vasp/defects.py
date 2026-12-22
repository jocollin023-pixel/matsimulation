"""Point defects and migration barriers with VASP (compute nodes).

The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
:func:`analysis.defects.vacancy_migration`): vacancies, self-interstitials, dopant
substitutions/interstitials and dopant-vacancy complexes in a supercell at least
``defect_min_length`` wide, relaxed at fixed lattice, spin-polarized; for insulators the
charge states −``defect_charges`` … +``defect_charges`` (``NELECT`` with VASP's
compensating background), point-charge image correction with ε = ``defect_dielectric``,
alignment of the electrostatic potential, transition and optical levels, Kohn-Sham
levels, density differences and complex binding energies; climbing-image NEB for vacancy
hops.

VASP specifics: k-points from the request's KSPACING (the mesh shrinks with the
supercell); band edges from the host's eigenvalues; the electrostatic potential
(``LVHAR``: ionic + Hartree, LOCPOT) and the density (CHGCAR) are on the same FFT grid
for the host and every defect cell (same lattice and cutoff).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.defects import (
    DefectBackend,
    defect_study,
    vacancy_migration,
)
from backend.engines.workflow.adapters.analysis.structures import structure_dict
from backend.engines.workflow.adapters.property_kit import reference_energy
from backend.engines.workflow.adapters.vasp.basic import vasp_ops
from backend.engines.workflow.adapters.vasp.engine import (
    base_document,
    ground_state,
    relax,
)

FIELD_TAGS = {"LVHAR": True, "LCHARG": True}


def read_volumetric(result: dict, name: str):
    """LOCPOT (eV) or CHGCAR (e/Å³) of a finished run on its FFT grid; None when
    missing."""
    if not result.get("dir_name"):
        return None
    path = Path(result["dir_name"]) / name
    if not path.exists():
        return None
    try:
        from pymatgen.io.vasp.outputs import Chgcar, Locpot

        data = (Locpot if name == "LOCPOT" else Chgcar).from_file(str(path))
        values = np.asarray(data.data["total"], dtype=float)
        return values if name == "LOCPOT" else values / data.structure.volume
    except Exception:  # noqa: BLE001 - alignment is reported as missing by the analysis
        return None


def vasp_backend(settings: dict) -> DefectBackend:
    from backend.engines.workflow.adapters.analysis.fields import field_entry

    ops = vasp_ops(settings)
    options = {"spin": True, "extra": FIELD_TAGS}

    return DefectBackend(
        program="VASP",
        host=lambda cell: ground_state(cell, settings, "defect_host", **options),
        relax=lambda cell, name, q: relax(cell, settings, name, charge=q, **options),
        single=lambda cell, name, q: ground_state(
            cell, settings, name, charge=q, **options
        ),
        hartree=lambda result: read_volumetric(result, "LOCPOT"),
        density=lambda result: read_volumetric(result, "CHGCAR"),
        field_entry=field_entry,
        reference=lambda el: reference_energy(ops, el, settings),
    )


@job
def vasp_defects(structure: dict, settings: dict) -> dict:
    host, defects = defect_study(
        structure_dict(structure), settings, vasp_backend(settings)
    )
    defects["notes"].append(
        "VASP PAW supercells; charged cells through NELECT with the compensating"
        " background; band edges from the host's eigenvalues."
    )
    return base_document(host, defects=defects)


@job
def vasp_migration(structure: dict, settings: dict) -> dict:
    host, migration = vacancy_migration(
        structure_dict(structure),
        settings,
        lambda s, name: relax(s, settings, name),
        lambda s, name: ground_state(s, settings, name),
        "VASP",
    )
    return base_document(host, migration=migration)
