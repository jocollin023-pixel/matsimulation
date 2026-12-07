"""Build LAMMPS flows from planned stages: one property engine job per stage.

| stage                | engine                                                                |
|----------------------|-----------------------------------------------------------------------|
| relax                | ``lammps_relax``: box/relax cycles and conjugate gradients (basic)    |
| static               | ``lammps_static``: energy, forces, stress (basic)                     |
| eos                  | ``lammps_eos``: relaxed volumes, EOS fits, enthalpy (basic)           |
| elastic              | ``lammps_elastic``: stress-strain Cij, moduli, stability (basic)      |
| phonons              | ``lammps_phonons``: phonopy finite displacements (basic)              |
| energetics           | ``lammps_energetics``: free atoms, elemental references (basic)       |
| surface              | ``lammps_surface``: slab surface energy (basic)                       |
| qha                  | ``lammps_qha``: phonons at several volumes, phonopy QHA (basic)       |
| thermal_conductivity | ``lammps_thermal_conductivity``: Green-Kubo or phono3py (dynamics)    |
| md                   | ``lammps_md``: NVT/NPT/NVE, g(r), MSD, diffusion (dynamics)           |
| defects              | ``lammps_defects``: neutral point defects and complexes (defects)     |
| migration            | ``lammps_migration``: CI-NEB vacancy hops (defects)                   |

The method's potential (pair style, file, elements) is the only method setting that reaches the input
(``lammps_settings``); every later stage starts from the relaxed structure when the relax stage is planned.
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import BuiltWorkflow, CalculationRequest


def build_lammps_flow(request: CalculationRequest, stage_keys: list[str], structure, name: str) -> BuiltWorkflow:
    from jobflow import Flow

    from backend.engines.workflow.adapters.lammps.basic import (
        lammps_elastic,
        lammps_energetics,
        lammps_eos,
        lammps_phonons,
        lammps_qha,
        lammps_relax,
        lammps_static,
        lammps_surface,
    )
    from backend.engines.workflow.adapters.lammps.defects import lammps_defects, lammps_migration
    from backend.engines.workflow.adapters.lammps.dynamics import lammps_md, lammps_thermal_conductivity
    from backend.engines.workflow.adapters.lammps.engine import lammps_settings

    settings = lammps_settings(request.parameters, request.method.get("program_settings") or {})
    stages = set(stage_keys)
    jobs, job_stages, compute_jobs = [], {}, {}

    def add(job, stage: str):
        job.name = stage
        jobs.append(job)
        job_stages[job.uuid] = stage
        compute_jobs.setdefault(stage, []).append(job)
        return job

    initial = structure.as_dict() if hasattr(structure, "as_dict") else structure
    current = initial
    if "relax" in stages:
        current = add(lammps_relax(initial, settings), "relax").output["output"]["structure"]
    for key, engine in (("static", lammps_static), ("eos", lammps_eos), ("elastic", lammps_elastic),
                        ("phonons", lammps_phonons), ("energetics", lammps_energetics), ("surface", lammps_surface),
                        ("qha", lammps_qha), ("thermal_conductivity", lammps_thermal_conductivity),
                        ("md", lammps_md), ("defects", lammps_defects), ("migration", lammps_migration)):
        if key in stages:
            add(engine(current, settings), key)

    return BuiltWorkflow(flow=Flow(jobs, name=name), job_stages=job_stages, compute_jobs=compute_jobs,
                         dynamic_filters={})
