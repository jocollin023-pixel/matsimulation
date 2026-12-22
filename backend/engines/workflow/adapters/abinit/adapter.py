"""ABINIT adapter: stages, checks and resource estimation.

Core-hours per stage::

    base(stage) x (atoms/ref)^size_exponent x (ecut/ref)^basis_exponent x (k-points/ref)
    x spin x method factor
                x number of ABINIT calculations in the stage

where k-points = kppa / atoms (k-points per reciprocal atom). The atomate2 stages
(relax, static, nscf_line, nscf_uniform) are one calculation each; the property engines
(abinit/*.py) run all their ABINIT calculations in one job, so their cost is the cost of
one SCF of their cell times ``calculations_per_stage``.
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import CalculationRequest, Issue
from backend.engines.workflow.adapters.staged import (
    COMMON_STAGE_LABELS,
    MAGNETIC_ELEMENTS,
    RESULT_SOURCES,
    StagedAdapter,
)

STAGE_LABELS = {
    **{
        k: COMMON_STAGE_LABELS[k]
        for k in ("relax", "static", "nscf_line", "nscf_uniform")
    },
    "eos": "Energy-volume curve (fixed-volume relaxations)",
    "elastic": "Strained cells (stress-strain fit)",
    "energetics": "Material, isolated atoms and elemental references",
    "pdos": "Projected DOS (FATBANDS, abipy)",
    "charge": "Density, potentials and ELF (abipy)",
    "surface": "Slab: surface energy, work function, adsorption",
    "phonons": "DFPT phonons on a q-mesh (anaddb, abipy)",
    "dielectric": "DFPT: electric field, strain, Born charges (anaddb)",
    "polarization": "Berry-phase polarization",
    "qha": "DFPT phonons at several volumes, quasi-harmonic (abipy QHA)",
    "optics": "Dielectric function (DDK + optic, abipy)",
    "transport": "Boltzmann transport (BoltzTraP2 on ABINIT bands)",
    "magnetic": "Magnetic orderings and exchange couplings",
    "magnetic_anisotropy": "Spin-orbit runs along four directions",
    "soc_bands": "Spin-orbit band structure",
    "defects": "Point defects: charge states, corrections, levels",
    "migration": "Vacancy migration (nudged elastic band)",
    "gw": "G₀W₀ quasiparticles (screening + self-energy)",
    "bse": "Bethe-Salpeter excitonic absorption",
    "hubbard": "DFT+U and plain DFT (PAW)",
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
    "dielectric": ["relax"],
    "polarization": ["relax"],
    "qha": ["relax"],
    "optics": ["relax"],
    "transport": ["relax"],
    "magnetic": ["relax"],
    "magnetic_anisotropy": ["relax"],
    "soc_bands": ["relax"],
    "defects": ["relax"],
    "migration": ["relax"],
    "gw": ["relax"],
    "bse": ["relax"],
    "hubbard": ["relax"],
}
_ELEC = ("ecut", "kppa", "spin_mode", "smearing")
STAGE_PARAMETERS = {
    "relax": (*_ELEC, "tolmxf"),
    "static": _ELEC,
    "nscf_line": ("ecut", "spin_mode", "smearing", "band_ndivsm"),
    "nscf_uniform": ("ecut", "spin_mode", "smearing", "dos_kppa"),
    "eos": (*_ELEC, "tolmxf", "eos_points", "eos_strain"),
    "elastic": (*_ELEC, "tolmxf", "elastic_strain"),
    "energetics": (*_ELEC, "tolmxf", "reference_box"),
    "pdos": (*_ELEC, "dos_kppa"),
    "charge": _ELEC,
    "surface": (
        *_ELEC,
        "tolmxf",
        "surface_miller",
        "slab_thickness",
        "slab_vacuum",
        "adsorbate",
        "reference_box",
    ),
    "phonons": (*_ELEC, "ph_ngqpt", "thermal_t_max"),
    "dielectric": (*_ELEC, "ph_ngqpt"),
    "polarization": _ELEC,
    "qha": (*_ELEC, "tolmxf", "ph_ngqpt", "thermal_t_max", "qha_points", "qha_strain"),
    "optics": (
        *_ELEC,
        "dos_kppa",
        "optics_nband_factor",
        "optics_broadening",
        "optics_max_energy",
    ),
    "transport": (*_ELEC, "dos_kppa", "transport_tau_fs", "transport_t_max"),
    "magnetic": _ELEC,
    "magnetic_anisotropy": _ELEC,
    "soc_bands": (*_ELEC, "band_ndivsm"),
    "defects": (
        *_ELEC,
        "tolmxf",
        "defect_min_length",
        "defect_dopant",
        "defect_max_interstitials",
        "defect_charges",
        "defect_dielectric",
        "reference_box",
    ),
    "migration": (*_ELEC, "tolmxf", "defect_min_length", "neb_images", "neb_fmax"),
    "gw": (*_ELEC, "gw_nband_factor", "gw_ecuteps", "gw_ecutsigx"),
    "bse": (
        *_ELEC,
        "gw_ecuteps",
        "bse_nband_below",
        "bse_nband_above",
        "bse_scissor",
        "bse_epsinf",
    ),
    "hubbard": (*_ELEC, "hubbard_u", "hubbard_j"),
}
ABINIT_RESULT_SOURCES = {
    "eos": (("eos",), None),
    "elastic": (("elastic",), None),
    "energetics": (("energetics",), None),
    "pdos": (("dos", "charges", "magnetism"), None),
    "charge": (("charge_density", "charges", "magnetism"), None),
    "surface": (("surface",), None),
    "phonons": (("phonons",), None),
    "dielectric": (("dielectric", "vibrational_spectra", "elastic"), None),
    "polarization": (("dielectric",), None),
    "qha": (("thermal",), None),
    "optics": (("optics",), None),
    "transport": (("transport",), None),
    "magnetic": (("magnetism",), None),
    "magnetic_anisotropy": (("magnetism",), None),
    "soc_bands": (("band_structure", "band_analysis", "spin_orbit"), None),
    "defects": (("defects",), None),
    "migration": (("migration",), None),
    "gw": (("gw",), None),
    "bse": (("excitons",), None),
    "hubbard": (("hubbard",), None),
}
RELAX_STEPS_PER_POINT = (
    4  # typical ionic steps of a fixed-cell relaxation, for the estimate
)
ELASTIC_DEFORMATIONS = 24  # 6 independent strains x 4 magnitudes
SLAB_SIZE_FACTOR = 4
MAGNETIC_RUNS = (
    6  # non-magnetic, ferromagnetic and up to four orderings (some in doubled cells)
)
SOC_FACTOR = 6.0  # non-collinear spin-orbit SCF relative to a collinear one
GW_RESPONSE_FACTOR = (
    6.0  # screening + self-energy relative to one SCF, per multiple of occupied bands
)
BSE_FACTOR = 12.0  # BSE Hamiltonian + Haydock on the shifted mesh relative to one SCF
PAW_FACTOR = 1.5  # PAW fine grid relative to norm-conserving
NEB_ITERATIONS = 40  # typical climbing-image NEB optimizer steps
ANISOTROPY_DIRECTIONS = (
    4  # slab atoms relative to the bulk cell (thickness + vacuum), for the estimate
)


def dfpt_counts(facts, ngqpt: int) -> tuple[int, int]:
    """(irreducible q-points, irreducible atomic perturbations per q), rough symmetry
    reduction: each perturbation costs about one SCF of the cell."""
    import math

    reduction = (
        8
        if facts.spacegroup_number >= 195
        else 4 if facts.spacegroup_number >= 75 else 2
    )
    return max(1, math.ceil(ngqpt**3 / reduction)), 3 * facts.n_inequivalent_sites


def defect_runs(request: CalculationRequest) -> float:
    """ABINIT calculations of the defects stage: a relaxation per defect and charge
    state (charge states only count for insulators, unknown before the run, so the
    estimate assumes all of them), vertical transitions, dopant-vacancy complexes,
    the host and the elemental references."""
    params, facts = request.parameters, request.structure
    dopant = params.get("defect_dopant") not in (None, "", "none")
    sites = min(facts.n_inequivalent_sites, 6)
    elements = len(set(facts.elements)) + (1 if dopant else 0)
    charged = (
        sites * (2 if dopant else 1)
        + int(params.get("defect_max_interstitials") or 1) * elements
    )
    states = (
        2
        * int(
            params.get("defect_charges")
            if params.get("defect_charges") is not None
            else 2
        )
        + 1
    )
    relaxations = charged * states + (sites if dopant else 0)
    vertical = charged * max(0, states - 1)
    references = elements * (1 + 2 * RELAX_STEPS_PER_POINT) / 8  # small cells
    return 1 + relaxations * RELAX_STEPS_PER_POINT + vertical + references


class AbinitAdapter(StagedAdapter):
    program_id = "abinit"
    program_label = "ABINIT"
    workflow_version = "abinit-atomate2-0.1.7/2"
    stage_labels = STAGE_LABELS
    stage_dependencies = STAGE_DEPENDENCIES
    stage_parameter_keys = STAGE_PARAMETERS

    def build_workflow(self, request, stage_keys, structure, name):
        from backend.engines.workflow.adapters.abinit.workflow import build_abinit_flow

        return build_abinit_flow(request, stage_keys, structure, name)

    def result_sources(self):
        return {
            **{k: v for k, v in RESULT_SOURCES.items() if k in self.stage_labels},
            **ABINIT_RESULT_SOURCES,
        }

    def extra_checks(self, request, stages, errors, warnings):
        if request.parameters.get(
            "spin_mode"
        ) == "unpolarized" and MAGNETIC_ELEMENTS & set(request.structure.elements):
            warnings.append(
                Issue(
                    "parameters.spin_mode",
                    "The structure contains elements that are often magnetic; "
                    "consider a spin-polarized calculation.",
                )
            )

    def calculations_per_stage(self, key: str, request: CalculationRequest) -> float:
        params = request.parameters
        if key == "eos":
            return (int(params.get("eos_points") or 7) + 1) * RELAX_STEPS_PER_POINT
        if key == "elastic":
            return (ELASTIC_DEFORMATIONS + 1) * RELAX_STEPS_PER_POINT
        if key == "energetics":
            # material + per element: atom in a box and a relaxed reference crystal or
            # molecule
            return 1 + len(set(request.structure.elements)) * (
                1 + 2 * RELAX_STEPS_PER_POINT
            )
        nq, perts = dfpt_counts(request.structure, int(params.get("ph_ngqpt") or 4))
        # probe + GS, then per q a non-SCF run and the perturbations
        per_volume = 2 + nq * (1 + perts)
        if key == "phonons":
            return per_volume
        if key == "dielectric":
            return per_volume + 1 + 3 + 6  # DDK, electric field and strain at Γ
        if key == "polarization":
            return 2 * 3  # probe + three Berry-phase directions
        if key == "qha":
            return int(params.get("qha_points") or 5) * (
                RELAX_STEPS_PER_POINT + per_volume
            )
        if key == "optics":
            # SCF + non-SCF with ~3x the bands + three DDK responses on the dense mesh
            return 1 + float(params.get("optics_nband_factor") or 3) + 3
        if key == "transport":
            return 1.5  # one dense-mesh SCF + interpolation
        if key == "magnetic":
            return MAGNETIC_RUNS * 2  # doubled cells cost about twice
        if key == "magnetic_anisotropy":
            return ANISOTROPY_DIRECTIONS * SOC_FACTOR
        if key == "soc_bands":
            return 2 * (1 + 1.5)  # SOC and scalar-relativistic: SCF + band path each
        if key == "defects":
            return defect_runs(request)
        if key == "migration":
            return 2 * (
                2 * RELAX_STEPS_PER_POINT
                + int(params.get("neb_images") or 5) * NEB_ITERATIONS
            )
        if key == "gw":
            # SCF + non-SCF with many empty bands + screening and self-energy (each ~
            # several SCFs per band set)
            factor = float(params.get("gw_nband_factor") or 4)
            return 2 + factor + GW_RESPONSE_FACTOR * factor
        if key == "bse":
            return 2 + BSE_FACTOR
        if key == "hubbard":
            return 2 * PAW_FACTOR
        if key == "surface":
            extra = (
                3 * RELAX_STEPS_PER_POINT * 2
                if params.get("adsorbate") not in (None, "none")
                else 0
            )
            return 1 + RELAX_STEPS_PER_POINT * 2 + 1 + extra
        return 1

    def stage_cost(self, key: str, request: CalculationRequest) -> tuple[float, int]:
        model = request.program["estimation_model"]
        params, facts = request.parameters, request.structure
        if key == "nscf_line":
            nk = max(1, round(params["band_ndivsm"] * 8))
        else:
            kppa = (
                params.get("dos_kppa")
                if key in ("nscf_uniform", "pdos", "optics", "transport")
                else params["kppa"]
            )
            nk = max(1, round(float(kppa or params["kppa"]) / facts.n_sites))
        base_key = key if key in model["stage_core_hours"] else "static"
        sites = facts.n_sites * SLAB_SIZE_FACTOR if key == "surface" else None
        if key in ("defects", "migration"):
            from backend.engines.workflow.adapters.analysis.structures import (
                supercell_multiple,
            )

            multiple = supercell_multiple(
                facts.reciprocal_abc, float(params.get("defect_min_length") or 8)
            )
            sites, nk = facts.n_sites * multiple, max(1, round(nk / multiple))
        cost = self.scaled_cost(
            model,
            base_key,
            request,
            sites=sites,
            kpoints=nk,
            basis_ratio=params["ecut"] / model["reference_ecut"],
            spin=(
                params.get("spin_mode") == "polarized"
                or key in ("magnetic", "defects", "hubbard")
            ),
        )
        if key == "soc_bands":
            # spinor runs (half of the stage is scalar-relativistic)
            cost *= SOC_FACTOR / 2
        return cost * self.calculations_per_stage(key, request), 1
