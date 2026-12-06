"""Quantum ESPRESSO adapter: stages, checks and resource estimation (next.md C5).

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (ecutwfc/ref)^basis_exponent x (k-points/ref) x spin x method
                x number of pw.x calculations in the stage

Property engines run all their pw.x calculations in one job (one stage = one job), so a stage's cost is the
cost of one SCF of its cell times the calculations it performs (``calculations_per_stage``).
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_LABELS,
    RESULT_SOURCES,
    StagedAdapter,
    kpoint_count,
)

STAGE_LABELS = {
    "relax": "Geometry and cell optimization",
    "static": COMMON_STAGE_LABELS["static"],
    "nscf_line": COMMON_STAGE_LABELS["nscf_line"],
    "nscf_uniform": COMMON_STAGE_LABELS["nscf_uniform"],
    "eos": "Energy-volume curve (fixed-volume relaxations)",
    "elastic": "Strained cells (stress-strain fit)",
    "energetics": "Isolated atoms and elemental references",
}
STAGE_DEPENDENCIES = {
    "relax": [], "static": ["relax"], "nscf_line": ["static"], "nscf_uniform": ["static"],
    "eos": ["relax"], "elastic": ["relax"], "energetics": ["static"],
}
_ELEC = ("ecutwfc", "ecutrho", "kspacing", "smearing", "degauss", "conv_thr", "spin_polarized")
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "relax_fmax", "relax_steps"),
    "static": _ELEC,
    "nscf_line": (*_ELEC, "band_line_density"),
    "nscf_uniform": (*_ELEC, "dos_kspacing"),
    "eos": (*_ELEC, "relax_fmax", "eos_points", "eos_strain"),
    "elastic": (*_ELEC, "relax_fmax", "elastic_strain"),
    "energetics": (*_ELEC, "relax_fmax", "reference_box"),
}
QE_RESULT_SOURCES = {
    "eos": (("eos",), None),
    "elastic": (("elastic",), None),
    "energetics": (("energetics",), None),
}
RELAX_STEPS_PER_POINT = 4          # typical ionic steps of a fixed-cell relaxation, for the estimate
ELASTIC_DEFORMATIONS = 24          # 6 independent strains x 4 magnitudes
METALLIC_HINT = frozenset({"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"})
MAGNETIC_HINT = frozenset({"Fe", "Co", "Ni", "Mn", "Cr"})


class QeAdapter(StagedAdapter):
    program_id = "qe"
    program_label = "Quantum ESPRESSO"
    workflow_version = "qe-qepy/2"
    stage_labels = STAGE_LABELS
    stage_dependencies = STAGE_DEPENDENCIES
    stage_parameter_keys = STAGE_PARAMETERS
    serial_stages = frozenset()

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.qe.workflow import build_qe_flow
        return build_qe_flow(request, stage_keys, structure, name)

    def result_sources(self):
        return {**{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels}, **QE_RESULT_SOURCES}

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

    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params = request.parameters
        if key == "eos":
            return (int(params.get("eos_points") or 7) + 1) * RELAX_STEPS_PER_POINT
        if key == "elastic":
            return (ELASTIC_DEFORMATIONS + 1) * RELAX_STEPS_PER_POINT
        return 1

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
        if key == "energetics":
            # isolated atoms and reference phases: small cells, Γ point or few k-points, one set per element
            per_element = model["stage_core_hours"]["energetics"] * ratio ** model.get("basis_exponent", 1.0)
            return max(0.05, per_element * len(set(facts.elements)) * float(request.method.get("cost_factor", 1.0))), 1
        base_key = key if key in model["stage_core_hours"] else "static"
        cost = self.scaled_cost(model, base_key, request, kpoints=nk, basis_ratio=ratio,
                                spin=bool(params.get("spin_polarized")))
        return cost * self.calculations_per_stage(key, request), 1
