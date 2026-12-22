"""Quantum ESPRESSO adapter: stages, checks and resource estimation (next.md C5).

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (ecutwfc/ref)^basis_exponent x
    (k-points/ref) x spin x method
                x number of pw.x calculations in the stage

Property engines run all their pw.x calculations in one job (one stage = one job), so a
stage's cost is the cost of one SCF of its cell times the calculations it performs
(``calculations_per_stage``).
"""

from __future__ import annotations

from backend.engines.workflow.adapters.analysis.structures import supercell_multiple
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
    "pdos": "Projected DOS (projwfc.x)",
    "charge": "Charge density, potential and ELF (pp.x)",
    "magnetic": "Magnetic orderings",
    "magnetic_anisotropy": "Spin-orbit runs along four directions",
    "phonons": "Phonons (displaced supercells, phonopy)",
    "qha": "Quasi-harmonic phonons at several volumes",
    "thermal_conductivity": "Third-order force constants (phono3py)",
    "optics": "Dielectric function (epsilon.x)",
    "dfpt": "Γ-point DFPT: infrared and Raman (ph.x)",
    "defects": "Point defects in a supercell",
    "migration": "Vacancy migration (nudged elastic band)",
    "surface": "Slab: surface energy, work function, adsorption",
    "transport": "Boltzmann transport (BoltzTraP2)",
}
STAGE_DEPENDENCIES = {
    "relax": [],
    "static": ["relax"],
    "nscf_line": ["static"],
    "nscf_uniform": ["static"],
    "eos": ["relax"],
    "elastic": ["relax"],
    "energetics": ["static"],
    "pdos": ["nscf_uniform"],
    "charge": ["static"],
    "magnetic": ["relax"],
    "magnetic_anisotropy": ["relax"],
    "phonons": ["relax"],
    "qha": ["relax"],
    "thermal_conductivity": ["relax"],
    "optics": ["relax"],
    "dfpt": ["relax"],
    "defects": ["relax"],
    "migration": ["relax"],
    "surface": ["relax"],
    "transport": ["nscf_uniform"],
}
_ELEC = (
    "ecutwfc",
    "ecutrho",
    "kspacing",
    "smearing",
    "degauss",
    "conv_thr",
    "spin_polarized",
)
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "relax_fmax", "relax_steps"),
    "static": _ELEC,
    "nscf_line": (*_ELEC, "band_line_density"),
    "nscf_uniform": (*_ELEC, "dos_kspacing"),
    "eos": (*_ELEC, "relax_fmax", "eos_points", "eos_strain"),
    "elastic": (*_ELEC, "relax_fmax", "elastic_strain"),
    "energetics": (*_ELEC, "relax_fmax", "reference_box"),
    "pdos": (*_ELEC, "dos_kspacing"),
    "charge": _ELEC,
    "magnetic": _ELEC,
    "magnetic_anisotropy": _ELEC,
    "phonons": (*_ELEC, "phonon_min_length", "phonon_displacement", "thermal_t_max"),
    "qha": (
        *_ELEC,
        "relax_fmax",
        "phonon_min_length",
        "phonon_displacement",
        "thermal_t_max",
        "qha_points",
        "qha_strain",
    ),
    "thermal_conductivity": (
        *_ELEC,
        "phonon_displacement",
        "thermal_t_max",
        "kappa_min_length",
        "kappa_mesh",
    ),
    "optics": (
        *_ELEC,
        "dos_kspacing",
        "optics_nbnd_factor",
        "optics_broadening",
        "optics_max_energy",
    ),
    "dfpt": _ELEC,
    "defects": (
        *_ELEC,
        "relax_fmax",
        "defect_min_length",
        "defect_dopant",
        "defect_max_interstitials",
        "reference_box",
    ),
    "migration": (*_ELEC, "relax_fmax", "defect_min_length", "neb_images", "neb_fmax"),
    "surface": (
        *_ELEC,
        "relax_fmax",
        "surface_miller",
        "slab_thickness",
        "slab_vacuum",
        "adsorbate",
        "reference_box",
    ),
    "transport": (*_ELEC, "dos_kspacing", "transport_tau_fs", "transport_t_max"),
}
QE_RESULT_SOURCES = {
    "eos": (("eos",), None),
    "elastic": (("elastic",), None),
    "energetics": (("energetics",), None),
    "static": (("summary", "structure_analysis", "magnetism"), None),
    "pdos": (("dos", "charges"), None),
    "charge": (("charge_density", "charges"), None),
    "magnetic": (("magnetism",), None),
    "magnetic_anisotropy": (("magnetism",), None),
    "phonons": (("phonons",), None),
    "qha": (("thermal",), None),
    "thermal_conductivity": (("thermal_conductivity",), None),
    "optics": (("optics",), None),
    "dfpt": (("vibrational_spectra", "dielectric"), None),
    "defects": (("defects",), None),
    "migration": (("migration",), None),
    "surface": (("surface",), None),
    "transport": (("transport",), None),
}
RELAX_STEPS_PER_POINT = (
    4  # typical ionic steps of a fixed-cell relaxation, for the estimate
)
ELASTIC_DEFORMATIONS = 24  # 6 independent strains x 4 magnitudes
MAGNETIC_RUNS = (
    6  # non-magnetic, ferromagnetic and up to four orderings (some in doubled cells)
)
SOC_FACTOR = 6.0  # non-collinear spin-orbit SCF relative to a collinear one
ANISOTROPY_DIRECTIONS = 4
OPTICS_RUNS = 4  # SCF + non-SCF with ~3x the bands on the dense mesh + epsilon.x
FC3_DISPLACEMENTS_PER_ATOM = (
    60  # rough count of phono3py displaced supercells per atom of the cell
)
NEB_ITERATIONS = 40  # typical climbing-image NEB optimizer steps
SLAB_SIZE_FACTOR = (
    4  # slab atoms relative to the bulk cell (thickness + vacuum), for the estimate
)
METALLIC_HINT = frozenset(
    {"Li", "Na", "K", "Mg", "Al", "Cu", "Ag", "Au", "Fe", "Ni", "Co", "Pt", "Pd", "Zn"}
)
MAGNETIC_HINT = frozenset({"Fe", "Co", "Ni", "Mn", "Cr"})


class QeAdapter(StagedAdapter):
    program_id = "qe"
    program_label = "Quantum ESPRESSO"
    workflow_version = "qe-pw/3"
    stage_labels = STAGE_LABELS
    stage_dependencies = STAGE_DEPENDENCIES
    stage_parameter_keys = STAGE_PARAMETERS
    serial_stages = frozenset()

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.qe.workflow import build_qe_flow

        return build_qe_flow(request, stage_keys, structure, name)

    def result_sources(self):
        return {
            **{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels},
            **QE_RESULT_SOURCES,
        }

    def extra_checks(self, request, stages, errors, warnings):
        params = request.parameters
        elements = set(request.structure.elements)
        if params.get("ecutrho") and params["ecutrho"] < 4 * params["ecutwfc"]:
            errors.append(
                Issue(
                    "parameters.ecutrho",
                    "The charge-density cutoff must be at least 4 x ecutwfc.",
                )
            )
        if not params.get("smearing") and elements and elements <= METALLIC_HINT:
            warnings.append(
                Issue(
                    "parameters.smearing",
                    "The structure contains only metallic elements; "
                    "enable smearing for metals.",
                )
            )
        if elements & MAGNETIC_HINT and not params.get("spin_polarized"):
            warnings.append(
                Issue(
                    "parameters.spin_polarized",
                    "The structure contains magnetic elements; "
                    "consider a spin-polarized calculation.",
                )
            )

    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params = request.parameters
        if key == "eos":
            return (int(params.get("eos_points") or 7) + 1) * RELAX_STEPS_PER_POINT
        if key == "elastic":
            return (ELASTIC_DEFORMATIONS + 1) * RELAX_STEPS_PER_POINT
        if key == "magnetic":
            return MAGNETIC_RUNS * 2  # doubled cells cost about twice
        if key == "magnetic_anisotropy":
            return ANISOTROPY_DIRECTIONS * SOC_FACTOR
        if key in ("pdos", "charge"):
            return 0.5  # post-processing of saved wavefunctions
        n = request.structure.n_sites
        if key == "phonons":
            return 3 * n  # displaced supercells (an upper bound; symmetry removes most)
        if key == "qha":
            return int(params.get("qha_points") or 5) * (3 * n + RELAX_STEPS_PER_POINT)
        if key == "thermal_conductivity":
            return FC3_DISPLACEMENTS_PER_ATOM * n
        if key == "optics":
            return OPTICS_RUNS
        if key == "dfpt":
            # one linear response per displacement and field direction
            return (3 * n + 3) * 2
        if key == "defects":
            # vacancies + interstitials (+ substitutions) per inequivalent site, each a
            # relaxation
            per_site = 2 if params.get("defect_dopant") not in (None, "none") else 1
            n_elements = len(set(request.structure.elements)) + (
                1 if per_site == 2 else 0
            )
            interstitials = (
                int(params.get("defect_max_interstitials") or 1) * n_elements
            )
            return (
                min(n, 6) * per_site + interstitials
            ) * RELAX_STEPS_PER_POINT * 2 + 1
        if key == "migration":
            return 2 * (
                2 * RELAX_STEPS_PER_POINT
                + int(params.get("neb_images") or 5) * NEB_ITERATIONS
            )
        if key == "surface":
            extra = (
                3 * RELAX_STEPS_PER_POINT * 2
                if params.get("adsorbate") not in (None, "none")
                else 0
            )
            return 1 + RELAX_STEPS_PER_POINT * 2 + 1 + extra
        if key == "transport":
            return 0.2  # interpolation and Boltzmann integrals; no pw.x
        return 1

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        if key in ("nscf_uniform", "pdos"):
            nk = kpoint_count(facts.reciprocal_abc, params["dos_kspacing"])
        elif key == "nscf_line":
            nk = max(
                1,
                round(
                    params["band_line_density"]
                    * sum(facts.reciprocal_abc)
                    / 6.2832
                    * 1.5
                ),
            )
        else:
            nk = kpoint_count(facts.reciprocal_abc, params["kspacing"])
        ratio = params["ecutwfc"] / model["reference_cutoff"]
        if key == "energetics":
            # isolated atoms and reference phases: small cells, Γ point or few k-points,
            # one set per element
            per_element = model["stage_core_hours"]["energetics"] * ratio ** model.get(
                "basis_exponent", 1.0
            )
            return (
                max(
                    0.05,
                    per_element
                    * len(set(facts.elements))
                    * float(request.method.get("cost_factor", 1.0)),
                ),
                1,
            )
        base_key = key if key in model["stage_core_hours"] else "static"
        spin = bool(params.get("spin_polarized")) or key == "magnetic"
        sites = None
        if key in ("defects", "migration"):
            multiple = supercell_multiple(
                facts.reciprocal_abc, float(params.get("defect_min_length") or 8)
            )
            sites, nk = facts.n_sites * multiple, max(1, round(nk / multiple))
        if key == "surface":
            sites = facts.n_sites * SLAB_SIZE_FACTOR
        if key in ("phonons", "qha", "thermal_conductivity"):
            # supercell calculations: more atoms, proportionally fewer k-points
            length = params.get(
                "kappa_min_length"
                if key == "thermal_conductivity"
                else "phonon_min_length"
            )
            multiple = supercell_multiple(
                facts.reciprocal_abc,
                float(length or (8 if key == "thermal_conductivity" else 10)),
            )
            sites, nk = facts.n_sites * multiple, max(1, round(nk / multiple))
        cost = self.scaled_cost(
            model,
            base_key,
            request,
            sites=sites,
            kpoints=nk,
            basis_ratio=ratio,
            spin=spin,
        )
        return cost * self.calculations_per_stage(key, request), 1
