"""Default LAMMPS catalog (classical interatomic potentials; property engines in this
package).

LAMMPS evaluates classical potentials (EAM, Finnis-Sinclair, Tersoff, Stillinger-Weber):
thousands of atoms and nanoseconds of dynamics are cheap, but every result is only as
good as the potential, which must describe every element and phase of the material. The
method is the potential: its pair style, its file (in the directory named by
``LAMMPS_POTENTIALS`` on the compute nodes) and the elements it covers. The default
methods are potential files distributed with LAMMPS; the HPC administrator adds or
removes methods for the files installed at the site (docs/modeling
program/lammps-properties.md).

No stage uses atomate2's LAMMPS support: every stage is a property engine (one jobflow
job each). Every property starts as "testing" and is validated on the cluster first.
"""

from backend.engines.workflow.adapters.catalog_common import (
    applies_to,
    property_doc,
    relax_first_param,
    shared_parameters,
    standard_profiles,
)

PROGRAM_ID = "lammps"


RELAX_FIRST = ["static", "formation_energy", "molecular_dynamics"]
MD_ENSEMBLES = (
    ("NVT", "NVT (Nosé-Hoover thermostat)"),
    ("NPT_I", "NPT (Nosé-Hoover, isotropic pressure)"),
    ("NVE", "NVE (no thermostat)"),
)
KAPPA_METHODS = (
    ("green_kubo", "Green-Kubo equilibrium MD"),
    ("bte", "Phonon Boltzmann equation (phono3py)"),
)

PROGRAM = {
    "program_id": PROGRAM_ID,
    "name": "LAMMPS",
    "description": (
        "Classical molecular dynamics with interatomic potentials (EAM, Tersoff,"
        " Stillinger-Weber): large cells, long dynamics and thermal transport."
    ),
    "enabled": True,
    "order": 60,
    "version_info": (
        "Installed on the HPC cluster with its potential files (see the HPC"
        " administrator)."
    ),
    "workflow_implementation": "lammps",
    "validation_status": "testing",
    "resource_constraints": {"max_sites": 5000},
    "pricing": {"credits_per_core_hour": 1.0},
    "execution": {"exec_config": None},
    "estimation_model": {
        # core-seconds per atom and force evaluation (EAM on one core; the method's
        # cost_factor scales it)
        "atom_step_seconds": 2e-6,
        "minimize_steps": 2000,
        "walltime_safety_factor": 3.0,
        "min_core_hours": 0.01,
        # fixed core-hours per stage on top of the force evaluations (start-up,
        # phonopy/phono3py, analysis)
        "stage_core_hours": {
            "relax": 0.005,
            "static": 0.002,
            "eos": 0.01,
            "elastic": 0.01,
            "phonons": 0.02,
            "energetics": 0.01,
            "surface": 0.01,
            "qha": 0.05,
            "thermal_conductivity": 0.05,
            "md": 0.02,
            "defects": 0.02,
            "migration": 0.02,
        },
    },
    "parameter_schema": [
        {
            "key": "relax_fmax",
            "label": "Force convergence",
            "program_key": "minimize",
            "type": "float",
            "unit": "eV/Å",
            "min": 1e-5,
            "max": 0.1,
            "default": 1e-3,
            "recommended": 1e-4,
            "applies_to": ["*"],
            "advanced": False,
            "description": (
                "Minimizations stop when every force component is below this value."
            ),
        },
        {
            "key": "relax_steps",
            "label": "Maximum minimization steps",
            "program_key": "minimize",
            "type": "int",
            "unit": None,
            "min": 100,
            "max": 100000,
            "default": 10000,
            "recommended": 10000,
            "applies_to": ["*"],
            "advanced": True,
            "description": (
                "Upper limit on conjugate-gradient iterations per minimization."
            ),
        },
        relax_first_param(RELAX_FIRST),
        *shared_parameters(
            "eos_points", "eos_strain", "elastic_strain", sources=("qe",)
        ),
        {
            "key": "phonon_min_length",
            "label": "Supercell minimum length",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 8,
            "max": 40,
            "default": 15,
            "recommended": 20,
            "applies_to": ["phonons", "thermal_expansion"],
            "advanced": False,
            "description": (
                "Minimum supercell width for finite displacements (cheap with classical"
                " potentials)."
            ),
        },
        {
            "key": "phonon_displacement",
            "label": "Displacement amplitude",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 0.001,
            "max": 0.05,
            "default": 0.01,
            "recommended": 0.01,
            "applies_to": ["phonons", "thermal_expansion", "thermal_conductivity"],
            "advanced": True,
            "description": "Atomic displacement used to compute force constants.",
        },
        *shared_parameters(
            "thermal_t_max", "qha_points", "qha_strain", sources=("qe",)
        ),
        {
            "key": "kappa_method",
            "label": "Thermal conductivity method",
            "program_key": None,
            "type": "choice",
            "choices": [{"value": v, "label": label} for v, label in KAPPA_METHODS],
            "default": "green_kubo",
            "recommended": "green_kubo",
            "applies_to": ["thermal_conductivity"],
            "advanced": False,
            "description": (
                "Green-Kubo includes all anharmonic orders at one temperature; the"
                " Boltzmann equation gives κ(T) over a range from third-order force"
                " constants (no quantum statistics in Green-Kubo)."
            ),
        },
        *[
            applies_to(p, "thermal_conductivity")
            for p in shared_parameters(
                "kappa_min_length", "kappa_mesh", sources=("qe",)
            )
        ],
        {
            "key": "gk_steps",
            "label": "Green-Kubo production steps",
            "program_key": "run",
            "type": "int",
            "unit": None,
            "min": 10000,
            "max": 5000000,
            "default": 500000,
            "recommended": 1000000,
            "applies_to": ["thermal_conductivity"],
            "advanced": False,
            "description": (
                "NVE steps over which the heat flux is sampled; longer runs give a"
                " cleaner plateau."
            ),
        },
        {
            "key": "gk_correlation_ps",
            "label": "Correlation time",
            "program_key": None,
            "type": "float",
            "unit": "ps",
            "min": 1,
            "max": 200,
            "default": 20,
            "recommended": 20,
            "applies_to": ["thermal_conductivity"],
            "advanced": True,
            "description": "Length of the heat-flux autocorrelation integrated for κ.",
        },
        {
            "key": "gk_sample",
            "label": "Heat-flux sampling interval",
            "program_key": "fix ave/time",
            "type": "int",
            "unit": "steps",
            "min": 1,
            "max": 50,
            "default": 5,
            "recommended": 5,
            "applies_to": ["thermal_conductivity"],
            "advanced": True,
            "description": "Steps between heat-flux samples.",
        },
        {
            "key": "gk_min_length",
            "label": "Green-Kubo supercell width",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 15,
            "max": 100,
            "default": 30,
            "recommended": 40,
            "applies_to": ["thermal_conductivity"],
            "advanced": True,
            "description": "The heat-flux run uses a supercell at least this wide.",
        },
        {
            "key": "md_ensemble",
            "label": "Ensemble",
            "program_key": "fix",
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
            "program_key": "velocity",
            "type": "float",
            "unit": "K",
            "min": 1,
            "max": 5000,
            "default": 300,
            "recommended": 300,
            "applies_to": ["molecular_dynamics", "thermal_conductivity"],
            "advanced": False,
            "description": (
                "Target temperature (and of the initial velocities); the Green-Kubo"
                " temperature."
            ),
        },
        {
            "key": "md_pressure",
            "label": "Pressure",
            "program_key": "fix npt",
            "type": "float",
            "unit": "GPa",
            "min": -10,
            "max": 500,
            "default": 0,
            "recommended": 0,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": "Target pressure of NPT runs.",
        },
        {
            "key": "md_steps",
            "label": "Steps",
            "program_key": "run",
            "type": "int",
            "unit": None,
            "min": 1000,
            "max": 10000000,
            "default": 50000,
            "recommended": 100000,
            "applies_to": ["molecular_dynamics"],
            "advanced": False,
            "description": "Number of MD steps.",
        },
        {
            "key": "md_timestep",
            "label": "Time step",
            "program_key": "timestep",
            "type": "float",
            "unit": "fs",
            "min": 0.1,
            "max": 5.0,
            "default": 1.0,
            "recommended": 1.0,
            "applies_to": ["molecular_dynamics", "thermal_conductivity"],
            "advanced": False,
            "description": (
                "Integration time step; use 0.5 fs with hydrogen or at high"
                " temperature."
            ),
        },
        {
            "key": "md_min_length",
            "label": "MD supercell width",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 10,
            "max": 100,
            "default": 25,
            "recommended": 30,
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
        {
            "key": "md_dump_every",
            "label": "Trajectory interval",
            "program_key": "dump",
            "type": "int",
            "unit": "steps",
            "min": 10,
            "max": 10000,
            "default": 100,
            "recommended": 100,
            "applies_to": ["molecular_dynamics"],
            "advanced": True,
            "description": (
                "Steps between saved frames (g(r), MSD and diffusion use these frames)."
            ),
        },
        *shared_parameters(
            "surface_miller", "slab_thickness", "slab_vacuum", sources=("qe",)
        ),
        {
            "key": "defect_min_length",
            "label": "Defect supercell width",
            "program_key": None,
            "type": "float",
            "unit": "Å",
            "min": 8,
            "max": 50,
            "default": 15,
            "recommended": 20,
            "applies_to": ["point_defects", "migration_barrier"],
            "advanced": False,
            "description": "Defect cells are supercells at least this wide.",
        },
        *shared_parameters(
            "defect_dopant",
            "defect_max_interstitials",
            "neb_images",
            "neb_fmax",
            sources=("qe",),
        ),
    ],
}

PROPERTIES = [
    property_doc(
        PROGRAM_ID,
        "relaxation",
        workflow_implementation="lammps.basic.relax",
        description=(
            "Positions and cell minimized with the interatomic potential (box/relax,"
            " then conjugate gradients)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "static",
        workflow_implementation="lammps.basic.static",
        description="Energy, forces and stress from the interatomic potential.",
    ),
    property_doc(
        PROGRAM_ID,
        "eos",
        stages=["eos"],
        workflow_implementation="lammps.basic.eos",
        description=(
            "E(V) with relaxed positions, four EOS fits, bulk modulus and enthalpy"
            " H(P)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "elastic",
        stages=["elastic"],
        workflow_implementation="lammps.basic.elastic",
        description=(
            "Elastic tensor from stress-strain with relaxed ions, moduli and Born"
            " stability."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "phonons",
        stages=["phonons"],
        workflow_implementation="lammps.basic.phonons",
        description=(
            "Phonon dispersion, DOS and harmonic thermodynamics (phonopy finite"
            " displacements)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "formation_energy",
        stages=["energetics"],
        workflow_implementation="lammps.energetics",
        description=(
            "Cohesive energy (free atoms) and formation energy against the elemental"
            " crystals, all with the same potential."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "surfaces",
        workflow_implementation="lammps.surfaces.slab",
        description="Relaxed and unrelaxed surface energy of a slab.",
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_expansion",
        workflow_implementation="lammps.vibrations.qha",
        description=(
            "Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp"
            " (phonopy QHA)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "thermal_conductivity",
        workflow_implementation="lammps.dynamics.thermal_conductivity",
        description=(
            "Lattice thermal conductivity from Green-Kubo equilibrium MD (heat-flux "
            "autocorrelation) or from the phonon Boltzmann equation (phono3py)."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "molecular_dynamics",
        workflow_implementation="lammps.dynamics.md",
        description=(
            "Classical molecular dynamics (NVT, NPT or NVE) in a large supercell:"
            " temperature and energy traces, radial distribution functions,"
            " coordination, mean-square displacement and diffusion coefficients."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "point_defects",
        workflow_implementation="lammps.defects.study",
        description=(
            "Vacancies, interstitials, substitutions and dopant-vacancy complexes in a"
            " supercell: neutral formation, relaxation and binding energies."
        ),
    ),
    property_doc(
        PROGRAM_ID,
        "migration_barrier",
        workflow_implementation="lammps.defects.neb",
        description="Climbing-image NEB barriers of vacancy hops.",
    ),
]
PROPERTIES.sort(key=lambda p: p["order"])


def _potential(
    method_id: str,
    name: str,
    style: str,
    file: str,
    elements: list[str],
    description: str,
    order: int,
    cost: float = 1.0,
) -> dict:
    category = {
        "eam": "EAM",
        "eam/alloy": "EAM",
        "eam/fs": "Finnis-Sinclair",
        "tersoff": "Tersoff",
        "sw": "Stillinger-Weber",
    }[style]
    return {
        "program_id": PROGRAM_ID,
        "method_id": method_id,
        "name": name,
        "category": category,
        "enabled": True,
        "description": f"{description} Elements: {', '.join(elements)}. File {file}.",
        "cost_factor": cost,
        "supported_properties": None,
        "program_settings": {
            "pair_style": style,
            "potential_file": file,
            "elements": elements,
        },
        "order": order,
    }


# Potential files distributed in the potentials/ directory of LAMMPS. The administrator
# keeps only those installed at the site (scripts/deploy/check_cluster_side.py lists the
# missing ones).
METHODS = [
    _potential(
        "eam_al_mishin",
        "Al (Mishin EAM)",
        "eam/alloy",
        "Al99.eam.alloy",
        ["Al"],
        "Embedded-atom potential for aluminium fitted to ab initio and experimental"
        " data (Mishin et al. 1999).",
        10,
    ),
    _potential(
        "eam_cu_foiles",
        "Cu (Foiles EAM)",
        "eam",
        "Cu_u3.eam",
        ["Cu"],
        "Embedded-atom potential for copper (Foiles, Baskes, Daw 1986).",
        20,
    ),
    _potential(
        "eam_ni_foiles",
        "Ni (Foiles EAM)",
        "eam",
        "Ni_u3.eam",
        ["Ni"],
        "Embedded-atom potential for nickel (Foiles, Baskes, Daw 1986).",
        30,
    ),
    _potential(
        "eam_nialh",
        "Ni-Al-H (Angelo EAM)",
        "eam/alloy",
        "NiAlH_jea.eam.alloy",
        ["Ni", "Al", "H"],
        "Embedded-atom potential for Ni, Al, their alloys and hydrogen (Angelo, Moody,"
        " Baskes 1995).",
        40,
    ),
    _potential(
        "fs_fe_mendelev",
        "Fe (Mendelev Finnis-Sinclair)",
        "eam/fs",
        "Fe_mm.eam.fs",
        ["Fe"],
        "Finnis-Sinclair potential for bcc iron (Mendelev et al. 2003).",
        50,
    ),
    _potential(
        "sw_si",
        "Si (Stillinger-Weber)",
        "sw",
        "Si.sw",
        ["Si"],
        "Stillinger-Weber three-body potential for silicon (1985).",
        60,
        1.5,
    ),
    _potential(
        "tersoff_si",
        "Si (Tersoff)",
        "tersoff",
        "Si.tersoff",
        ["Si"],
        "Tersoff bond-order potential for silicon (Tersoff 1988).",
        70,
        2.0,
    ),
    _potential(
        "tersoff_sic",
        "Si-C (Tersoff)",
        "tersoff",
        "SiC.tersoff",
        ["Si", "C"],
        "Tersoff bond-order potential for silicon carbide (Tersoff 1989).",
        80,
        2.0,
    ),
    _potential(
        "tersoff_gan",
        "Ga-N (Tersoff)",
        "tersoff",
        "GaN.tersoff",
        ["Ga", "N"],
        "Tersoff bond-order potential for gallium nitride (Nord et al. 2003).",
        90,
        2.0,
    ),
]

PROFILES = standard_profiles(
    PROGRAM_ID,
    {
        "quick": {
            "relax_fmax": 1e-2,
            "phonon_min_length": 12,
            "md_steps": 20000,
            "gk_steps": 200000,
            "kappa_mesh": 9,
        },
        "standard": {
            "relax_fmax": 1e-3,
            "phonon_min_length": 15,
            "md_steps": 50000,
            "gk_steps": 500000,
            "kappa_mesh": 11,
        },
        "accurate": {
            "relax_fmax": 1e-4,
            "phonon_min_length": 20,
            "md_steps": 200000,
            "gk_steps": 1000000,
            "kappa_mesh": 15,
        },
        "high_accuracy": {
            "relax_fmax": 1e-5,
            "phonon_min_length": 25,
            "md_steps": 500000,
            "gk_steps": 2000000,
            "kappa_mesh": 19,
        },
    },
)
