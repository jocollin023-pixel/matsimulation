"""VASP adapter: request checks and resource estimation (Phase 2).

The estimate is a transparent heuristic, not a benchmark. Each stage's
core-hours are calculated as::

    base(stage) x (atoms / ref_atoms)^size_exponent x (ENCUT / ref_ENCUT)^encut_exponent
      x (k-points / ref_k-points) x spin factor x method cost factor

All coefficients live in the program's ``estimation_model`` (MongoDB), so
administrators can calibrate them against real accounting data.
"""

from __future__ import annotations

import math

from workflow_engine.adapters.base import (
    CalculationRequest,
    ClusterLimits,
    Estimate,
    Issue,
    ProgramAdapter,
    StageEstimate,
    round_walltime,
)

STAGE_LABELS = {
    "relax": "Geometry optimization",
    "static": "Static SCF",
    "nscf_line": "Non-SCF band structure (line mode)",
    "nscf_uniform": "Non-SCF uniform mesh (DOS)",
    "phonon_displacement": "Phonon displaced supercells",
    "phonon_analysis": "Phonon post-processing",
}
STAGE_DEPENDENCIES = {
    "relax": [],
    "static": ["relax"],
    "nscf_line": ["static"],
    "nscf_uniform": ["static"],
    "phonon_displacement": ["relax"],
    "phonon_analysis": ["phonon_displacement"],
}
STAGE_ORDER = list(STAGE_LABELS)

MAGNETIC_ELEMENTS = frozenset({"V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Mo", "Ru", "Rh", "Gd", "Tb", "Dy",
                               "Ho", "Er", "Tm", "Nd", "Sm", "Eu", "Ce", "Pr", "U", "Np", "Pu"})
FORCE_STAGES = {"relax", "phonon_displacement"}
HYBRID_WARN_SITES = 40
PHONON_WARN_SUPERCELL_SITES = 400


def kpoint_count(reciprocal_abc: tuple[float, ...], spacing: float) -> int:
    """VASP KSPACING rule: N_i = max(1, ceil(|b_i| / KSPACING))."""
    return math.prod(max(1, math.ceil(b / spacing)) for b in reciprocal_abc)


def phonon_supercell(abc: tuple[float, ...], min_length: float) -> tuple[int, int, int]:
    return tuple(max(1, math.ceil(min_length / a)) for a in abc)  # type: ignore[return-value]


def displacements_per_site(spacegroup_number: int) -> int:
    """Symmetry-reduced displacement directions (rough): cubic 1, tetragonal..hexagonal 2, lower 3."""
    if spacegroup_number >= 195:
        return 1
    if spacegroup_number >= 75:
        return 2
    return 3


STAGE_PARAMETERS = {
    "relax": ("encut", "kspacing", "ediff", "ediffg", "ismear", "sigma", "ispin"),
    "static": ("encut", "kspacing", "ediff", "ismear", "sigma", "ispin"),
    "nscf_line": ("encut", "ediff", "ismear", "sigma", "ispin", "band_line_density"),
    "nscf_uniform": ("encut", "ediff", "ismear", "sigma", "ispin", "dos_kspacing"),
    "phonon_displacement": ("encut", "kspacing", "ediff", "ismear", "sigma", "ispin", "phonon_min_length",
                            "phonon_displacement"),
    "phonon_analysis": ("phonon_min_length", "phonon_displacement"),
}


class VaspAdapter(ProgramAdapter):
    program_id = "vasp"
    workflow_version = "vasp-atomate2-0.1.7/1"

    def stage_parameters(self, stage_key, parameters):
        return {k: parameters.get(k) for k in STAGE_PARAMETERS.get(stage_key, ())}

    def build_workflow(self, request, stage_keys, structure, name):
        from workflow_engine.adapters.vasp.workflow import build_vasp_flow
        return build_vasp_flow(request, stage_keys, structure, name)

    def stage_for_job_name(self, job_name):
        from workflow_engine.adapters.vasp.workflow import stage_for_job_name
        return stage_for_job_name(job_name)

    # --- planning helpers ----------------------------------------------------
    def required_stages(self, request: CalculationRequest) -> dict[str, list[str]]:
        """Stage key -> requesting properties. Shared stages appear once (webapp.md 6.2)."""
        stages: dict[str, list[str]] = {}
        relax_first = bool(request.parameters.get("relax_first", True))
        for prop in request.properties:
            pid = prop["property_id"]
            keys = list(prop["stages"])
            if prop.get("relaxation") == "always" or (prop.get("relaxation") == "optional" and relax_first):
                keys = ["relax", *keys]
            for key in keys:
                stages.setdefault(key, []).append(pid)
        # Keep only dependencies that are actually part of this plan.
        return {k: stages[k] for k in STAGE_ORDER if k in stages}

    # --- checks --------------------------------------------------------------
    def check_request(self, request: CalculationRequest, limits: ClusterLimits) -> tuple[list[Issue], list[Issue]]:
        errors: list[Issue] = []
        warnings: list[Issue] = []
        params = request.parameters
        facts = request.structure
        max_sites = (request.program.get("resource_constraints") or {}).get("max_sites")
        if max_sites and facts.n_sites > max_sites:
            errors.append(Issue("material", f"The structure has {facts.n_sites} atoms; VASP calculations on this "
                                            f"platform are limited to {max_sites}."))

        stages = self.required_stages(request)
        if params.get("ismear") == -5 and FORCE_STAGES & set(stages):
            warnings.append(Issue("parameters.ismear", "The tetrahedron method (ISMEAR = -5) gives inaccurate forces; "
                                                       "Gaussian smearing is recommended for relaxations and phonons."))
        if params.get("ispin") == 1 and MAGNETIC_ELEMENTS & set(facts.elements):
            warnings.append(Issue("parameters.ispin", "The structure contains elements that are often magnetic; "
                                                      "consider a spin-polarized calculation."))
        if request.method.get("category") == "hybrid" and facts.n_sites > HYBRID_WARN_SITES:
            warnings.append(Issue("method", f"Hybrid functionals on {facts.n_sites} atoms are very expensive."))
        if "phonon_displacement" in stages:
            sc = phonon_supercell(facts.abc, params["phonon_min_length"])
            sc_sites = facts.n_sites * math.prod(sc)
            if sc_sites > PHONON_WARN_SUPERCELL_SITES:
                warnings.append(Issue("parameters.phonon_min_length",
                                      f"The phonon supercell ({sc[0]}x{sc[1]}x{sc[2]}) has {sc_sites} atoms; "
                                      "this will be expensive."))
        if not errors:
            for stage in self.estimate(request, limits).stages:
                if stage.walltime_hours_per_job > limits.max_walltime_hours:
                    errors.append(Issue("parameters", f"{stage.label} needs about {stage.walltime_hours_per_job:g} h "
                                                      f"per job, above the {limits.max_walltime_hours:g} h limit. "
                                                      "Use looser settings or a smaller structure."))
        return errors, warnings

    # --- estimation ----------------------------------------------------------
    def _stage_core_hours(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        """(core-hours per job, number of jobs) for one stage."""
        model = request.program["estimation_model"]
        params = request.parameters
        facts = request.structure
        base = model["stage_core_hours"][key]
        sites = facts.n_sites
        reciprocal = facts.reciprocal_abc
        jobs = 1

        if key == "phonon_analysis":
            return base, 1
        if key == "phonon_displacement":
            sc = phonon_supercell(facts.abc, params["phonon_min_length"])
            sites = facts.n_sites * math.prod(sc)
            reciprocal = tuple(b / m for b, m in zip(facts.reciprocal_abc, sc))
            jobs = facts.n_inequivalent_sites * displacements_per_site(facts.spacegroup_number)

        if key == "nscf_uniform":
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

    def _resources(self, core_hours: float, limits: ClusterLimits, safety: float) -> tuple[int, float]:
        nodes = 1
        hours = core_hours / limits.cores_per_node * safety
        if hours > limits.single_node_walltime_hours and limits.max_nodes > 1:
            nodes = min(limits.max_nodes, math.ceil(hours / limits.single_node_walltime_hours))
            hours = core_hours / (nodes * limits.cores_per_node) * safety
        return nodes, round_walltime(hours)

    def estimate(self, request: CalculationRequest, limits: ClusterLimits) -> Estimate:
        model = request.program["estimation_model"]
        safety = model.get("walltime_safety_factor", 1.5)
        planned = self.required_stages(request)
        stages: list[StageEstimate] = []
        for key, props in planned.items():
            per_job, jobs = self._stage_core_hours(key, request)
            if key == "phonon_analysis":
                nodes, cores, wall = 1, 1, round_walltime(per_job * safety)
            else:
                nodes, wall = self._resources(per_job, limits, safety)
                cores = nodes * limits.cores_per_node
            stages.append(StageEstimate(
                key=key, label=STAGE_LABELS[key], properties=props,
                depends_on=[d for d in STAGE_DEPENDENCIES[key] if d in planned],
                jobs=jobs, core_hours_per_job=round(per_job, 3), nodes=nodes, cores=cores,
                walltime_hours_per_job=wall,
            ))

        # Runtime = longest dependency path; parallel jobs run in waves.
        finish: dict[str, float] = {}
        for s in stages:
            waves = math.ceil(s.jobs / max(1, limits.max_concurrent_jobs))
            start = max((finish[d] for d in s.depends_on), default=0.0)
            finish[s.key] = start + waves * s.walltime_hours_per_job / model.get("walltime_safety_factor", 1.5)
        total = sum(s.core_hours for s in stages)
        rate = float((request.program.get("pricing") or {}).get("credits_per_core_hour", 0.0))
        base_credits = sum(float((p.get("pricing") or {}).get("base_credits", 0.0)) for p in request.properties)
        notes = ["Estimates are approximate and exclude queue waiting time.",
                 "Shared stages are counted once."] if len(request.properties) > 1 else \
                ["Estimates are approximate and exclude queue waiting time."]
        return Estimate(stages=stages, total_core_hours=total, estimated_runtime_hours=max(finish.values()),
                        credits=base_credits + rate * total, notes=notes)
