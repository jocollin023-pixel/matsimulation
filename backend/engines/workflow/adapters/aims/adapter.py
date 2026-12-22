"""FHI-aims adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x basis_factor(level) x (k-points/ref) x
    spin x method factor
              x number of FHI-aims calculations in the stage (property engines)

The atomate2 stages (relax, static, bands, phonons, elastic, EOS) are one calculation
per job; the property engines (aims/*.py) run all their FHI-aims calculations in one
job, so their cost is the cost of one SCF of their cell times
``calculations_per_stage``.
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.analysis.structures import supercell_multiple
from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_DEPENDENCIES,
    COMMON_STAGE_LABELS,
    MAGNETIC_ELEMENTS,
    RESULT_SOURCES,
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
    **{
        k: COMMON_STAGE_LABELS[k]
        for k in (
            "phonon_displacement",
            "phonon_analysis",
            "elastic_deformation",
            "elastic_analysis",
            "eos_deformation",
            "eos_analysis",
        )
    },
    "dos": "Total and projected DOS (dense k-point mesh)",
    "charge": "Density, spin density, Hartree potential, ELF and charges",
    "energetics": "Material, free atoms and elemental references",
    "surface": "Slab: surface energy, work function, adsorption",
    "qha": "Phonons at several volumes (quasi-harmonic)",
    "dielectric": "DFPT ε∞, displaced cells (Born charges, Γ modes), strains",
    "polarization": "Berry-phase polarization",
    "md": "Molecular dynamics (supercell)",
    "magnetic": "Magnetic orderings (NM, FM, AFM)",
    "hubbard": "DFT and DFT+U ground states",
    "defects": "Defect supercells: charge states, relaxations, references",
    "migration": "Nudged elastic band (vacancy hops)",
    "optics": "Independent-particle dielectric function",
    "transport": "Band energies on a dense mesh, BoltzTraP2",
    "soc_bands": "Spin-orbit band structure (second variation)",
    "gw": "G₀W₀ quasiparticles along the band path",
}
ENGINE_STAGES = (
    "dos",
    "charge",
    "energetics",
    "surface",
    "qha",
    "dielectric",
    "polarization",
    "md",
    "magnetic",
    "hubbard",
    "defects",
    "migration",
    "optics",
    "transport",
    "soc_bands",
    "gw",
)
STAGE_DEPENDENCIES = {
    **COMMON_STAGE_DEPENDENCIES,
    "bands": ["relax"],
    **{k: ["relax"] for k in ENGINE_STAGES},
}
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
    "dos": (*_ELEC, "dos_k_density"),
    "charge": _ELEC,
    "energetics": (*_ELEC, "relax_max_force", "reference_box"),
    "surface": (
        *_ELEC,
        "relax_max_force",
        "surface_miller",
        "slab_thickness",
        "slab_vacuum",
        "adsorbate",
        "reference_box",
    ),
    "qha": (
        *_ELEC,
        "relax_max_force",
        "phonon_min_length",
        "phonon_displacement",
        "thermal_t_max",
        "qha_points",
        "qha_strain",
    ),
    "dielectric": ("basis", "k_density", "sc_accuracy_rho", "phonon_displacement"),
    "polarization": ("basis", "k_density", "sc_accuracy_rho"),
    "md": (
        *_ELEC,
        "md_ensemble",
        "md_temperature",
        "md_steps",
        "md_timestep",
        "md_min_length",
        "md_equilibration",
    ),
    "magnetic": ("basis", "k_density", "sc_accuracy_rho"),
    "hubbard": ("basis", "k_density", "sc_accuracy_rho", "hubbard_u", "hubbard_j"),
    "defects": (
        "basis",
        "k_density",
        "sc_accuracy_rho",
        "relax_max_force",
        "defect_min_length",
        "defect_dopant",
        "defect_max_interstitials",
        "defect_charges",
        "defect_dielectric",
        "reference_box",
    ),
    "migration": (
        "basis",
        "k_density",
        "sc_accuracy_rho",
        "relax_max_force",
        "defect_min_length",
        "neb_images",
        "neb_fmax",
    ),
    "optics": (*_ELEC, "dos_k_density", "optics_broadening", "optics_max_energy"),
    "transport": (
        "basis",
        "k_density",
        "sc_accuracy_rho",
        "dos_k_density",
        "transport_tau_fs",
        "transport_t_max",
    ),
    "soc_bands": ("basis", "k_density", "sc_accuracy_rho", "band_density"),
    "gw": (
        "basis",
        "k_density",
        "sc_accuracy_rho",
        "band_density",
        "gw_frequency_points",
    ),
}
AIMS_RESULT_SOURCES = {
    "dos": (("dos", "charges"), None),
    "charge": (("charge_density", "charges", "magnetism"), None),
    "energetics": (("energetics",), None),
    "surface": (("surface",), None),
    "qha": (("thermal",), None),
    "dielectric": (("dielectric", "vibrational_spectra"), None),
    "polarization": (("dielectric",), None),
    "md": (("md",), None),
    "magnetic": (("magnetism",), None),
    "hubbard": (("hubbard",), None),
    "defects": (("defects",), None),
    "migration": (("migration",), None),
    "optics": (("optics",), None),
    "transport": (("transport",), None),
    "soc_bands": (("band_structure", "band_analysis", "spin_orbit"), None),
    "gw": (("gw",), None),
}
RELAX_STEPS = 6
SLAB_SIZE_FACTOR = 4
MD_STEP_FRACTION = 0.3  # one MD step ≈ this fraction of an SCF (extrapolated density)
NEB_STEPS = 30
GW_FACTOR = 40  # periodic G0W0 ≈ this many SCFs of the cell (grows steeply with size)
SOC_FACTOR = 1.5
METALLIC_HINT = frozenset(
    {"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"}
)


class AimsAdapter(StagedAdapter):
    program_id = "aims"
    program_label = "FHI-aims"
    workflow_version = "aims-atomate2-0.1.7/2"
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

    def result_sources(self):
        return {
            **{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels},
            **AIMS_RESULT_SOURCES,
        }

    def extra_checks(self, request, stages, errors, warnings):
        if request.parameters.get("spin") == "none" and MAGNETIC_ELEMENTS & set(
            request.structure.elements
        ):
            warnings.append(
                Issue(
                    "parameters.spin",
                    "The structure contains elements that are often magnetic; "
                    "consider a collinear spin calculation.",
                )
            )
        self.phonon_size_warning(request, stages, warnings)
        elements = set(request.structure.elements)
        if (
            {"dielectric", "polarization"} & set(stages)
            and elements
            and elements <= METALLIC_HINT
        ):
            warnings.append(
                Issue(
                    "material",
                    "Dielectric response and polarization need an insulator; the "
                    "structure contains only metallic elements.",
                )
            )

    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params, facts = request.parameters, request.structure
        if key == "energetics":
            return 1 + len(set(facts.elements)) * (1 + 2 * RELAX_STEPS) / 4
        if key == "surface":
            extra = (
                3 * RELAX_STEPS * 2
                if params.get("adsorbate") not in (None, "none")
                else 0
            )
            return 1 + RELAX_STEPS * 2 + 1 + extra
        n_disp = 3 * facts.n_sites
        if key == "qha":  # supercell cost per volume: phonopy's displacements
            return int(params.get("qha_points") or 5) * phonon_jobs(facts)
        if key == "dielectric":
            return 2 + 2 * n_disp + 12  # DFPT, ±displacements, ±strains
        if key == "md":
            return int(params.get("md_steps") or 2000) * MD_STEP_FRACTION
        if key == "magnetic":
            return 2 + 4 * 2
        if key == "hubbard":
            return 2
        if key == "defects":
            elements = len(set(facts.elements))
            charges = 2 * int(params.get("defect_charges") or 0) + 1
            return (
                1 + (2 * elements + 1) * charges * RELAX_STEPS + elements * RELAX_STEPS
            )
        if key == "migration":
            return min(2, len(set(facts.elements))) * (
                2 * RELAX_STEPS + int(params.get("neb_images") or 5) * NEB_STEPS
            )
        if key == "gw":
            return GW_FACTOR
        if key == "soc_bands":
            return SOC_FACTOR
        return 1

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        if key in ("phonon_analysis", "elastic_analysis", "eos_analysis"):
            return model["stage_core_hours"][key], 1
        sites, reciprocal, jobs = facts.n_sites, facts.reciprocal_abc, 1
        density = params["k_density"]
        if key == "phonon_displacement":
            sc = phonon_supercell(facts.abc, params["phonon_min_length"])
            sites = facts.n_sites * math.prod(sc)
            reciprocal = tuple(b / m for b, m in zip(facts.reciprocal_abc, sc))
            jobs = phonon_jobs(facts)
        elif key == "qha":
            sc = phonon_supercell(facts.abc, params.get("phonon_min_length") or 12)
            sites = facts.n_sites * math.prod(sc)
            reciprocal = tuple(b / m for b, m in zip(facts.reciprocal_abc, sc))
            relaxations = (
                int(params.get("qha_points") or 5)
                * RELAX_STEPS
                * self.scaled_cost(
                    request.program["estimation_model"],
                    "qha",
                    request,
                    kpoints=kpoints_from_density(
                        facts.reciprocal_abc, density, even=True
                    ),
                    basis_ratio=float(
                        request.program["estimation_model"]
                        .get("basis_factors", {})
                        .get(params.get("basis"), 1.0)
                    ),
                )
            )
        elif key == "elastic_deformation":
            jobs = elastic_deformations(facts.spacegroup_number)
        elif key == "eos_deformation":
            jobs = EOS_POINTS
        elif key in ("md", "defects", "migration"):
            length = (
                params.get("md_min_length")
                if key == "md"
                else params.get("defect_min_length")
            )
            multiple = supercell_multiple(facts.reciprocal_abc, float(length or 10.0))
            sites = facts.n_sites * multiple
            reciprocal = tuple(b / multiple ** (1 / 3) for b in facts.reciprocal_abc)
        elif key == "magnetic":
            sites = facts.n_sites * 2
        elif key == "surface":
            sites = facts.n_sites * SLAB_SIZE_FACTOR
        elif key in ("dos", "optics", "transport"):
            density = params.get("dos_k_density") or density
        nk = kpoints_from_density(reciprocal, density, even=True)
        if key in ("bands", "soc_bands", "gw"):
            nk += max(1, round(params["band_density"] * sum(reciprocal) * 1.5))
        basis = float(model.get("basis_factors", {}).get(params.get("basis"), 1.0))
        base_key = key if key in model["stage_core_hours"] else "static"
        cost = self.scaled_cost(
            model,
            base_key,
            request,
            sites=sites,
            kpoints=nk,
            basis_ratio=basis,
            spin=params.get("spin") == "collinear"
            or key in ("magnetic", "hubbard", "defects"),
        )
        cost *= self.calculations_per_stage(key, request)
        if key == "qha":
            cost += relaxations
        return cost, jobs
