"""Shared implementation for stage-based program adapters (webapp.md 6.2, 6.3).

A program adapter describes its calculation *stages* (relax, static, non-SCF, phonon
displacements, ...), how they depend on each other, which parameters influence each
one, and what one job of each stage costs. Planning, checks and estimation are then
the same for every program:

* ``required_stages`` collects the stages of all requested properties, adds the
  relaxation when a property needs it, and keeps each shared stage once.
* ``estimate`` sizes each stage (nodes, walltime) from its core-hours and computes
  the runtime along the longest dependency path, with parallel jobs in waves.
* ``check_request`` applies the site limit and the walltime limit; adapters add
  program-specific warnings in ``extra_checks``.

Each program implements ``stage_cost`` (core-hours per job and number of jobs) from
its own ``estimation_model`` in the catalog, so administrators can calibrate it.
"""

from __future__ import annotations

import math
from typing import Any

from backend.engines.workflow.adapters.base import (
    CalculationRequest,
    ClusterLimits,
    Estimate,
    Issue,
    ProgramAdapter,
    StageEstimate,
    StructureFacts,
    round_walltime,
)

MAGNETIC_ELEMENTS = frozenset(
    {
        "V",
        "Cr",
        "Mn",
        "Fe",
        "Co",
        "Ni",
        "Cu",
        "Mo",
        "Ru",
        "Rh",
        "Gd",
        "Tb",
        "Dy",
        "Ho",
        "Er",
        "Tm",
        "Nd",
        "Sm",
        "Eu",
        "Ce",
        "Pr",
        "U",
        "Np",
        "Pu",
    }
)
PHONON_WARN_SUPERCELL_SITES = 400

# Stages shared by several programs: label and default dependencies.
COMMON_STAGE_LABELS = {
    "relax": "Geometry optimization",
    "static": "Static SCF",
    "nscf_line": "Non-SCF band structure (line mode)",
    "nscf_uniform": "Non-SCF uniform mesh (DOS)",
    "phonon_displacement": "Phonon displaced supercells",
    "phonon_analysis": "Phonon post-processing",
    "elastic_deformation": "Elastic deformations",
    "elastic_analysis": "Elastic tensor fit",
    "eos_deformation": "Equation-of-state volumes",
    "eos_analysis": "Equation-of-state fit",
}
COMMON_STAGE_DEPENDENCIES = {
    "relax": [],
    "static": ["relax"],
    "nscf_line": ["static"],
    "nscf_uniform": ["static"],
    "phonon_displacement": ["relax"],
    "phonon_analysis": ["phonon_displacement"],
    "elastic_deformation": ["relax"],
    "elastic_analysis": ["elastic_deformation"],
    "eos_deformation": ["relax"],
    "eos_analysis": ["eos_deformation"],
}
ANALYSIS_STAGES = frozenset({"phonon_analysis", "elastic_analysis", "eos_analysis"})

# Which normalized results a completed stage provides (webapp.md 4.4, 4.5), and how to
# pick the job whose output holds them: a name fragment (analysis jobs), or None for the
# stage's own job.
RESULT_SOURCES: dict[str, tuple[tuple[str, ...], str | None]] = {
    "relax": (("summary", "convergence", "structure_analysis"), None),
    "static": (("summary", "structure_analysis"), None),
    "bands": (("summary", "band_structure", "band_analysis"), None),
    "nscf_line": (("band_structure", "band_analysis"), None),
    "nscf_uniform": (("dos",), None),
    "nscf_optics": (("optics",), None),
    "dielectric": (("dielectric",), None),
    "phonon_analysis": (("phonons",), "generate_frequencies_eigenvectors"),
    "elastic_analysis": (("elastic",), "fit_elastic_tensor"),
    "eos_analysis": (("eos",), "postprocess"),
}


# --- structure-based counting helpers (no pymatgen needed) ---------------------


def kpoint_count(reciprocal_abc: tuple[float, ...], spacing: float) -> int:
    """VASP KSPACING rule: N_i = max(1, ceil(|b_i| / KSPACING))."""
    return math.prod(max(1, math.ceil(b / spacing)) for b in reciprocal_abc)


def kpoints_from_density(
    reciprocal_abc: tuple[float, ...], density: float, even: bool = False
) -> int:
    """Grid from a linear density in k-points per Å⁻¹ (ASE / FHI-aims ``k_grid``
    density, |b_i| including 2π): N_i = ceil(density·|b_i|)."""
    counts = []
    for b in reciprocal_abc:
        n = max(1, math.ceil(density * b))
        if even and n % 2:
            n += 1
        counts.append(n)
    return math.prod(counts)


def kpoints_from_reciprocal_density(volume: float, density: float) -> int:
    """pymatgen ``reciprocal_density`` (k-points per Å⁻³ of reciprocal volume): N ≈
    density·(2π)³/V."""
    return max(1, round(density * (2 * math.pi) ** 3 / volume))


def phonon_supercell(abc: tuple[float, ...], min_length: float) -> tuple[int, int, int]:
    return tuple(max(1, math.ceil(min_length / a)) for a in abc)  # type: ignore[return-value]


def displacements_per_site(spacegroup_number: int) -> int:
    """Symmetry-reduced displacement directions (rough): cubic 1,
    tetragonal..hexagonal 2, lower 3."""
    if spacegroup_number >= 195:
        return 1
    if spacegroup_number >= 75:
        return 2
    return 3


def phonon_jobs(facts: StructureFacts) -> int:
    return facts.n_inequivalent_sites * displacements_per_site(facts.spacegroup_number)


def elastic_deformations(spacegroup_number: int) -> int:
    """Strained structures after symmetry reduction (rough; atomate2 starts from 24 =
    6 strains x 4 sizes)."""
    if spacegroup_number >= 195:
        return 8
    if spacegroup_number >= 75:
        return 12
    if spacegroup_number >= 16:
        return 16
    return 24


MEASURED_SAFETY = (
    1.25  # on top of the upper measured estimate: Slurm kills jobs at the limit
)


class StagedAdapter(ProgramAdapter):
    """Generic planning, checks and estimation; subclasses define stages and costs."""

    program_label: str = ""
    stage_labels: dict[str, str] = COMMON_STAGE_LABELS
    stage_dependencies: dict[str, list[str]] = COMMON_STAGE_DEPENDENCIES
    stage_parameter_keys: dict[str, tuple[str, ...]] = {}
    serial_stages: frozenset[str] = (
        ANALYSIS_STAGES  # single process (post-processing, ML models)
    )
    # (lower-case substring, stage) for runtime jobs
    job_name_rules: tuple[tuple[str, str], ...] = ()

    # --- interface -------------------------------------------------------------
    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        """(core-hours per job, number of jobs) for one stage."""
        raise NotImplementedError

    def extra_checks(
        self,
        request: CalculationRequest,
        stages: dict[str, list[str]],
        errors: list[Issue],
        warnings: list[Issue],
    ) -> None:
        """Program-specific checks (append to ``errors`` / ``warnings``)."""

    # --- planning ----------------------------------------------------------------
    @property
    def stage_order(self) -> list[str]:
        return list(self.stage_labels)

    def stage_parameters(
        self, stage_key: str, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            k: parameters.get(k) for k in self.stage_parameter_keys.get(stage_key, ())
        }

    def required_stages(self, request: CalculationRequest) -> dict[str, list[str]]:
        """Stage key -> requesting properties. Shared stages appear once (webapp.md
        6.2); stages reused from an earlier calculation are left out."""
        stages: dict[str, list[str]] = {}
        relax_first = bool(request.parameters.get("relax_first", True))
        for prop in request.properties:
            keys = list(prop["stages"])
            if prop.get("relaxation") == "always" or (
                prop.get("relaxation") == "optional" and relax_first
            ):
                keys = ["relax", *keys]
            for key in keys:
                if key in request.reused_stages:
                    continue  # taken from an earlier calculation
                stages.setdefault(key, []).append(prop["property_id"])
        unknown = set(stages) - set(self.stage_labels)
        if unknown:
            raise ValueError(
                f"{self.program_id}: unknown stages {sorted(unknown)} in the property"
                " catalog."
            )
        return {k: stages[k] for k in self.stage_order if k in stages}

    def result_sources(self) -> dict[str, tuple[tuple[str, ...], str | None]]:
        """Result kinds per stage of this program (only stages the program has)."""
        return {k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels}

    def stage_for_job_name(self, job_name: str) -> str | None:
        """Stage of a job created at runtime (unknown uuid), from its name."""
        name = (job_name or "").lower()
        for needle, stage in self.job_name_rules:
            if needle in name:
                return stage
        first = name.split(" ")[0]
        return first if first in self.stage_labels else None

    # --- checks -------------------------------------------------------------------
    def check_request(
        self, request: CalculationRequest, limits: ClusterLimits
    ) -> tuple[list[Issue], list[Issue]]:
        errors: list[Issue] = []
        warnings: list[Issue] = []
        facts = request.structure
        max_sites = (request.program.get("resource_constraints") or {}).get("max_sites")
        if max_sites and facts.n_sites > max_sites:
            errors.append(
                Issue(
                    "material",
                    f"The structure has {facts.n_sites} atoms; {self.program_label} "
                    f"calculations on this platform are limited to {max_sites}.",
                )
            )
        stages = self.required_stages(request)
        self.extra_checks(request, stages, errors, warnings)
        if not errors:
            for stage in self.estimate(request, limits).stages:
                if stage.walltime_hours_per_job > limits.max_walltime_hours:
                    errors.append(
                        Issue(
                            "parameters",
                            f"{stage.label} needs about"
                            f" {stage.walltime_hours_per_job:g} h per job, above the"
                            f" {limits.max_walltime_hours:g} h limit. Use looser"
                            " settings or a smaller structure.",
                        )
                    )
        return errors, warnings

    def phonon_size_warning(
        self,
        request: CalculationRequest,
        stages: dict[str, list[str]],
        warnings: list[Issue],
        key: str = "phonon_min_length",
    ) -> None:
        if "phonon_displacement" not in stages or key not in request.parameters:
            return
        facts = request.structure
        sc = phonon_supercell(facts.abc, request.parameters[key])
        sc_sites = facts.n_sites * math.prod(sc)
        if sc_sites > PHONON_WARN_SUPERCELL_SITES:
            warnings.append(
                Issue(
                    f"parameters.{key}",
                    f"The phonon supercell ({sc[0]}x{sc[1]}x{sc[2]}) has "
                    f"{sc_sites} atoms; this will be expensive.",
                )
            )

    # --- estimation ---------------------------------------------------------------
    @staticmethod
    def scaled_cost(
        model: dict,
        key: str,
        request: CalculationRequest,
        *,
        sites: int | None = None,
        kpoints: int | None = None,
        basis_ratio: float = 1.0,
        spin: bool = False,
    ) -> float:
        """base(stage) x (atoms/ref)^size_exp x basis_ratio^basis_exp x
        (k-points/ref) x spin x method factor."""
        sites = request.structure.n_sites if sites is None else sites
        factor = (sites / model["reference_sites"]) ** model["size_exponent"]
        factor *= basis_ratio ** model.get("basis_exponent", 1.0)
        if kpoints is not None and model.get("reference_kpoints"):
            factor *= kpoints / model["reference_kpoints"]
        if spin:
            factor *= model.get("spin_polarized_factor", 1.0)
        factor *= float(request.method.get("cost_factor", 1.0))
        return max(0.01, model["stage_core_hours"][key] * factor)

    def _resources(
        self, core_hours: float, limits: ClusterLimits, safety: float
    ) -> tuple[int, float]:
        nodes = 1
        hours = core_hours / limits.cores_per_node * safety
        if hours > limits.single_node_walltime_hours and limits.max_nodes > 1:
            nodes = min(
                limits.max_nodes, math.ceil(hours / limits.single_node_walltime_hours)
            )
            hours = core_hours / (nodes * limits.cores_per_node) * safety
        return nodes, round_walltime(hours)

    def is_serial(self, key: str, request: CalculationRequest) -> bool:
        return key in self.serial_stages

    def estimate(self, request: CalculationRequest, limits: ClusterLimits) -> Estimate:
        """Per-stage resources: measured jobs when there are any (estimation.predict),
        else the catalog's default numbers. Credits use the median prediction; Slurm
        time limits use the upper one.
        """
        from backend.engines.workflow.estimation import predict, stage_features

        model = request.program["estimation_model"]
        safety = model.get("walltime_safety_factor", 1.5)
        planned = self.required_stages(request)
        stages: list[StageEstimate] = []
        runtime: dict[str, float] = {}
        for key, props in planned.items():
            features = stage_features(self, key, request)
            prediction = predict(
                self.program_id, key, request.method.get("method_id"), features
            )
            serial = self.is_serial(key, request)
            if prediction is not None:
                per_job, jobs = prediction.core_hours, self.stage_cost(key, request)[1]
                budget, factor = prediction.core_hours_high, MEASURED_SAFETY
                memory, basis, samples = (
                    prediction.memory_mb_high,
                    prediction.basis,
                    prediction.samples,
                )
            else:
                per_job, jobs = self.stage_cost(key, request)
                budget, factor, memory, basis, samples = (
                    per_job,
                    safety,
                    None,
                    "default",
                    0,
                )
            if serial:
                nodes, cores, wall = 1, 1, round_walltime(budget * factor)
            else:
                nodes, wall = self._resources(budget, limits, factor)
                cores = nodes * limits.cores_per_node
            runtime[key] = per_job / max(1, cores)
            stages.append(
                StageEstimate(
                    key=key,
                    label=self.stage_labels[key],
                    properties=props,
                    depends_on=[
                        d for d in self.stage_dependencies[key] if d in planned
                    ],
                    jobs=jobs,
                    core_hours_per_job=round(per_job, 4),
                    nodes=nodes,
                    cores=cores,
                    walltime_hours_per_job=wall,
                    memory_mb_per_job=round(memory, 0) if memory else None,
                    basis=basis,
                    samples=samples,
                    features=features,
                )
            )

        # Runtime = longest dependency path; parallel jobs run in waves.
        finish: dict[str, float] = {}
        for s in stages:
            waves = math.ceil(s.jobs / max(1, limits.max_concurrent_jobs))
            start = max((finish[d] for d in s.depends_on), default=0.0)
            finish[s.key] = start + waves * runtime[s.key]
        total = sum(s.core_hours for s in stages)
        rate = float(
            (request.program.get("pricing") or {}).get("credits_per_core_hour", 0.0)
        )
        base_credits = sum(
            float((p.get("pricing") or {}).get("base_credits", 0.0))
            for p in request.properties
        )
        notes = ["Estimates exclude queue waiting time."]
        measured = [s for s in stages if s.basis != "default"]
        if measured and len(measured) == len(stages):
            notes.append(
                f"All stages are estimated from {sum(s.samples for s in measured)}"
                " measured jobs."
            )
        elif measured:
            notes.append(
                f"{len(measured)} of {len(stages)} stages are estimated from measured"
                " jobs; the others use the catalog's default numbers until they have"
                " been run once."
            )
        else:
            notes.append(
                "No measured jobs for these stages yet: default numbers from the"
                " catalog are used. Estimates improve automatically as calculations"
                " finish."
            )
        if len(request.properties) > 1:
            notes.append("Shared stages are counted once.")
        return Estimate(
            stages=stages,
            total_core_hours=total,
            estimated_runtime_hours=max(finish.values()),
            credits=base_credits + rate * total,
            notes=notes,
        )


# --- atomate2 flows -------------------------------------------------------------------


def assign_eos_jobs(eos_flow, job_stages: dict, compute_jobs: dict) -> None:
    """EOS volume calculations are compute jobs; strain generation and the fit are
    light helpers."""
    for job in iter_jobs(eos_flow):
        lname = job.name.lower()
        if "postprocess" in lname or "fit" in lname:
            job_stages[job.uuid] = "eos_analysis"
        else:
            job_stages[job.uuid] = "eos_deformation"
            if "relax" in lname or "static" in lname:
                compute_jobs.setdefault("eos_deformation", []).append(job)


def iter_jobs(flow):
    """All jobs of a (nested) flow."""
    for item in flow.jobs:
        if hasattr(item, "jobs"):
            yield from iter_jobs(item)
        else:
            yield item
