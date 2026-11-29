"""Quantum ESPRESSO adapter: stages, checks and resource estimation (next.md C5).

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (ecutwfc/ref)^basis_exponent x (k-points/ref) x spin x method
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import COMMON_STAGE_LABELS, StagedAdapter, kpoint_count

STAGE_LABELS = {
    "relax": "Geometry and cell optimization",
    "static": COMMON_STAGE_LABELS["static"],
    "nscf_line": COMMON_STAGE_LABELS["nscf_line"],
    "nscf_uniform": COMMON_STAGE_LABELS["nscf_uniform"],
}
_ELEC = ("ecutwfc", "ecutrho", "kspacing", "smearing", "degauss", "conv_thr", "spin_polarized")
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "relax_fmax", "relax_steps"),
    "static": _ELEC,
    "nscf_line": (*_ELEC, "band_line_density"),
    "nscf_uniform": (*_ELEC, "dos_kspacing"),
}
METALLIC_HINT = frozenset({"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"})
MAGNETIC_HINT = frozenset({"Fe", "Co", "Ni", "Mn", "Cr"})


class QeAdapter(StagedAdapter):
    program_id = "qe"
    program_label = "Quantum ESPRESSO"
    workflow_version = "qe-qepy/1"
    stage_labels = STAGE_LABELS
    stage_parameter_keys = STAGE_PARAMETERS

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.qe.workflow import build_qe_flow
        return build_qe_flow(request, stage_keys, structure, name)

    def extra_checks(self, request, stages, errors, warnings):
        params = request.parameters
        elements = set(request.structure.elements)
        if params.get("ecutrho") and params["ecutrho"] < 4 * params["ecutwfc"]:
            errors.append(Issue("parameters.ecutrho", "The charge-density cutoff must be at least 4 x ecutwfc."))
        if not params.get("smearing") and elements and elements <= METALLIC_HINT:
            warnings.append(Issue("parameters.smearing", "The structure contains only metallic elements; "
                                                         "enable smearing for metals."))
        if elements & MAGNETIC_HINT and not params.get("spin_polarized"):
            warnings.append(Issue("parameters.spin_polarized", "The structure contains magnetic elements; "
                                                               "consider a spin-polarized calculation."))

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        if key == "nscf_uniform":
            nk = kpoint_count(facts.reciprocal_abc, params["dos_kspacing"])
        elif key == "nscf_line":
            nk = max(1, round(params["band_line_density"] * sum(facts.reciprocal_abc) / 6.2832 * 1.5))
        else:
            nk = kpoint_count(facts.reciprocal_abc, params["kspacing"])
        ratio = params["ecutwfc"] / model["reference_cutoff"]
        return self.scaled_cost(model, key, request, kpoints=nk, basis_ratio=ratio,
                                spin=bool(params.get("spin_polarized"))), 1
