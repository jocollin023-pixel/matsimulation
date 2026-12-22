# ML force fields: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/forcefields/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

Universal machine-learning interatomic potentials (MACE, CHGNet, M3GNet) for fast screening.

Installed program: Model packages installed in the HPC workflow environment (see the HPC administrator).

Structures are limited to 2000 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Relax atomic positions and lattice to the minimum-energy structure. | relax | always | testing |
| **Static total energy** (`static`) | Single-point energy, forces and stress from the ML model. | static | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion, phonon DOS and harmonic thermodynamics (finite displacements, phonopy). | phonon_displacement, phonon_analysis | always | testing |
| **Elastic tensor** (`elastic`) | Elastic constants, bulk and shear moduli from strained, relaxed structures (stress-strain fit). | elastic_deformation, elastic_analysis | always | testing |
| **Equation of state** (`eos`) | Energy-volume curve from six fixed-volume calculations; equilibrium volume and bulk modulus. | eos_deformation, eos_analysis | always | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **MACE-MP-0** (`mace_mp_0`) | MLIP | MACE foundation model trained on Materials Project relaxations (PBE/PBE+U). | ×1.0 |
| **CHGNet** (`chgnet`) | MLIP | Charge-informed graph network trained on Materials Project data. | ×1.0 |
| **M3GNet** (`m3gnet`) | MLIP | Materials 3-body graph network universal potential (matgl). | ×1.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Force convergence (`relax_fmax`) | 0.1 | 0.05 | 0.02 | 0.005 |
| Maximum optimization steps (`relax_steps`) | 300 | 500 | 1000 | 3000 |
| Supercell minimum length (`phonon_min_length`) | 12 | 15 | 18 | 20 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Force convergence** (`relax_fmax`) | fmax | float (eV/Å) | 0.001 … 0.2 | 0.05 | 0.02 | all properties | Relaxations stop when all forces are below this value. |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy | Relax the structure before the property calculation. Phonons, elastic and equation-of-state calculations always relax first. |
| **Supercell minimum length** (`phonon_min_length`) |  | float (Å) | 8 … 25 | 15 | 15 | Phonons | Minimum supercell edge length for finite displacements. Larger is more accurate and costly. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Maximum optimization steps** (`relax_steps`) | steps | int | 50 … 5000 | 500 | 1000 | all properties | Upper limit on optimizer steps per relaxation. |
| **Displacement amplitude** (`phonon_displacement`) |  | float (Å) | 0.005 … 0.05 | 0.01 | 0.01 | Phonons | Atomic displacement used to compute force constants. |
| **Maximum volume strain** (`eos_max_strain`) |  | float | 0.02 … 0.15 | 0.05 | 0.05 | Equation of state | Linear strain range ±x applied to the lattice for the six equation-of-state volumes. |
