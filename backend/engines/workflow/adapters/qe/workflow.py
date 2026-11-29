"""Build the Quantum ESPRESSO flow from planned stages (next.md C5).

| stage         | job                                                             |
|---------------|-----------------------------------------------------------------|
| relax         | ``qe_relax`` (positions and cell)                               |
| static        | ``qe_scf`` on the relaxed (or input) structure                  |
| nscf_line     | ``qe_nscf_bands`` from the static stage's saved charge density  |
| nscf_uniform  | ``qe_nscf_dos`` from the static stage's saved charge density    |

The non-SCF jobs take the SCF job's directory (``dir_name``) and Fermi level as inputs, so
jobflow orders them after it and passes the values at run time.
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import BuiltWorkflow, CalculationRequest
from backend.engines.workflow.adapters.qe.inputs import qe_settings


def build_qe_flow(request: CalculationRequest, stage_keys: list[str], structure, name: str) -> BuiltWorkflow:
    from jobflow import Flow

    from backend.engines.workflow.adapters.qe.jobs import qe_nscf_bands, qe_nscf_dos, qe_relax, qe_scf

    settings = qe_settings(request.parameters, request.method.get("program_settings") or {})
    stages = set(stage_keys)
    jobs, job_stages, compute_jobs = [], {}, {}

    def add(job, stage: str):
        job.name = stage
        jobs.append(job)
        job_stages[job.uuid] = stage
        compute_jobs.setdefault(stage, []).append(job)
        return job

    current = structure.as_dict()
    if "relax" in stages:
        current = add(qe_relax(current, settings), "relax").output["output"]["structure"]
    scf = None
    if "static" in stages or stages & {"nscf_line", "nscf_uniform"}:
        scf = add(qe_scf(current, settings), "static")
        current = scf.output["output"]["structure"]
    if "nscf_line" in stages:
        add(qe_nscf_bands(current, settings, scf.output["dir_name"], scf.output["output"]["efermi"]), "nscf_line")
    if "nscf_uniform" in stages:
        add(qe_nscf_dos(current, settings, scf.output["dir_name"], scf.output["output"]["efermi"]), "nscf_uniform")
    return BuiltWorkflow(flow=Flow(jobs, name=name), job_stages=job_stages, compute_jobs=compute_jobs,
                         dynamic_filters={})
