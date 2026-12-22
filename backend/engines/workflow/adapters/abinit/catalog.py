"""Default ABINIT catalog (atomate2.abinit with abipy, verified against atomate2 0.1.7).

ABINIT is a plane-wave DFT code with norm-conserving PseudoDojo pseudopotentials.
The functional follows the pseudopotential table (PBE or PBEsol). The HPC
administrator must install ABINIT, abipy (with its manager configuration) and the
PseudoDojo tables in the workflow environment.

Energies are in Hartree, as in ABINIT. Every property starts as "testing".
"""

from backend.engines.workflow.adapters.catalog_common import (
    applies_to,
    property_doc,
    relax_first_param,
    shared_parameters,
    standard_profiles,
)

PROGRAM_ID = "abinit"


RELAX_FIRST = [
    "static",
    "band_structure",
    "dos",
    "formation_energy",
    "pdos",
    "charge_density",
    "polarization",
    "optics",
    "transport",
    "magnetism",
    "magnetic_anisotropy",
    "spin_orbit_bands",
    "gw",
    "bse",
    "dft_u",
]

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "ABINIT",
    "description": (
        "Open-source plane-wave DFT with norm-conserving PseudoDojo pseudopotentials."
    ),
    "enabled": True,
    "order": 30,
    "version_info": (
        "Installed on the HPC cluster with abipy and the PseudoDojo tables (see the HPC"
        " administrator)."
    ),
    "workflow_implementation": "abinit",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 150},
    "pricing": {"credits_per_core_hour": 1.0},
    "execution": {"exec_config": None},
    "estimation_model": {
        "reference_sites": 10,
        "size_exponent": 2.0,
        "reference_ecut": 40,
        "basis_exponent": 1.5,
        "reference_kpoints": 64,
        "spin_polarized_factor": 1.6,
        "walltime_safety_factor": 1.5,
        # engines: cost of one SCF of their cell, multiplied by their number of
        # calculations (adapter)
        "stage_core_hours": {
            "relax": 5.0,
            "static": 1.2,
            "nscf_line": 1.5,
            "nscf_uniform": 2.0,
            "eos": 1.2,
            "elastic": 1.2,
            "energetics": 0.4,
            "pdos": 2.0,
            "charge": 1.4,
            "surface": 1.2,
            "phonons": 1.2,
            "dielectric": 1.2,
            "polarization": 1.2,
            "qha": 1.2,
            "optics": 1.2,
            "transport": 1.2,
            "magnetic": 1.2,
            "magnetic_anisotropy": 1.2,
            "soc_bands": 1.2,
            "defects": 1.2,
            "migration": 1.2,
            "gw": 1.2,
            "bse": 1.2,
            "hubbard": 1.2,
        },
    },
    "parameter_schema": [
        {
            "key": "ecut",
            "label": "Plane-wave cutoff",
            "program_key": "ecut",
            "type": "float",
            "unit": "Ha",
            "min": 15,
            "max": 80,
            "default": 40,
            "recommended": 42,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Kinetic-energy cutoff of the plane-wave basis (1 Ha = 27.2 eV)."
            ),
        },
        {
            "key": "kppa",
            "label": "k-points per atom",
            "program_key": "kppa",
            "type": "int",
            "unit": None,
            "min": 100,
            "max": 20000,
            "default": 1000,
            "recommended": 1500,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "k-points per reciprocal atom of the SCF Monkhorst-Pack mesh."
            ),
        },
        {
            "key": "spin_mode",
            "label": "Spin polarization",
            "program_key": "nsppol",
            "type": "choice",
            "choices": [
                {"value": "unpolarized", "label": "Non-spin-polarized"},
                {"value": "polarized", "label": "Spin-polarized"},
            ],
            "default": "polarized",
            "recommended": "polarized",
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Spin-polarized calculations are needed for magnetic materials and cost"
                " more."
            ),
        },
        {
            "key": "smearing",
            "label": "Smearing",
            "program_key": "occopt",
            "type": "choice",
            "choices": [
                {"value": "fermi_dirac:0.1 eV", "label": "Fermi-Dirac, 0.1 eV"},
                {"value": "gaussian:0.05 eV", "label": "Gaussian, 0.05 eV"},
                {"value": "nosmearing", "label": "None (insulators)"},
            ],
            "default": "fermi_dirac:0.1 eV",
            "recommended": "fermi_dirac:0.1 eV",
            "applies_to": ["*"],
            "advanced": True,
            "description": "Occupation smearing; needed for metals.",
        },
        {
            "key": "tolmxf",
            "label": "Force convergence",
            "program_key": "tolmxf",
            "type": "float",
            "unit": "Ha/Bohr",
            "min": 1e-6,
            "max": 1e-3,
            "default": 5e-5,
            "recommended": 2e-5,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Geometry optimization stops when all forces are below this value."
            ),
        },
        {
            "key": "relax_steps",
            "label": "Maximum relaxation steps",
            "program_key": "ntime",
            "type": "int",
            "unit": None,
            "min": 10,
            "max": 1000,
            "default": 100,
            "recommended": 150,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Upper limit on ionic steps of the relaxations inside property engines."
            ),
        },
        relax_first_param(RELAX_FIRST),
        {
            "key": "band_ndivsm",
            "label": "Band path divisions",
            "program_key": "ndivsm",
            "type": "int",
            "unit": None,
            "min": 5,
            "max": 50,
            "default": 15,
            "recommended": 20,
            "applies_to": ["band_structure"],
            "advanced": True,
            "description": (
                "Number of divisions of the smallest segment of the high-symmetry path."
            ),
        },
        {
            "key": "dos_kppa",
            "label": "DOS k-points per atom",
            "program_key": "kppa",
            "type": "int",
            "unit": None,
            "min": 500,
            "max": 50000,
            "default": 3000,
            "recommended": 5000,
            "applies_to": ["dos", "pdos", "optics", "transport"],
            "advanced": True,
            "description": "Denser uniform mesh used for the DOS calculation.",
        },
        *shared_parameters(
            "eos_points",
            "eos_strain",
            "elastic_strain",
            sources=("qe",),
            keep_program_key=True,
        ),
        applies_to(
            shared_parameters("reference_box", sources=("qe",), keep_program_key=True)[
                0
            ],
            "formation_energy",
            "surfaces",
            "point_defects",
        ),
        *shared_parameters(
            "surface_miller",
            "slab_thickness",
            "slab_vacuum",
            "adsorbate",
            sources=("qe",),
            keep_program_key=True,
        ),
        {
            "key": "ph_ngqpt",
            "label": "Phonon q-mesh",
            "program_key": "ngqpt",
            "type": "int",
            "unit": "n x n x n",
            "min": 2,
            "max": 12,
            "default": 4,
            "recommended": 6,
            "applies_to": ["phonons", "thermal_expansion", "dielectric"],
            "advanced": False,
            "description": (
                "Γ-centred q-point mesh of the DFPT calculations; force constants are"
                " Fourier interpolated from it. The cost grows with the number of"
                " irreducible q-points."
            ),
        },
        applies_to(
            shared_parameters("thermal_t_max", sources=("qe",), keep_program_key=True)[
                0
            ],
            "phonons",
            "thermal_expansion",
        ),
        *[
            applies_to(p, "thermal_expansion")
            for p in shared_parameters(
                "qha_points", "qha_strain", sources=("qe",), keep_program_key=True
            )
        ],
        {
            "key": "optics_nband_factor",
            "label": "Bands (x occupied)",
            "program_key": "nband",
            "type": "float",
            "unit": None,
            "min": 1.5,
            "max": 6,
            "default": 3,
            "recommended": 3,
            "applies_to": ["optics"],
            "advanced": True,
            "description": (
                "Empty bands for the transitions: this multiple of the occupied bands."
            ),
        },
        *shared_parameters(
            "optics_broadening",
            "optics_max_energy",
            "transport_tau_fs",
            "transport_t_max",
            sources=("qe",),
            keep_program_key=True,
        ),
        *shared_parameters(
            "defect_min_length",
            "defect_dopant",
            "defect_max_interstitials",
            sources=("qe",),
            keep_program_key=True,
        ),
        {
            "key": "defect_charges",
            "label": "Defect charge states",
            "program_key": "charge",
            "type": "int",
            "unit": "±q",
            "min": 0,
            "max": 3,
            "default": 2,
            "recommended": 2,
            "applies_to": ["point_defects"],
            "advanced": False,
            "description": (
                "Charge states −q … +q of every defect in an insulating host (metals: "
                "neutral only). Each charge state is one more relaxation per defect."
            ),
        },
        {
            "key": "defect_dielectric",
            "label": "Dielectric constant (corrections)",
            "program_key": None,
            "type": "float",
            "unit": None,
            "min": 1,
            "max": 100,
            "default": 10,
            "recommended": 10,
            "applies_to": ["point_defects"],
            "advanced": True,
            "description": (
                "Static dielectric constant ε0 of the host for the point-charge image"
                " correction of charged defects (take it from the dielectric property)."
            ),
        },
        *shared_parameters(
            "neb_images", "neb_fmax", sources=("qe",), keep_program_key=True
        ),
        {
            "key": "gw_nband_factor",
            "label": "GW bands (x occupied)",
            "program_key": "nband",
            "type": "float",
            "unit": None,
            "min": 2,
            "max": 20,
            "default": 4,
            "recommended": 6,
            "applies_to": ["gw"],
            "advanced": False,
            "description": (
                "Bands in the screening and the self-energy: this multiple of the "
                "occupied bands. Quasiparticle gaps converge slowly with it."
            ),
        },
        {
            "key": "gw_ecuteps",
            "label": "Screening cutoff",
            "program_key": "ecuteps",
            "type": "float",
            "unit": "Ha",
            "min": 1,
            "max": 30,
            "default": 6,
            "recommended": 8,
            "applies_to": ["gw", "bse"],
            "advanced": False,
            "description": (
                "Plane-wave cutoff of the dielectric matrix (GW) and of the BSE"
                " screened interaction."
            ),
        },
        {
            "key": "gw_ecutsigx",
            "label": "Exchange cutoff",
            "program_key": "ecutsigx",
            "type": "float",
            "unit": "Ha",
            "min": 0,
            "max": 120,
            "default": 0,
            "recommended": 0,
            "applies_to": ["gw"],
            "advanced": True,
            "description": (
                "Cutoff of the exchange part of the self-energy; 0 = the wavefunction "
                "cutoff."
            ),
        },
        {
            "key": "bse_nband_below",
            "label": "Occupied bands in the e-h basis",
            "program_key": "bs_loband",
            "type": "int",
            "unit": None,
            "min": 1,
            "max": 20,
            "default": 4,
            "recommended": 4,
            "applies_to": ["bse"],
            "advanced": False,
            "description": (
                "Highest occupied bands included in the electron-hole basis."
            ),
        },
        {
            "key": "bse_nband_above",
            "label": "Empty bands in the e-h basis",
            "program_key": "nband",
            "type": "int",
            "unit": None,
            "min": 1,
            "max": 20,
            "default": 4,
            "recommended": 6,
            "applies_to": ["bse"],
            "advanced": False,
            "description": "Lowest empty bands included in the electron-hole basis.",
        },
        {
            "key": "bse_scissor",
            "label": "Scissor shift",
            "program_key": "mbpt_sciss",
            "type": "float",
            "unit": "eV",
            "min": 0,
            "max": 10,
            "default": 0,
            "recommended": 0,
            "applies_to": ["bse"],
            "advanced": False,
            "description": (
                "Opens the Kohn-Sham gap to the quasiparticle gap (take the gap"
                " correction of the GW property)."
            ),
        },
        {
            "key": "bse_epsinf",
            "label": "ε∞ of the model screening",
            "program_key": "mdf_epsinf",
            "type": "float",
            "unit": None,
            "min": 1,
            "max": 100,
            "default": 12,
            "recommended": 12,
            "applies_to": ["bse"],
            "advanced": False,
            "description": (
                "Electronic dielectric constant of the model dielectric function (take "
                "ε∞ from the dielectric property)."
            ),
        },
        {
            "key": "hubbard_u",
            "label": "Hubbard U",
            "program_key": "upawu",
            "type": "float",
            "unit": "eV",
            "min": 0,
            "max": 12,
            "default": 4,
            "recommended": 4,
            "applies_to": ["dft_u"],
            "advanced": False,
            "description": (
                "On-site Coulomb U on the d shell of transition metals and the f shell"
                " of lanthanides and actinides."
            ),
        },
        {
            "key": "hubbard_j",
            "label": "Hund's J",
            "program_key": "jpawu",
            "type": "float",
            "unit": "eV",
            "min": 0,
            "max": 3,
            "default": 0,
            "recommended": 0,
            "applies_to": ["dft_u"],
            "advanced": True,
            "description": "On-site exchange J (U_eff = U − J).",
        },
    ],
}

# in catalog order (PROPERTY_INFO "order"), as the API lists them
PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation"),
    property_doc(PROGRAM_ID, "static"),
    property_doc(PROGRAM_ID, "band_structure"),
    property_doc(PROGRAM_ID, "dos"),
    property_doc(
        PROGRAM_ID,
        "eos",
        stages=["eos"],
        workflow_implementation="abinit.mechanics.eos",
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
        workflow_implementation="abinit.mechanics.elastic",
        description=(
            "Elastic constants Cij from stress-strain (relaxed ions); bulk, shear and"
            " Young's moduli, Poisson's ratio, anisotropy index and the Born"
            " mechanical-stability test."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "formation_energy",
        stages=["energetics"],
        workflow_implementation="abinit.energetics",
    ),
    property_doc(
        PROGRAM_ID,
        "pdos",
        stages=["pdos"],
        workflow_implementation="abinit.electronic.pdos",
        description=(
            "Density of states projected on elements and angular momenta (s, p, d, f)"
            " from ABINIT's atomic-sphere projections (prtdos 3, abipy), electrons in"
            " atomic spheres."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "charge_density",
        stages=["charge"],
        workflow_implementation="abinit.electronic.charge",
        description=(
            "Electron density, spin density, electrostatic (Hartree + local) and"
            " Kohn-Sham potentials and the electron localization function (cube files"
            " and planar averages, abipy), electrons in atomic spheres."
        ),
    ),
    property_doc(
        PROGRAM_ID, "surfaces", workflow_implementation="abinit.surfaces.slab"
    ),
    property_doc(
        PROGRAM_ID,
        "phonons",
        stages=["phonons"],
        workflow_implementation="abinit.dfpt.phonons",
        description=(
            "Phonon dispersion and DOS from density-functional perturbation theory"
            " (DFPT, anaddb), frequencies and eigenvectors at Γ, LO-TO splitting of"
            " polar insulators, dynamical stability, zero-point energy and the harmonic"
            " F, S, Cv and U."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_expansion",
        workflow_implementation="abinit.dfpt.qha",
        description=(
            "Quasi-harmonic G(T), H(T), S(T), V(T), thermal expansion, bulk modulus"
            " B(T), Cv and Cp from DFPT phonon DOS at several volumes (abipy QHA)."
        ),
    ),
    property_doc(
        PROGRAM_ID, "dielectric", workflow_implementation="abinit.dfpt.dielectric"
    ),
    property_doc(
        PROGRAM_ID, "polarization", workflow_implementation="abinit.dfpt.berry"
    ),
    property_doc(
        PROGRAM_ID,
        "optics",
        workflow_implementation="abinit.optics.optic",
        description=(
            "Independent-particle dielectric tensor ε1, ε2 (DDK + optic): absorption,"
            " refractive index n, extinction k, reflectivity, optical conductivity,"
            " EELS loss function and interband transitions."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "transport",
        stages=["transport"],
        workflow_implementation="abinit.optics.boltztrap2",
        requires=["BoltzTraP2"],
    ),
    property_doc(
        PROGRAM_ID,
        "magnetism",
        workflow_implementation="abinit.magnetism.orderings",
        description=(
            "Non-magnetic, ferromagnetic and antiferromagnetic states: moments,"
            " energies, ground state, spin density and the nearest-neighbour exchange"
            " J₁ by energy mapping."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "magnetic_anisotropy",
        workflow_implementation="abinit.magnetism.anisotropy",
        requires=["fully relativistic pseudopotentials (method setting fr_pseudos)"],
    ),
    property_doc(
        PROGRAM_ID,
        "spin_orbit_bands",
        workflow_implementation="abinit.magnetism.soc_bands",
        requires=["fully relativistic pseudopotentials (method setting fr_pseudos)"],
    ),
    property_doc(
        PROGRAM_ID,
        "point_defects",
        workflow_implementation="abinit.defects.charged",
        description=(
            "Vacancies, interstitials, substitutional dopants and dopant-vacancy"
            " complexes in a supercell (relaxed, spin-polarized): formation energies of"
            " the charge states with image-charge and potential-alignment corrections,"
            " formation energy versus Fermi level, charge-transition and optical"
            " (vertical) levels, Kohn-Sham defect states, magnetic moments, defect"
            " density difference and binding energies."
        ),
        expected_outputs=[
            "formation_energy",
            "transition_levels",
            "optical_levels",
            "defect_states",
            "binding_energy",
        ],
    ),
    property_doc(
        PROGRAM_ID, "migration_barrier", workflow_implementation="abinit.defects.neb"
    ),
    property_doc(PROGRAM_ID, "gw", workflow_implementation="abinit.excited.g0w0"),
    property_doc(PROGRAM_ID, "bse", workflow_implementation="abinit.excited.bse"),
    property_doc(
        PROGRAM_ID,
        "dft_u",
        workflow_implementation="abinit.hubbard.dftu",
        requires=["PAW datasets (method setting paw_pseudos)"],
    ),
]
PROPERTIES.sort(key=lambda p: p["order"])

METHODS = [
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe",
        "name": "PBE",
        "category": "GGA",
        "enabled": True,
        "description": "PBE with PseudoDojo ONCVPSP v0.4 (standard) pseudopotentials.",
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"pseudos": "ONCVPSP-PBE-SR-PDv0.4:standard"},
        "order": 10,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbesol",
        "name": "PBEsol",
        "category": "GGA",
        "enabled": True,
        "description": (
            "PBEsol with PseudoDojo ONCVPSP v0.4 (standard) pseudopotentials; better"
            " lattice constants."
        ),
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"pseudos": "ONCVPSP-PBEsol-SR-PDv0.4:standard"},
        "order": 20,
    },
]

PROFILES = standard_profiles(
    PROGRAM_ID,
    {
        "quick": {
            "ecut": 30,
            "kppa": 500,
            "tolmxf": 1e-4,
            "band_ndivsm": 10,
            "dos_kppa": 1500,
        },
        "standard": {
            "ecut": 40,
            "kppa": 1000,
            "tolmxf": 5e-5,
            "band_ndivsm": 15,
            "dos_kppa": 3000,
        },
        "accurate": {
            "ecut": 48,
            "kppa": 2000,
            "tolmxf": 2e-5,
            "band_ndivsm": 20,
            "dos_kppa": 6000,
        },
        "high_accuracy": {
            "ecut": 55,
            "kppa": 4000,
            "tolmxf": 1e-5,
            "band_ndivsm": 30,
            "dos_kppa": 10000,
        },
    },
)
