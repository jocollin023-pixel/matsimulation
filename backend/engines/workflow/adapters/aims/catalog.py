"""Default FHI-aims catalog (atomate2.aims + pymatgen-io-aims, verified against atomate2
0.1.7).

FHI-aims is an all-electron DFT code with numeric atom-centred orbitals. Basis
quality is chosen with the species defaults level (light, intermediate, tight);
the HPC administrator sets ``AIMS_SPECIES_DIR`` (the species_defaults root) and
the FHI-aims command for atomate2 in the workflow environment.

Relaxation, static, band structure, phonons, elastic constants and the equation of
state are atomate2 stages; every other property is a property engine in this
package (docs/modeling program/aims-properties.md).

Every property starts as "testing" and is validated on the cluster first.
"""

from backend.engines.workflow.adapters.catalog_common import (
    applies_to,
    eos_strain_param,
    phonon_params,
    property_doc,
    relax_first_param,
    shared_parameters,
    standard_profiles,
)

PROGRAM_ID = "aims"


RELAX_FIRST = [
    "static",
    "band_structure",
    "dos",
    "pdos",
    "charge_density",
    "formation_energy",
    "polarization",
    "molecular_dynamics",
    "magnetism",
    "dft_u",
    "optics",
    "transport",
    "spin_orbit_bands",
    "gw",
]
MD_ENSEMBLES = (
    ("NVT", "NVT (Bussi-Donadio-Parrinello thermostat)"),
    ("NVE", "NVE (no thermostat)"),
)
_PHONON_MIN_LENGTH, _PHONON_DISPLACEMENT = phonon_params()

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "FHI-aims",
    "description": (
        "All-electron DFT with numeric atom-centred orbitals; accurate for heavy"
        " elements."
    ),
    "enabled": True,
    "order": 40,
    "version_info": (
        "Installed and licensed on the HPC cluster with its species defaults (see the"
        " HPC administrator)."
    ),
    "workflow_implementation": "aims",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 200},
    "pricing": {"credits_per_core_hour": 1.0},
    "execution": {"exec_config": None},
    "estimation_model": {
        "reference_sites": 10,
        "size_exponent": 2.0,
        "basis_factors": {"light": 1.0, "intermediate": 1.8, "tight": 3.0},
        "basis_exponent": 1.0,
        "reference_kpoints": 64,
        "spin_polarized_factor": 1.6,
        "walltime_safety_factor": 1.5,
        # engines: cost of one SCF of their cell, multiplied by their number of
        # calculations (adapter)
        "stage_core_hours": {
            "relax": 4.0,
            "static": 1.0,
            "bands": 1.5,
            "phonon_displacement": 1.0,
            "phonon_analysis": 0.05,
            "elastic_deformation": 2.5,
            "elastic_analysis": 0.05,
            "eos_deformation": 2.5,
            "eos_analysis": 0.02,
            "dos": 1.5,
            "charge": 1.2,
            "energetics": 0.5,
            "surface": 1.0,
            "qha": 1.0,
            "dielectric": 1.5,
            "polarization": 1.2,
            "md": 0.25,
            "magnetic": 1.2,
            "hubbard": 1.2,
            "defects": 1.0,
            "migration": 1.0,
            "optics": 2.0,
            "transport": 1.5,
            "soc_bands": 1.8,
            "gw": 1.0,
        },
    },
    "parameter_schema": [
        {
            "key": "basis",
            "label": "Basis set (species defaults)",
            "program_key": "species_dir",
            "type": "choice",
            "choices": [
                {"value": "light", "label": "Light"},
                {"value": "intermediate", "label": "Intermediate"},
                {"value": "tight", "label": "Tight"},
            ],
            "default": "light",
            "recommended": "intermediate",
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Numeric atom-centred basis quality. Tight is converged but much more"
                " expensive."
            ),
        },
        {
            "key": "k_density",
            "label": "k-point density",
            "program_key": "k_grid",
            "type": "float",
            "unit": "k-points/Å⁻¹",
            "min": 1,
            "max": 15,
            "default": 5,
            "recommended": 6,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Linear k-point density of the SCF mesh (points per reciprocal"
                " ångström)."
            ),
        },
        {
            "key": "sc_accuracy_rho",
            "label": "SCF density convergence",
            "program_key": "sc_accuracy_rho",
            "type": "float",
            "unit": None,
            "min": 1e-8,
            "max": 1e-3,
            "default": 1e-5,
            "recommended": 1e-6,
            "applies_to": ["*"],
            "advanced": True,
            "description": "Convergence criterion for the electron density.",
        },
        {
            "key": "spin",
            "label": "Spin polarization",
            "program_key": "spin",
            "type": "choice",
            "choices": [
                {"value": "none", "label": "Non-spin-polarized"},
                {"value": "collinear", "label": "Collinear"},
            ],
            "default": "none",
            "recommended": "none",
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Collinear spin needs initial magnetic moments in the structure."
            ),
        },
        {
            "key": "relax_max_force",
            "label": "Force convergence",
            "program_key": "relax_geometry",
            "type": "float",
            "unit": "eV/Å",
            "min": 1e-4,
            "max": 0.1,
            "default": 1e-3,
            "recommended": 1e-3,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Geometry optimization stops when all forces are below this value."
            ),
        },
        relax_first_param(RELAX_FIRST),
        {
            "key": "band_density",
            "label": "Band path density",
            "program_key": None,
            "type": "int",
            "unit": "k-points/Å⁻¹",
            "min": 10,
            "max": 100,
            "default": 20,
            "recommended": 20,
            "applies_to": ["band_structure", "spin_orbit_bands", "gw"],
            "advanced": True,
            "description": (
                "Number of k-points per reciprocal ångström along the high-symmetry"
                " path."
            ),
        },
        {
            "key": "dos_k_density",
            "label": "DOS k-point density",
            "program_key": "k_grid",
            "type": "float",
            "unit": "k-points/Å⁻¹",
            "min": 2,
            "max": 30,
            "default": 10,
            "recommended": 12,
            "applies_to": ["dos", "pdos", "optics", "transport"],
            "advanced": True,
            "description": (
                "Denser k-point mesh for the DOS, the dielectric function and the"
                " transport band energies."
            ),
        },
        applies_to(_PHONON_MIN_LENGTH, "phonons", "thermal_expansion"),
        applies_to(_PHONON_DISPLACEMENT, "phonons", "thermal_expansion", "dielectric"),
        eos_strain_param(),
        applies_to(
            shared_parameters("reference_box")[0],
            "formation_energy",
            "surfaces",
            "point_defects",
        ),
        *shared_parameters(
            "surface_miller", "slab_thickness", "slab_vacuum", "adsorbate"
        ),
        applies_to(shared_parameters("thermal_t_max")[0], "thermal_expansion"),
        *[
            applies_to(p, "thermal_expansion")
            for p in shared_parameters("qha_points", "qha_strain")
        ],
        {
            "key": "md_ensemble",
            "label": "Ensemble",
            "program_key": "MD_run",
            "type": "choice",
            "choices": [{"value": v, "label": label} for v, label in MD_ENSEMBLES],
            "default": "NVT",
            "recommended": "NVT",
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": (
                "Thermodynamic ensemble of the molecular dynamics run (FHI-aims has no"
                " barostat)."
            ),
        },
        {
            "key": "md_temperature",
            "label": "Temperature",
            "program_key": "MD_run",
            "type": "float",
            "unit": "K",
            "min": 10,
            "max": 5000,
            "default": 300,
            "recommended": 300,
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": "Target temperature (and of the initial velocities).",
        },
        {
            "key": "md_steps",
            "label": "Steps",
            "program_key": "MD_run",
            "type": "int",
            "unit": None,
            "min": 100,
            "max": 100000,
            "default": 2000,
            "recommended": 5000,
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": "Number of MD steps; each costs about one SCF.",
        },
        {
            "key": "md_timestep",
            "label": "Time step",
            "program_key": "MD_time_step",
            "type": "float",
            "unit": "fs",
            "min": 0.1,
            "max": 5.0,
            "default": 1.0,
            "recommended": 1.0,
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": "Integration time step; use 0.5 fs with hydrogen.",
        },
        {
            "key": "md_min_length",
            "label": "MD supercell width",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 4,
            "max": 30,
            "default": 8,
            "recommended": 10,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": "The run uses a supercell at least this wide.",
        },
        {
            "key": "md_equilibration",
            "label": "Equilibration fraction",
            "program_key": None,
            "type": "float",
            "unit": None,
            "min": 0.0,
            "max": 0.8,
            "default": 0.2,
            "recommended": 0.2,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": (
                "Leading fraction of the trajectory left out of the averages, g(r) and"
                " diffusion."
            ),
        },
        *shared_parameters(
            "defect_min_length",
            "defect_dopant",
            "defect_max_interstitials",
            "defect_charges",
            "defect_dielectric",
            "neb_images",
            "neb_fmax",
            "hubbard_u",
            "hubbard_j",
            "optics_broadening",
            "optics_max_energy",
            "transport_tau_fs",
            "transport_t_max",
        ),
        {
            "key": "gw_frequency_points",
            "label": "GW frequency points",
            "program_key": "frequency_points",
            "type": "int",
            "unit": None,
            "min": 10,
            "max": 200,
            "default": 40,
            "recommended": 60,
            "applies_to": ["gw"],
            "advanced": True,
            "description": (
                "Imaginary frequencies of the self-energy before analytic continuation."
            ),
        },
    ],
}

PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation"),
    property_doc(PROGRAM_ID, "static"),
    property_doc(
        PROGRAM_ID,
        "band_structure",
        stages=["bands"],
        description=(
            "Electronic bands along the high-symmetry k-path (SCF with band output)."
        ),
    ),
    property_doc(PROGRAM_ID, "phonons"),
    property_doc(PROGRAM_ID, "elastic"),
    property_doc(PROGRAM_ID, "eos"),
    property_doc(
        PROGRAM_ID,
        "dos",
        stages=["dos"],
        workflow_implementation="aims.electronic.dos",
        description=(
            "Total density of states on a dense k-point mesh (FHI-aims output dos)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "pdos",
        stages=["dos"],
        workflow_implementation="aims.electronic.dos",
        description=(
            "Density of states projected on elements and angular momenta (s, p, d, f;"
            " FHI-aims species_proj_dos), with Hirshfeld and Mulliken charges."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "charge_density",
        stages=["charge"],
        workflow_implementation="aims.electronic.charge",
        description=(
            "All-electron density, spin density, Hartree potential and electron"
            " localization function (cube files and planar averages), Hirshfeld and"
            " Mulliken charges."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "formation_energy",
        stages=["energetics"],
        workflow_implementation="aims.energetics",
    ),
    property_doc(
        PROGRAM_ID,
        "surfaces",
        workflow_implementation="aims.surfaces.slab",
        description=(
            "Surface energy of a relaxed slab, work function from FHI-aims'"
            " dipole-corrected vacuum levels and adsorption energies at the top, bridge"
            " and hollow sites."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_expansion",
        workflow_implementation="aims.vibrations.qha",
        description=(
            "Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp"
            " from phonons at several volumes (phonopy QHA with FHI-aims forces)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dielectric",
        workflow_implementation="aims.response.dielectric",
        description=(
            "ε∞ from DFPT, Born effective charges from Berry-phase polarizations of"
            " displaced cells, Γ phonons and infrared intensities, ionic and static"
            " dielectric tensors ε0 and the relaxed-ion piezoelectric tensor."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "polarization",
        workflow_implementation="aims.response.berry",
        description=(
            "Berry-phase electric polarization of an insulator and the polarization"
            " quantum."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "molecular_dynamics",
        workflow_implementation="aims.dynamics.md",
        description=(
            "Born-Oppenheimer molecular dynamics (NVT or NVE) in a supercell:"
            " temperature and energy traces, radial distribution functions,"
            " coordination, mean-square displacement and diffusion coefficients."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "magnetism",
        workflow_implementation="aims.correlated.orderings",
        description=(
            "Non-magnetic, ferromagnetic and antiferromagnetic configurations:"
            " energies, Mulliken moments, magnetic ground state and J₁ estimate."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dft_u",
        workflow_implementation="aims.correlated.hubbard",
        description=(
            "DFT+U (plus_u on the d or f shell, U_eff = U − J) against U = 0: band gap"
            " and magnetic moments."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "point_defects",
        workflow_implementation="aims.defects.study",
        description=(
            "Vacancies, interstitials, substitutions and dopant-vacancy complexes in a"
            " supercell: formation energies of every charge state with image and"
            " alignment corrections, transition and optical levels, Kohn-Sham levels,"
            " moments and density differences."
        ),
    ),
    property_doc(
        PROGRAM_ID, "migration_barrier", workflow_implementation="aims.defects.neb"
    ),
    property_doc(
        PROGRAM_ID,
        "optics",
        workflow_implementation="aims.response.optics",
        description=(
            "Independent-particle dielectric function ε(ω) from the Kohn-Sham states"
            " (compute_dielectric): absorption, refractive index, extinction,"
            " reflectivity and optical conductivity."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "transport",
        stages=["transport"],
        workflow_implementation="aims.transport.boltztrap2",
        requires=["BoltzTraP2"],
    ),
    property_doc(
        PROGRAM_ID,
        "spin_orbit_bands",
        workflow_implementation="aims.electronic.soc_bands",
        description=(
            "Band structure with spin-orbit coupling in second variation, compared with"
            " the scalar-relativistic bands of the same run."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "gw",
        workflow_implementation="aims.correlated.gw",
        description=(
            "Periodic one-shot G₀W₀ quasiparticle band gap, band-edge shifts and"
            " quasiparticle bands along the high-symmetry path."
        ),
    ),
]
PROPERTIES.sort(key=lambda p: p["order"])

# DFPT (dielectric) works with LDA/GGA only; hybrids and dispersion-corrected methods
# offer everything else
DFPT_FREE = [p["property_id"] for p in PROPERTIES if p["property_id"] != "dielectric"]

METHODS = [
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe",
        "name": "PBE",
        "category": "GGA",
        "enabled": True,
        "description": "Standard GGA functional (scalar-relativistic atomic ZORA).",
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"xc": "pbe"},
        "order": 10,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbesol",
        "name": "PBEsol",
        "category": "GGA",
        "enabled": True,
        "description": "GGA revised for solids; better lattice constants than PBE.",
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"xc": "pbesol"},
        "order": 20,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe_ts",
        "name": "PBE+TS",
        "category": "GGA + dispersion",
        "enabled": True,
        "description": (
            "PBE with the Tkatchenko-Scheffler dispersion correction"
            " (Hirshfeld-partitioned C6 coefficients) for layered, molecular and"
            " adsorption systems."
        ),
        "cost_factor": 1.0,
        "supported_properties": DFPT_FREE,
        "program_settings": {"xc": "pbe", "vdw": "ts"},
        "order": 30,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe_mbd",
        "name": "PBE+MBD",
        "category": "GGA + dispersion",
        "enabled": True,
        "description": (
            "PBE with many-body dispersion (MBD@rsSCS): collective screening beyond "
            "pairwise corrections."
        ),
        "cost_factor": 1.1,
        "supported_properties": DFPT_FREE,
        "program_settings": {"xc": "pbe", "vdw": "mbd"},
        "order": 40,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe0",
        "name": "PBE0",
        "category": "Hybrid",
        "enabled": True,
        "description": (
            "PBE0 hybrid (25 % exact exchange) with k-points (resolution of identity,"
            " LVL)."
        ),
        "cost_factor": 6.0,
        "supported_properties": DFPT_FREE,
        "program_settings": {"xc": "pbe0"},
        "order": 50,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "hse06",
        "name": "HSE06",
        "category": "Hybrid",
        "enabled": True,
        "description": (
            "HSE06 screened hybrid (ω = 0.11 bohr⁻¹) with k-points; much better band"
            " gaps than PBE."
        ),
        "cost_factor": 6.0,
        "supported_properties": DFPT_FREE,
        "program_settings": {"xc": "hse06"},
        "order": 60,
    },
]

PROFILES = standard_profiles(
    PROGRAM_ID,
    {
        "quick": {
            "basis": "light",
            "k_density": 3,
            "sc_accuracy_rho": 1e-4,
            "relax_max_force": 1e-2,
            "band_density": 15,
            "phonon_min_length": 10,
            "dos_k_density": 6,
        },
        "standard": {
            "basis": "light",
            "k_density": 5,
            "sc_accuracy_rho": 1e-5,
            "relax_max_force": 1e-3,
            "band_density": 20,
            "phonon_min_length": 12,
            "dos_k_density": 10,
        },
        "accurate": {
            "basis": "intermediate",
            "k_density": 7,
            "sc_accuracy_rho": 1e-6,
            "relax_max_force": 5e-4,
            "band_density": 30,
            "phonon_min_length": 15,
            "dos_k_density": 14,
        },
        "high_accuracy": {
            "basis": "tight",
            "k_density": 9,
            "sc_accuracy_rho": 1e-7,
            "relax_max_force": 1e-4,
            "band_density": 40,
            "phonon_min_length": 18,
            "dos_k_density": 18,
        },
    },
)
