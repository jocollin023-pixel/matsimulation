"""VASP adapter: stages, request checks and resource estimation.

The estimate is a transparent heuristic, not a benchmark. Each stage's
core-hours are calculated as::

    base(stage) x (atoms / ref_atoms)^size_exponent x (ENCUT / ref_ENCUT)^encut_exponent
      x (k-points / ref_k-points) x spin factor x method cost factor

All coefficients live in the program's ``estimation_model`` (MongoDB), so
administrators can calibrate them against real accounting data.
"""

from __future__ import annotations

import math

from backend.workflow_engine.adapters.base import CalculationRequest, Issue
from backend.workflow_engine.adapters.staged import (  # noqa: F401  (re-exported helpers)
    COMMON_STAGE_DEPENDENCIES,
    COMMON_STAGE_LABELS,
    MAGNETIC_ELEMENTS,
    PHONON_WARN_SUPERCELL_SITES,
    StagedAdapter,
    displacements_per_site,
    elastic_deformations,
    kpoint_count,
    phonon_jobs,
    phonon_supercell,
)

STAGE_LABELS = {
    "relax": COMMON_STAGE_LABELS["relax"],
    "static": COMMON_STAGE_LABELS["static"],
    "nscf_line": COMMON_STAGE_LABELS["nscf_line"],
    "nscf_uniform": COMMON_STAGE_LABELS["nscf_uniform"],
    "nscf_optics": "Non-SCF optics (LOPTICS)",
    "dielectric": "Dielectric DFPT (LEPSILON)",
    "phonon_displacement": COMMON_STAGE_LABELS["phonon_displacement"],
    "phonon_analysis": COMMON_STAGE_LABELS["phonon_analysis"],
    "elastic_deformation": COMMON_STAGE_LABELS["elastic_deformation"],
    "elastic_analysis": COMMON_STAGE_LABELS["elastic_analysis"],
    "eos_deformation": COMMON_STAGE_LABELS["eos_deformation"],
    "eos_analysis": COMMON_STAGE_LABELS["eos_analysis"],
}
STAGE_DEPENDENCIES = {**COMMON_STAGE_DEPENDENCIES, "nscf_optics": ["static"], "dielectric": ["relax"]}
STAGE_ORDER = list(STAGE_LABELS)

FORCE_STAGES = {"relax", "phonon_displacement", "elastic_deformation", "eos_deformation", "dielectric"}
HYBRID_WARN_SITES = 40
EOS_POINTS = 6

_ELEC = ("encut", "kspacing", "ediff", "ismear", "sigma", "ispin")
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "ediffg"),
    "static": _ELEC,
    "nscf_line": ("encut", "ediff", "ismear", "sigma", "ispin", "band_line_density"),
    "nscf_uniform": ("encut", "ediff", "ismear", "sigma", "ispin", "dos_kspacing"),
    "nscf_optics": ("encut", "ediff", "ismear", "sigma", "ispin", "dos_kspacing"),
    "dielectric": _ELEC,
    "phonon_displacement": (*_ELEC, "phonon_min_length", "phonon_displacement"),
    "phonon_analysis": ("phonon_min_length", "phonon_displacement"),
    "elastic_deformation": (*_ELEC, "ediffg"),
    "elastic_analysis": (),
    "eos_deformation": (*_ELEC, "ediffg", "eos_max_strain"),
    "eos_analysis": ("eos_max_strain",),
}


class VaspAdapter(StagedAdapter):
    program_id = "vasp"
    program_label = "VASP"
    workflow_version = "vasp-atomate2-0.1.7/2"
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
        from backend.workflow_engine.adapters.vasp.workflow import build_vasp_flow
        return build_vasp_flow(request, stage_keys, structure, name)

    # --- checks --------------------------------------------------------------
    def extra_checks(self, request, stages, errors, warnings):
        params, facts = request.parameters, request.structure
        if params.get("ismear") == -5 and FORCE_STAGES & set(stages):
            warnings.append(Issue("parameters.ismear", "The tetrahedron method (ISMEAR = -5) gives inaccurate forces; "
                                                       "Gaussian smearing is recommended for relaxations and phonons."))
        if params.get("ispin") == 1 and MAGNETIC_ELEMENTS & set(facts.elements):
            warnings.append(Issue("parameters.ispin", "The structure contains elements that are often magnetic; "
                                                      "consider a spin-polarized calculation."))
        if request.method.get("category") == "hybrid" and facts.n_sites > HYBRID_WARN_SITES:
            warnings.append(Issue("method", f"Hybrid functionals on {facts.n_sites} atoms are very expensive."))
        self.phonon_size_warning(request, stages, warnings)

    # --- estimation ----------------------------------------------------------
    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        base = model["stage_core_hours"][key]
        sites, reciprocal, jobs = facts.n_sites, facts.reciprocal_abc, 1

        if key in ("phonon_analysis", "elastic_analysis", "eos_analysis"):
            return base, 1
        if key == "phonon_displacement":
            sc = phonon_supercell(facts.abc, params["phonon_min_length"])
            sites = facts.n_sites * math.prod(sc)
            reciprocal = tuple(b / m for b, m in zip(facts.reciprocal_abc, sc))
            jobs = phonon_jobs(facts)
        elif key == "elastic_deformation":
            jobs = elastic_deformations(facts.spacegroup_number)
        elif key == "eos_deformation":
            jobs = EOS_POINTS

        if key in ("nscf_uniform", "nscf_optics"):
            nk = kpoint_count(reciprocal, params["dos_kspacing"])
        elif key == "nscf_line":
            nk = max(1, round(params["band_line_density"] * sum(reciprocal) * 1.5))
        else:
            nk = kpoint_count(reciprocal, params["kspacing"])

        factor = (
            (sites / model["reference_sites"]) ** model["size_exponent"]
            * (params["encut"] / model["reference_encut"]) ** model["encut_exponent"]
            * (nk / model["reference_kpoints"])
            * (model["spin_polarized_factor"] if params.get("ispin") == 2 else 1.0)
            * float(request.method.get("cost_factor", 1.0))
        )
        return max(0.01, base * factor), jobs
