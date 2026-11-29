"""Default CP2K catalog (atomate2.cp2k, verified against atomate2 0.1.7).

CP2K uses mixed Gaussian and plane-wave basis sets (GPW). atomate2's default
basis sets and GTH pseudopotentials are made for PBE, so only PBE is offered.
The HPC administrator must install CP2K and its basis/potential data files and
configure the CP2K command for atomate2 in the workflow environment.

Every property starts as "testing" and is validated end to end on the cluster
before users see it in production. The stage costs are uncalibrated starting
points; tune them from ``sacct`` accounting data.
"""

from backend.engines.workflow.adapters.catalog_common import property_doc, relax_first_param, standard_profiles

PROGRAM_ID = "cp2k"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "CP2K",
    "description": "Gaussian and plane-wave DFT (GPW) for periodic systems; efficient for large cells.",
    "enabled": True,
    "order": 20,
    "version_info": "Installed on the HPC cluster with its basis-set and pseudopotential data (see the HPC "
                    "administrator).",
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
        "stage_core_hours": {"relax": 3.0, "static": 0.6, "nscf_line": 1.0, "nscf_uniform": 1.2},
    },
    "parameter_schema": [
        {"key": "cutoff", "label": "Density cutoff", "program_key": "CUTOFF", "type": "float", "unit": "Ry",
         "min": 200, "max": 1500, "default": 500, "recommended": 600, "applies_to": ["*"], "advanced": False,
         "description": "Plane-wave cutoff of the finest multigrid for the electron density."},
        {"key": "rel_cutoff", "label": "Relative cutoff", "program_key": "REL_CUTOFF", "type": "float", "unit": "Ry",
         "min": 30, "max": 100, "default": 50, "recommended": 60, "applies_to": ["*"], "advanced": True,
         "description": "Cutoff that decides which multigrid level each Gaussian is mapped onto."},
        {"key": "eps_scf", "label": "SCF convergence", "program_key": "EPS_SCF", "type": "float", "unit": None,
         "min": 1e-9, "max": 1e-4, "default": 1e-6, "recommended": 1e-7, "applies_to": ["*"], "advanced": True,
         "description": "Target accuracy of the self-consistent field loop."},
        {"key": "kpoint_density", "label": "k-point density", "program_key": "KPOINTS", "type": "int",
         "unit": "k-points/Å⁻³", "min": 10, "max": 1000, "default": 64, "recommended": 100, "applies_to": ["*"],
         "advanced": False,
         "description": "Reciprocal-space density of the SCF k-point mesh. Large cells need few k-points."},
        {"key": "smearing", "label": "Fermi-Dirac smearing", "program_key": "SMEAR", "type": "bool",
         "default": False, "recommended": False, "applies_to": ["*"], "advanced": False,
         "description": "Use electronic smearing (needed for metals; disables orbital transformation)."},
        relax_first_param(["static", "band_structure", "dos"]),
        {"key": "band_line_density", "label": "Band path density", "program_key": None, "type": "int",
         "unit": "k-points/Å⁻¹", "min": 10, "max": 100, "default": 20, "recommended": 20,
         "applies_to": ["band_structure"], "advanced": True,
         "description": "Number of k-points per reciprocal ångström along the high-symmetry path."},
        {"key": "dos_kpoint_density", "label": "DOS k-point density", "program_key": "KPOINTS", "type": "int",
         "unit": "k-points/Å⁻³", "min": 50, "max": 3000, "default": 300, "recommended": 500, "applies_to": ["dos"],
         "advanced": True, "description": "Denser uniform mesh used for the DOS calculation."},
    ],
}

PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation",
                 description="Optimize atomic positions and cell parameters (CP2K CELL_OPT)."),
    property_doc(PROGRAM_ID, "static"),
    property_doc(PROGRAM_ID, "band_structure"),
    property_doc(PROGRAM_ID, "dos"),
]

METHODS = [
    {"program_id": PROGRAM_ID, "method_id": "pbe", "name": "PBE", "category": "GGA", "enabled": True,
     "description": "Standard GGA functional with GTH-PBE pseudopotentials and DZVP-MOLOPT basis sets.",
     "cost_factor": 1.0, "supported_properties": None, "program_settings": {"xc_functionals": ["PBE"]},
     "order": 10},
]

PROFILES = standard_profiles(PROGRAM_ID, {
    "quick": {"cutoff": 350, "rel_cutoff": 40, "eps_scf": 1e-5, "kpoint_density": 30, "band_line_density": 15,
              "dos_kpoint_density": 150},
    "standard": {"cutoff": 500, "rel_cutoff": 50, "eps_scf": 1e-6, "kpoint_density": 64, "band_line_density": 20,
                 "dos_kpoint_density": 300},
    "accurate": {"cutoff": 700, "rel_cutoff": 60, "eps_scf": 1e-7, "kpoint_density": 150, "band_line_density": 30,
                 "dos_kpoint_density": 600},
    "high_accuracy": {"cutoff": 900, "rel_cutoff": 70, "eps_scf": 1e-8, "kpoint_density": 300,
                      "band_line_density": 40, "dos_kpoint_density": 1000},
})
