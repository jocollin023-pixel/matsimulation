"""Build atomate2 ML force field flows from planned stages (verified against atomate2 0.1.7).

| stage               | atomate2                                                           |
|---------------------|--------------------------------------------------------------------|
| relax               | ``ForceFieldRelaxMaker`` (positions and cell)                      |
| static              | ``ForceFieldStaticMaker``                                          |
| phonon_displacement | ``PhononMaker`` with ``ForceFieldStaticMaker`` displacements       |
| phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job        |
| elastic_deformation | ``ElasticMaker`` with fixed-cell ``ForceFieldRelaxMaker`` jobs     |
| elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job                      |
| eos_deformation     | ``ForceFieldEosMaker`` fixed-cell relaxations at six volumes       |
| eos_analysis        | ``ForceFieldEosMaker``'s post-processing                           |

The model comes from the method's ``force_field_name`` (an atomate2 ``MLFF`` name).
"""

from __future__ import annotations

import warnings

from backend.engines.workflow.adapters.base import BuiltWorkflow, CalculationRequest

PHONON_DISPLACEMENT_JOB = "phonon static"
ELASTIC_DEFORMATION_JOB = "elastic relax"
EOS_POINTS = 6
DEFAULT_MODEL = "MACE-MP-0"


def build_forcefield_flow(request: CalculationRequest, stage_keys: list[str], structure, name: str) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.forcefields.jobs import ForceFieldRelaxMaker, ForceFieldStaticMaker
        from jobflow import Flow

    params = request.parameters
    model = (request.method.get("program_settings") or {}).get("force_field_name", DEFAULT_MODEL)
    relax_kwargs = {"fmax": params["relax_fmax"]}
    stages = set(stage_keys)
    jobs, job_stages, compute_jobs, dynamic_filters = [], {}, {}, {}

    def add(job, stage: str):
        job.name = stage
        jobs.append(job)
        job_stages[job.uuid] = stage
        compute_jobs.setdefault(stage, []).append(job)
        return job

    def fixed_cell_relax(job_name: str):
        return ForceFieldRelaxMaker(name=job_name, force_field_name=model, relax_cell=False,
                                    steps=params["relax_steps"], relax_kwargs=relax_kwargs)

    current = structure
    if "relax" in stages:
        relax = add(ForceFieldRelaxMaker(force_field_name=model, relax_cell=True, steps=params["relax_steps"],
                                         relax_kwargs=relax_kwargs).make(structure), "relax")
        current = relax.output.structure

    if "static" in stages:
        add(ForceFieldStaticMaker(force_field_name=model).make(current), "static")

    if "phonon_displacement" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.forcefields.flows.phonons import PhononMaker
        phonon_flow = PhononMaker(
            min_length=params["phonon_min_length"], displacement=params["phonon_displacement"],
            bulk_relax_maker=None, static_energy_maker=None, born_maker=None,
            phonon_displacement_maker=ForceFieldStaticMaker(name=PHONON_DISPLACEMENT_JOB, force_field_name=model),
        ).make(current)
        jobs.append(phonon_flow)
        for job in phonon_flow.jobs:
            job_stages[job.uuid] = ("phonon_analysis" if job.name == "generate_frequencies_eigenvectors"
                                    else "phonon_displacement")
        dynamic_filters["phonon_displacement"] = PHONON_DISPLACEMENT_JOB

    if "elastic_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.forcefields.flows.elastic import ElasticMaker
        elastic_flow = ElasticMaker(bulk_relax_maker=None,
                                    elastic_relax_maker=fixed_cell_relax(ELASTIC_DEFORMATION_JOB)).make(current)
        jobs.append(elastic_flow)
        for job in elastic_flow.jobs:
            job_stages[job.uuid] = ("elastic_analysis" if job.name == "fit_elastic_tensor"
                                    else "elastic_deformation")
        dynamic_filters["elastic_deformation"] = ELASTIC_DEFORMATION_JOB

    if "eos_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.forcefields.flows.eos import ForceFieldEosMaker

            from backend.engines.workflow.adapters.vasp.workflow import assign_eos_jobs
        strain = params.get("eos_max_strain", 0.05)
        eos_flow = ForceFieldEosMaker(initial_relax_maker=None, eos_relax_maker=fixed_cell_relax("eos relax"),
                                      static_maker=None, linear_strain=(-strain, strain),
                                      number_of_frames=EOS_POINTS).make(current)
        jobs.append(eos_flow)
        assign_eos_jobs(eos_flow, job_stages, compute_jobs)

    return BuiltWorkflow(flow=Flow(jobs, name=name), job_stages=job_stages, compute_jobs=compute_jobs,
                         dynamic_filters=dynamic_filters)
