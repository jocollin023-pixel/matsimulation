"""Default CP2K catalog (atomate2.cp2k, verified against atomate2 0.1.7).

CP2K uses mixed Gaussian and plane-wave basis sets (GPW). atomate2's default basis sets
(MOLOPT-UZH, with ADMM auxiliary bases) and GTH pseudopotentials are made for PBE, so
the methods are PBE, PBE with D3(BJ) dispersion and the PBE-based hybrids PBE0 and HSE06
(ADMM, Γ point). The HPC administrator must install CP2K and configure the CP2K command
for atomate2 in the workflow environment. Property engines beyond the atomate2 stages
are in this package (docs/modeling program/cp2k-properties.md).

Every property starts as "testing" and is validated end to end on the cluster
before users see it in production. The stage costs are uncalibrated starting
points; tune them from ``sacct`` accounting data.
"""

from backend.engines.workflow.adapters.catalog_common import (
    applies_to,
    property_doc,
    relax_first_param,
    shared_parameters,
    standard_profiles,
)

PROGRAM_ID = "cp2k"


RELAX_FIRST = [
    "static",
    "band_structure",
    "dos",
    "formation_energy",
    "pdos",
    "charge_density",
    "polarization",
    "molecular_dynamics",
    "magnetism",
    "dft_u",
    "optics",
    "transport",
]
GAMMA_SUPERCELL = ["pdos", "dielectric", "polarization", "dft_u", "optics"]
MD_ENSEMBLES = (
    ("NVT", "NVT (CSVR thermostat)"),
    ("NPT_I", "NPT, isotropic cell"),
    ("NVE", "NVE (no thermostat)"),
)

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "CP2K",
    "description": (
        "Gaussian and plane-wave DFT (GPW) for periodic systems; efficient for large"
        " cells."
    ),
    "enabled": True,
    "order": 20,
    "version_info": (
        "Installed on the HPC cluster with its basis-set and pseudopotential data (see"
        " the HPC administrator)."
    ),
    "workflow_implementation": "cp2k",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 500},
    "pricing": {"credits_per_core_hour": 1.0},
    "execution": {"exec_config": None},
    "estimation_model": {
        "reference_sites": 20,
        "size_exponent": 2.0,
        "reference_cutoff": 500,
        "basis_exponent": 1.5,
        "reference_kpoints": 8,
        "spin_polarized_factor": 1.6,
        "walltime_safety_factor": 1.5,
        # engines: cost of one SCF of their cell, multiplied by their number of
        # calculations (adapter)
        "stage_core_hours": {
            "relax": 3.0,
            "static": 0.6,
            "nscf_line": 1.0,
            "nscf_uniform": 1.2,
            "eos": 0.6,
            "elastic": 0.6,
            "energetics": 0.3,
            "pdos": 0.6,
            "charge": 0.8,
            "surface": 0.6,
            "phonons": 0.6,
            "qha": 0.6,
            "dielectric": 0.6,
            "polarization": 0.6,
            "md": 0.6,
            "magnetic": 0.8,
            "hubbard": 0.8,
            "defects": 0.6,
            "migration": 0.6,
            "optics": 1.5,
            "transport": 1.0,
        },
    },
    "parameter_schema": [
        {
            "key": "cutoff",
            "label": "Density cutoff",
            "program_key": "CUTOFF",
            "type": "float",
            "unit": "Ry",
            "min": 200,
            "max": 1500,
            "default": 500,
            "recommended": 600,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Plane-wave cutoff of the finest multigrid for the electron density."
            ),
        },
        {
            "key": "rel_cutoff",
            "label": "Relative cutoff",
            "program_key": "REL_CUTOFF",
            "type": "float",
            "unit": "Ry",
            "min": 30,
            "max": 100,
            "default": 50,
            "recommended": 60,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Cutoff that decides which multigrid level each Gaussian is mapped"
                " onto."
            ),
        },
        {
            "key": "eps_scf",
            "label": "SCF convergence",
            "program_key": "EPS_SCF",
            "type": "float",
            "unit": None,
            "min": 1e-9,
            "max": 1e-4,
            "default": 1e-6,
            "recommended": 1e-7,
            "applies_to": ["*"],
            "advanced": True,
            "description": "Target accuracy of the self-consistent field loop.",
        },
        {
            "key": "kpoint_density",
            "label": "k-point density",
            "program_key": "KPOINTS",
            "type": "int",
            "unit": "k-points/Å⁻³",
            "min": 10,
            "max": 1000,
            "default": 64,
            "recommended": 100,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Reciprocal-space density of the SCF k-point mesh. Large cells need few"
                " k-points."
            ),
        },
        {
            "key": "smearing",
            "label": "Fermi-Dirac smearing",
            "program_key": "SMEAR",
            "type": "bool",
            "default": False,
            "recommended": False,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Use electronic smearing (needed for metals; disables orbital"
                " transformation)."
            ),
        },
        {
            "key": "max_force",
            "label": "Force convergence",
            "program_key": "MAX_FORCE",
            "type": "float",
            "unit": "Ha/Bohr",
            "min": 1e-5,
            "max": 3e-3,
            "default": 4.5e-4,
            "recommended": 3e-4,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Geometry optimizations inside the property engines stop when every "
                "force is below this value."
            ),
        },
        {
            "key": "relax_steps",
            "label": "Maximum relaxation steps",
            "program_key": "MAX_ITER",
            "type": "int",
            "unit": None,
            "min": 10,
            "max": 1000,
            "default": 200,
            "recommended": 200,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Upper limit on optimizer steps of the relaxations inside property "
                "engines."
            ),
        },
        relax_first_param(RELAX_FIRST),
        {
            "key": "band_line_density",
            "label": "Band path density",
            "program_key": None,
            "type": "int",
            "unit": "k-points/Å⁻¹",
            "min": 10,
            "max": 100,
            "default": 20,
            "recommended": 20,
            "applies_to": ["band_structure"],
            "advanced": True,
            "description": (
                "Number of k-points per reciprocal ångström along the high-symmetry"
                " path."
            ),
        },
        {
            "key": "dos_kpoint_density",
            "label": "DOS k-point density",
            "program_key": "KPOINTS",
            "type": "int",
            "unit": "k-points/Å⁻³",
            "min": 50,
            "max": 3000,
            "default": 300,
            "recommended": 500,
            "applies_to": ["dos", "transport"],
            "advanced": True,
            "description": (
                "Denser uniform mesh used for the DOS calculation and the transport"
                " band energies."
            ),
        },
        *shared_parameters("eos_points", "eos_strain", "elastic_strain"),
        applies_to(
            shared_parameters("reference_box")[0],
            "formation_energy",
            "surfaces",
            "point_defects",
        ),
        {
            "key": "gamma_min_length",
            "label": "Γ-point supercell width",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 8,
            "max": 30,
            "default": 12,
            "recommended": 15,
            "applies_to": GAMMA_SUPERCELL,
            "advanced": True,
            "description": (
                "CP2K's orbital projections, Berry phase and periodic electric field"
                " work at the Γ point only: these properties run in a supercell at"
                " least this wide."
            ),
        },
        {
            "key": "pdos_nlumo",
            "label": "Empty states per cell",
            "program_key": "NLUMO",
            "type": "int",
            "unit": None,
            "min": 0,
            "max": 200,
            "default": 20,
            "recommended": 20,
            "applies_to": ["pdos"],
            "advanced": True,
            "description": (
                "Unoccupied orbitals (per cell of the structure) in the projected DOS."
            ),
        },
        *shared_parameters(
            "surface_miller", "slab_thickness", "slab_vacuum", "adsorbate"
        ),
        applies_to(
            shared_parameters("phonon_min_length")[0], "phonons", "thermal_expansion"
        ),
        applies_to(
            shared_parameters("phonon_displacement")[0],
            "phonons",
            "thermal_expansion",
            "dielectric",
        ),
        applies_to(
            shared_parameters("thermal_t_max")[0], "phonons", "thermal_expansion"
        ),
        *[
            applies_to(p, "thermal_expansion")
            for p in shared_parameters("qha_points", "qha_strain")
        ],
        {
            "key": "md_ensemble",
            "label": "Ensemble",
            "program_key": "ENSEMBLE",
            "type": "choice",
            "choices": [{"value": v, "label": label} for v, label in MD_ENSEMBLES],
            "default": "NVT",
            "recommended": "NVT",
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": "Thermodynamic ensemble of the molecular dynamics run.",
        },
        {
            "key": "md_temperature",
            "label": "Temperature",
            "program_key": "TEMPERATURE",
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
            "program_key": "STEPS",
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
            "program_key": "TIMESTEP",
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
            "key": "md_pressure",
            "label": "Pressure (NPT)",
            "program_key": "PRESSURE",
            "type": "float",
            "unit": "GPa",
            "min": -10,
            "max": 500,
            "default": 0.0,
            "recommended": 0.0,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": "Target pressure of the NPT ensemble.",
        },
        {
            "key": "md_min_length",
            "label": "MD supercell width",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 6,
            "max": 30,
            "default": 10,
            "recommended": 12,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": "The run uses a Γ-point supercell at least this wide.",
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
            "transport_tau_fs",
            "transport_t_max",
        ),
        {
            "key": "tddfpt_states",
            "label": "Excited states",
            "program_key": "NSTATES",
            "type": "int",
            "unit": None,
            "min": 1,
            "max": 200,
            "default": 10,
            "recommended": 20,
            "applies_to": ["optics"],
            "advanced": False,
            "description": (
                "Number of TDDFT excitations computed; the spectrum covers energies up"
                " to the highest one."
            ),
        },
    ],
}

PROPERTIES = [
    property_doc(
        PROGRAM_ID,
        "relaxation",
        description="Optimize atomic positions and cell parameters (CP2K CELL_OPT).",
    ),
    property_doc(PROGRAM_ID, "static"),
    property_doc(PROGRAM_ID, "band_structure"),
    property_doc(PROGRAM_ID, "dos"),
    property_doc(
        PROGRAM_ID,
        "eos",
        stages=["eos"],
        workflow_implementation="cp2k.mechanics.eos",
        description=(
            "Energy-volume curve with positions relaxed at each volume; equilibrium"
            " volume, lattice parameters and structure, bulk modulus B₀ and B₀′,"
            " pressure and enthalpy H = E + PV at every volume."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "elastic",
        stages=["elastic"],
        workflow_implementation="cp2k.mechanics.elastic",
        description=(
            "Elastic constants Cij from stress-strain with CP2K's analytical stress"
            " (relaxed ions); bulk, shear and Young's moduli, Poisson's ratio,"
            " anisotropy index and the Born mechanical-stability test."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "formation_energy",
        stages=["energetics"],
        workflow_implementation="cp2k.energetics",
    ),
    property_doc(
        PROGRAM_ID,
        "pdos",
        stages=["pdos"],
        workflow_implementation="cp2k.electronic.pdos",
        description=(
            "Density of states projected on elements and angular momenta (s, p, d, f)"
            " from the Γ-point orbitals of a supercell, with Hirshfeld and Mulliken"
            " charges."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "charge_density",
        stages=["charge"],
        workflow_implementation="cp2k.electronic.charge",
        description=(
            "Electron and spin density, Hartree potential and electron localization"
            " function (cube files and planar averages), Hirshfeld charges and charge"
            " transfer."
        ),
    ),
    property_doc(PROGRAM_ID, "surfaces", workflow_implementation="cp2k.surfaces.slab"),
    property_doc(
        PROGRAM_ID,
        "phonons",
        stages=["phonons"],
        workflow_implementation="cp2k.vibrations.phonons",
        description=(
            "Phonon dispersion and DOS from finite displacements (phonopy) with CP2K"
            " forces, Γ frequencies, dynamical stability and the harmonic F, S, Cv"
            " and U."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_expansion",
        workflow_implementation="cp2k.vibrations.qha",
        description=(
            "Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp"
            " from phonons at several volumes (phonopy QHA)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dielectric",
        workflow_implementation="cp2k.response.dielectric",
        description=(
            "ε∞ and Born effective charges from finite periodic electric fields (Berry"
            " phase), Γ phonons and infrared intensities, ionic and static dielectric"
            " tensors ε0 and the relaxed-ion piezoelectric tensor (finite differences"
            " in a Γ-point supercell)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "polarization",
        workflow_implementation="cp2k.response.berry",
        description=(
            "Berry-phase electric polarization of an insulator (Γ-point supercell) and"
            " the polarization quantum."
        ),
    ),
    property_doc(
        PROGRAM_ID, "molecular_dynamics", workflow_implementation="cp2k.dynamics.md"
    ),
    property_doc(
        PROGRAM_ID,
        "magnetism",
        workflow_implementation="cp2k.magnetism.orderings",
        description=(
            "Non-magnetic, ferromagnetic and antiferromagnetic configurations"
            " (unrestricted Kohn-Sham): energies, moments, magnetic ground state, J₁"
            " estimate and spin density."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dft_u",
        workflow_implementation="cp2k.magnetism.hubbard",
        description=(
            "DFT+U (Dudarev, Mulliken projectors) on the d or f shell against U = 0:"
            " band gap and magnetic moments (Γ-point supercell)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "point_defects",
        workflow_implementation="cp2k.defects.study",
        description=(
            "Vacancies, interstitials, substitutions and dopant-vacancy complexes in a"
            " Γ-point supercell: formation energies of every charge state with image"
            " and alignment corrections, transition and optical levels, Kohn-Sham"
            " levels, moments and density differences."
        ),
    ),
    property_doc(
        PROGRAM_ID, "migration_barrier", workflow_implementation="cp2k.defects.neb"
    ),
    property_doc(
        PROGRAM_ID,
        "optics",
        workflow_implementation="cp2k.excited.tddfpt",
        description=(
            "Excitation energies and oscillator strengths from linear-response TDDFT"
            " (TDDFPT, Γ-point supercell; hybrids with ADMM), optical gap and the"
            " absorption spectrum, refractive index, reflectivity and optical"
            " conductivity built from the excitations."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "transport",
        stages=["transport"],
        workflow_implementation="cp2k.transport.boltztrap2",
        requires=["BoltzTraP2"],
    ),
]
PROPERTIES.sort(key=lambda p: p["order"])

# hybrids run at the Γ point: no k-point band structure or uniform-mesh DOS
HYBRID_PROPERTIES = [
    p["property_id"]
    for p in PROPERTIES
    if p["property_id"] not in ("band_structure", "dos")
]

METHODS = [
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe",
        "name": "PBE",
        "category": "GGA",
        "enabled": True,
        "description": (
            "Standard GGA functional with GTH-PBE pseudopotentials and DZVP-MOLOPT"
            " basis sets."
        ),
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"xc_functionals": ["PBE"]},
        "order": 10,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe_d3",
        "name": "PBE-D3(BJ)",
        "category": "GGA + dispersion",
        "enabled": True,
        "description": (
            "PBE with Grimme's D3 dispersion correction (Becke-Johnson damping) for "
            "layered, molecular and adsorption systems."
        ),
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"xc_functionals": ["PBE"], "vdw": "DFTD3(BJ)"},
        "order": 20,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe0",
        "name": "PBE0",
        "category": "Hybrid",
        "enabled": True,
        "description": (
            "PBE0 hybrid (25 % exact exchange, truncated Coulomb operator) with the"
            " auxiliary density matrix method (ADMM); Γ point only, so use supercells"
            " at least ~12 Å wide."
        ),
        "cost_factor": 8.0,
        "supported_properties": HYBRID_PROPERTIES,
        "program_settings": {
            "xc_functionals": ["PBE"],
            "hybrid": {"hybrid_functional": "PBE0"},
        },
        "order": 30,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "hse06",
        "name": "HSE06",
        "category": "Hybrid",
        "enabled": True,
        "description": (
            "HSE06 screened hybrid with ADMM; better band gaps than PBE. Γ point only,"
            " so use supercells at least ~12 Å wide."
        ),
        "cost_factor": 8.0,
        "supported_properties": HYBRID_PROPERTIES,
        "program_settings": {
            "xc_functionals": ["PBE"],
            "hybrid": {"hybrid_functional": "HSE06"},
        },
        "order": 40,
    },
]

PROFILES = standard_profiles(
    PROGRAM_ID,
    {
        "quick": {
            "cutoff": 350,
            "rel_cutoff": 40,
            "eps_scf": 1e-5,
            "kpoint_density": 30,
            "band_line_density": 15,
            "dos_kpoint_density": 150,
        },
        "standard": {
            "cutoff": 500,
            "rel_cutoff": 50,
            "eps_scf": 1e-6,
            "kpoint_density": 64,
            "band_line_density": 20,
            "dos_kpoint_density": 300,
        },
        "accurate": {
            "cutoff": 700,
            "rel_cutoff": 60,
            "eps_scf": 1e-7,
            "kpoint_density": 150,
            "band_line_density": 30,
            "dos_kpoint_density": 600,
        },
        "high_accuracy": {
            "cutoff": 900,
            "rel_cutoff": 70,
            "eps_scf": 1e-8,
            "kpoint_density": 300,
            "band_line_density": 40,
            "dos_kpoint_density": 1000,
        },
    },
)
