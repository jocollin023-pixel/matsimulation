"""ABINIT adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (ecut/ref)^basis_exponent x (k-points/ref) x spin x method factor

where k-points = kppa / atoms (k-points per reciprocal atom).
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import COMMON_STAGE_LABELS, MAGNETIC_ELEMENTS, StagedAdapter

STAGE_LABELS = {k: COMMON_STAGE_LABELS[k] for k in ("relax", "static", "nscf_line", "nscf_uniform")}
_ELEC = ("ecut", "kppa", "spin_mode", "smearing")
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "tolmxf"),
    "static": _ELEC,
    "nscf_line": ("ecut", "spin_mode", "smearing", "band_ndivsm"),
    "nscf_uniform": ("ecut", "spin_mode", "smearing", "dos_kppa"),
}


class AbinitAdapter(StagedAdapter):
    program_id = "abinit"
    program_label = "ABINIT"
    workflow_version = "abinit-atomate2-0.1.7/1"
    stage_labels = STAGE_LABELS
    stage_parameter_keys = STAGE_PARAMETERS

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.abinit.workflow import build_abinit_flow
        return build_abinit_flow(request, stage_keys, structure, name)

    def extra_checks(self, request, stages, errors, warnings):
        if request.parameters.get("spin_mode") == "unpolarized" and \
                MAGNETIC_ELEMENTS & set(request.structure.elements):
            warnings.append(Issue("parameters.spin_mode", "The structure contains elements that are often magnetic; "
                                                          "consider a spin-polarized calculation."))

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        if key == "nscf_line":
            nk = max(1, round(params["band_ndivsm"] * 8))
        else:
            kppa = params["dos_kppa"] if key == "nscf_uniform" else params["kppa"]
            nk = max(1, round(kppa / facts.n_sites))
        return self.scaled_cost(model, key, request, kpoints=nk, basis_ratio=params["ecut"] / model["reference_ecut"],
                                spin=params.get("spin_mode") == "polarized"), 1
