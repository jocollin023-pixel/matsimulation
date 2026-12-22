"""Default machine-learning force field catalog (atomate2.forcefields, verified against
atomate2 0.1.7).

Universal ML interatomic potentials (MACE, CHGNet, M3GNet) give near-DFT
structures and phonons in seconds to minutes. They are a fast screening tool,
not a replacement for DFT. The model is the "method". The HPC administrator must
install the model packages (``mace-torch``, ``chgnet``, ``matgl``) in the
workflow environment; the web backend itself only needs ``ase``.

Jobs run as a single process. Every property starts as "testing".
"""

from backend.engines.workflow.adapters.catalog_common import (
    eos_strain_param,
    phonon_params,
    property_doc,
    relax_first_param,
    standard_profiles,
)

PROGRAM_ID = "forcefields"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "ML force fields",
    "description": (
        "Universal machine-learning interatomic potentials (MACE, CHGNet, M3GNet) for"
        " fast screening."
    ),
    "enabled": True,
    "order": 50,
    "version_info": (
        "Model packages installed in the HPC workflow environment (see the HPC"
        " administrator)."
    ),
    "workflow_implementation": "forcefields",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 2000},
    "pricing": {"credits_per_core_hour": 1.0},
    "execution": {"exec_config": None},
    "estimation_model": {
        "reference_sites": 100,
        "size_exponent": 1.0,
        "walltime_safety_factor": 3.0,
        # core-hours (one process) for `reference_sites` atoms
        "stage_core_hours": {
            "relax": 0.05,
            "static": 0.005,
            "phonon_displacement": 0.005,
            "phonon_analysis": 0.05,
            "elastic_deformation": 0.03,
            "elastic_analysis": 0.02,
            "eos_deformation": 0.03,
            "eos_analysis": 0.01,
        },
    },
    "parameter_schema": [
        {
            "key": "relax_fmax",
            "label": "Force convergence",
            "program_key": "fmax",
            "type": "float",
            "unit": "eV/Å",
            "min": 0.001,
            "max": 0.2,
            "default": 0.05,
            "recommended": 0.02,
            "applies_to": ["*"],
            "advanced": False,
            "description": "Relaxations stop when all forces are below this value.",
        },
        {
            "key": "relax_steps",
            "label": "Maximum optimization steps",
            "program_key": "steps",
            "type": "int",
            "unit": None,
            "min": 50,
            "max": 5000,
            "default": 500,
            "recommended": 1000,
            "applies_to": ["*"],
            "advanced": True,
            "description": "Upper limit on optimizer steps per relaxation.",
        },
        relax_first_param(["static"]),
        *phonon_params(default_min_length=15),
        eos_strain_param(),
    ],
}

PROPERTIES = [
    property_doc(PROGRAM_ID, "relaxation"),
    property_doc(
        PROGRAM_ID,
        "static",
        description="Single-point energy, forces and stress from the ML model.",
    ),
    property_doc(PROGRAM_ID, "phonons"),
    property_doc(PROGRAM_ID, "elastic"),
    property_doc(PROGRAM_ID, "eos"),
]


def _model(method_id, name, field_name, description, order):
    return {
        "program_id": PROGRAM_ID,
        "method_id": method_id,
        "name": name,
        "category": "MLIP",
        "enabled": True,
        "description": description,
        "cost_factor": 1.0,
        "supported_properties": None,
        "program_settings": {"force_field_name": field_name},
        "order": order,
    }


METHODS = [
    _model(
        "mace_mp_0",
        "MACE-MP-0",
        "MACE-MP-0",
        "MACE foundation model trained on Materials Project relaxations (PBE/PBE+U).",
        10,
    ),
    _model(
        "chgnet",
        "CHGNet",
        "CHGNet",
        "Charge-informed graph network trained on Materials Project data.",
        20,
    ),
    _model(
        "m3gnet",
        "M3GNet",
        "M3GNet",
        "Materials 3-body graph network universal potential (matgl).",
        30,
    ),
]

PROFILES = standard_profiles(
    PROGRAM_ID,
    {
        "quick": {"relax_fmax": 0.1, "relax_steps": 300, "phonon_min_length": 12},
        "standard": {"relax_fmax": 0.05, "relax_steps": 500, "phonon_min_length": 15},
        "accurate": {"relax_fmax": 0.02, "relax_steps": 1000, "phonon_min_length": 18},
        "high_accuracy": {
            "relax_fmax": 0.005,
            "relax_steps": 3000,
            "phonon_min_length": 20,
        },
    },
)
