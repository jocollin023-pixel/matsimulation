"""Default ABINIT catalog (atomate2.abinit with abipy, verified against atomate2 0.1.7).

ABINIT is a plane-wave DFT code with norm-conserving PseudoDojo pseudopotentials.
The functional follows the pseudopotential table (PBE or PBEsol). The HPC
administrator must install ABINIT, abipy (with its manager configuration) and the
PseudoDojo tables in the workflow environment.

Energies are in Hartree, as in ABINIT. Every property starts as "testing".
"""

from backend.engines.workflow.adapters.catalog_common import property_doc, relax_first_param, standard_profiles

PROGRAM_ID = "abinit"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "ABINIT",
    "description": "Open-source plane-wave DFT with norm-conserving PseudoDojo pseudopotentials.",
    "enabled": True,
    "order": 30,
    "version_info": "Installed on the HPC cluster with abipy and the PseudoDojo tables (see the HPC administrator).",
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
        "stage_core_hours": {"relax": 5.0, "static": 1.2, "nscf_line": 1.5, "nscf_uniform": 2.0},
    },
    "parameter_schema": [
        {"key": "ecut", "label": "Plane-wave cutoff", "program_key": "ecut", "type": "float", "unit": "Ha",
         "min": 15, "max": 80, "default": 40, "recommended": 42, "applies_to": ["*"], "advanced": False,
         "description": "Kinetic-energy cutoff of the plane-wave basis (1 Ha = 27.2 eV)."},
        {"key": "kppa", "label": "k-points per atom", "program_key": "kppa", "type": "int", "unit": None,
         "min": 100, "max": 20000, "default": 1000, "recommended": 1500, "applies_to": ["*"], "advanced": False,
         "description": "k-points per reciprocal atom of the SCF Monkhorst-Pack mesh."},
        {"key": "spin_mode", "label": "Spin polarization", "program_key": "nsppol", "type": "choice",
         "choices": [{"value": "unpolarized", "label": "Non-spin-polarized"},
                     {"value": "polarized", "label": "Spin-polarized"}],
         "default": "polarized", "recommended": "polarized", "applies_to": ["*"], "advanced": False,
         "description": "Spin-polarized calculations are needed for magnetic materials and cost more."},
        {"key": "smearing", "label": "Smearing", "program_key": "occopt", "type": "choice",
         "choices": [{"value": "fermi_dirac:0.1 eV", "label": "Fermi-Dirac, 0.1 eV"},
                     {"value": "gaussian:0.05 eV", "label": "Gaussian, 0.05 eV"},
                     {"value": "nosmearing", "label": "None (insulators)"}],
         "default": "fermi_dirac:0.1 eV", "recommended": "fermi_dirac:0.1 eV", "applies_to": ["*"],
         "advanced": True, "description": "Occupation smearing; needed for metals."},
        {"key": "tolmxf", "label": "Force convergence", "program_key": "tolmxf", "type": "float", "unit": "Ha/Bohr",
         "min": 1e-6, "max": 1e-3, "default": 5e-5, "recommended": 2e-5, "applies_to": ["*"], "advanced": True,
         "description": "Geometry optimization stops when all forces are below this value."},
        relax_first_param(["static", "band_structure", "dos"]),
        {"key": "band_ndivsm", "label": "Band path divisions", "program_key": "ndivsm", "type": "int", "unit": None,
         "min": 5, "max": 50, "default": 15, "recommended": 20, "applies_to": ["band_structure"], "advanced": True,
         "description": "Number of divisions of the smallest segment of the high-symmetry path."},
        {"key": "dos_kppa", "label": "DOS k-points per atom", "program_key": "kppa", "type": "int", "unit": None,
         "min": 500, "max": 50000, "default": 3000, "recommended": 5000, "applies_to": ["dos"], "advanced": True,
         "description": "Denser uniform mesh used for the DOS calculation."},
    ],
}

PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation"),
    property_doc(PROGRAM_ID, "static"),
    property_doc(PROGRAM_ID, "band_structure"),
    property_doc(PROGRAM_ID, "dos"),
]

METHODS = [
    {"program_id": PROGRAM_ID, "method_id": "pbe", "name": "PBE", "category": "GGA", "enabled": True,
     "description": "PBE with PseudoDojo ONCVPSP v0.4 (standard) pseudopotentials.",
     "cost_factor": 1.0, "supported_properties": None,
     "program_settings": {"pseudos": "ONCVPSP-PBE-SR-PDv0.4:standard"}, "order": 10},
    {"program_id": PROGRAM_ID, "method_id": "pbesol", "name": "PBEsol", "category": "GGA", "enabled": True,
     "description": "PBEsol with PseudoDojo ONCVPSP v0.4 (standard) pseudopotentials; better lattice constants.",
     "cost_factor": 1.0, "supported_properties": None,
     "program_settings": {"pseudos": "ONCVPSP-PBEsol-SR-PDv0.4:standard"}, "order": 20},
]

PROFILES = standard_profiles(PROGRAM_ID, {
    "quick": {"ecut": 30, "kppa": 500, "tolmxf": 1e-4, "band_ndivsm": 10, "dos_kppa": 1500},
    "standard": {"ecut": 40, "kppa": 1000, "tolmxf": 5e-5, "band_ndivsm": 15, "dos_kppa": 3000},
    "accurate": {"ecut": 48, "kppa": 2000, "tolmxf": 2e-5, "band_ndivsm": 20, "dos_kppa": 6000},
    "high_accuracy": {"ecut": 55, "kppa": 4000, "tolmxf": 1e-5, "band_ndivsm": 30, "dos_kppa": 10000},
})
