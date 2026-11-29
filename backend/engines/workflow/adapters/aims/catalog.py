"""Default FHI-aims catalog (atomate2.aims + pymatgen-io-aims, verified against atomate2 0.1.7).

FHI-aims is an all-electron DFT code with numeric atom-centred orbitals. Basis
quality is chosen with the species defaults level (light, intermediate, tight);
the HPC administrator sets ``AIMS_SPECIES_DIR`` (the species_defaults root) and
the FHI-aims command for atomate2 in the workflow environment.

Every property starts as "testing" and is validated on the cluster first.
"""

from backend.engines.workflow.adapters.catalog_common import (
    eos_strain_param,
    phonon_params,
    property_doc,
    relax_first_param,
    standard_profiles,
)

PROGRAM_ID = "aims"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "FHI-aims",
    "description": "All-electron DFT with numeric atom-centred orbitals; accurate for heavy elements.",
    "enabled": True,
    "order": 40,
    "version_info": "Installed and licensed on the HPC cluster with its species defaults (see the HPC "
                    "administrator).",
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
        "stage_core_hours": {
            "relax": 4.0, "static": 1.0, "bands": 1.5,
            "phonon_displacement": 1.0, "phonon_analysis": 0.05,
            "elastic_deformation": 2.5, "elastic_analysis": 0.05,
            "eos_deformation": 2.5, "eos_analysis": 0.02,
        },
    },
    "parameter_schema": [
        {"key": "basis", "label": "Basis set (species defaults)", "program_key": "species_dir", "type": "choice",
         "choices": [{"value": "light", "label": "Light"}, {"value": "intermediate", "label": "Intermediate"},
                     {"value": "tight", "label": "Tight"}],
         "default": "light", "recommended": "intermediate", "applies_to": ["*"], "advanced": False,
         "description": "Numeric atom-centred basis quality. Tight is converged but much more expensive."},
        {"key": "k_density", "label": "k-point density", "program_key": "k_grid", "type": "float",
         "unit": "k-points/Å⁻¹", "min": 1, "max": 15, "default": 5, "recommended": 6, "applies_to": ["*"],
         "advanced": False, "description": "Linear k-point density of the SCF mesh (points per reciprocal ångström)."},
        {"key": "sc_accuracy_rho", "label": "SCF density convergence", "program_key": "sc_accuracy_rho",
         "type": "float", "unit": None, "min": 1e-8, "max": 1e-3, "default": 1e-5, "recommended": 1e-6,
         "applies_to": ["*"], "advanced": True, "description": "Convergence criterion for the electron density."},
        {"key": "spin", "label": "Spin polarization", "program_key": "spin", "type": "choice",
         "choices": [{"value": "none", "label": "Non-spin-polarized"}, {"value": "collinear", "label": "Collinear"}],
         "default": "none", "recommended": "none", "applies_to": ["*"], "advanced": False,
         "description": "Collinear spin needs initial magnetic moments in the structure."},
        {"key": "relax_max_force", "label": "Force convergence", "program_key": "relax_geometry", "type": "float",
         "unit": "eV/Å", "min": 1e-4, "max": 0.1, "default": 1e-3, "recommended": 1e-3, "applies_to": ["*"],
         "advanced": True, "description": "Geometry optimization stops when all forces are below this value."},
        relax_first_param(["static", "band_structure"]),
        {"key": "band_density", "label": "Band path density", "program_key": None, "type": "int",
         "unit": "k-points/Å⁻¹", "min": 10, "max": 100, "default": 20, "recommended": 20,
         "applies_to": ["band_structure"], "advanced": True,
         "description": "Number of k-points per reciprocal ångström along the high-symmetry path."},
        *phonon_params(),
        eos_strain_param(),
    ],
}

PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation"),
    property_doc(PROGRAM_ID, "static"),
    property_doc(PROGRAM_ID, "band_structure", stages=["bands"],
                 description="Electronic bands along the high-symmetry k-path (SCF with band output)."),
    property_doc(PROGRAM_ID, "phonons"),
    property_doc(PROGRAM_ID, "elastic"),
    property_doc(PROGRAM_ID, "eos"),
]

METHODS = [
    {"program_id": PROGRAM_ID, "method_id": "pbe", "name": "PBE", "category": "GGA", "enabled": True,
     "description": "Standard GGA functional (scalar-relativistic atomic ZORA).",
     "cost_factor": 1.0, "supported_properties": None, "program_settings": {"xc": "pbe"}, "order": 10},
    {"program_id": PROGRAM_ID, "method_id": "pbesol", "name": "PBEsol", "category": "GGA", "enabled": True,
     "description": "GGA revised for solids; better lattice constants than PBE.",
     "cost_factor": 1.0, "supported_properties": None, "program_settings": {"xc": "pbesol"}, "order": 20},
]

PROFILES = standard_profiles(PROGRAM_ID, {
    "quick": {"basis": "light", "k_density": 3, "sc_accuracy_rho": 1e-4, "relax_max_force": 1e-2,
              "band_density": 15, "phonon_min_length": 10},
    "standard": {"basis": "light", "k_density": 5, "sc_accuracy_rho": 1e-5, "relax_max_force": 1e-3,
                 "band_density": 20, "phonon_min_length": 12},
    "accurate": {"basis": "intermediate", "k_density": 7, "sc_accuracy_rho": 1e-6, "relax_max_force": 5e-4,
                 "band_density": 30, "phonon_min_length": 15},
    "high_accuracy": {"basis": "tight", "k_density": 9, "sc_accuracy_rho": 1e-7, "relax_max_force": 1e-4,
                      "band_density": 40, "phonon_min_length": 18},
})
