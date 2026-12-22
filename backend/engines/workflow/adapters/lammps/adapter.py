"""LAMMPS adapter: stages, checks and resource estimation.

Every stage is one property engine job (lammps/*.py). Core-hours per stage::

    stage_core_hours(stage) + atom_step_seconds x cost_factor(potential) x Σ (atoms x force evaluations) / 3600

where the force evaluations of a stage are counted from its LAMMPS runs:
``minimize_steps`` per minimization, one per finite displacement, the requested steps
for dynamics. Molecular dynamics and Green-Kubo runs use the whole allocation (LAMMPS
with MPI, ``LAMMPS_MPICMD``); every other stage runs as one process.
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.analysis.structures import supercell_multiple
from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_LABELS,
    RESULT_SOURCES,
    StagedAdapter,
    phonon_jobs,
    phonon_supercell,
)

STAGE_LABELS = {
    "relax": COMMON_STAGE_LABELS["relax"],
    "static": "Single point (energy, forces, stress)",
    "eos": "Equation of state (relaxed volumes)",
    "elastic": "Elastic tensor (strained cells)",
    "phonons": "Phonons (finite displacements)",
    "energetics": "Material, free atoms and elemental references",
    "surface": "Slab: surface energy",
    "qha": "Phonons at several volumes (quasi-harmonic)",
    "thermal_conductivity": "Lattice thermal conductivity (Green-Kubo or phonon BTE)",
    "md": "Molecular dynamics (supercell)",
    "defects": "Defect supercells and elemental references",
    "migration": "Nudged elastic band (vacancy hops)",
}
ENGINE_STAGES = tuple(k for k in STAGE_LABELS if k != "relax")
STAGE_DEPENDENCIES = {"relax": [], **{k: ["relax"] for k in ENGINE_STAGES}}
_RELAX = ("relax_fmax", "relax_steps")
STAGE_PARAMETERS = {
    "relax": _RELAX,
    "static": (),
    "eos": (*_RELAX, "eos_points", "eos_strain"),
    "elastic": (*_RELAX, "elastic_strain"),
    "phonons": ("phonon_min_length", "phonon_displacement", "thermal_t_max"),
    "energetics": _RELAX,
    "surface": (*_RELAX, "surface_miller", "slab_thickness", "slab_vacuum"),
    "qha": (
        *_RELAX,
        "phonon_min_length",
        "phonon_displacement",
        "thermal_t_max",
        "qha_points",
        "qha_strain",
    ),
    "thermal_conductivity": (
        "kappa_method",
        "kappa_min_length",
        "kappa_mesh",
        "phonon_displacement",
        "thermal_t_max",
        "gk_steps",
        "gk_correlation_ps",
        "gk_sample",
        "gk_min_length",
        "md_temperature",
        "md_timestep",
    ),
    "md": (
        "md_ensemble",
        "md_temperature",
        "md_pressure",
        "md_steps",
        "md_timestep",
        "md_min_length",
        "md_equilibration",
        "md_dump_every",
    ),
    "defects": (
        *_RELAX,
        "defect_min_length",
        "defect_dopant",
        "defect_max_interstitials",
    ),
    "migration": (*_RELAX, "defect_min_length", "neb_images", "neb_fmax"),
}
LAMMPS_RESULT_SOURCES = {
    "eos": (("eos",), None),
    "elastic": (("elastic",), None),
    "phonons": (("phonons",), None),
    "energetics": (("energetics",), None),
    "surface": (("surface",), None),
    "qha": (("thermal",), None),
    "thermal_conductivity": (("thermal_conductivity",), None),
    "md": (("md",), None),
    "defects": (("defects",), None),
    "migration": (("migration",), None),
}
PARALLEL_STAGES = frozenset({"md", "thermal_conductivity"})
ELASTIC_STRAINS = 24  # 6 independent strains x 4 magnitudes (property_kit)
SLAB_SIZE_FACTOR = 4
GK_EQUILIBRATION = 20000  # lammps.dynamics
GK_FLUX_OVERHEAD = 1.5  # per-atom energies and centroid stresses every step
NEB_FORCE_CALLS = 200  # FIRE steps of a NEB image, upper estimate
BTE_DISPLACEMENTS_PER_ATOM2 = (
    30  # phono3py displacement pairs ≈ this x (atoms of the primitive cell)²
)


def _sites(facts, length: float) -> int:
    return facts.n_sites * supercell_multiple(facts.reciprocal_abc, float(length))


class LammpsAdapter(StagedAdapter):
    program_id = "lammps"
    program_label = "LAMMPS"
    workflow_version = "lammps-engines/1"
    stage_labels = STAGE_LABELS
    stage_dependencies = STAGE_DEPENDENCIES
    stage_parameter_keys = STAGE_PARAMETERS

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.lammps.workflow import build_lammps_flow

        return build_lammps_flow(request, stage_keys, structure, name)

    def result_sources(self):
        return {
            **{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels},
            **LAMMPS_RESULT_SOURCES,
        }

    def is_serial(self, key, request):
        return key not in PARALLEL_STAGES

    def extra_checks(self, request, stages, errors, warnings):
        settings = request.method.get("program_settings") or {}
        covered = set(settings.get("elements") or [])
        elements = set(request.structure.elements)
        dopant = request.parameters.get("defect_dopant")
        if "defects" in stages and dopant not in (None, "", "none"):
            elements.add(dopant)
        missing = sorted(elements - covered) if covered else []
        if missing:
            errors.append(
                Issue(
                    "method",
                    f"The potential {settings.get('potential_file')} has no parameters"
                    f" for {', '.join(missing)}; it covers"
                    f" {', '.join(sorted(covered))}. Choose a potential for every"
                    " element of the material.",
                )
            )
        if (
            settings.get("pair_style") == "eam"
            and len(set(request.structure.elements)) > 1
        ):
            errors.append(
                Issue(
                    "method",
                    "This EAM (funcfl) potential describes a single element; choose an"
                    " alloy potential.",
                )
            )
        self.phonon_size_warning(
            request,
            {"phonon_displacement": []} if "phonons" in stages else {},
            warnings,
        )

    def force_calls(self, key: str, request: CalculationRequest) -> float:
        """Σ atoms x force evaluations of the stage's LAMMPS runs."""
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        n, minimize = facts.n_sites, int(model.get("minimize_steps", 2000))
        if key == "relax":
            return n * minimize * 4  # three box/relax cycles and a final minimization
        if key == "static":
            return n
        if key == "eos":
            return n * minimize * int(params.get("eos_points") or 7)
        if key == "elastic":
            return n * minimize * ELASTIC_STRAINS
        phonon_sites = n * math.prod(
            phonon_supercell(facts.abc, params.get("phonon_min_length") or 15)
        )
        if key == "phonons":
            return phonon_sites * phonon_jobs(facts)
        if key == "qha":
            points = int(params.get("qha_points") or 5)
            return points * (n * minimize * 4 + phonon_sites * phonon_jobs(facts))
        if key == "energetics":
            return n + len(set(facts.elements)) * (4 * minimize * 4 + 1)
        if key == "surface":
            return 2 * n * SLAB_SIZE_FACTOR * minimize
        if key == "thermal_conductivity":
            if params.get("kappa_method") == "bte":
                sites = _sites(facts, params.get("kappa_min_length") or 8)
                return sites * BTE_DISPLACEMENTS_PER_ATOM2 * n**2
            sites = _sites(facts, params.get("gk_min_length") or 30)
            return (
                sites
                * (GK_EQUILIBRATION + int(params.get("gk_steps") or 500000))
                * GK_FLUX_OVERHEAD
            )
        if key == "md":
            return _sites(facts, params.get("md_min_length") or 25) * int(
                params.get("md_steps") or 50000
            )
        sites = _sites(facts, params.get("defect_min_length") or 15)
        if key == "defects":
            defects = (
                2 * len(set(facts.elements))
                + 2
                + int(params.get("defect_max_interstitials") or 1)
            )
            return (
                sites * minimize * (1 + defects)
                + len(set(facts.elements)) * 4 * minimize * 4
            )
        if key == "migration":
            hops = min(2, len(set(facts.elements)))
            images = int(params.get("neb_images") or 5)
            return hops * sites * (2 * minimize + images * NEB_FORCE_CALLS)
        return n

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        seconds = self.force_calls(key, request) * float(model["atom_step_seconds"])
        seconds *= float(request.method.get("cost_factor", 1.0))
        extra = float(model.get("stage_core_hours", {}).get(key, 0.0))
        if (
            key == "thermal_conductivity"
            and request.parameters.get("kappa_method") == "bte"
        ):
            mesh = int(request.parameters.get("kappa_mesh") or 11)
            # phono3py's collision sums
            extra += 0.05 * (mesh / 11) ** 3 * request.structure.n_sites**2
        return (
            max(float(model.get("min_core_hours", 0.01)), seconds / 3600.0 + extra),
            1,
        )
