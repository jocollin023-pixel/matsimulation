"""ML force field adapter: stages, checks and resource estimation.

Every stage runs as one process. Core-hours per job::

    base(stage) x (atoms/ref)^size_exponent        (phonon supercells use the supercell size)
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.base import CalculationRequest
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_LABELS,
    StagedAdapter,
    elastic_deformations,
    phonon_jobs,
    phonon_supercell,
)

EOS_POINTS = 6
STAGE_LABELS = {
    k: COMMON_STAGE_LABELS[k]
    for k in (
        "relax",
        "static",
        "phonon_displacement",
        "phonon_analysis",
        "elastic_deformation",
        "elastic_analysis",
        "eos_deformation",
        "eos_analysis",
    )
}
_RELAX = ("relax_fmax", "relax_steps")
STAGE_PARAMETERS = {
    "relax": _RELAX,
    "static": (),
    "phonon_displacement": ("phonon_min_length", "phonon_displacement"),
    "phonon_analysis": ("phonon_min_length", "phonon_displacement"),
    "elastic_deformation": _RELAX,
    "elastic_analysis": (),
    "eos_deformation": (*_RELAX, "eos_max_strain"),
    "eos_analysis": ("eos_max_strain",),
}


class ForceFieldAdapter(StagedAdapter):
    program_id = "forcefields"
    program_label = "ML force field"
    workflow_version = "forcefields-atomate2-0.1.7/1"
    stage_labels = STAGE_LABELS
    stage_parameter_keys = STAGE_PARAMETERS
    job_name_rules = (
        ("generate_frequencies_eigenvectors", "phonon_analysis"),
        ("phonon", "phonon_displacement"),
        ("fit_elastic_tensor", "elastic_analysis"),
        ("elastic", "elastic_deformation"),
        ("postprocess", "eos_analysis"),
        ("eos", "eos_deformation"),
    )

    def is_serial(self, key, request):
        return True

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.forcefields.workflow import (
            build_forcefield_flow,
        )

        return build_forcefield_flow(request, stage_keys, structure, name)

    def extra_checks(self, request, stages, errors, warnings):
        self.phonon_size_warning(request, stages, warnings)

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        sites, jobs = facts.n_sites, 1
        if key == "phonon_displacement":
            sites = facts.n_sites * math.prod(
                phonon_supercell(facts.abc, params["phonon_min_length"])
            )
            jobs = phonon_jobs(facts)
        elif key == "elastic_deformation":
            jobs = elastic_deformations(facts.spacegroup_number)
        elif key == "eos_deformation":
            jobs = EOS_POINTS
        return self.scaled_cost(model, key, request, sites=sites), jobs
