"""Default VASP catalog: program, properties, methods, profiles, parameter schema,
estimation model.

Seed data only. ``manage.py seed_catalog`` loads it into MongoDB, and from then on
administrators manage it (Phase 6). These parameters are VASP-specific and are
never applied to another program (webapp.md 4.3 step 5).

Every property starts as ``validation_status = "testing"``. It becomes
``"validated"`` only after its atomate2 workflow has run end to end on the cluster
(Phase 3). Until then it is hidden from users in production (webapp.md 5.3).

The stage costs below are uncalibrated starting points. Tune them from real
``sacct`` accounting data (webapp.md 5.7).

Relaxation, static, band structure, DOS, phonons, elastic constants, the equation of
state, the dielectric tensor and optics are atomate2 stages; every other property is a
property engine in this package (docs/modeling program/vasp-properties.md).
"""

from backend.engines.workflow.adapters.catalog_common import (
    property_doc,
    shared_parameters,
)

PROGRAM_ID = "vasp"


RELAX_FIRST = [
    "static",
    "band_structure",
    "dos",
    "optics",
    "pdos",
    "charge_density",
    "formation_energy",
    "magnetism",
    "magnetic_anisotropy",
    "molecular_dynamics",
    "polarization",
    "spin_orbit_bands",
    "transport",
    "gw",
    "bse",
    "dft_u",
]
MD_ENSEMBLES = (
    ("NVT", "NVT (Nosé-Hoover thermostat)"),
    ("NPT_I", "NPT (Parrinello-Rahman, Langevin)"),
    ("NVE", "NVE (no thermostat)"),
)

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "VASP",
    "description": (
        "Vienna Ab initio Simulation Package: plane-wave DFT with PAW pseudopotentials."
    ),
    "enabled": True,
    "order": 10,
    "version_info": (
        "Installed and licensed on the HPC cluster (see the HPC administrator)."
    ),
    # adapter id in backend.engines.workflow.adapters.registry
    "workflow_implementation": "vasp",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 200},
    "pricing": {"credits_per_core_hour": 1.0},
    # Optional jobflow-remote exec_config (for example module loads) for this program's
    # compute jobs.
    "execution": {"exec_config": None},
    "estimation_model": {
        "reference_sites": 10,
        "size_exponent": 2.0,
        "reference_encut": 520,
        "encut_exponent": 1.5,
        "reference_kpoints": 64,
        "spin_polarized_factor": 1.6,
        "walltime_safety_factor": 1.5,
        # core-hours for `reference_sites` atoms at reference settings with PBE
        "stage_core_hours": {
            "relax": 4.0,
            "static": 1.0,
            "nscf_line": 1.5,
            "nscf_uniform": 2.0,
            "phonon_displacement": 1.0,  # per displaced supercell, before size scaling
            "phonon_analysis": 0.05,
            "nscf_optics": 3.0,
            "dielectric": 6.0,  # DFPT: roughly six static runs
            # per strained structure (fixed-cell relaxation)
            "elastic_deformation": 2.5,
            "elastic_analysis": 0.05,
            "eos_deformation": 3.0,  # per volume (fixed-volume relaxation)
            "eos_analysis": 0.02,
            # property engines: one SCF of their cell, times their number of
            # calculations (adapter)
            "pdos": 1.5,
            "charge": 1.2,
            "energetics": 0.5,
            "surface": 1.0,
            "qha": 1.0,
            "thermal_conductivity": 1.0,
            "dfpt": 1.0,
            "md": 0.25,
            "magnetic": 1.2,
            "magnetic_anisotropy": 1.2,
            "hubbard": 1.2,
            "defects": 1.0,
            "migration": 1.0,
            "transport": 1.5,
            "soc_bands": 1.5,
            "polarization": 1.2,
            "gw": 1.0,
            "bse": 1.0,
        },
    },
    "parameter_schema": [
        {
            "key": "encut",
            "label": "Plane-wave cutoff",
            "program_key": "ENCUT",
            "type": "float",
            "unit": "eV",
            "min": 300,
            "max": 1000,
            "default": 520,
            "recommended": 520,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Kinetic-energy cutoff of the plane-wave basis. Higher is more accurate"
                " and more costly."
            ),
        },
        {
            "key": "kspacing",
            "label": "k-point spacing",
            "program_key": "KSPACING",
            "type": "float",
            "unit": "Å⁻¹",
            "min": 0.1,
            "max": 0.6,
            "default": 0.25,
            "recommended": 0.22,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Maximum spacing between k-points in the SCF mesh. Smaller is denser"
                " and more costly."
            ),
        },
        {
            "key": "ediff",
            "label": "Electronic convergence",
            "program_key": "EDIFF",
            "type": "float",
            "unit": "eV",
            "min": 1e-8,
            "max": 1e-3,
            "default": 1e-5,
            "recommended": 1e-5,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Energy change that stops the electronic self-consistency loop."
            ),
        },
        {
            "key": "ediffg",
            "label": "Force convergence",
            "program_key": "EDIFFG",
            "type": "float",
            "unit": "eV/Å",
            "min": -0.2,
            "max": -0.001,
            "default": -0.05,
            "recommended": -0.02,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Geometry optimization stops when all forces are below this magnitude"
                " (negative = forces). Used whenever the structure is relaxed first."
            ),
        },
        {
            "key": "ismear",
            "label": "Smearing method",
            "program_key": "ISMEAR",
            "type": "choice",
            "choices": [
                {"value": -5, "label": "Tetrahedron (Blöchl)"},
                {"value": 0, "label": "Gaussian"},
                {"value": 1, "label": "Methfessel-Paxton"},
            ],
            "default": 0,
            "recommended": 0,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "How electronic occupations are smeared. Gaussian is safe for most"
                " systems."
            ),
        },
        {
            "key": "sigma",
            "label": "Smearing width",
            "program_key": "SIGMA",
            "type": "float",
            "unit": "eV",
            "min": 0.01,
            "max": 0.3,
            "default": 0.05,
            "recommended": 0.05,
            "applies_to": ["*"],
            "advanced": True,
            "description": "Width of the smearing function.",
        },
        {
            "key": "ispin",
            "label": "Spin polarization",
            "program_key": "ISPIN",
            "type": "choice",
            "choices": [
                {"value": 1, "label": "Non-spin-polarized"},
                {"value": 2, "label": "Spin-polarized"},
            ],
            "default": 2,
            "recommended": 2,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Spin-polarized calculations are needed for magnetic materials and cost"
                " more."
            ),
        },
        {
            "key": "relax_first",
            "label": "Optimize geometry first",
            "program_key": None,
            "type": "bool",
            "default": True,
            "recommended": True,
            "applies_to": RELAX_FIRST,
            "advanced": False,
            "description": (
                "Relax the structure before the property calculation. Phonons always"
                " relax first."
            ),
        },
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
            "applies_to": ["band_structure", "spin_orbit_bands"],
            "advanced": True,
            "description": (
                "Number of k-points per reciprocal ångström along the high-symmetry"
                " path."
            ),
        },
        {
            "key": "dos_kspacing",
            "label": "DOS k-point spacing",
            "program_key": "KSPACING",
            "type": "float",
            "unit": "Å⁻¹",
            "min": 0.05,
            "max": 0.4,
            "default": 0.2,
            "recommended": 0.15,
            "applies_to": ["dos", "optics", "pdos", "transport"],
            "advanced": True,
            "description": (
                "Denser uniform mesh for the DOS, optics, projected DOS and transport"
                " calculations."
            ),
        },
        {
            "key": "phonon_min_length",
            "label": "Supercell minimum length",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 8,
            "max": 25,
            "default": 12,
            "recommended": 15,
            "applies_to": ["phonons", "thermal_expansion"],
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
            "applies_to": [
                "phonons",
                "thermal_expansion",
                "thermal_conductivity",
                "raman_ir",
            ],
            "advanced": True,
            "description": (
                "Atomic displacement for force constants and for the Raman finite"
                " differences."
            ),
        },
        {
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
        },
        *shared_parameters(
            "reference_box", applies=("formation_energy", "surfaces", "point_defects")
        ),
        *shared_parameters(
            "surface_miller",
            "slab_thickness",
            "slab_vacuum",
            "adsorbate",
            applies=("surfaces",),
        ),
        *shared_parameters(
            "thermal_t_max", applies=("thermal_expansion", "thermal_conductivity")
        ),
        *shared_parameters("qha_points", "qha_strain", applies=("thermal_expansion",)),
        *shared_parameters(
            "kappa_min_length", "kappa_mesh", applies=("thermal_conductivity",)
        ),
        {
            "key": "dfpt_raman",
            "label": "Raman activities",
            "program_key": "LEPSILON",
            "type": "bool",
            "default": True,
            "recommended": True,
            "applies_to": ["raman_ir"],
            "advanced": True,
            "description": (
                "Compute Raman activities from ε∞ of cells displaced along every"
                " optical mode (two LEPSILON runs per mode); off: infrared only."
            ),
        },
        {
            "key": "md_ensemble",
            "label": "Ensemble",
            "program_key": "MDALGO",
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
            "program_key": "TEBEG",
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
            "key": "md_pressure",
            "label": "Pressure",
            "program_key": "PSTRESS",
            "type": "float",
            "unit": "GPa",
            "min": 0,
            "max": 100,
            "default": 0,
            "recommended": 0,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": "Target pressure of NPT runs.",
        },
        {
            "key": "md_steps",
            "label": "Steps",
            "program_key": "NSW",
            "type": "int",
            "unit": None,
            "min": 100,
            "max": 100000,
            "default": 2000,
            "recommended": 5000,
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": "Number of MD steps; each costs a fraction of an SCF.",
        },
        {
            "key": "md_timestep",
            "label": "Time step",
            "program_key": "POTIM",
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
            "defect_min_length", applies=("point_defects", "migration_barrier")
        ),
        *shared_parameters(
            "defect_dopant",
            "defect_max_interstitials",
            "defect_charges",
            "defect_dielectric",
            applies=("point_defects",),
        ),
        *shared_parameters("neb_images", "neb_fmax", applies=("migration_barrier",)),
        *shared_parameters("hubbard_u", "hubbard_j", applies=("dft_u",)),
        *shared_parameters(
            "transport_tau_fs", "transport_t_max", applies=("transport",)
        ),
        {
            "key": "gw_nbands_factor",
            "label": "GW bands (x occupied)",
            "program_key": "NBANDS",
            "type": "int",
            "unit": None,
            "min": 2,
            "max": 20,
            "default": 4,
            "recommended": 8,
            "applies_to": ["gw", "bse"],
            "advanced": True,
            "description": (
                "Number of bands of the GW steps as a multiple of the occupied bands."
            ),
        },
        {
            "key": "gw_frequency_points",
            "label": "GW frequency points",
            "program_key": "NOMEGA",
            "type": "int",
            "unit": None,
            "min": 10,
            "max": 200,
            "default": 50,
            "recommended": 64,
            "applies_to": ["gw", "bse"],
            "advanced": True,
            "description": (
                "Frequency points of the full-frequency screened interaction."
            ),
        },
        {
            "key": "bse_nbands_occupied",
            "label": "BSE valence bands",
            "program_key": "NBANDSO",
            "type": "int",
            "unit": None,
            "min": 1,
            "max": 40,
            "default": 4,
            "recommended": 6,
            "applies_to": ["bse"],
            "advanced": True,
            "description": "Occupied bands in the electron-hole basis.",
        },
        {
            "key": "bse_nbands_empty",
            "label": "BSE conduction bands",
            "program_key": "NBANDSV",
            "type": "int",
            "unit": None,
            "min": 1,
            "max": 60,
            "default": 8,
            "recommended": 10,
            "applies_to": ["bse"],
            "advanced": True,
            "description": "Empty bands in the electron-hole basis.",
        },
        {
            "key": "bse_max_energy",
            "label": "Spectrum upper limit",
            "program_key": "OMEGAMAX",
            "type": "float",
            "unit": "eV",
            "min": 5,
            "max": 60,
            "default": 20,
            "recommended": 20,
            "applies_to": ["bse"],
            "advanced": True,
            "description": "Upper end of the excitonic spectrum.",
        },
        {
            "key": "bse_broadening",
            "label": "Spectral broadening",
            "program_key": "CSHIFT",
            "type": "float",
            "unit": "eV",
            "min": 0.01,
            "max": 0.5,
            "default": 0.1,
            "recommended": 0.1,
            "applies_to": ["bse"],
            "advanced": True,
            "description": (
                "Lorentzian broadening of the excitonic dielectric function."
            ),
        },
    ],
}

PROPERTIES = [
    # atomate2 stages
    property_doc(
        PROGRAM_ID, "relaxation", workflow_implementation="atomate2.vasp.relax"
    ),
    property_doc(PROGRAM_ID, "static", workflow_implementation="atomate2.vasp.static"),
    property_doc(
        PROGRAM_ID,
        "band_structure",
        workflow_implementation="atomate2.vasp.band_structure",
        description=(
            "Electronic bands along the high-symmetry k-path (static SCF + non-SCF line"
            " mode)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dos",
        workflow_implementation="atomate2.vasp.dos",
        description="Total and projected DOS from a dense uniform non-SCF calculation.",
    ),
    property_doc(
        PROGRAM_ID, "phonons", workflow_implementation="atomate2.vasp.phonons"
    ),
    property_doc(
        PROGRAM_ID, "elastic", workflow_implementation="atomate2.vasp.elastic"
    ),
    property_doc(
        PROGRAM_ID,
        "eos",
        workflow_implementation="atomate2.vasp.eos",
        description=(
            "Energy-volume curve from six fixed-volume relaxations; equilibrium volume"
            " and bulk modulus."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dielectric",
        workflow_implementation="atomate2.vasp.dielectric",
        description=(
            "Static dielectric tensor, Born effective charges and piezoelectric tensor"
            " from DFPT (LEPSILON) on the relaxed structure."
        ),
        expected_outputs=["dielectric_tensor", "born_charges", "piezoelectric_tensor"],
    ),
    property_doc(
        PROGRAM_ID,
        "optics",
        stages=["static", "nscf_optics"],
        relaxation="optional",
        workflow_implementation="atomate2.vasp.optics",
        description=(
            "Frequency-dependent dielectric function (LOPTICS) and absorption from a"
            " dense non-SCF run."
        ),
        expected_outputs=["dielectric_function", "absorption"],
    ),
    # property engines (vasp/*.py)
    property_doc(
        PROGRAM_ID,
        "pdos",
        stages=["pdos"],
        workflow_implementation="vasp.electronic.pdos",
        description=(
            "Density of states projected on elements and orbitals (s, p, d, f; LORBIT ="
            " 11) on a dense mesh, with Bader charges when the bader program is"
            " installed."
        ),
        expected_outputs=[
            "pdos",
            "orbital_contributions",
            "atomic_contributions",
            "bader_charges",
        ],
    ),
    property_doc(
        PROGRAM_ID,
        "charge_density",
        stages=["charge"],
        workflow_implementation="vasp.electronic.charge",
        description=(
            "Electron density, spin density, electrostatic potential (LVHAR) and"
            " electron localization function (cube files and planar averages), Bader"
            " charges and moments."
        ),
        expected_outputs=[
            "electron_density",
            "electrostatic_potential",
            "elf",
            "charge_transfer",
        ],
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_expansion",
        workflow_implementation="vasp.vibrations.qha",
        description=(
            "Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp"
            " from phonons at several volumes (phonopy QHA with VASP forces)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_conductivity",
        workflow_implementation="vasp.vibrations.phono3py",
        requires=["phono3py"],
        description=(
            "Lattice thermal conductivity κ(T) from second- and third-order force"
            " constants with VASP forces (phono3py, relaxation-time approximation)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "raman_ir",
        workflow_implementation="vasp.response.dfpt",
        description=(
            "Γ-point modes from linear response (IBRION = 8) with infrared intensities"
            " from the Born charges and Raman activities from ε∞ of mode-displaced"
            " cells; ε∞, ε0 and Born charges."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "molecular_dynamics",
        workflow_implementation="vasp.dynamics.md",
        description=(
            "Born-Oppenheimer molecular dynamics (NVT, NPT or NVE) in a supercell:"
            " temperature and energy traces, radial distribution functions,"
            " coordination, mean-square displacement and diffusion coefficients."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "formation_energy",
        stages=["energetics"],
        workflow_implementation="vasp.energetics",
    ),
    property_doc(
        PROGRAM_ID,
        "magnetism",
        workflow_implementation="vasp.correlated.orderings",
        description=(
            "Non-magnetic, ferromagnetic and antiferromagnetic configurations:"
            " energies, site moments, magnetic ground state and J₁ estimate."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "magnetic_anisotropy",
        workflow_implementation="vasp.correlated.mae",
        description=(
            "Magnetic anisotropy energy from the magnetic force theorem: spin-orbit"
            " runs (vasp_ncl) from the collinear density with the moments along [001],"
            " [100], [110] and [111]."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "spin_orbit_bands",
        workflow_implementation="vasp.electronic.soc_bands",
        description=(
            "Band structure with spin-orbit coupling (LSORBIT, vasp_ncl) compared with"
            " the scalar-relativistic bands from the same density."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "transport",
        stages=["transport"],
        workflow_implementation="vasp.transport.boltztrap2",
        requires=["BoltzTraP2"],
    ),
    property_doc(
        PROGRAM_ID,
        "polarization",
        workflow_implementation="vasp.response.berry",
        description=(
            "Berry-phase electric polarization (LCALCPOL) of an insulator and the"
            " polarization quantum."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "point_defects",
        workflow_implementation="vasp.defects.study",
        description=(
            "Vacancies, interstitials, substitutions and dopant-vacancy complexes in a"
            " supercell: formation energies of every charge state with image and"
            " alignment corrections, transition and optical levels, Kohn-Sham levels,"
            " moments and density differences."
        ),
    ),
    property_doc(
        PROGRAM_ID, "migration_barrier", workflow_implementation="vasp.defects.neb"
    ),
    property_doc(
        PROGRAM_ID,
        "surfaces",
        workflow_implementation="vasp.surfaces.slab",
        description=(
            "Surface energy of a relaxed slab, work function from the dipole-corrected"
            " electrostatic potential (LVHAR) and adsorption energies at the top,"
            " bridge and hollow sites."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "gw",
        workflow_implementation="vasp.correlated.gw",
        description=(
            "One-shot G₀W₀ (ALGO = EVGW0): quasiparticle band gap, band-edge shifts, "
            "renormalization factors and quasiparticle corrections on the k-point mesh."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "bse",
        workflow_implementation="vasp.correlated.bse",
        description=(
            "Bethe-Salpeter equation on top of G₀W₀ (ALGO = BSE): excitonic dielectric"
            " function, first excitonic peak and exciton binding estimate."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "dft_u",
        workflow_implementation="vasp.correlated.hubbard",
        description=(
            "Dudarev DFT+U (LDAUTYPE = 2, U_eff = U − J on the d or f shell) against U"
            " = 0: band gap and magnetic moments."
        ),
    ),
]
PROPERTIES.sort(key=lambda p: p["order"])
ALL = [p["property_id"] for p in PROPERTIES]
# VASP's linear response (IBRION = 7/8, LEPSILON) needs LDA/GGA; ICHARG = 11 band paths
# and the force theorem are not available with hybrids, and hybrid phonons, dynamics and
# defect searches are out of budget.
LINEAR_RESPONSE = {"dielectric", "raman_ir"}
HYBRID_PROPERTIES = [
    "static",
    "band_structure",
    "dos",
    "optics",
    "pdos",
    "charge_density",
    "formation_energy",
    "magnetism",
    "polarization",
    "transport",
    "point_defects",
    "gw",
    "bse",
]

METHODS = [
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe",
        "name": "PBE",
        "category": "GGA",
        "enabled": True,
        "description": (
            "Standard GGA functional. Robust default; underestimates band gaps."
        ),
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"GGA": "PE"},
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
        "program_settings": {"GGA": "PS"},
        "order": 20,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "r2scan",
        "name": "r²SCAN",
        "category": "meta-GGA",
        "enabled": True,
        "description": (
            "Regularized SCAN meta-GGA; more accurate energetics, about 3x the cost of"
            " PBE."
        ),
        "cost_factor": 3.0,
        "program_settings": {"METAGGA": "R2SCAN"},
        "order": 30,
        # DFPT (LEPSILON, IBRION = 7/8) is not available for meta-GGAs in VASP.
        "supported_properties": [p for p in ALL if p not in LINEAR_RESPONSE],
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "hse06",
        "name": "HSE06",
        "category": "hybrid",
        "enabled": True,
        "description": (
            "Screened hybrid functional; accurate band gaps, typically 20-50x the cost"
            " of PBE."
        ),
        "cost_factor": 25.0,
        "supported_properties": HYBRID_PROPERTIES,
        "program_settings": {"LHFCALC": True, "HFSCREEN": 0.2},
        "order": 40,
    },
]

_P = {"program_id": PROGRAM_ID, "enabled": True}
PROFILES = [
    {
        **_P,
        "profile_id": "quick",
        "name": "Quick",
        "editable": False,
        "order": 10,
        "description": (
            "Fast screening; loose convergence. Not for publication-quality numbers."
        ),
        "defaults": {
            "encut": 400,
            "kspacing": 0.4,
            "ediff": 1e-4,
            "ediffg": -0.1,
            "sigma": 0.1,
            "band_line_density": 15,
            "dos_kspacing": 0.3,
            "phonon_min_length": 10,
        },
    },
    {
        **_P,
        "profile_id": "standard",
        "name": "Standard",
        "editable": False,
        "order": 20,
        "description": "Balanced accuracy and cost; a good default.",
        "defaults": {
            "encut": 520,
            "kspacing": 0.25,
            "ediff": 1e-5,
            "ediffg": -0.05,
            "sigma": 0.05,
            "band_line_density": 20,
            "dos_kspacing": 0.2,
            "phonon_min_length": 12,
        },
    },
    {
        **_P,
        "profile_id": "accurate",
        "name": "Accurate",
        "editable": False,
        "order": 30,
        "description": "Tighter convergence and denser meshes.",
        "defaults": {
            "encut": 600,
            "kspacing": 0.2,
            "ediff": 1e-6,
            "ediffg": -0.02,
            "sigma": 0.05,
            "band_line_density": 30,
            "dos_kspacing": 0.15,
            "phonon_min_length": 15,
        },
    },
    {
        **_P,
        "profile_id": "high_accuracy",
        "name": "High accuracy",
        "editable": False,
        "order": 40,
        "description": (
            "Very tight convergence for benchmark-quality results; expensive."
        ),
        "defaults": {
            "encut": 700,
            "kspacing": 0.15,
            "ediff": 1e-7,
            "ediffg": -0.01,
            "sigma": 0.03,
            "band_line_density": 40,
            "dos_kspacing": 0.1,
            "phonon_min_length": 18,
        },
    },
    {
        **_P,
        "profile_id": "custom",
        "name": "Custom",
        "editable": True,
        "order": 50,
        "description": "Start from Standard and adjust individual parameters.",
        "defaults": {
            "encut": 520,
            "kspacing": 0.25,
            "ediff": 1e-5,
            "ediffg": -0.05,
            "sigma": 0.05,
            "band_line_density": 20,
            "dos_kspacing": 0.2,
            "phonon_min_length": 12,
        },
    },
]
