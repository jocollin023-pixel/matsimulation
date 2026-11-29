"""Build atomate2 FHI-aims flows from planned stages (verified against atomate2 0.1.7).

| stage               | atomate2                                                          |
|---------------------|-------------------------------------------------------------------|
| relax               | ``RelaxMaker.full_relaxation`` (positions and lattice)            |
| static              | ``StaticMaker`` on the relaxed structure                          |
| bands               | ``BandStructureMaker`` (SCF with band output along the k-path)    |
| phonon_displacement | ``PhononMaker`` displaced supercells (runtime jobs)               |
| phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job       |
| elastic_deformation | ``ElasticMaker`` strained fixed-cell relaxations (runtime jobs)   |
| elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job                     |
| eos_deformation     | ``AimsEosMaker`` fixed-cell relaxations at six volumes            |
| eos_analysis        | ``AimsEosMaker``'s post-processing                                |

The species defaults level (light/intermediate/tight) is passed as the relative
``species_dir``; the root comes from ``AIMS_SPECIES_DIR`` on the HPC. atomate2's
own initial relaxations are disabled because the relax stage is shared.
"""

from __future__ import annotations

import warnings

from backend.engines.workflow.adapters.base import BuiltWorkflow, CalculationRequest

ALLOWED_METHOD_KEYS = {"xc"}
RELATIVISTIC = "atomic_zora scalar"
PHONON_DISPLACEMENT_JOB = "phonon static aims"
ELASTIC_DEFORMATION_JOB = "elastic relax"
EOS_POINTS = 6


def user_params(params: dict, method: dict, **extra) -> dict:
    settings = {
        "species_dir": params["basis"],
        "relativistic": RELATIVISTIC,
        "sc_accuracy_rho": params["sc_accuracy_rho"],
        "spin": params["spin"],
    }
    settings.update({k: v for k, v in (method.get("program_settings") or {}).items() if k in ALLOWED_METHOD_KEYS})
    settings.update(extra)
    return settings


def build_aims_flow(request: CalculationRequest, stage_keys: list[str], structure, name: str) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.aims.jobs.core import BandStructureMaker, RelaxMaker, StaticMaker
        from jobflow import Flow
        from pymatgen.io.aims.sets.bs import BandStructureSetGenerator
        from pymatgen.io.aims.sets.core import RelaxSetGenerator, StaticSetGenerator

    params, method = request.parameters, request.method
    stages = set(stage_keys)
    kpoints = {"density": params["k_density"], "even": True}
    jobs, job_stages, compute_jobs, dynamic_filters = [], {}, {}, {}

    def add(job, stage: str):
        job.name = stage
        jobs.append(job)
        job_stages[job.uuid] = stage
        compute_jobs.setdefault(stage, []).append(job)
        return job

    def fixed_cell_relax(job_name: str):
        return RelaxMaker(name=job_name, input_set_generator=RelaxSetGenerator(
            relax_cell=False, max_force=params["relax_max_force"],
            user_params=user_params(params, method, compute_analytical_stress=True), user_kpoints_settings=kpoints))

    current, prev_dir = structure, None
    if "relax" in stages:
        relax = add(RelaxMaker(input_set_generator=RelaxSetGenerator(
            relax_cell=True, max_force=params["relax_max_force"], user_params=user_params(params, method),
            user_kpoints_settings=kpoints)).make(structure), "relax")
        current, prev_dir = relax.output.structure, relax.output.dir_name

    if "static" in stages:
        add(StaticMaker(input_set_generator=StaticSetGenerator(
            user_params=user_params(params, method), user_kpoints_settings=kpoints)).make(current, prev_dir=prev_dir),
            "static")

    if "bands" in stages:
        add(BandStructureMaker(input_set_generator=BandStructureSetGenerator(
            user_params=user_params(params, method), user_kpoints_settings=kpoints,
            k_point_density=params["band_density"])).make(current, prev_dir=prev_dir), "bands")

    if "phonon_displacement" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.aims.flows.phonons import PhononMaker
            from atomate2.aims.jobs.phonons import PhononDisplacementMaker
        displacement_maker = PhononDisplacementMaker(input_set_generator=StaticSetGenerator(
            user_params=user_params(params, method, compute_forces=True), user_kpoints_settings=kpoints))
        phonon_flow = PhononMaker(
            min_length=params["phonon_min_length"], displacement=params["phonon_displacement"],
            bulk_relax_maker=None, static_energy_maker=None, born_maker=None,
            phonon_displacement_maker=displacement_maker,
        ).make(current, prev_dir=prev_dir)
        jobs.append(phonon_flow)
        for job in phonon_flow.jobs:
            job_stages[job.uuid] = ("phonon_analysis" if job.name == "generate_frequencies_eigenvectors"
                                    else "phonon_displacement")
        dynamic_filters["phonon_displacement"] = PHONON_DISPLACEMENT_JOB

    if "elastic_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.aims.flows.elastic import ElasticMaker
        elastic_flow = ElasticMaker(bulk_relax_maker=None,
                                    elastic_relax_maker=fixed_cell_relax(ELASTIC_DEFORMATION_JOB),
                                    ).make(current, prev_dir=prev_dir)
        jobs.append(elastic_flow)
        for job in elastic_flow.jobs:
            job_stages[job.uuid] = ("elastic_analysis" if job.name == "fit_elastic_tensor"
                                    else "elastic_deformation")
        dynamic_filters["elastic_deformation"] = ELASTIC_DEFORMATION_JOB

    if "eos_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.aims.flows.eos import AimsEosMaker

            from backend.engines.workflow.adapters.vasp.workflow import assign_eos_jobs
        strain = params.get("eos_max_strain", 0.05)
        eos_flow = AimsEosMaker(initial_relax_maker=None, eos_relax_maker=fixed_cell_relax("eos relax"),
                                static_maker=None, linear_strain=(-strain, strain), number_of_frames=EOS_POINTS,
                                ).make(current, prev_dir=prev_dir)
        jobs.append(eos_flow)
        assign_eos_jobs(eos_flow, job_stages, compute_jobs)

    return BuiltWorkflow(flow=Flow(jobs, name=name), job_stages=job_stages, compute_jobs=compute_jobs,
                         dynamic_filters=dynamic_filters)

