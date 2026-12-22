"""Default Quantum ESPRESSO catalog: pw.x and the post-processing programs as
subprocesses.

The HPC administrator builds Quantum ESPRESSO (QE_BIN in site/site.conf) and installs
the SSSP pseudopotential libraries with scripts/setup/prepare_data.py --qe
(docs/programs-and-data.md). Every property starts as "testing" and is validated end to
end on the cluster before users see it in production. The stage costs are uncalibrated
starting points; tune them from ``sacct`` accounting data.
"""

from backend.engines.workflow.adapters.catalog_common import (
    phonon_params,
    property_doc,
    relax_first_param,
    standard_profiles,
)

# elements H-Bi without the noble gases: allowed dopants (a fixed list; users never type
# free text)
DOPANTS = (
    "H Li Be B C N O F Na Mg Al Si P S Cl K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se"
    " Br Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Cs Ba La Ce Pr Nd Sm Eu Gd Tb"
    " Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi"
).split()
FACETS = ("1 0 0", "1 1 0", "1 1 1", "0 0 1", "1 0 1", "2 1 0", "2 1 1")
ADSORBATES = (
    ("none", "None"),
    ("H", "H atom"),
    ("O", "O atom"),
    ("N", "N atom"),
    ("OH", "OH"),
    ("CO", "CO"),
    ("H2O", "H₂O"),
)

_PHONON_PARAMS = [
    {
        **p,
        "applies_to": (
            ["phonons", "thermal_expansion", "thermal_conductivity"]
            if p["key"] == "phonon_displacement"
            else ["phonons", "thermal_expansion"]
        ),
    }
    for p in phonon_params(10)
]

PROGRAM_ID = "qe"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "Quantum ESPRESSO",
    "description": "Plane-wave pseudopotential DFT (pw.x).",
    "enabled": True,
    "order": 15,
    "version_info": (
        "Quantum ESPRESSO (pw.x, projwfc.x, pp.x, ph.x) and the SSSP pseudopotentials,"
        " installed on the HPC cluster (see the HPC administrator)."
    ),
    "workflow_implementation": "qe",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 200},
    "pricing": {"credits_per_core_hour": 1.0},
    "execution": {"exec_config": None},
    "estimation_model": {
        "reference_sites": 10,
        "size_exponent": 2.0,
        "reference_cutoff": 45,
        "basis_exponent": 1.5,
        "reference_kpoints": 64,
        "spin_polarized_factor": 1.8,
        "walltime_safety_factor": 1.5,
        "stage_core_hours": {
            "relax": 4.0,
            "static": 0.8,
            "nscf_line": 1.0,
            "nscf_uniform": 1.5,
            "energetics": 0.5,
        },
    },
    "parameter_schema": [
        {
            "key": "ecutwfc",
            "label": "Wavefunction cutoff",
            "program_key": "ecutwfc",
            "type": "float",
            "unit": "Ry",
            "min": 20,
            "max": 200,
            "default": 45,
            "recommended": 50,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Kinetic-energy cutoff of the plane-wave basis. Check the"
                " pseudopotentials' recommendation."
            ),
        },
        {
            "key": "ecutrho",
            "label": "Charge-density cutoff",
            "program_key": "ecutrho",
            "type": "float",
            "unit": "Ry",
            "min": 80,
            "max": 1600,
            "default": 360,
            "recommended": 400,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Cutoff for the charge density: 4 x ecutwfc for norm-conserving, 8-12 x"
                " for ultrasoft/PAW."
            ),
        },
        {
            "key": "kspacing",
            "label": "k-point spacing",
            "program_key": None,
            "type": "float",
            "unit": "Å⁻¹",
            "min": 0.05,
            "max": 1.0,
            "default": 0.25,
            "recommended": 0.2,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Largest spacing between k-points of the SCF mesh (2π included)."
                " Smaller is denser."
            ),
        },
        {
            "key": "smearing",
            "label": "Marzari-Vanderbilt smearing",
            "program_key": "occupations",
            "type": "bool",
            "default": True,
            "recommended": True,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Fractional occupations (needed for metals; harmless for most"
                " insulators)."
            ),
        },
        {
            "key": "degauss",
            "label": "Smearing width",
            "program_key": "degauss",
            "type": "float",
            "unit": "Ry",
            "min": 0.001,
            "max": 0.05,
            "default": 0.01,
            "recommended": 0.01,
            "applies_to": ["*"],
            "advanced": True,
            "description": "Width of the occupation smearing.",
        },
        {
            "key": "conv_thr",
            "label": "SCF convergence",
            "program_key": "conv_thr",
            "type": "float",
            "unit": "Ry",
            "min": 1e-12,
            "max": 1e-5,
            "default": 1e-8,
            "recommended": 1e-9,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Estimated energy error at which the self-consistent loop stops."
            ),
        },
        {
            "key": "spin_polarized",
            "label": "Spin-polarized",
            "program_key": "nspin",
            "type": "bool",
            "default": False,
            "recommended": False,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Collinear spin polarization (nspin = 2) for magnetic systems."
            ),
        },
        {
            "key": "relax_fmax",
            "label": "Force convergence",
            "program_key": None,
            "type": "float",
            "unit": "eV/Å",
            "min": 0.001,
            "max": 0.2,
            "default": 0.02,
            "recommended": 0.01,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "The relaxation stops when all forces (and the cell stress) fall below"
                " this value."
            ),
        },
        {
            "key": "relax_steps",
            "label": "Maximum relaxation steps",
            "program_key": None,
            "type": "int",
            "unit": None,
            "min": 10,
            "max": 1000,
            "default": 100,
            "recommended": 150,
            "applies_to": ["*"],
            "advanced": True,
            "description": "Upper limit on ionic steps of a relaxation.",
        },
        relax_first_param(
            [
                "static",
                "band_structure",
                "dos",
                "formation_energy",
                "pdos",
                "charge_density",
                "magnetism",
                "magnetic_anisotropy",
                "optics",
                "transport",
            ]
        ),
        {
            "key": "band_line_density",
            "label": "Band path density",
            "program_key": None,
            "type": "int",
            "unit": "k-points/Å⁻¹",
            "min": 5,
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
            "key": "dos_kspacing",
            "label": "DOS k-point spacing",
            "program_key": None,
            "type": "float",
            "unit": "Å⁻¹",
            "min": 0.03,
            "max": 0.5,
            "default": 0.12,
            "recommended": 0.1,
            "applies_to": ["dos", "pdos", "optics", "transport"],
            "advanced": True,
            "description": "Denser uniform mesh used for the density of states.",
        },
        {
            "key": "eos_points",
            "label": "Volumes",
            "program_key": None,
            "type": "int",
            "unit": None,
            "min": 5,
            "max": 15,
            "default": 7,
            "recommended": 9,
            "applies_to": ["eos"],
            "advanced": False,
            "description": "Number of cell volumes on the energy-volume curve.",
        },
        {
            "key": "eos_strain",
            "label": "Volume range",
            "program_key": None,
            "type": "float",
            "unit": "±fraction",
            "min": 0.02,
            "max": 0.15,
            "default": 0.06,
            "recommended": 0.06,
            "applies_to": ["eos"],
            "advanced": True,
            "description": "Volumes span ±this fraction of the relaxed volume.",
        },
        {
            "key": "elastic_strain",
            "label": "Largest normal strain",
            "program_key": None,
            "type": "float",
            "unit": None,
            "min": 0.003,
            "max": 0.02,
            "default": 0.01,
            "recommended": 0.01,
            "applies_to": ["elastic"],
            "advanced": True,
            "description": (
                "Normal strains of ±this value and half of it (shear strains 6x)."
            ),
        },
        {
            "key": "reference_box",
            "label": "Box for atoms and molecules",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 8,
            "max": 20,
            "default": 12,
            "recommended": 14,
            "applies_to": ["formation_energy", "point_defects", "surfaces"],
            "advanced": True,
            "description": (
                "Edge of the vacuum box of isolated atoms and reference molecules."
            ),
        },
        *_PHONON_PARAMS,
        {
            "key": "thermal_t_max",
            "label": "Highest temperature",
            "program_key": None,
            "type": "float",
            "unit": "K",
            "min": 100,
            "max": 3000,
            "default": 1000,
            "recommended": 1000,
            "applies_to": ["phonons", "thermal_expansion", "thermal_conductivity"],
            "advanced": False,
            "description": (
                "Thermodynamic properties are reported from 0 K up to this temperature."
            ),
        },
        {
            "key": "qha_points",
            "label": "Volumes",
            "program_key": None,
            "type": "int",
            "unit": None,
            "min": 5,
            "max": 11,
            "default": 5,
            "recommended": 7,
            "applies_to": ["thermal_expansion"],
            "advanced": False,
            "description": (
                "Cell volumes at which phonons are computed for the quasi-harmonic"
                " approximation."
            ),
        },
        {
            "key": "qha_strain",
            "label": "Volume range",
            "program_key": None,
            "type": "float",
            "unit": "±fraction",
            "min": 0.01,
            "max": 0.08,
            "default": 0.03,
            "recommended": 0.03,
            "applies_to": ["thermal_expansion"],
            "advanced": True,
            "description": "Volumes span ±this fraction of the relaxed volume.",
        },
        {
            "key": "kappa_min_length",
            "label": "Supercell minimum length (third order)",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 6,
            "max": 15,
            "default": 8,
            "recommended": 10,
            "applies_to": ["thermal_conductivity"],
            "advanced": False,
            "description": (
                "Minimum supercell width for third-order force constants; the cost"
                " grows very fast."
            ),
        },
        {
            "key": "kappa_mesh",
            "label": "q-point mesh",
            "program_key": None,
            "type": "int",
            "unit": None,
            "min": 5,
            "max": 31,
            "default": 11,
            "recommended": 15,
            "applies_to": ["thermal_conductivity"],
            "advanced": True,
            "description": (
                "Uniform q-point mesh (n x n x n) for the Boltzmann equation."
            ),
        },
        {
            "key": "optics_nbnd_factor",
            "label": "Bands (x occupied)",
            "program_key": None,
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
        {
            "key": "optics_broadening",
            "label": "Broadening",
            "program_key": None,
            "type": "float",
            "unit": "eV",
            "min": 0.01,
            "max": 0.5,
            "default": 0.1,
            "recommended": 0.1,
            "applies_to": ["optics"],
            "advanced": True,
            "description": (
                "Gaussian broadening of the interband (and Drude) transitions."
            ),
        },
        {
            "key": "optics_max_energy",
            "label": "Highest photon energy",
            "program_key": None,
            "type": "float",
            "unit": "eV",
            "min": 5,
            "max": 60,
            "default": 20,
            "recommended": 20,
            "applies_to": ["optics"],
            "advanced": True,
            "description": "The spectra are computed from 0 up to this photon energy.",
        },
        {
            "key": "defect_min_length",
            "label": "Supercell minimum length",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 6,
            "max": 20,
            "default": 8,
            "recommended": 10,
            "applies_to": ["point_defects", "migration_barrier"],
            "advanced": False,
            "description": (
                "Minimum width of the defect supercell; larger reduces defect-defect"
                " interaction."
            ),
        },
        {
            "key": "defect_dopant",
            "label": "Dopant",
            "program_key": None,
            "type": "choice",
            "choices": (
                [{"value": "none", "label": "None (intrinsic defects only)"}]
                + [{"value": el, "label": el} for el in DOPANTS]
            ),
            "default": "none",
            "recommended": "none",
            "applies_to": ["point_defects"],
            "advanced": False,
            "description": (
                "Element substituted on every inequivalent site and placed at the"
                " interstitial sites."
            ),
        },
        {
            "key": "defect_max_interstitials",
            "label": "Interstitial sites",
            "program_key": None,
            "type": "int",
            "unit": None,
            "min": 0,
            "max": 4,
            "default": 1,
            "recommended": 2,
            "applies_to": ["point_defects"],
            "advanced": True,
            "description": (
                "Number of largest empty spaces tried as interstitial sites."
            ),
        },
        {
            "key": "neb_images",
            "label": "NEB images",
            "program_key": None,
            "type": "int",
            "unit": None,
            "min": 3,
            "max": 11,
            "default": 5,
            "recommended": 7,
            "applies_to": ["migration_barrier"],
            "advanced": False,
            "description": "Intermediate images along each migration path.",
        },
        {
            "key": "neb_fmax",
            "label": "NEB force convergence",
            "program_key": None,
            "type": "float",
            "unit": "eV/Å",
            "min": 0.01,
            "max": 0.2,
            "default": 0.05,
            "recommended": 0.03,
            "applies_to": ["migration_barrier"],
            "advanced": True,
            "description": (
                "The band is optimized until all perpendicular forces fall below this"
                " value."
            ),
        },
        {
            "key": "surface_miller",
            "label": "Facet (Miller indices)",
            "program_key": None,
            "type": "choice",
            "choices": [
                {"value": f, "label": f"({f.replace(' ', '')})"} for f in FACETS
            ],
            "default": "1 1 1",
            "recommended": "1 1 1",
            "applies_to": ["surfaces"],
            "advanced": False,
            "description": (
                "Surface orientation, relative to the conventional standard cell."
            ),
        },
        {
            "key": "slab_thickness",
            "label": "Slab thickness",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 6,
            "max": 30,
            "default": 10,
            "recommended": 12,
            "applies_to": ["surfaces"],
            "advanced": False,
            "description": "Minimum slab thickness.",
        },
        {
            "key": "slab_vacuum",
            "label": "Vacuum",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 10,
            "max": 30,
            "default": 15,
            "recommended": 15,
            "applies_to": ["surfaces"],
            "advanced": True,
            "description": "Vacuum between periodic images of the slab.",
        },
        {
            "key": "adsorbate",
            "label": "Adsorbate",
            "program_key": None,
            "type": "choice",
            "choices": [{"value": v, "label": label} for v, label in ADSORBATES],
            "default": "none",
            "recommended": "none",
            "applies_to": ["surfaces"],
            "advanced": False,
            "description": (
                "Adsorbate placed at the top, bridge and hollow sites (none: surface"
                " only)."
            ),
        },
        {
            "key": "transport_tau_fs",
            "label": "Relaxation time τ",
            "program_key": None,
            "type": "float",
            "unit": "fs",
            "min": 0.1,
            "max": 1000,
            "default": 10,
            "recommended": 10,
            "applies_to": ["transport"],
            "advanced": False,
            "description": (
                "Constant carrier relaxation time; σ, κₑ and the mobility scale"
                " with it."
            ),
        },
        {
            "key": "transport_t_max",
            "label": "Highest temperature",
            "program_key": None,
            "type": "float",
            "unit": "K",
            "min": 200,
            "max": 1500,
            "default": 800,
            "recommended": 800,
            "applies_to": ["transport"],
            "advanced": True,
            "description": "Transport coefficients from 100 K up to this temperature.",
        },
    ],
}

PROPERTIES = [
    property_doc(
        PROGRAM_ID,
        "relaxation",
        description="Optimize atomic positions and cell parameters.",
    ),
    property_doc(PROGRAM_ID, "static"),
    property_doc(
        PROGRAM_ID,
        "band_structure",
        description=(
            "Electronic bands along the high-symmetry path; VBM, CBM, direct and"
            " indirect gaps, effective masses and band dispersion."
        ),
    ),
    property_doc(PROGRAM_ID, "dos"),
    property_doc(
        PROGRAM_ID,
        "eos",
        stages=["eos"],
        workflow_implementation="qe.mechanics.eos",
        description=(
            "Energy-volume curve with positions relaxed at each volume; equilibrium"
            " volume and structure, bulk modulus B₀ and B₀′, and the pressure at every"
            " volume."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "elastic",
        stages=["elastic"],
        workflow_implementation="qe.mechanics.elastic",
        description=(
            "Elastic constants Cij from stress-strain; bulk, shear and Young's moduli,"
            " Poisson's ratio and the Born mechanical-stability test."
        ),
    ),
    property_doc(
        PROGRAM_ID, "formation_energy", workflow_implementation="qe.energetics"
    ),
    property_doc(
        PROGRAM_ID,
        "pdos",
        workflow_implementation="qe.electronic.pdos",
        requires=["projwfc.x"],
    ),
    property_doc(
        PROGRAM_ID,
        "charge_density",
        workflow_implementation="qe.electronic.charge",
        requires=["pp.x", "projwfc.x"],
    ),
    property_doc(
        PROGRAM_ID, "magnetism", workflow_implementation="qe.magnetism.orderings"
    ),
    property_doc(
        PROGRAM_ID,
        "magnetic_anisotropy",
        workflow_implementation="qe.magnetism.anisotropy",
        requires=[
            "fully relativistic pseudopotentials (method setting fr_pseudo_family)"
        ],
    ),
    property_doc(
        PROGRAM_ID,
        "phonons",
        stages=["phonons"],
        workflow_implementation="qe.phonons.harmonic",
        description=(
            "Phonon dispersion and DOS, frequencies and modes at Γ, dynamical"
            " stability, and the harmonic heat capacity, vibrational entropy and"
            " Helmholtz free energy (finite displacements, phonopy)."
        ),
        requires=["phonopy"],
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_expansion",
        workflow_implementation="qe.phonons.qha",
        requires=["phonopy"],
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_conductivity",
        workflow_implementation="qe.phonons.phono3py",
        requires=["phono3py"],
    ),
    property_doc(
        PROGRAM_ID,
        "optics",
        workflow_implementation="qe.optics.epsilon",
        requires=[
            "epsilon.x",
            "norm-conserving pseudopotentials (method setting nc_pseudo_family)",
        ],
    ),
    property_doc(
        PROGRAM_ID,
        "raman_ir",
        workflow_implementation="qe.dfpt.gamma",
        requires=[
            "ph.x",
            "dynmat.x",
            "Raman: norm-conserving pseudopotentials (nc_pseudo_family)",
        ],
    ),
    property_doc(
        PROGRAM_ID, "point_defects", workflow_implementation="qe.defects.neutral"
    ),
    property_doc(
        PROGRAM_ID, "migration_barrier", workflow_implementation="qe.defects.neb"
    ),
    property_doc(
        PROGRAM_ID,
        "surfaces",
        workflow_implementation="qe.surfaces.slab",
        requires=["pp.x (work function)"],
    ),
    property_doc(
        PROGRAM_ID,
        "transport",
        workflow_implementation="qe.transport.boltztrap2",
        requires=["BoltzTraP2"],
    ),
]

METHODS = [
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe",
        "name": "PBE",
        "category": "GGA",
        "enabled": True,
        "description": "PBE with the SSSP efficiency pseudopotentials.",
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"pseudo_family": "SSSP_efficiency"},
        "order": 10,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbe_precision",
        "name": "PBE (SSSP precision)",
        "category": "GGA",
        "enabled": True,
        "description": (
            "PBE with the SSSP precision pseudopotentials (higher cutoffs advised)."
        ),
        "cost_factor": 1.3,
        "supported_properties": None,
        "program_settings": {"pseudo_family": "SSSP_precision"},
        "order": 20,
    },
    {
        "program_id": PROGRAM_ID,
        "method_id": "pbesol",
        "name": "PBEsol",
        "category": "GGA",
        "enabled": True,
        "description": (
            "PBEsol (better lattice constants of solids) on the SSSP efficiency"
            " pseudopotentials."
        ),
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"pseudo_family": "SSSP_efficiency", "input_dft": "pbesol"},
        "order": 30,
    },
]

PROFILES = standard_profiles(
    PROGRAM_ID,
    {
        "quick": {
            "ecutwfc": 35,
            "ecutrho": 280,
            "kspacing": 0.35,
            "conv_thr": 1e-6,
            "relax_fmax": 0.05,
            "band_line_density": 15,
            "dos_kspacing": 0.2,
        },
        "standard": {
            "ecutwfc": 45,
            "ecutrho": 360,
            "kspacing": 0.25,
            "conv_thr": 1e-8,
            "relax_fmax": 0.02,
            "band_line_density": 20,
            "dos_kspacing": 0.12,
        },
        "accurate": {
            "ecutwfc": 60,
            "ecutrho": 480,
            "kspacing": 0.18,
            "conv_thr": 1e-9,
            "relax_fmax": 0.01,
            "band_line_density": 30,
            "dos_kspacing": 0.08,
        },
        "high_accuracy": {
            "ecutwfc": 80,
            "ecutrho": 640,
            "kspacing": 0.12,
            "conv_thr": 1e-10,
            "relax_fmax": 0.005,
            "band_line_density": 40,
            "dos_kspacing": 0.06,
        },
    },
)
