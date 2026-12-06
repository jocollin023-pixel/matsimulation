"""Default Quantum ESPRESSO catalog: pw.x through QEpy (next.md C5).

The HPC administrator builds Quantum ESPRESSO with QEpy in the workflow environment and
installs the SSSP pseudopotential libraries under ``$QE_PSEUDO_DIR`` (HPC-environment.md,
"Quantum ESPRESSO"). Every property starts as "testing" and is validated end to end on the
cluster before users see it in production. The stage costs are uncalibrated starting points;
tune them from ``sacct`` accounting data.
"""

from backend.engines.workflow.adapters.catalog_common import property_doc, relax_first_param, standard_profiles

PROGRAM_ID = "qe"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "Quantum ESPRESSO",
    "description": "Plane-wave pseudopotential DFT (pw.x), run in-process through QEpy.",
    "enabled": True,
    "order": 15,
    "version_info": "Quantum ESPRESSO with QEpy and the SSSP pseudopotentials, installed on the HPC cluster "
                    "(see the HPC administrator).",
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
        "stage_core_hours": {"relax": 4.0, "static": 0.8, "nscf_line": 1.0, "nscf_uniform": 1.5,
                             "energetics": 0.5},
    },
    "parameter_schema": [
        {"key": "ecutwfc", "label": "Wavefunction cutoff", "program_key": "ecutwfc", "type": "float", "unit": "Ry",
         "min": 20, "max": 200, "default": 45, "recommended": 50, "applies_to": ["*"], "advanced": False,
         "description": "Kinetic-energy cutoff of the plane-wave basis. Check the pseudopotentials' recommendation."},
        {"key": "ecutrho", "label": "Charge-density cutoff", "program_key": "ecutrho", "type": "float", "unit": "Ry",
         "min": 80, "max": 1600, "default": 360, "recommended": 400, "applies_to": ["*"], "advanced": True,
         "description": "Cutoff for the charge density: 4 x ecutwfc for norm-conserving, 8-12 x for ultrasoft/PAW."},
        {"key": "kspacing", "label": "k-point spacing", "program_key": None, "type": "float", "unit": "Å⁻¹",
         "min": 0.05, "max": 1.0, "default": 0.25, "recommended": 0.2, "applies_to": ["*"], "advanced": False,
         "description": "Largest spacing between k-points of the SCF mesh (2π included). Smaller is denser."},
        {"key": "smearing", "label": "Marzari-Vanderbilt smearing", "program_key": "occupations", "type": "bool",
         "default": True, "recommended": True, "applies_to": ["*"], "advanced": False,
         "description": "Fractional occupations (needed for metals; harmless for most insulators)."},
        {"key": "degauss", "label": "Smearing width", "program_key": "degauss", "type": "float", "unit": "Ry",
         "min": 0.001, "max": 0.05, "default": 0.01, "recommended": 0.01, "applies_to": ["*"], "advanced": True,
         "description": "Width of the occupation smearing."},
        {"key": "conv_thr", "label": "SCF convergence", "program_key": "conv_thr", "type": "float", "unit": "Ry",
         "min": 1e-12, "max": 1e-5, "default": 1e-8, "recommended": 1e-9, "applies_to": ["*"], "advanced": True,
         "description": "Estimated energy error at which the self-consistent loop stops."},
        {"key": "spin_polarized", "label": "Spin-polarized", "program_key": "nspin", "type": "bool",
         "default": False, "recommended": False, "applies_to": ["*"], "advanced": False,
         "description": "Collinear spin polarization (nspin = 2) for magnetic systems."},
        {"key": "relax_fmax", "label": "Force convergence", "program_key": None, "type": "float", "unit": "eV/Å",
         "min": 0.001, "max": 0.2, "default": 0.02, "recommended": 0.01, "applies_to": ["*"], "advanced": False,
         "description": "The relaxation stops when all forces (and the cell stress) fall below this value."},
        {"key": "relax_steps", "label": "Maximum relaxation steps", "program_key": None, "type": "int",
         "unit": None, "min": 10, "max": 1000, "default": 100, "recommended": 150, "applies_to": ["*"],
         "advanced": True, "description": "Upper limit on ionic steps of a relaxation."},
        relax_first_param(["static", "band_structure", "dos", "formation_energy", "pdos", "charge_density",
                           "magnetism", "magnetic_anisotropy"]),
        {"key": "band_line_density", "label": "Band path density", "program_key": None, "type": "int",
         "unit": "k-points/Å⁻¹", "min": 5, "max": 100, "default": 20, "recommended": 20,
         "applies_to": ["band_structure"], "advanced": True,
         "description": "Number of k-points per reciprocal ångström along the high-symmetry path."},
        {"key": "dos_kspacing", "label": "DOS k-point spacing", "program_key": None, "type": "float", "unit": "Å⁻¹",
         "min": 0.03, "max": 0.5, "default": 0.12, "recommended": 0.1, "applies_to": ["dos", "pdos"],
         "advanced": True,
         "description": "Denser uniform mesh used for the density of states."},
        {"key": "eos_points", "label": "Volumes", "program_key": None, "type": "int", "unit": None,
         "min": 5, "max": 15, "default": 7, "recommended": 9, "applies_to": ["eos"], "advanced": False,
         "description": "Number of cell volumes on the energy-volume curve."},
        {"key": "eos_strain", "label": "Volume range", "program_key": None, "type": "float", "unit": "±fraction",
         "min": 0.02, "max": 0.15, "default": 0.06, "recommended": 0.06, "applies_to": ["eos"], "advanced": True,
         "description": "Volumes span ±this fraction of the relaxed volume."},
        {"key": "elastic_strain", "label": "Largest normal strain", "program_key": None, "type": "float",
         "unit": None, "min": 0.003, "max": 0.02, "default": 0.01, "recommended": 0.01, "applies_to": ["elastic"],
         "advanced": True, "description": "Normal strains of ±this value and half of it (shear strains 6x)."},
        {"key": "reference_box", "label": "Box for atoms and molecules", "program_key": None, "type": "float",
         "unit": "Å", "min": 8, "max": 20, "default": 12, "recommended": 14, "applies_to": ["formation_energy"],
         "advanced": True, "description": "Edge of the vacuum box of isolated atoms and reference molecules."},
    ],
}

PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation", description="Optimize atomic positions and cell parameters."),
    property_doc(PROGRAM_ID, "static"),
    property_doc(PROGRAM_ID, "band_structure",
                 description="Electronic bands along the high-symmetry path; VBM, CBM, direct and indirect gaps, "
                             "effective masses and band dispersion."),
    property_doc(PROGRAM_ID, "dos"),
    property_doc(PROGRAM_ID, "eos", stages=["eos"], workflow_implementation="qe.mechanics.eos",
                 description="Energy-volume curve with positions relaxed at each volume; equilibrium volume and "
                             "structure, bulk modulus B₀ and B₀′, and the pressure at every volume."),
    property_doc(PROGRAM_ID, "elastic", stages=["elastic"], workflow_implementation="qe.mechanics.elastic",
                 description="Elastic constants Cij from stress-strain; bulk, shear and Young's moduli, Poisson's "
                             "ratio and the Born mechanical-stability test."),
    property_doc(PROGRAM_ID, "formation_energy", workflow_implementation="qe.energetics"),
    property_doc(PROGRAM_ID, "pdos", workflow_implementation="qe.electronic.pdos",
                 requires=["projwfc.x"]),
    property_doc(PROGRAM_ID, "charge_density", workflow_implementation="qe.electronic.charge",
                 requires=["pp.x", "projwfc.x"]),
    property_doc(PROGRAM_ID, "magnetism", workflow_implementation="qe.magnetism.orderings"),
    property_doc(PROGRAM_ID, "magnetic_anisotropy", workflow_implementation="qe.magnetism.anisotropy",
                 requires=["fully relativistic pseudopotentials (method setting fr_pseudo_family)"]),
]

METHODS = [
    {"program_id": PROGRAM_ID, "method_id": "pbe", "name": "PBE", "category": "GGA", "enabled": True,
     "description": "PBE with the SSSP efficiency pseudopotentials.", "cost_factor": 1.0,
     "supported_properties": None, "program_settings": {"pseudo_family": "SSSP_efficiency"}, "order": 10},
    {"program_id": PROGRAM_ID, "method_id": "pbe_precision", "name": "PBE (SSSP precision)", "category": "GGA",
     "enabled": True, "description": "PBE with the SSSP precision pseudopotentials (higher cutoffs advised).",
     "cost_factor": 1.3, "supported_properties": None, "program_settings": {"pseudo_family": "SSSP_precision"},
     "order": 20},
    {"program_id": PROGRAM_ID, "method_id": "pbesol", "name": "PBEsol", "category": "GGA", "enabled": True,
     "description": "PBEsol (better lattice constants of solids) on the SSSP efficiency pseudopotentials.",
     "cost_factor": 1.0, "supported_properties": None,
     "program_settings": {"pseudo_family": "SSSP_efficiency", "input_dft": "pbesol"}, "order": 30},
]

PROFILES = standard_profiles(PROGRAM_ID, {
    "quick": {"ecutwfc": 35, "ecutrho": 280, "kspacing": 0.35, "conv_thr": 1e-6, "relax_fmax": 0.05,
              "band_line_density": 15, "dos_kspacing": 0.2},
    "standard": {"ecutwfc": 45, "ecutrho": 360, "kspacing": 0.25, "conv_thr": 1e-8, "relax_fmax": 0.02,
                 "band_line_density": 20, "dos_kspacing": 0.12},
    "accurate": {"ecutwfc": 60, "ecutrho": 480, "kspacing": 0.18, "conv_thr": 1e-9, "relax_fmax": 0.01,
                 "band_line_density": 30, "dos_kspacing": 0.08},
    "high_accuracy": {"ecutwfc": 80, "ecutrho": 640, "kspacing": 0.12, "conv_thr": 1e-10, "relax_fmax": 0.005,
                      "band_line_density": 40, "dos_kspacing": 0.06},
})
