"""VASP adapter: stages, request checks and resource estimation.

The estimate is a transparent heuristic, not a benchmark. Each stage's
core-hours are calculated as::

    base(stage) x (atoms / ref_atoms)^size_exponent x (ENCUT / ref_ENCUT)^encut_exponent
      x (k-points / ref_k-points) x spin factor x method cost factor

All coefficients live in the program's ``estimation_model`` (MongoDB), so
administrators can calibrate them against real accounting data.

The atomate2 stages are one calculation per job; the property engines (vasp/*.py) run
all their VASP calculations in one job, so their cost is the cost of one SCF of their
cell times ``calculations_per_stage``.
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.analysis.structures import supercell_multiple
from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (  # noqa: F401  (re-exported helpers)
    COMMON_STAGE_DEPENDENCIES,
    COMMON_STAGE_LABELS,
    MAGNETIC_ELEMENTS,
    PHONON_WARN_SUPERCELL_SITES,
    RESULT_SOURCES,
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
    # property engines (vasp/*.py)
    "pdos": "Projected DOS and Bader charges (dense k-point mesh)",
    "charge": "Density, spin density, electrostatic potential, ELF",
    "energetics": "Material, free atoms and elemental references",
    "surface": "Slab: surface energy, work function, adsorption",
    "qha": "Phonons at several volumes (quasi-harmonic)",
    "thermal_conductivity": "Third-order force constants (phono3py)",
    "dfpt": "Linear-response Γ modes, Born charges, Raman displacements",
    "md": "Molecular dynamics (supercell)",
    "magnetic": "Magnetic orderings (NM, FM, AFM)",
    "magnetic_anisotropy": "Spin-orbit runs along four directions (force theorem)",
    "hubbard": "DFT and DFT+U ground states",
    "defects": "Defect supercells: charge states, relaxations, references",
    "migration": "Nudged elastic band (vacancy hops)",
    "transport": "Band energies on a dense mesh, BoltzTraP2",
    "soc_bands": "Band paths with and without spin-orbit coupling",
    "polarization": "Berry-phase polarization (LCALCPOL)",
    "gw": "SCF, exact diagonalization, G₀W₀",
    "bse": "SCF, exact diagonalization, G₀W₀, Bethe-Salpeter",
}
ENGINE_STAGES = (
    "pdos",
    "charge",
    "energetics",
    "surface",
    "qha",
    "thermal_conductivity",
    "dfpt",
    "md",
    "magnetic",
    "magnetic_anisotropy",
    "hubbard",
    "defects",
    "migration",
    "transport",
    "soc_bands",
    "polarization",
    "gw",
    "bse",
)
STAGE_DEPENDENCIES = {
    **COMMON_STAGE_DEPENDENCIES,
    "nscf_optics": ["static"],
    "dielectric": ["relax"],
    **{k: ["relax"] for k in ENGINE_STAGES},
}

FORCE_STAGES = {
    "relax",
    "phonon_displacement",
    "elastic_deformation",
    "eos_deformation",
    "dielectric",
    "qha",
    "thermal_conductivity",
    "md",
    "defects",
    "migration",
    "surface",
}
SPIN_ORBIT_STAGES = {"magnetic_anisotropy", "soc_bands"}
HYBRID_WARN_SITES = 40
EOS_POINTS = 6
RELAX_STEPS = 6  # typical ionic steps of an engine relaxation, for the estimate
SLAB_SIZE_FACTOR = 4
MD_STEP_FRACTION = (
    0.3  # one MD step ≈ this fraction of an SCF (extrapolated wavefunctions)
)
NEB_STEPS = 30
SOC_FACTOR = 4.0  # non-collinear spin-orbit run relative to a collinear one
FC3_DISPLACEMENTS_PER_ATOM = (
    60  # rough count of phono3py displaced supercells per atom of the cell
)
LEPSILON_FACTOR = 3.0  # a LEPSILON run relative to an SCF
GW_FACTOR = 40  # exact diagonalization + G₀W₀ ≈ this many SCFs of the cell
BSE_FACTOR = 60
METALLIC_HINT = frozenset(
    {"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"}
)
VASP_RESULT_SOURCES = {
    "pdos": (("dos", "charges"), None),
    "charge": (("charge_density", "charges", "magnetism"), None),
    "energetics": (("energetics",), None),
    "surface": (("surface",), None),
    "qha": (("thermal",), None),
    "thermal_conductivity": (("thermal_conductivity",), None),
    "dfpt": (("vibrational_spectra", "dielectric"), None),
    "md": (("md",), None),
    "magnetic": (("magnetism",), None),
    "magnetic_anisotropy": (("magnetism",), None),
    "hubbard": (("hubbard",), None),
    "defects": (("defects",), None),
    "migration": (("migration",), None),
    "transport": (("transport",), None),
    "soc_bands": (("band_structure", "band_analysis", "spin_orbit"), None),
    "polarization": (("dielectric",), None),
    "gw": (("gw",), None),
    "bse": (("excitons",), None),
}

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
    "pdos": (*_ELEC, "dos_kspacing"),
    "charge": _ELEC,
    "energetics": (*_ELEC, "ediffg", "reference_box"),
    "surface": (
        *_ELEC,
        "ediffg",
        "surface_miller",
        "slab_thickness",
        "slab_vacuum",
        "adsorbate",
        "reference_box",
    ),
    "qha": (
        *_ELEC,
        "ediffg",
        "phonon_min_length",
        "phonon_displacement",
        "thermal_t_max",
        "qha_points",
        "qha_strain",
    ),
    "thermal_conductivity": (
        *_ELEC,
        "kappa_min_length",
        "kappa_mesh",
        "phonon_displacement",
        "thermal_t_max",
    ),
    "dfpt": ("encut", "kspacing", "ediff", "phonon_displacement", "dfpt_raman"),
    "md": (
        *_ELEC,
        "md_ensemble",
        "md_temperature",
        "md_pressure",
        "md_steps",
        "md_timestep",
        "md_min_length",
        "md_equilibration",
    ),
    "magnetic": ("encut", "kspacing", "ediff", "ismear", "sigma"),
    "magnetic_anisotropy": ("encut", "kspacing", "ediff", "ismear", "sigma"),
    "hubbard": (
        "encut",
        "kspacing",
        "ediff",
        "ismear",
        "sigma",
        "hubbard_u",
        "hubbard_j",
    ),
    "defects": (
        *_ELEC,
        "ediffg",
        "defect_min_length",
        "defect_dopant",
        "defect_max_interstitials",
        "defect_charges",
        "defect_dielectric",
        "reference_box",
    ),
    "migration": (*_ELEC, "ediffg", "defect_min_length", "neb_images", "neb_fmax"),
    "transport": (
        "encut",
        "ediff",
        "ismear",
        "sigma",
        "dos_kspacing",
        "transport_tau_fs",
        "transport_t_max",
    ),
    "soc_bands": ("encut", "kspacing", "ediff", "ismear", "sigma", "band_line_density"),
    "polarization": ("encut", "kspacing", "ediff"),
    "gw": ("encut", "kspacing", "ediff", "gw_nbands_factor", "gw_frequency_points"),
    "bse": (
        "encut",
        "kspacing",
        "ediff",
        "gw_nbands_factor",
        "gw_frequency_points",
        "bse_nbands_occupied",
        "bse_nbands_empty",
        "bse_max_energy",
        "bse_broadening",
    ),
}


class VaspAdapter(StagedAdapter):
    program_id = "vasp"
    program_label = "VASP"
    workflow_version = "vasp-atomate2-0.1.7/3"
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
        from backend.engines.workflow.adapters.vasp.workflow import build_vasp_flow

        return build_vasp_flow(request, stage_keys, structure, name)

    def result_sources(self):
        return {
            **{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels},
            **VASP_RESULT_SOURCES,
        }

    # --- checks --------------------------------------------------------------
    def extra_checks(self, request, stages, errors, warnings):
        params, facts = request.parameters, request.structure
        if params.get("ismear") == -5 and FORCE_STAGES & set(stages):
            warnings.append(
                Issue(
                    "parameters.ismear",
                    "The tetrahedron method (ISMEAR = -5) gives inaccurate forces; "
                    "Gaussian smearing is recommended for relaxations and phonons.",
                )
            )
        if params.get("ispin") == 1 and MAGNETIC_ELEMENTS & set(facts.elements):
            warnings.append(
                Issue(
                    "parameters.ispin",
                    "The structure contains elements that are often magnetic; "
                    "consider a spin-polarized calculation.",
                )
            )
        if (
            request.method.get("category") == "hybrid"
            and facts.n_sites > HYBRID_WARN_SITES
        ):
            warnings.append(
                Issue(
                    "method",
                    f"Hybrid functionals on {facts.n_sites} atoms are very expensive.",
                )
            )
        self.phonon_size_warning(request, stages, warnings)
        elements = set(facts.elements)
        if (
            {"dfpt", "polarization", "dielectric"} & set(stages)
            and elements
            and elements <= METALLIC_HINT
        ):
            warnings.append(
                Issue(
                    "material",
                    "Dielectric response, infrared/Raman spectra and polarization need"
                    " an insulator; the structure contains only metallic elements.",
                )
            )
        if {"magnetic", "magnetic_anisotropy"} & set(
            stages
        ) and not MAGNETIC_ELEMENTS & elements:
            warnings.append(
                Issue(
                    "material",
                    "The structure has no typically magnetic element; magnetic"
                    " orderings and anisotropy will fail without magnetic sites.",
                )
            )
        if {"gw", "bse"} & set(stages) and facts.n_sites > 16:
            warnings.append(
                Issue(
                    "material",
                    f"G₀W₀ and BSE on {facts.n_sites} atoms are very expensive; the "
                    "engines use the primitive cell.",
                )
            )

    # --- estimation of the property engines -------------------------------------------
    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params, facts = request.parameters, request.structure
        elements = len(set(facts.elements))
        if key == "energetics":
            return 1 + elements * (1 + 2 * RELAX_STEPS) / 4
        if key == "surface":
            extra = (
                3 * RELAX_STEPS * 2
                if params.get("adsorbate") not in (None, "none")
                else 0
            )
            return 1 + RELAX_STEPS * 2 + 1 + extra
        if key == "qha":
            return int(params.get("qha_points") or 5) * phonon_jobs(facts)
        if key == "thermal_conductivity":
            return FC3_DISPLACEMENTS_PER_ATOM * facts.n_inequivalent_sites
        if key == "dfpt":
            modes = max(0, 3 * facts.n_sites - 3)
            raman = 2 * modes * LEPSILON_FACTOR if params.get("dfpt_raman", True) else 0
            return 3 * facts.n_sites + LEPSILON_FACTOR + raman
        if key == "md":
            return int(params.get("md_steps") or 2000) * MD_STEP_FRACTION
        if key == "magnetic":
            return 2 + 4 * 2
        if key == "magnetic_anisotropy":
            return 1 + 4 * SOC_FACTOR
        if key == "hubbard":
            return 2
        if key == "defects":
            charges = 2 * int(params.get("defect_charges") or 0) + 1
            return (
                1 + (2 * elements + 1) * charges * RELAX_STEPS + elements * RELAX_STEPS
            )
        if key == "migration":
            return min(2, elements) * (
                2 * RELAX_STEPS + int(params.get("neb_images") or 5) * NEB_STEPS
            )
        if key == "soc_bands":
            return 2 + SOC_FACTOR
        if key == "polarization":
            return 2
        if key == "gw":
            return GW_FACTOR
        if key == "bse":
            return BSE_FACTOR
        return 1

    # --- estimation ----------------------------------------------------------
    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        base = model["stage_core_hours"][key]
        sites, reciprocal, jobs = facts.n_sites, facts.reciprocal_abc, 1

        if key in ("phonon_analysis", "elastic_analysis", "eos_analysis"):
            return base, 1
        if key in ("phonon_displacement", "qha"):
            sc = phonon_supercell(facts.abc, params.get("phonon_min_length") or 12)
            sites = facts.n_sites * math.prod(sc)
            reciprocal = tuple(b / m for b, m in zip(facts.reciprocal_abc, sc))
            if key == "phonon_displacement":
                jobs = phonon_jobs(facts)
        elif key == "elastic_deformation":
            jobs = elastic_deformations(facts.spacegroup_number)
        elif key == "eos_deformation":
            jobs = EOS_POINTS
        elif key in ("md", "defects", "migration", "thermal_conductivity"):
            length = {
                "md": params.get("md_min_length"),
                "thermal_conductivity": params.get("kappa_min_length"),
            }.get(key, params.get("defect_min_length"))
            multiple = supercell_multiple(facts.reciprocal_abc, float(length or 10.0))
            sites = facts.n_sites * multiple
            reciprocal = tuple(b / multiple ** (1 / 3) for b in facts.reciprocal_abc)
        elif key == "magnetic":
            sites = facts.n_sites * 2
        elif key == "surface":
            sites = facts.n_sites * SLAB_SIZE_FACTOR

        if key in ("nscf_uniform", "nscf_optics", "pdos", "transport"):
            nk = kpoint_count(reciprocal, params["dos_kspacing"])
        elif key == "nscf_line":
            nk = max(1, round(params["band_line_density"] * sum(reciprocal) * 1.5))
        else:
            nk = kpoint_count(reciprocal, params["kspacing"])
        if key == "soc_bands":
            nk += max(1, round(params["band_line_density"] * sum(reciprocal) * 1.5))

        spin = params.get("ispin") == 2 or key in (
            "magnetic",
            "magnetic_anisotropy",
            "hubbard",
            "defects",
        )
        factor = (
            (sites / model["reference_sites"]) ** model["size_exponent"]
            * (params["encut"] / model["reference_encut"]) ** model["encut_exponent"]
            * (nk / model["reference_kpoints"])
            * (model["spin_polarized_factor"] if spin else 1.0)
            * float(request.method.get("cost_factor", 1.0))
        )
        cost = max(0.01, base * factor)
        if key in ENGINE_STAGES:
            cost *= self.calculations_per_stage(key, request)
        if key == "qha":  # relaxations at every volume, in the primitive cell
            cost += (
                int(params.get("qha_points") or 5)
                * RELAX_STEPS
                * self.stage_cost("static", request)[0]
            )
        return cost, jobs
