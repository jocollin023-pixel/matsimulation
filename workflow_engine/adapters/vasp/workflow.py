"""Build atomate2 VASP flows from planned stages (verified against atomate2 0.1.7).

Stage to atomate2 maker:

| stage               | atomate2                                                        |
|---------------------|-----------------------------------------------------------------|
| relax               | ``RelaxMaker`` (ISIF=3 full relaxation)                         |
| static              | ``StaticMaker`` on the relaxed structure (``prev_dir`` = relax) |
| nscf_line           | ``NonSCFMaker(mode="line")`` from the static run                |
| nscf_uniform        | ``NonSCFMaker(mode="uniform")`` from the static run             |
| phonon_displacement | ``PhononMaker`` displacements (relax supplied by our stage)     |
| phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job     |

Shared stages are built once: band structure and DOS both start from the same
static job, and phonons start from the same relaxation.

Phonon limitation: ``born_maker`` is disabled, so no Born charges and no LO-TO
splitting. Polar materials need that added and validated before the property is
published.
"""

from __future__ import annotations

import dataclasses
import warnings

from workflow_engine.adapters.base import BuiltWorkflow, CalculationRequest
from workflow_engine.adapters.vasp.inputs import base_incar, nscf_incar, reciprocal_density, relax_incar

PHONON_ANALYSIS_JOB = "generate_frequencies_eigenvectors"
PHONON_DISPLACEMENT_JOB = "phonon static"  # atomate2 PhononDisplacementMaker default name ("phonon static i/n")


def build_vasp_flow(request: CalculationRequest, stage_keys: list[str], structure, name: str) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.vasp.jobs.core import NonSCFMaker, RelaxMaker, StaticMaker
        from atomate2.vasp.sets.core import NonSCFSetGenerator, RelaxSetGenerator, StaticSetGenerator
        from jobflow import Flow

    params, method = request.parameters, request.method
    stages = set(stage_keys)
    jobs: list = []
    job_stages: dict[str, str] = {}
    compute_jobs: dict[str, list] = {}
    dynamic_filters: dict[str, str] = {}

    def add(job, stage: str, job_name: str | None = None):
        if job_name:
            job.name = job_name
        jobs.append(job)
        job_stages[job.uuid] = stage
        compute_jobs.setdefault(stage, []).append(job)
        return job

    current_structure, prev_dir = structure, None
    if "relax" in stages:
        relax = add(RelaxMaker(input_set_generator=RelaxSetGenerator(
            user_incar_settings=relax_incar(params, method))).make(structure), "relax", "relax")
        current_structure, prev_dir = relax.output.structure, relax.output.dir_name

    static = None
    if "static" in stages:
        static = add(StaticMaker(input_set_generator=StaticSetGenerator(
            user_incar_settings=base_incar(params, method))).make(current_structure, prev_dir=prev_dir),
            "static", "static")

    if "nscf_line" in stages:
        maker = NonSCFMaker(input_set_generator=NonSCFSetGenerator(
            mode="line", line_density=params["band_line_density"], user_incar_settings=nscf_incar(params, method)))
        add(maker.make(static.output.structure, prev_dir=static.output.dir_name, mode="line"),
            "nscf_line", "nscf_line")

    if "nscf_uniform" in stages:
        maker = NonSCFMaker(input_set_generator=NonSCFSetGenerator(
            mode="uniform", reciprocal_density=reciprocal_density(params["dos_kspacing"]),
            user_incar_settings=nscf_incar(params, method)))
        add(maker.make(static.output.structure, prev_dir=static.output.dir_name, mode="uniform"),
            "nscf_uniform", "nscf_uniform")

    if "phonon_displacement" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.vasp.flows.phonons import PhononMaker
            from atomate2.vasp.jobs.phonons import PhononDisplacementMaker
        default_disp = PhononDisplacementMaker()
        # The displacement set writes explicit KPOINTS, so KSPACING would be ignored: translate it into
        # the equivalent reciprocal density instead (pymatgen warns otherwise).
        disp_incar = {**default_disp.input_set_generator.user_incar_settings, **base_incar(params, method)}
        disp_incar.pop("KSPACING", None)
        generator = dataclasses.replace(
            default_disp.input_set_generator, user_incar_settings=disp_incar,
            user_kpoints_settings={"reciprocal_density": reciprocal_density(params["kspacing"])})
        phonon_flow = PhononMaker(
            min_length=params["phonon_min_length"], displacement=params["phonon_displacement"],
            bulk_relax_maker=None, static_energy_maker=None, born_maker=None,
            phonon_displacement_maker=PhononDisplacementMaker(input_set_generator=generator),
        ).make(current_structure, prev_dir=prev_dir)
        jobs.append(phonon_flow)
        for job in phonon_flow.jobs:
            # Static jobs here are light helpers; the VASP displacement runs are created at runtime.
            job_stages[job.uuid] = "phonon_analysis" if job.name == PHONON_ANALYSIS_JOB else "phonon_displacement"
        dynamic_filters["phonon_displacement"] = PHONON_DISPLACEMENT_JOB

    return BuiltWorkflow(flow=Flow(jobs, name=name), job_stages=job_stages, compute_jobs=compute_jobs,
                         dynamic_filters=dynamic_filters)


def stage_for_job_name(job_name: str) -> str | None:
    """Jobs created at runtime (phonon displaced supercells) have unknown uuids; map them by name."""
    name = (job_name or "").lower()
    if PHONON_ANALYSIS_JOB in name:
        return "phonon_analysis"
    if "phonon" in name:
        return "phonon_displacement"
    if name.startswith(("relax", "static", "nscf_line", "nscf_uniform")):
        return name.split(" ")[0]
    return None
