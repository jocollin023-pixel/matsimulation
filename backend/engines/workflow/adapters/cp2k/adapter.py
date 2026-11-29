"""CP2K adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (CUTOFF/ref)^basis_exponent x (k-points/ref) x method factor
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import COMMON_STAGE_LABELS, StagedAdapter, kpoints_from_reciprocal_density

STAGE_LABELS = {
    "relax": "Geometry and cell optimization",
    "static": COMMON_STAGE_LABELS["static"],
    "nscf_line": COMMON_STAGE_LABELS["nscf_line"],
    "nscf_uniform": COMMON_STAGE_LABELS["nscf_uniform"],
}
_ELEC = ("cutoff", "rel_cutoff", "eps_scf", "kpoint_density", "smearing")
STAGE_PARAMETERS = {
    "relax": _ELEC,
    "static": _ELEC,
    "nscf_line": ("cutoff", "rel_cutoff", "smearing", "band_line_density"),
    "nscf_uniform": ("cutoff", "rel_cutoff", "smearing", "dos_kpoint_density"),
}
METALLIC_HINT = frozenset({"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"})


class Cp2kAdapter(StagedAdapter):
    program_id = "cp2k"
    program_label = "CP2K"
    workflow_version = "cp2k-atomate2-0.1.7/1"
    stage_labels = STAGE_LABELS
    stage_parameter_keys = STAGE_PARAMETERS

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.cp2k.workflow import build_cp2k_flow
        return build_cp2k_flow(request, stage_keys, structure, name)

    def extra_checks(self, request, stages, errors, warnings):
        elements = set(request.structure.elements)
        if not request.parameters.get("smearing") and elements and elements <= METALLIC_HINT:
            warnings.append(Issue("parameters.smearing", "The structure contains only metallic elements; "
                                                         "enable smearing for metals."))

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        density = params["dos_kpoint_density"] if key == "nscf_uniform" else params["kpoint_density"]
        if key == "nscf_line":
            nk = max(1, round(params["band_line_density"] * sum(facts.reciprocal_abc) * 1.5))
        else:
            nk = kpoints_from_reciprocal_density(facts.volume, density)
        ratio = params["cutoff"] / model["reference_cutoff"]
        return self.scaled_cost(model, key, request, kpoints=nk, basis_ratio=ratio), 1
