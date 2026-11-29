"""Build atomate2 CP2K flows from planned stages (verified against atomate2 0.1.7).

| stage        | atomate2                                                          |
|--------------|-------------------------------------------------------------------|
| relax        | ``CellOptMaker`` (CELL_OPT: positions and lattice)                |
| static       | ``StaticMaker`` on the relaxed structure (``prev_dir`` = relax)   |
| nscf_line    | ``NonSCFMaker(mode="line")`` from the static run                  |
| nscf_uniform | ``NonSCFMaker(mode="uniform")`` from the static run               |

Only the keys below reach the CP2K input (``DftSet`` arguments); users cannot
inject arbitrary sections.
"""

from __future__ import annotations

import warnings

from backend.engines.workflow.adapters.base import BuiltWorkflow, CalculationRequest

ALLOWED_METHOD_KEYS = {"xc_functionals"}


def input_settings(params: dict, method: dict) -> dict:
    settings = {
        "cutoff": params["cutoff"],
        "rel_cutoff": params["rel_cutoff"],
        "eps_scf": params["eps_scf"],
        "smearing": bool(params.get("smearing", False)),
    }
    settings.update({k: v for k, v in (method.get("program_settings") or {}).items() if k in ALLOWED_METHOD_KEYS})
    return settings


def build_cp2k_flow(request: CalculationRequest, stage_keys: list[str], structure, name: str) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.cp2k.jobs.core import CellOptMaker, NonSCFMaker, StaticMaker
        from atomate2.cp2k.sets.core import CellOptSetGenerator, NonSCFSetGenerator, StaticSetGenerator
        from jobflow import Flow

    params, method = request.parameters, request.method
    stages = set(stage_keys)
    settings = input_settings(params, method)
    kpoints = {"reciprocal_density": params["kpoint_density"]}
    jobs, job_stages, compute_jobs = [], {}, {}

    def add(job, stage: str):
        job.name = stage
        jobs.append(job)
        job_stages[job.uuid] = stage
        compute_jobs.setdefault(stage, []).append(job)
        return job

    current, prev_dir = structure, None
    if "relax" in stages:
        relax = add(CellOptMaker(input_set_generator=CellOptSetGenerator(
            user_input_settings=settings, user_kpoints_settings=kpoints)).make(structure), "relax")
        current, prev_dir = relax.output.structure, relax.output.dir_name

    static = None
    if "static" in stages:
        static = add(StaticMaker(input_set_generator=StaticSetGenerator(
            user_input_settings=settings, user_kpoints_settings=kpoints)).make(current, prev_dir=prev_dir), "static")

    if "nscf_line" in stages:
        maker = NonSCFMaker(input_set_generator=NonSCFSetGenerator(
            mode="line", line_density=params["band_line_density"], user_input_settings=settings))
        add(maker.make(static.output.structure, prev_dir=static.output.dir_name, mode="line"), "nscf_line")

    if "nscf_uniform" in stages:
        maker = NonSCFMaker(input_set_generator=NonSCFSetGenerator(
            mode="uniform", reciprocal_density=params["dos_kpoint_density"], user_input_settings=settings))
        add(maker.make(static.output.structure, prev_dir=static.output.dir_name, mode="uniform"), "nscf_uniform")

    return BuiltWorkflow(flow=Flow(jobs, name=name), job_stages=job_stages, compute_jobs=compute_jobs)
