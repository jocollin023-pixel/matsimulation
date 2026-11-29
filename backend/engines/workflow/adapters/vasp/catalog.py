"""Default VASP catalog: program, properties, methods, profiles, parameter schema, estimation model.

Seed data only. ``manage.py seed_catalog`` loads it into MongoDB, and from then on
administrators manage it (Phase 6). These parameters are VASP-specific and are
never applied to another program (webapp.md 4.3 step 5).

Every property starts as ``validation_status = "testing"``. It becomes
``"validated"`` only after its atomate2 workflow has run end to end on the cluster
(Phase 3). Until then it is hidden from users in production (webapp.md 5.3).

The stage costs below are uncalibrated starting points. Tune them from real
``sacct`` accounting data (webapp.md 5.7).
"""

PROGRAM_ID = "vasp"

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "VASP",
    "description": "Vienna Ab initio Simulation Package: plane-wave DFT with PAW pseudopotentials.",
    "enabled": True,
    "order": 10,
    "version_info": "Installed and licensed on the HPC cluster (see the HPC administrator).",
    "workflow_implementation": "vasp",  # adapter id in backend.engines.workflow.adapters.registry
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 200},
    "pricing": {"credits_per_core_hour": 1.0},
    # Optional jobflow-remote exec_config (for example module loads) for this program's compute jobs.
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
            "phonon_displacement": 1.0,   # per displaced supercell, before size scaling
            "phonon_analysis": 0.05,
            "nscf_optics": 3.0,
            "dielectric": 6.0,             # DFPT: roughly six static runs
            "elastic_deformation": 2.5,    # per strained structure (fixed-cell relaxation)
            "elastic_analysis": 0.05,
            "eos_deformation": 3.0,        # per volume (fixed-volume relaxation)
            "eos_analysis": 0.02,
        },
    },
    "parameter_schema": [
        {"key": "encut", "label": "Plane-wave cutoff", "program_key": "ENCUT", "type": "float", "unit": "eV",
         "min": 300, "max": 1000, "default": 520, "recommended": 520, "applies_to": ["*"], "advanced": False,
         "description": "Kinetic-energy cutoff of the plane-wave basis. Higher is more accurate and more costly."},
        {"key": "kspacing", "label": "k-point spacing", "program_key": "KSPACING", "type": "float", "unit": "Å⁻¹",
         "min": 0.1, "max": 0.6, "default": 0.25, "recommended": 0.22, "applies_to": ["*"], "advanced": False,
         "description": "Maximum spacing between k-points in the SCF mesh. Smaller is denser and more costly."},
        {"key": "ediff", "label": "Electronic convergence", "program_key": "EDIFF", "type": "float", "unit": "eV",
         "min": 1e-8, "max": 1e-3, "default": 1e-5, "recommended": 1e-5, "applies_to": ["*"], "advanced": True,
         "description": "Energy change that stops the electronic self-consistency loop."},
        {"key": "ediffg", "label": "Force convergence", "program_key": "EDIFFG", "type": "float", "unit": "eV/Å",
         "min": -0.2, "max": -0.001, "default": -0.05, "recommended": -0.02,
         "applies_to": ["*"], "advanced": True,
         "description": "Geometry optimization stops when all forces are below this magnitude (negative = forces). "
                        "Used whenever the structure is relaxed first."},
        {"key": "ismear", "label": "Smearing method", "program_key": "ISMEAR", "type": "choice",
         "choices": [{"value": -5, "label": "Tetrahedron (Blöchl)"}, {"value": 0, "label": "Gaussian"},
                     {"value": 1, "label": "Methfessel-Paxton"}],
         "default": 0, "recommended": 0, "applies_to": ["*"], "advanced": True,
         "description": "How electronic occupations are smeared. Gaussian is safe for most systems."},
        {"key": "sigma", "label": "Smearing width", "program_key": "SIGMA", "type": "float", "unit": "eV",
         "min": 0.01, "max": 0.3, "default": 0.05, "recommended": 0.05, "applies_to": ["*"], "advanced": True,
         "description": "Width of the smearing function."},
        {"key": "ispin", "label": "Spin polarization", "program_key": "ISPIN", "type": "choice",
         "choices": [{"value": 1, "label": "Non-spin-polarized"}, {"value": 2, "label": "Spin-polarized"}],
         "default": 2, "recommended": 2, "applies_to": ["*"], "advanced": False,
         "description": "Spin-polarized calculations are needed for magnetic materials and cost more."},
        {"key": "relax_first", "label": "Optimize geometry first", "program_key": None, "type": "bool",
         "default": True, "recommended": True, "applies_to": ["static", "band_structure", "dos", "optics"],
         "advanced": False,
         "description": "Relax the structure before the property calculation. Phonons always relax first."},
        {"key": "band_line_density", "label": "Band path density", "program_key": None, "type": "int",
         "unit": "k-points/Å⁻¹", "min": 10, "max": 100, "default": 20, "recommended": 20,
         "applies_to": ["band_structure"], "advanced": True,
         "description": "Number of k-points per reciprocal ångström along the high-symmetry path."},
        {"key": "dos_kspacing", "label": "DOS k-point spacing", "program_key": "KSPACING", "type": "float",
         "unit": "Å⁻¹", "min": 0.05, "max": 0.4, "default": 0.2, "recommended": 0.15, "applies_to": ["dos", "optics"],
         "advanced": True,
         "description": "Denser uniform mesh used for the non-self-consistent DOS and optics calculations."},
        {"key": "phonon_min_length", "label": "Supercell minimum length", "program_key": None, "type": "float",
         "unit": "Å", "min": 8, "max": 25, "default": 12, "recommended": 15, "applies_to": ["phonons"],
         "advanced": False,
         "description": "Minimum supercell edge length for finite displacements. Larger is more accurate and costly."},
        {"key": "phonon_displacement", "label": "Displacement amplitude", "program_key": None, "type": "float",
         "unit": "Å", "min": 0.005, "max": 0.05, "default": 0.01, "recommended": 0.01, "applies_to": ["phonons"],
         "advanced": True, "description": "Atomic displacement used to compute force constants."},
        {"key": "eos_max_strain", "label": "Maximum volume strain", "program_key": None, "type": "float",
         "min": 0.02, "max": 0.15, "default": 0.05, "recommended": 0.05, "applies_to": ["eos"], "advanced": True,
         "description": "Linear strain range ±x applied to the lattice for the six equation-of-state volumes."},
    ],
}

_COMMON = {"category": None, "enabled": True, "validation_status": "testing", "program_id": PROGRAM_ID}

PROPERTIES = [
    {**_COMMON, "property_id": "relaxation", "name": "Geometry optimization", "category": "structural",
     "description": "Relax atomic positions and lattice to the minimum-energy structure.",
     "stages": ["relax"], "relaxation": "always",
     "workflow_implementation": "atomate2.vasp.relax",
     "expected_outputs": ["optimized_structure", "total_energy", "lattice_parameters", "convergence"],
     "visualization_types": ["structure", "energy_convergence"],
     "pricing": {"base_credits": 1.0}, "order": 10},
    {**_COMMON, "property_id": "static", "name": "Static total energy", "category": "electronic",
     "description": "Single-point self-consistent energy, forces and stress.",
     "stages": ["static"], "relaxation": "optional",
     "workflow_implementation": "atomate2.vasp.static",
     "expected_outputs": ["total_energy", "forces", "stress", "band_gap"],
     "visualization_types": ["structure"],
     "pricing": {"base_credits": 0.5}, "order": 20},
    {**_COMMON, "property_id": "band_structure", "name": "Band structure", "category": "electronic",
     "description": "Electronic bands along the high-symmetry k-path (static SCF + non-SCF line mode).",
     "stages": ["static", "nscf_line"], "relaxation": "optional",
     "workflow_implementation": "atomate2.vasp.band_structure",
     "expected_outputs": ["band_structure", "band_gap"],
     "visualization_types": ["band_structure"],
     "pricing": {"base_credits": 2.0}, "order": 30},
    {**_COMMON, "property_id": "dos", "name": "Density of states", "category": "electronic",
     "description": "Total and projected DOS from a dense uniform non-SCF calculation.",
     "stages": ["static", "nscf_uniform"], "relaxation": "optional",
     "workflow_implementation": "atomate2.vasp.dos",
     "expected_outputs": ["dos", "pdos", "band_gap"],
     "visualization_types": ["dos"],
     "pricing": {"base_credits": 2.0}, "order": 40},
    {**_COMMON, "property_id": "phonons", "name": "Phonons", "category": "vibrational",
     "description": "Phonon dispersion, phonon DOS and harmonic thermodynamics (finite displacements).",
     "stages": ["phonon_displacement", "phonon_analysis"], "relaxation": "always",
     "workflow_implementation": "atomate2.vasp.phonons",
     "expected_outputs": ["phonon_band_structure", "phonon_dos", "thermal_properties"],
     "visualization_types": ["phonon_dispersion", "phonon_dos"],
     "pricing": {"base_credits": 5.0}, "order": 50},
    {**_COMMON, "property_id": "elastic", "name": "Elastic tensor", "category": "structural",
     "description": "Elastic constants, bulk and shear moduli from strained, relaxed structures (stress-strain fit).",
     "stages": ["elastic_deformation", "elastic_analysis"], "relaxation": "always",
     "workflow_implementation": "atomate2.vasp.elastic",
     "expected_outputs": ["elastic_tensor", "bulk_modulus", "shear_modulus", "derived_properties"],
     "visualization_types": ["tensor"],
     "pricing": {"base_credits": 5.0}, "order": 60},
    {**_COMMON, "property_id": "eos", "name": "Equation of state", "category": "structural",
     "description": "Energy-volume curve from six fixed-volume relaxations; equilibrium volume and bulk modulus.",
     "stages": ["eos_deformation", "eos_analysis"], "relaxation": "always",
     "workflow_implementation": "atomate2.vasp.eos",
     "expected_outputs": ["energy_volume_curve", "equilibrium_volume", "bulk_modulus"],
     "visualization_types": ["eos_curve"],
     "pricing": {"base_credits": 3.0}, "order": 70},
    {**_COMMON, "property_id": "dielectric", "name": "Dielectric and piezoelectric tensors", "category": "advanced",
     "description": "Static dielectric tensor, Born effective charges and piezoelectric tensor from DFPT "
                    "(LEPSILON) on the relaxed structure.",
     "stages": ["dielectric"], "relaxation": "always",
     "workflow_implementation": "atomate2.vasp.dielectric",
     "expected_outputs": ["dielectric_tensor", "born_charges", "piezoelectric_tensor"],
     "visualization_types": ["tensor"],
     "pricing": {"base_credits": 3.0}, "order": 80},
    {**_COMMON, "property_id": "optics", "name": "Optical properties", "category": "advanced",
     "description": "Frequency-dependent dielectric function (LOPTICS) and absorption from a dense non-SCF run.",
     "stages": ["static", "nscf_optics"], "relaxation": "optional",
     "workflow_implementation": "atomate2.vasp.optics",
     "expected_outputs": ["dielectric_function", "absorption"],
     "visualization_types": ["optical_spectrum"],
     "pricing": {"base_credits": 3.0}, "order": 90},
]

METHODS = [
    {"program_id": PROGRAM_ID, "method_id": "pbe", "name": "PBE", "category": "GGA", "enabled": True,
     "description": "Standard GGA functional. Robust default; underestimates band gaps.",
     "cost_factor": 1.0, "supported_properties": None, "program_settings": {"GGA": "PE"}, "order": 10},
    {"program_id": PROGRAM_ID, "method_id": "pbesol", "name": "PBEsol", "category": "GGA", "enabled": True,
     "description": "GGA revised for solids; better lattice constants than PBE.",
     "cost_factor": 1.0, "supported_properties": None, "program_settings": {"GGA": "PS"}, "order": 20},
    {"program_id": PROGRAM_ID, "method_id": "r2scan", "name": "r²SCAN", "category": "meta-GGA", "enabled": True,
     "description": "Regularized SCAN meta-GGA; more accurate energetics, about 3x the cost of PBE.",
     "cost_factor": 3.0, "program_settings": {"METAGGA": "R2SCAN"}, "order": 30,
     # DFPT (LEPSILON) is not available for meta-GGAs in VASP.
     "supported_properties": ["relaxation", "static", "band_structure", "dos", "phonons", "elastic", "eos",
                              "optics"]},
    {"program_id": PROGRAM_ID, "method_id": "hse06", "name": "HSE06", "category": "hybrid", "enabled": True,
     "description": "Screened hybrid functional; accurate band gaps, typically 20-50x the cost of PBE.",
     "cost_factor": 25.0, "supported_properties": ["static", "band_structure", "dos", "optics"],
     "program_settings": {"LHFCALC": True, "HFSCREEN": 0.2}, "order": 40},
]

_P = {"program_id": PROGRAM_ID, "enabled": True}
PROFILES = [
    {**_P, "profile_id": "quick", "name": "Quick", "editable": False, "order": 10,
     "description": "Fast screening; loose convergence. Not for publication-quality numbers.",
     "defaults": {"encut": 400, "kspacing": 0.4, "ediff": 1e-4, "ediffg": -0.1, "sigma": 0.1,
                  "band_line_density": 15, "dos_kspacing": 0.3, "phonon_min_length": 10}},
    {**_P, "profile_id": "standard", "name": "Standard", "editable": False, "order": 20,
     "description": "Balanced accuracy and cost; a good default.",
     "defaults": {"encut": 520, "kspacing": 0.25, "ediff": 1e-5, "ediffg": -0.05, "sigma": 0.05,
                  "band_line_density": 20, "dos_kspacing": 0.2, "phonon_min_length": 12}},
    {**_P, "profile_id": "accurate", "name": "Accurate", "editable": False, "order": 30,
     "description": "Tighter convergence and denser meshes.",
     "defaults": {"encut": 600, "kspacing": 0.2, "ediff": 1e-6, "ediffg": -0.02, "sigma": 0.05,
                  "band_line_density": 30, "dos_kspacing": 0.15, "phonon_min_length": 15}},
    {**_P, "profile_id": "high_accuracy", "name": "High accuracy", "editable": False, "order": 40,
     "description": "Very tight convergence for benchmark-quality results; expensive.",
     "defaults": {"encut": 700, "kspacing": 0.15, "ediff": 1e-7, "ediffg": -0.01, "sigma": 0.03,
                  "band_line_density": 40, "dos_kspacing": 0.1, "phonon_min_length": 18}},
    {**_P, "profile_id": "custom", "name": "Custom", "editable": True, "order": 50,
     "description": "Start from Standard and adjust individual parameters.",
     "defaults": {"encut": 520, "kspacing": 0.25, "ediff": 1e-5, "ediffg": -0.05, "sigma": 0.05,
                  "band_line_density": 20, "dos_kspacing": 0.2, "phonon_min_length": 12}},
]
