"""Shared catalog building blocks: property descriptions and parameter definitions.

The same scientific property (for example "Phonons") is described identically for
every program; each program's catalog chooses which properties it supports and
maps them onto its own stages. Program-specific parameters (cutoffs, k-points,
basis sets) stay in each program's catalog and are never shared (webapp.md 4.3).
"""

from __future__ import annotations

PROPERTY_INFO = {
    "relaxation": dict(
        name="Geometry optimization",
        category="structural",
        description=(
            "Relax atomic positions and lattice to the minimum-energy structure."
        ),
        expected_outputs=[
            "optimized_structure",
            "total_energy",
            "lattice_parameters",
            "convergence",
        ],
        visualization_types=["structure", "energy_convergence"],
        base_credits=1.0,
        order=10,
    ),
    "static": dict(
        name="Static total energy",
        category="electronic",
        description="Single-point self-consistent energy, forces and stress.",
        expected_outputs=["total_energy", "forces", "stress", "band_gap"],
        visualization_types=["structure"],
        base_credits=0.5,
        order=20,
    ),
    "band_structure": dict(
        name="Band structure",
        category="electronic",
        description="Electronic bands along the high-symmetry k-path.",
        expected_outputs=["band_structure", "band_gap"],
        visualization_types=["band_structure"],
        base_credits=2.0,
        order=30,
    ),
    "dos": dict(
        name="Density of states",
        category="electronic",
        description="Total and projected DOS from a dense uniform k-point mesh.",
        expected_outputs=["dos", "pdos", "band_gap"],
        visualization_types=["dos"],
        base_credits=2.0,
        order=40,
    ),
    "phonons": dict(
        name="Phonons",
        category="vibrational",
        description=(
            "Phonon dispersion, phonon DOS and harmonic thermodynamics (finite"
            " displacements, phonopy)."
        ),
        expected_outputs=["phonon_band_structure", "phonon_dos", "thermal_properties"],
        visualization_types=["phonon_dispersion", "phonon_dos"],
        base_credits=5.0,
        order=50,
    ),
    "elastic": dict(
        name="Elastic tensor",
        category="structural",
        description=(
            "Elastic constants, bulk and shear moduli from strained, relaxed structures"
            " (stress-strain fit)."
        ),
        expected_outputs=[
            "elastic_tensor",
            "bulk_modulus",
            "shear_modulus",
            "derived_properties",
        ],
        visualization_types=["tensor"],
        base_credits=5.0,
        order=60,
    ),
    "eos": dict(
        name="Equation of state",
        category="structural",
        description=(
            "Energy-volume curve from six fixed-volume calculations; equilibrium volume"
            " and bulk modulus."
        ),
        expected_outputs=["energy_volume_curve", "equilibrium_volume", "bulk_modulus"],
        visualization_types=["eos_curve"],
        base_credits=3.0,
        order=70,
    ),
    "formation_energy": dict(
        name="Formation and cohesive energy",
        category="structural",
        description=(
            "Total, cohesive and formation energy per atom with isolated atoms and"
            " elemental reference phases computed at the same settings; stability"
            " against the elements."
        ),
        expected_outputs=[
            "total_energy",
            "cohesive_energy",
            "formation_energy",
            "pressure",
        ],
        visualization_types=["table"],
        base_credits=3.0,
        order=80,
    ),
    "pdos": dict(
        name="Projected DOS and charges",
        category="electronic",
        description=(
            "Density of states projected on atoms and orbitals (s, p, d, f), Löwdin"
            " charges and charge transfer."
        ),
        expected_outputs=[
            "pdos",
            "orbital_contributions",
            "atomic_contributions",
            "lowdin_charges",
        ],
        visualization_types=["dos", "table"],
        base_credits=2.5,
        order=45,
    ),
    "charge_density": dict(
        name="Charge density and potential",
        category="electronic",
        description=(
            "Electron density, charge-density difference, electrostatic potential,"
            " electron localization function and spin density (cube files and planar"
            " averages), Löwdin charge transfer."
        ),
        expected_outputs=[
            "electron_density",
            "density_difference",
            "electrostatic_potential",
            "elf",
            "charge_transfer",
        ],
        visualization_types=["planar_average", "table"],
        base_credits=2.0,
        order=48,
    ),
    "magnetism": dict(
        name="Magnetic ordering",
        category="magnetic",
        description=(
            "Magnetic moments and energies of the non-magnetic, ferromagnetic and"
            " antiferromagnetic states; FM/AFM energy differences and the magnetic"
            " ground state."
        ),
        expected_outputs=[
            "magnetic_moments",
            "magnetic_ordering",
            "fm_afm_energy_difference",
        ],
        visualization_types=["table"],
        base_credits=4.0,
        order=90,
    ),
    "magnetic_anisotropy": dict(
        name="Magnetic anisotropy",
        category="magnetic",
        description=(
            "Magnetic anisotropy energy from spin-orbit-coupled calculations with the"
            " moments along [001], [100], [110] and [111]; easy and hard axes."
        ),
        expected_outputs=["magnetic_anisotropy_energy", "easy_axis"],
        visualization_types=["table"],
        base_credits=6.0,
        order=95,
    ),
    "thermal_expansion": dict(
        name="Quasi-harmonic thermodynamics",
        category="vibrational",
        description=(
            "Gibbs free energy, thermal expansion, temperature-dependent volume and"
            " bulk modulus and the constant-pressure heat capacity from phonons at"
            " several volumes (quasi-harmonic approximation)."
        ),
        expected_outputs=[
            "gibbs_free_energy",
            "thermal_expansion",
            "heat_capacity_p",
            "bulk_modulus_t",
        ],
        visualization_types=["line"],
        base_credits=10.0,
        order=55,
    ),
    "thermal_conductivity": dict(
        name="Lattice thermal conductivity",
        category="vibrational",
        description=(
            "Lattice thermal conductivity κ(T) from third-order force constants"
            " (phono3py, relaxation-time approximation)."
        ),
        expected_outputs=["lattice_thermal_conductivity"],
        visualization_types=["line"],
        base_credits=20.0,
        order=57,
    ),
    "molecular_dynamics": dict(
        name="Molecular dynamics",
        category="vibrational",
        description=(
            "Ab initio molecular dynamics at a set temperature (NVT, NPT or NVE):"
            " temperature and energy traces, radial distribution functions,"
            " coordination numbers, mean-square displacements and self-diffusion"
            " coefficients."
        ),
        expected_outputs=[
            "trajectory",
            "radial_distribution_function",
            "mean_square_displacement",
            "diffusion_coefficient",
        ],
        visualization_types=["line", "table"],
        base_credits=15.0,
        order=59,
    ),
    "optics": dict(
        name="Optical properties",
        category="optical",
        description=(
            "Dielectric function, absorption, reflectivity, refractive index,"
            " extinction coefficient, optical conductivity and interband transitions."
        ),
        expected_outputs=[
            "dielectric_function",
            "absorption",
            "reflectivity",
            "refractive_index",
            "optical_conductivity",
        ],
        visualization_types=["spectrum"],
        base_credits=4.0,
        order=100,
    ),
    "raman_ir": dict(
        name="Infrared and Raman spectra",
        category="vibrational",
        description=(
            "Γ-point phonon modes with infrared intensities and Raman activities, Born"
            " effective charges and the electronic dielectric tensor"
            " (density-functional perturbation theory)."
        ),
        expected_outputs=[
            "gamma_modes",
            "ir_intensities",
            "raman_activities",
            "born_charges",
            "dielectric_tensor",
        ],
        visualization_types=["spectrum", "table"],
        base_credits=6.0,
        order=58,
    ),
    "dielectric": dict(
        name="Dielectric, Born charges and piezoelectricity",
        category="optical",
        description=(
            "Electronic and static dielectric tensors, Born effective charges,"
            " piezoelectric and relaxed-ion elastic tensors and infrared-active modes"
            " (density-functional perturbation theory)."
        ),
        expected_outputs=[
            "dielectric_tensor",
            "born_charges",
            "piezoelectric_tensor",
            "ir_intensities",
        ],
        visualization_types=["tensor", "table"],
        base_credits=6.0,
        order=101,
    ),
    "polarization": dict(
        name="Electric polarization",
        category="transport",
        description=(
            "Berry-phase electric polarization of an insulator and the polarization"
            " quantum."
        ),
        expected_outputs=["polarization"],
        visualization_types=["table"],
        base_credits=2.0,
        order=106,
    ),
    "spin_orbit_bands": dict(
        name="Spin-orbit band structure",
        category="magnetic",
        description=(
            "Band structure with spin-orbit coupling (non-collinear spinors) compared"
            " with the scalar-relativistic bands: SOC splittings and the change of the"
            " gap."
        ),
        expected_outputs=["band_structure", "band_gap", "soc_gap_change"],
        visualization_types=["band_structure"],
        base_credits=4.0,
        order=96,
    ),
    "point_defects": dict(
        name="Point defects",
        category="defects",
        description=(
            "Formation energies of neutral vacancies, interstitials and substitutional"
            " dopants in a supercell, with relaxed positions."
        ),
        expected_outputs=[
            "vacancy_formation_energy",
            "interstitial_formation_energy",
            "substitution_energy",
        ],
        visualization_types=["table"],
        base_credits=10.0,
        order=110,
    ),
    "migration_barrier": dict(
        name="Migration barriers",
        category="defects",
        description=(
            "Vacancy-mediated migration barriers from climbing-image nudged elastic"
            " band calculations."
        ),
        expected_outputs=["migration_barrier", "energy_path"],
        visualization_types=["line"],
        base_credits=12.0,
        order=115,
    ),
    "surfaces": dict(
        name="Surface energy, work function and adsorption",
        category="surfaces",
        description=(
            "Surface energy of a facet, its work function and, optionally, adsorption"
            " energies of an adsorbate at the top, bridge and hollow sites."
        ),
        expected_outputs=["surface_energy", "work_function", "adsorption_energy"],
        visualization_types=["table", "planar_average"],
        base_credits=8.0,
        order=120,
    ),
    "transport": dict(
        name="Electronic transport",
        category="transport",
        description=(
            "Electrical conductivity, Seebeck coefficient, electronic thermal"
            " conductivity, power factor and mobility in the constant relaxation-time"
            " approximation (BoltzTraP2)."
        ),
        expected_outputs=[
            "electrical_conductivity",
            "seebeck_coefficient",
            "electronic_thermal_conductivity",
            "mobility",
        ],
        visualization_types=["line"],
        base_credits=4.0,
        order=105,
    ),
    "gw": dict(
        name="Quasiparticle gap (GW)",
        category="advanced",
        description=(
            "One-shot G₀W₀ quasiparticle energies: corrected band gap, band-edge"
            " shifts, renormalization factors and the quasiparticle band structure."
        ),
        expected_outputs=["quasiparticle_gap", "qp_corrections", "band_structure"],
        visualization_types=["band_structure", "table"],
        base_credits=20.0,
        order=130,
    ),
    "bse": dict(
        name="Excitons and optical absorption (BSE)",
        category="advanced",
        description=(
            "Optical absorption with electron-hole interaction from the Bethe-Salpeter"
            " equation: excitonic dielectric function, first excitonic peak and exciton"
            " binding estimate."
        ),
        expected_outputs=[
            "excitonic_dielectric_function",
            "absorption",
            "exciton_binding_energy",
        ],
        visualization_types=["spectrum"],
        base_credits=20.0,
        order=131,
    ),
    "dft_u": dict(
        name="DFT+U (Hubbard correction)",
        category="advanced",
        description=(
            "Ground state with a Hubbard U on the d or f shell compared with plain DFT:"
            " band gap, band edges and magnetic moments."
        ),
        expected_outputs=["band_gap", "magnetic_moments"],
        visualization_types=["table"],
        base_credits=4.0,
        order=132,
    ),
}

# (property, stages, relaxation rule) used by most programs
STANDARD_STAGES = {
    "relaxation": (["relax"], "always"),
    "static": (["static"], "optional"),
    "band_structure": (["static", "nscf_line"], "optional"),
    "dos": (["static", "nscf_uniform"], "optional"),
    "phonons": (["phonon_displacement", "phonon_analysis"], "always"),
    "elastic": (["elastic_deformation", "elastic_analysis"], "always"),
    "eos": (["eos_deformation", "eos_analysis"], "always"),
    "formation_energy": (["static", "energetics"], "optional"),
    "pdos": (["static", "nscf_uniform", "pdos"], "optional"),
    "charge_density": (["static", "charge"], "optional"),
    "magnetism": (["magnetic"], "optional"),
    "magnetic_anisotropy": (["magnetic_anisotropy"], "optional"),
    "thermal_expansion": (["qha"], "always"),
    "thermal_conductivity": (["thermal_conductivity"], "always"),
    "molecular_dynamics": (["md"], "optional"),
    "optics": (["optics"], "optional"),
    "raman_ir": (["dfpt"], "always"),
    "dielectric": (["dielectric"], "always"),
    "polarization": (["polarization"], "optional"),
    "spin_orbit_bands": (["soc_bands"], "optional"),
    "point_defects": (["defects"], "always"),
    "migration_barrier": (["migration"], "always"),
    "surfaces": (["surface"], "always"),
    "transport": (["static", "nscf_uniform", "transport"], "optional"),
    "gw": (["gw"], "optional"),
    "bse": (["bse"], "optional"),
    "dft_u": (["hubbard"], "optional"),
}


def property_doc(
    program_id: str,
    property_id: str,
    *,
    stages: list[str] | None = None,
    relaxation: str | None = None,
    description: str | None = None,
    **extra,
) -> dict:
    """Catalog document for a property of one program. Every property starts as
    "testing" and is shown to users in production only after it is validated on the
    cluster (webapp.md 5.3).
    """
    info = PROPERTY_INFO[property_id]
    default_stages, default_relax = STANDARD_STAGES[property_id]
    doc = {
        "program_id": program_id,
        "property_id": property_id,
        "name": info["name"],
        "category": info["category"],
        "description": description or info["description"],
        "enabled": True,
        "validation_status": "testing",
        "stages": stages or default_stages,
        "relaxation": relaxation or default_relax,
        "workflow_implementation": f"atomate2.{program_id}.{property_id}",
        "expected_outputs": info["expected_outputs"],
        "visualization_types": info["visualization_types"],
        "pricing": {"base_credits": info["base_credits"]},
        "order": info["order"],
    }
    doc.update(extra)
    return doc


def relax_first_param(applies_to: list[str]) -> dict:
    return {
        "key": "relax_first",
        "label": "Optimize geometry first",
        "program_key": None,
        "type": "bool",
        "default": True,
        "recommended": True,
        "applies_to": applies_to,
        "advanced": False,
        "description": (
            "Relax the structure before the property calculation. Phonons, elastic and "
            "equation-of-state calculations always relax first."
        ),
    }


def phonon_params(default_min_length: float = 12) -> list[dict]:
    return [
        {
            "key": "phonon_min_length",
            "label": "Supercell minimum length",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 8,
            "max": 25,
            "default": default_min_length,
            "recommended": 15,
            "applies_to": ["phonons"],
            "advanced": False,
            "description": (
                "Minimum supercell edge length for finite displacements. Larger is more"
                " accurate and costly."
            ),
        },
        {
            "key": "phonon_displacement",
            "label": "Displacement amplitude",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 0.005,
            "max": 0.05,
            "default": 0.01,
            "recommended": 0.01,
            "applies_to": ["phonons"],
            "advanced": True,
            "description": "Atomic displacement used to compute force constants.",
        },
    ]


def eos_strain_param() -> dict:
    return {
        "key": "eos_max_strain",
        "label": "Maximum volume strain",
        "program_key": None,
        "type": "float",
        "min": 0.02,
        "max": 0.15,
        "default": 0.05,
        "recommended": 0.05,
        "applies_to": ["eos"],
        "advanced": True,
        "description": (
            "Linear strain range ±x applied to the lattice for the six"
            " equation-of-state volumes."
        ),
    }


def standard_profiles(program_id: str, levels: dict[str, dict]) -> list[dict]:
    """Quick / Standard / Accurate / High accuracy / Custom (Custom starts from
    Standard and is editable)."""
    meta = [
        (
            "quick",
            "Quick",
            "Fast screening; loose convergence. Not for publication-quality numbers.",
        ),
        ("standard", "Standard", "Balanced accuracy and cost; a good default."),
        ("accurate", "Accurate", "Tighter convergence and denser meshes."),
        (
            "high_accuracy",
            "High accuracy",
            "Very tight convergence for benchmark-quality results; expensive.",
        ),
    ]
    profiles = [
        {
            "program_id": program_id,
            "enabled": True,
            "profile_id": pid,
            "name": name,
            "editable": False,
            "order": 10 * (i + 1),
            "description": desc,
            "defaults": dict(levels[pid]),
        }
        for i, (pid, name, desc) in enumerate(meta)
        if pid in levels
    ]
    profiles.append(
        {
            "program_id": program_id,
            "enabled": True,
            "profile_id": "custom",
            "name": "Custom",
            "editable": True,
            "order": 50,
            "description": "Start from Standard and adjust individual parameters.",
            "defaults": dict(levels["standard"]),
        }
    )
    return profiles


# --- parameters shared between programs -----------------------------------------------


def shared_parameters(
    *keys: str,
    sources: tuple[str, ...] = ("abinit", "qe"),
    keep_program_key: bool = False,
    applies: tuple[str, ...] | list[str] | None = None,
) -> list[dict]:
    """Program-independent parameters, defined once in another program's catalog: the
    Quantum ESPRESSO catalog, or the ABINIT catalog for charged defects and DFT+U
    (later ``sources`` win). ``program_key`` is cleared (the parameter has no keyword
    in the borrowing program) unless ``keep_program_key``; ``applies`` overrides
    ``applies_to``."""
    import importlib

    by_key: dict[str, dict] = {}
    for name in sources:
        catalog = importlib.import_module(
            f"backend.engines.workflow.adapters.{name}.catalog"
        )
        by_key.update({p["key"]: p for p in catalog.PROGRAM["parameter_schema"]})
    out = []
    for key in keys:
        param = dict(by_key[key])
        if not keep_program_key:
            param["program_key"] = None
        if applies is not None:
            param["applies_to"] = list(applies)
        out.append(param)
    return out


def applies_to(param: dict, *properties: str) -> dict:
    """``param`` restricted to ``properties``."""
    return {**param, "applies_to": list(properties)}
