"""CP2K adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (CUTOFF/ref)^basis_exponent x
    (k-points/ref) x method factor
                x number of CP2K calculations in the stage

The atomate2 stages (relax, static, nscf_line, nscf_uniform) are one calculation each;
the property engines (cp2k/*.py) run all their CP2K calculations in one job, so their
cost is the cost of one SCF of their cell times ``calculations_per_stage``. Γ-point
supercells count their atoms and a single k-point.
"""

from __future__ import annotations

import math

from backend.engines.workflow.adapters.analysis.structures import supercell_multiple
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
    "phonons": "Displaced supercells (phonopy)",
    "qha": "Phonons at several volumes (quasi-harmonic)",
    "dielectric": "Finite fields, displacements and strains (Γ supercell)",
    "polarization": "Berry-phase polarization (Γ supercell)",
    "md": "Molecular dynamics (Γ supercell)",
    "magnetic": "Magnetic orderings (NM, FM, AFM)",
    "hubbard": "DFT and DFT+U ground states (Γ supercell)",
    "defects": "Defect supercells: charge states, relaxations, references",
    "migration": "Nudged elastic band (vacancy hops)",
    "optics": "Linear-response TDDFT excitations (Γ supercell)",
    "transport": "Band energies on a dense mesh, BoltzTraP2",
}
STAGE_DEPENDENCIES = {
    "relax": [],
    "static": ["relax"],
    "nscf_line": ["static"],
    "nscf_uniform": ["static"],
    "eos": ["relax"],
    "elastic": ["relax"],
    "energetics": ["relax"],
    "pdos": ["relax"],
    "charge": ["relax"],
    "surface": ["relax"],
    "phonons": ["relax"],
    "qha": ["relax"],
    "dielectric": ["relax"],
    "polarization": ["relax"],
    "md": ["relax"],
    "magnetic": ["relax"],
    "hubbard": ["relax"],
    "defects": ["relax"],
    "migration": ["relax"],
    "optics": ["relax"],
    "transport": ["relax"],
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
    "surface": (
        *_ELEC,
        "max_force",
        "surface_miller",
        "slab_thickness",
        "slab_vacuum",
        "adsorbate",
        "reference_box",
    ),
    "phonons": (*_ELEC, "phonon_min_length", "phonon_displacement", "thermal_t_max"),
    "qha": (
        *_ELEC,
        "max_force",
        "phonon_min_length",
        "phonon_displacement",
        "thermal_t_max",
        "qha_points",
        "qha_strain",
    ),
    "dielectric": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "gamma_min_length",
        "phonon_displacement",
    ),
    "polarization": ("cutoff", "rel_cutoff", "eps_scf", "gamma_min_length"),
    "md": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "smearing",
        "md_ensemble",
        "md_temperature",
        "md_steps",
        "md_timestep",
        "md_pressure",
        "md_min_length",
        "md_equilibration",
    ),
    "magnetic": ("cutoff", "rel_cutoff", "eps_scf", "kpoint_density"),
    "hubbard": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "gamma_min_length",
        "hubbard_u",
        "hubbard_j",
    ),
    "defects": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "smearing",
        "max_force",
        "defect_min_length",
        "defect_dopant",
        "defect_max_interstitials",
        "defect_charges",
        "defect_dielectric",
        "reference_box",
    ),
    "migration": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "smearing",
        "max_force",
        "defect_min_length",
        "neb_images",
        "neb_fmax",
    ),
    "optics": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "gamma_min_length",
        "tddfpt_states",
        "optics_broadening",
    ),
    "transport": (
        "cutoff",
        "rel_cutoff",
        "eps_scf",
        "kpoint_density",
        "dos_kpoint_density",
        "transport_tau_fs",
        "transport_t_max",
    ),
}
CP2K_RESULT_SOURCES = {
    "eos": (("eos",), None),
    "elastic": (("elastic",), None),
    "energetics": (("energetics",), None),
    "pdos": (("dos", "charges"), None),
    "charge": (("charge_density", "charges", "magnetism"), None),
    "surface": (("surface",), None),
    "phonons": (("phonons",), None),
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
}
METALLIC_HINT = frozenset(
    {"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"}
)
RELAX_STEPS = 6  # typical optimizer steps of a fixed-cell relaxation, for the estimate
ELASTIC_DEFORMATIONS = 24  # 6 independent strains x 4 magnitudes
SLAB_SIZE_FACTOR = 4
HYBRID_MIN_WIDTH = 10.0  # Å: Γ-only hybrids need cells at least this wide
MD_STEP_FRACTION = (
    0.3  # one MD step ≈ this fraction of an SCF (extrapolated wavefunctions)
)
NEB_STEPS = 30  # typical optimizer steps of a NEB
TDDFPT_FACTOR = 20  # TDDFPT run ≈ this many SCFs (grows with the number of states)
GAMMA_STAGES = {
    "pdos": "gamma_min_length",
    "dielectric": "gamma_min_length",
    "polarization": "gamma_min_length",
    "md": "md_min_length",
    "phonons": "phonon_min_length",
    "qha": "phonon_min_length",
    "hubbard": "gamma_min_length",
    "optics": "gamma_min_length",
    "defects": "defect_min_length",
    "migration": "defect_min_length",
}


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
        return {
            **{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels},
            **CP2K_RESULT_SOURCES,
        }

    def extra_checks(self, request, stages, errors, warnings):
        elements = set(request.structure.elements)
        if (
            not request.parameters.get("smearing")
            and elements
            and elements <= METALLIC_HINT
        ):
            warnings.append(
                Issue(
                    "parameters.smearing",
                    "The structure contains only metallic elements; "
                    "enable smearing for metals.",
                )
            )
        if (request.method.get("program_settings") or {}).get("hybrid"):
            width = min(2 * math.pi / r for r in request.structure.reciprocal_abc)
            if width < HYBRID_MIN_WIDTH:
                warnings.append(
                    Issue(
                        "material",
                        "Hybrid functionals run at the Γ point in CP2K; the cell is"
                        f" only {width:.1f} Å wide, so use a supercell at least"
                        f" {HYBRID_MIN_WIDTH:g}–12 Å wide for converged results.",
                    )
                )

    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params = request.parameters
        if key == "eos":
            return (int(params.get("eos_points") or 7) + 1) * RELAX_STEPS
        if key == "elastic":
            return 1 + ELASTIC_DEFORMATIONS * RELAX_STEPS
        if key == "energetics":
            # small cells
            return 1 + len(set(request.structure.elements)) * (1 + 2 * RELAX_STEPS) / 4
        if key == "surface":
            extra = (
                3 * RELAX_STEPS * 2
                if params.get("adsorbate") not in (None, "none")
                else 0
            )
            return 1 + RELAX_STEPS * 2 + 1 + extra
        # upper bound: phonopy uses symmetry to need fewer
        n_disp = 3 * request.structure.n_sites
        if key == "phonons":
            return n_disp
        if key == "qha":
            return int(params.get("qha_points") or 5) * (RELAX_STEPS + n_disp)
        if key == "dielectric":
            return 1 + 6 + n_disp + 12  # probe, ±fields, displacements, ±strains
        if key == "md":
            return int(params.get("md_steps") or 2000) * MD_STEP_FRACTION
        if key == "magnetic":
            return 2 + 4 * 2  # NM, FM and up to four AFM orderings in doubled cells
        if key == "hubbard":
            return 2
        if key == "defects":
            elements = len(set(request.structure.elements))
            defects = 2 * elements + 1  # vacancies and interstitials (rough count)
            charges = 2 * int(params.get("defect_charges") or 0) + 1
            # + elemental references
            return 1 + defects * charges * RELAX_STEPS + elements * RELAX_STEPS
        if key == "migration":
            return min(2, len(set(request.structure.elements))) * (
                2 * RELAX_STEPS + int(params.get("neb_images") or 5) * NEB_STEPS
            )
        if key == "optics":
            return TDDFPT_FACTOR * max(1.0, int(params.get("tddfpt_states") or 10) / 10)
        if key == "transport":
            return 3
        return 1

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        density = (
            params["dos_kpoint_density"]
            if key == "nscf_uniform"
            else params["kpoint_density"]
        )
        if key == "nscf_line":
            nk = max(
                1, round(params["band_line_density"] * sum(facts.reciprocal_abc) * 1.5)
            )
        else:
            nk = kpoints_from_reciprocal_density(facts.volume, density)
        sites = None
        if key in GAMMA_STAGES:
            default = (
                10.0
                if key in ("md", "phonons", "qha", "defects", "migration")
                else 12.0
            )
            multiple = supercell_multiple(
                facts.reciprocal_abc, float(params.get(GAMMA_STAGES[key]) or default)
            )
            sites = facts.n_sites * multiple
            nk = max(1, round(nk / multiple)) if key in ("phonons", "qha") else 1
        elif key == "magnetic":
            sites = facts.n_sites * 2
        elif key == "surface":
            sites, nk = facts.n_sites * SLAB_SIZE_FACTOR, max(
                1, round(nk / SLAB_SIZE_FACTOR)
            )
        if (request.method.get("program_settings") or {}).get("hybrid"):
            nk = 1
        ratio = params["cutoff"] / model["reference_cutoff"]
        base_key = key if key in model["stage_core_hours"] else "static"
        cost = self.scaled_cost(
            model, base_key, request, sites=sites, kpoints=nk, basis_ratio=ratio
        )
        return cost * self.calculations_per_stage(key, request), 1
