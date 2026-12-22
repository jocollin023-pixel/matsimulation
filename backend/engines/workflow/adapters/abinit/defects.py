"""Point defects and migration barriers with ABINIT (compute nodes).

``abinit_defects``
    Vacancies (every symmetry-inequivalent site), self-interstitials (largest empty
    spaces) and, with a dopant,
    substitutions, dopant interstitials and dopant-vacancy complexes, in a supercell
    whose widths are at least
    ``defect_min_length`` (candidate generation shared with the Quantum ESPRESSO
    engine). Every cell is relaxed
    at fixed lattice, spin-polarized (defect moments). Formation energy of charge state
    q::

        E_f(q, E_F) = E(q) − E(host) − Σᵢ nᵢ μᵢ + q (E_VBM + ΔV + E_F) + E_corr(q)

    μᵢ: elemental reference phases (element-rich limit). For insulators (host gap > 0.05
    eV) the charge states
    −``defect_charges`` … +``defect_charges`` are computed (ABINIT ``charge``); E_corr
    is the point-charge
    image correction −q² E_Madelung/ε (pymatgen Ewald sum of a point charge in a
    neutralizing background,
    ε = ``defect_dielectric``) and ΔV the potential alignment (planar-averaged Hartree
    potentials of the defect and
    host cells far from the defect, abipy). Reported: E_f of every charge state at E_F =
    VBM, the lowest E_f
    versus E_F across the gap, thermodynamic charge-transition levels ε(q/q′), vertical
    (optical) transition
    levels at fixed geometry with the Franck-Condon shift, Kohn-Sham defect levels in
    the gap, magnetic moments,
    the density difference ρ(defect) − ρ(host) of neutral defects (cube files) and
    binding energies of
    dopant-vacancy complexes E_b = E_f(A) + E_f(B) − E_f(AB) (positive: bound).

``abinit_migration``
    Vacancy migration by the climbing-image nudged elastic band (ASE NEB, every image an
    ABINIT ground state),
    end points relaxed with ABINIT.

The analysis is program-independent: :func:`defect_study` and :func:`vacancy_migration`
take a :class:`DefectBackend` (how to run and read one program); the analysis is
:mod:`analysis.defects`.
"""

from __future__ import annotations

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.energetics import reference_energy
from backend.engines.workflow.adapters.abinit.engine import (
    abiopen,
    base_document,
    find_output,
    ground_state,
    relax,
)
from backend.engines.workflow.adapters.analysis.defects import (
    DefectBackend,
    defect_study,
    vacancy_migration,
)

COULOMB_EV_A = 14.399645  # e²/(4πε₀) in eV·Å


# --- corrections ----------------------------------------------------------------------


# --- formation energies versus the Fermi level ----------------------------------------


# --- defect cells ---------------------------------------------------------------------


def _abinit_array(result: dict, suffix: str, attribute: str, total: bool = False):
    path = (
        find_output(result["dir_name"], suffix, required=False)
        if result.get("dir_name")
        else None
    )
    if path is None:
        return None
    with abiopen(path) as nc:
        data = np.asarray(getattr(nc, attribute).datar, dtype=float)
    return data.sum(axis=0) if total else data[0]


def abinit_backend(settings: dict) -> DefectBackend:
    from backend.engines.workflow.adapters.abinit.electronic import field_entry

    spin = {**settings, "spin_mode": "polarized"}
    return DefectBackend(
        program="ABINIT",
        host=lambda cell: ground_state(cell, spin, "defect_host", extra={"prtvha": 1}),
        relax=lambda cell, name, q: relax(
            cell, spin, name, charge=q, extra={"prtvha": 1}
        ),
        single=lambda cell, name, q: ground_state(cell, spin, name, charge=q),
        hartree=lambda result: _abinit_array(result, "_VHA.nc", "vh"),
        density=lambda result: _abinit_array(result, "_DEN.nc", "density", total=True),
        field_entry=field_entry,
        reference=lambda el: reference_energy(el, settings),
    )


@job
def abinit_defects(structure: dict, settings: dict) -> dict:
    host, defects = defect_study(structure, settings, abinit_backend(settings))
    return base_document(host, defects=defects)


# --- migration ------------------------------------------------------------------------


@job
def abinit_migration(structure: dict, settings: dict) -> dict:
    host, migration = vacancy_migration(
        structure,
        settings,
        lambda s, name: relax(s, settings, name),
        lambda s, name: ground_state(s, settings, name),
        "ABINIT",
    )
    return base_document(host, migration=migration)
