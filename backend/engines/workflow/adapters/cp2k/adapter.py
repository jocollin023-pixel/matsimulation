"""CP2K adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (CUTOFF/ref)^basis_exponent x (k-points/ref) x method factor
                x number of CP2K calculations in the stage

The atomate2 stages (relax, static, nscf_line, nscf_uniform) are one calculation each; the property engines
(cp2k/*.py) run all their CP2K calculations in one job, so their cost is the cost of one SCF of their cell
times ``calculations_per_stage``. Γ-point supercells count their atoms and a single k-point.
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_LABELS,
    RESULT_SOURCES,
    StagedAdapter,
    kpoints_from_reciprocal_density,
)

STAGE_LABELS = {
    "relax": "Geometry and cell optimization",
    "static": COMMON_STAGE_LABELS["static"],
    "nscf_line": COMMON_STAGE_LABELS["nscf_line"],
    "nscf_uniform": COMMON_STAGE_LABELS["nscf_uniform"],
    "eos": "Energy-volume curve (fixed-volume relaxations)",
    "elastic": "Strained cells (stress-strain fit)",
    "energetics": "Material, isolated atoms and elemental references",
    "pdos": "Projected DOS (Γ-point supercell)",
    "charge": "Density, Hartree potential, ELF and charges",
    "surface": "Slab: surface energy, work function, adsorption",
}
STAGE_DEPENDENCIES = {
    "relax": [], "static": ["relax"], "nscf_line": ["static"], "nscf_uniform": ["static"],
    "eos": ["relax"], "elastic": ["relax"], "energetics": ["relax"], "pdos": ["relax"], "charge": ["relax"],
    "surface": ["relax"],
}
_ELEC = ("cutoff", "rel_cutoff", "eps_scf", "kpoint_density", "smearing")
STAGE_PARAMETERS = {
    "relax": _ELEC,
    "static": _ELEC,
    "nscf_line": ("cutoff", "rel_cutoff", "smearing", "band_line_density"),
    "nscf_uniform": ("cutoff", "rel_cutoff", "smearing", "dos_kpoint_density"),
    "eos": (*_ELEC, "max_force", "eos_points", "eos_strain"),
    "elastic": (*_ELEC, "max_force", "elastic_strain"),
    "energetics": (*_ELEC, "max_force", "reference_box"),
    "pdos": (*_ELEC, "gamma_min_length", "pdos_nlumo"),
    "charge": _ELEC,
    "surface": (*_ELEC, "max_force", "surface_miller", "slab_thickness", "slab_vacuum", "adsorbate",
                "reference_box"),
}
CP2K_RESULT_SOURCES = {
    "eos": (("eos",), None),
    "elastic": (("elastic",), None),
    "energetics": (("energetics",), None),
    "pdos": (("dos", "charges"), None),
    "charge": (("charge_density", "charges", "magnetism"), None),
    "surface": (("surface",), None),
}
METALLIC_HINT = frozenset({"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"})
RELAX_STEPS = 6                    # typical optimizer steps of a fixed-cell relaxation, for the estimate
ELASTIC_DEFORMATIONS = 24          # 6 independent strains x 4 magnitudes
SLAB_SIZE_FACTOR = 4
HYBRID_MIN_WIDTH = 10.0            # Å: Γ-only hybrids need cells at least this wide


def supercell_multiple(facts, min_length: float) -> int:
    """Cells in the diagonal supercell whose widths (2π/|b*ᵢ|) all reach ``min_length``."""
    return math.prod(max(1, math.ceil(min_length * r / (2 * math.pi) - 1e-6)) for r in facts.reciprocal_abc)


class Cp2kAdapter(StagedAdapter):
    program_id = "cp2k"
    program_label = "CP2K"
    workflow_version = "cp2k-atomate2-0.1.7/2"
    stage_labels = STAGE_LABELS
    stage_dependencies = STAGE_DEPENDENCIES
    stage_parameter_keys = STAGE_PARAMETERS

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.cp2k.workflow import build_cp2k_flow
        return build_cp2k_flow(request, stage_keys, structure, name)

    def result_sources(self):
        return {**{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels}, **CP2K_RESULT_SOURCES}

    def extra_checks(self, request, stages, errors, warnings):
        elements = set(request.structure.elements)
        if not request.parameters.get("smearing") and elements and elements <= METALLIC_HINT:
            warnings.append(Issue("parameters.smearing", "The structure contains only metallic elements; "
                                                         "enable smearing for metals."))
        if (request.method.get("program_settings") or {}).get("hybrid"):
            width = min(2 * math.pi / r for r in request.structure.reciprocal_abc)
            if width < HYBRID_MIN_WIDTH:
                warnings.append(Issue("material", f"Hybrid functionals run at the Γ point in CP2K; the cell is only "
                                                  f"{width:.1f} Å wide, so use a supercell at least "
                                                  f"{HYBRID_MIN_WIDTH:g}–12 Å wide for converged results."))

    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params = request.parameters
        if key == "eos":
            return (int(params.get("eos_points") or 7) + 1) * RELAX_STEPS
        if key == "elastic":
            return 1 + ELASTIC_DEFORMATIONS * RELAX_STEPS
        if key == "energetics":
            return 1 + len(set(request.structure.elements)) * (1 + 2 * RELAX_STEPS) / 4     # small cells
        if key == "surface":
            extra = 3 * RELAX_STEPS * 2 if params.get("adsorbate") not in (None, "none") else 0
            return 1 + RELAX_STEPS * 2 + 1 + extra
        return 1

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        density = params["dos_kpoint_density"] if key == "nscf_uniform" else params["kpoint_density"]
        if key == "nscf_line":
            nk = max(1, round(params["band_line_density"] * sum(facts.reciprocal_abc) * 1.5))
        else:
            nk = kpoints_from_reciprocal_density(facts.volume, density)
        sites = None
        if key == "pdos":
            multiple = supercell_multiple(facts, float(params.get("gamma_min_length") or 12))
            sites, nk = facts.n_sites * multiple, 1
        elif key == "surface":
            sites, nk = facts.n_sites * SLAB_SIZE_FACTOR, max(1, round(nk / SLAB_SIZE_FACTOR))
        if (request.method.get("program_settings") or {}).get("hybrid"):
            nk = 1
        ratio = params["cutoff"] / model["reference_cutoff"]
        base_key = key if key in model["stage_core_hours"] else "static"
        cost = self.scaled_cost(model, base_key, request, sites=sites, kpoints=nk, basis_ratio=ratio)
        return cost * self.calculations_per_stage(key, request), 1
