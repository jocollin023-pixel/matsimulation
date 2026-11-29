"""FHI-aims adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x basis_factor(level) x (k-points/ref) x spin x method factor
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_DEPENDENCIES,
    COMMON_STAGE_LABELS,
    MAGNETIC_ELEMENTS,
    StagedAdapter,
    elastic_deformations,
    kpoints_from_density,
    phonon_jobs,
    phonon_supercell,
)

EOS_POINTS = 6
STAGE_LABELS = {
    "relax": COMMON_STAGE_LABELS["relax"],
    "static": COMMON_STAGE_LABELS["static"],
    "bands": "Band structure (SCF + band output)",
    **{k: COMMON_STAGE_LABELS[k] for k in ("phonon_displacement", "phonon_analysis", "elastic_deformation",
                                           "elastic_analysis", "eos_deformation", "eos_analysis")},
}
STAGE_DEPENDENCIES = {**COMMON_STAGE_DEPENDENCIES, "bands": ["relax"]}
_ELEC = ("basis", "k_density", "sc_accuracy_rho", "spin")
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "relax_max_force"),
    "static": _ELEC,
    "bands": (*_ELEC, "band_density"),
    "phonon_displacement": (*_ELEC, "phonon_min_length", "phonon_displacement"),
    "phonon_analysis": ("phonon_min_length", "phonon_displacement"),
    "elastic_deformation": (*_ELEC, "relax_max_force"),
    "elastic_analysis": (),
    "eos_deformation": (*_ELEC, "relax_max_force", "eos_max_strain"),
    "eos_analysis": ("eos_max_strain",),
}


class AimsAdapter(StagedAdapter):
    program_id = "aims"
    program_label = "FHI-aims"
    workflow_version = "aims-atomate2-0.1.7/1"
    stage_labels = STAGE_LABELS
    stage_dependencies = STAGE_DEPENDENCIES
    stage_parameter_keys = STAGE_PARAMETERS
    job_name_rules = (
        ("generate_frequencies_eigenvectors", "phonon_analysis"),
        ("phonon", "phonon_displacement"),
        ("fit_elastic_tensor", "elastic_analysis"),
        ("elastic", "elastic_deformation"),
        ("postprocess", "eos_analysis"),
        ("eos", "eos_deformation"),
    )

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.aims.workflow import build_aims_flow
        return build_aims_flow(request, stage_keys, structure, name)

    def extra_checks(self, request, stages, errors, warnings):
        if request.parameters.get("spin") == "none" and MAGNETIC_ELEMENTS & set(request.structure.elements):
            warnings.append(Issue("parameters.spin", "The structure contains elements that are often magnetic; "
                                                     "consider a collinear spin calculation."))
        self.phonon_size_warning(request, stages, warnings)

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        if key in ("phonon_analysis", "elastic_analysis", "eos_analysis"):
            return model["stage_core_hours"][key], 1
        sites, reciprocal, jobs = facts.n_sites, facts.reciprocal_abc, 1
        if key == "phonon_displacement":
            sc = phonon_supercell(facts.abc, params["phonon_min_length"])
            sites = facts.n_sites * math.prod(sc)
            reciprocal = tuple(b / m for b, m in zip(facts.reciprocal_abc, sc))
            jobs = phonon_jobs(facts)
        elif key == "elastic_deformation":
            jobs = elastic_deformations(facts.spacegroup_number)
        elif key == "eos_deformation":
            jobs = EOS_POINTS
        nk = kpoints_from_density(reciprocal, params["k_density"], even=True)
        if key == "bands":
            nk += max(1, round(params["band_density"] * sum(reciprocal) * 1.5))
        basis = float(model.get("basis_factors", {}).get(params.get("basis"), 1.0))
        cost = self.scaled_cost(model, key, request, sites=sites, kpoints=nk, basis_ratio=basis,
                                spin=params.get("spin") == "collinear")
        return cost, jobs
