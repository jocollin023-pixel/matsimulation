# LAMMPS: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/lammps/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

Classical molecular dynamics with interatomic potentials (EAM, Tersoff, Stillinger-Weber): large cells, long dynamics and thermal transport.

Installed program: Installed on the HPC cluster with its potential files (see the HPC administrator).

Structures are limited to 5000 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Positions and cell minimized with the interatomic potential (box/relax, then conjugate gradients). | relax | always | testing |
| **Static total energy** (`static`) | Energy, forces and stress from the interatomic potential. | static | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion, DOS and harmonic thermodynamics (phonopy finite displacements). | phonons | always | testing |
| **Quasi-harmonic thermodynamics** (`thermal_expansion`) | Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp (phonopy QHA). | qha | always | testing |
| **Lattice thermal conductivity** (`thermal_conductivity`) | Lattice thermal conductivity from Green-Kubo equilibrium MD (heat-flux autocorrelation) or from the phonon Boltzmann equation (phono3py). | thermal_conductivity | always | testing |
| **Molecular dynamics** (`molecular_dynamics`) | Classical molecular dynamics (NVT, NPT or NVE) in a large supercell: temperature and energy traces, radial distribution functions, coordination, mean-square displacement and diffusion coefficients. | md | optional | testing |
| **Elastic tensor** (`elastic`) | Elastic tensor from stress-strain with relaxed ions, moduli and Born stability. | elastic | always | testing |
| **Equation of state** (`eos`) | E(V) with relaxed positions, four EOS fits, bulk modulus and enthalpy H(P). | eos | always | testing |
| **Formation and cohesive energy** (`formation_energy`) | Cohesive energy (free atoms) and formation energy against the elemental crystals, all with the same potential. | energetics | optional | testing |
| **Point defects** (`point_defects`) | Vacancies, interstitials, substitutions and dopant-vacancy complexes in a supercell: neutral formation, relaxation and binding energies. | defects | always | testing |
| **Migration barriers** (`migration_barrier`) | Climbing-image NEB barriers of vacancy hops. | migration | always | testing |
| **Surface energy, work function and adsorption** (`surfaces`) | Relaxed and unrelaxed surface energy of a slab. | surface | always | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **Al (Mishin EAM)** (`eam_al_mishin`) | EAM | Embedded-atom potential for aluminium fitted to ab initio and experimental data (Mishin et al. 1999). Elements: Al. File Al99.eam.alloy. | ×1.0 |
| **Cu (Foiles EAM)** (`eam_cu_foiles`) | EAM | Embedded-atom potential for copper (Foiles, Baskes, Daw 1986). Elements: Cu. File Cu_u3.eam. | ×1.0 |
| **Ni (Foiles EAM)** (`eam_ni_foiles`) | EAM | Embedded-atom potential for nickel (Foiles, Baskes, Daw 1986). Elements: Ni. File Ni_u3.eam. | ×1.0 |
| **Ni-Al-H (Angelo EAM)** (`eam_nialh`) | EAM | Embedded-atom potential for Ni, Al, their alloys and hydrogen (Angelo, Moody, Baskes 1995). Elements: Ni, Al, H. File NiAlH_jea.eam.alloy. | ×1.0 |
| **Fe (Mendelev Finnis-Sinclair)** (`fs_fe_mendelev`) | Finnis-Sinclair | Finnis-Sinclair potential for bcc iron (Mendelev et al. 2003). Elements: Fe. File Fe_mm.eam.fs. | ×1.0 |
| **Si (Stillinger-Weber)** (`sw_si`) | Stillinger-Weber | Stillinger-Weber three-body potential for silicon (1985). Elements: Si. File Si.sw. | ×1.5 |
| **Si (Tersoff)** (`tersoff_si`) | Tersoff | Tersoff bond-order potential for silicon (Tersoff 1988). Elements: Si. File Si.tersoff. | ×2.0 |
| **Si-C (Tersoff)** (`tersoff_sic`) | Tersoff | Tersoff bond-order potential for silicon carbide (Tersoff 1989). Elements: Si, C. File SiC.tersoff. | ×2.0 |
| **Ga-N (Tersoff)** (`tersoff_gan`) | Tersoff | Tersoff bond-order potential for gallium nitride (Nord et al. 2003). Elements: Ga, N. File GaN.tersoff. | ×2.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Force convergence (`relax_fmax`) | 0.01 | 0.001 | 0.0001 | 1e-05 |
| Supercell minimum length (`phonon_min_length`) | 12 | 15 | 20 | 25 |
| q-point mesh (`kappa_mesh`) | 9 | 11 | 15 | 19 |
| Green-Kubo production steps (`gk_steps`) | 200000 | 500000 | 1000000 | 2000000 |
| Steps (`md_steps`) | 20000 | 50000 | 200000 | 500000 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Force convergence** (`relax_fmax`) | minimize | float (eV/Å) | 1e-05 … 0.1 | 0.001 | 0.0001 | all properties | Minimizations stop when every force component is below this value. |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy, Formation and cohesive energy, Molecular dynamics | Relax the structure before the property calculation. Phonons, elastic and equation-of-state calculations always relax first. |
| **Volumes** (`eos_points`) |  | int | 5 … 15 | 7 | 9 | Equation of state | Number of cell volumes on the energy-volume curve. |
| **Supercell minimum length** (`phonon_min_length`) |  | float (Å) | 8 … 40 | 15 | 20 | Phonons, Quasi-harmonic thermodynamics | Minimum supercell width for finite displacements (cheap with classical potentials). |
| **Highest temperature** (`thermal_t_max`) |  | float (K) | 100 … 3000 | 1000 | 1000 | Phonons, Quasi-harmonic thermodynamics, Lattice thermal conductivity | Thermodynamic properties are reported from 0 K up to this temperature. |
| **Volumes** (`qha_points`) |  | int | 5 … 11 | 5 | 7 | Quasi-harmonic thermodynamics | Cell volumes at which phonons are computed for the quasi-harmonic approximation. |
| **Thermal conductivity method** (`kappa_method`) |  | choice | `green_kubo` (Green-Kubo equilibrium MD), `bte` (Phonon Boltzmann equation (phono3py)) | green_kubo | green_kubo | Lattice thermal conductivity | Green-Kubo includes all anharmonic orders at one temperature; the Boltzmann equation gives κ(T) over a range from third-order force constants (no quantum statistics in Green-Kubo). |
| **Supercell minimum length (third order)** (`kappa_min_length`) |  | float (Å) | 6 … 15 | 8 | 10 | Lattice thermal conductivity | Minimum supercell width for third-order force constants; the cost grows very fast. |
| **Green-Kubo production steps** (`gk_steps`) | run | int | 10000 … 5000000 | 500000 | 1000000 | Lattice thermal conductivity | NVE steps over which the heat flux is sampled; longer runs give a cleaner plateau. |
| **Ensemble** (`md_ensemble`) | fix | choice | `NVT` (NVT (Nosé-Hoover thermostat)), `NPT_I` (NPT (Nosé-Hoover, isotropic pressure)), `NVE` (NVE (no thermostat)) | NVT | NVT | Molecular dynamics | Thermodynamic ensemble of the molecular dynamics run. |
| **Temperature** (`md_temperature`) | velocity | float (K) | 1 … 5000 | 300 | 300 | Molecular dynamics, Lattice thermal conductivity | Target temperature (and of the initial velocities); the Green-Kubo temperature. |
| **Steps** (`md_steps`) | run | int | 1000 … 10000000 | 50000 | 100000 | Molecular dynamics | Number of MD steps. |
| **Time step** (`md_timestep`) | timestep | float (fs) | 0.1 … 5.0 | 1.0 | 1.0 | Molecular dynamics, Lattice thermal conductivity | Integration time step; use 0.5 fs with hydrogen or at high temperature. |
| **Facet (Miller indices)** (`surface_miller`) |  | choice | `1 0 0` ((100)), `1 1 0` ((110)), `1 1 1` ((111)), `0 0 1` ((001)), `1 0 1` ((101)), `2 1 0` ((210)), `2 1 1` ((211)) | 1 1 1 | 1 1 1 | Surface energy, work function and adsorption | Surface orientation, relative to the conventional standard cell. |
| **Slab thickness** (`slab_thickness`) |  | float (Å) | 6 … 30 | 10 | 12 | Surface energy, work function and adsorption | Minimum slab thickness. |
| **Defect supercell width** (`defect_min_length`) |  | float (Å) | 8 … 50 | 15 | 20 | Point defects, Migration barriers | Defect cells are supercells at least this wide. |
| **Dopant** (`defect_dopant`) |  | choice | `none` (None (intrinsic defects only)), `H` (H), `Li` (Li), `Be` (Be), `B` (B), `C` (C), `N` (N), `O` (O), `F` (F), `Na` (Na), `Mg` (Mg), `Al` (Al), `Si` (Si), `P` (P), `S` (S), `Cl` (Cl), `K` (K), `Ca` (Ca), `Sc` (Sc), `Ti` (Ti), `V` (V), `Cr` (Cr), `Mn` (Mn), `Fe` (Fe), `Co` (Co), `Ni` (Ni), `Cu` (Cu), `Zn` (Zn), `Ga` (Ga), `Ge` (Ge), `As` (As), `Se` (Se), `Br` (Br), `Rb` (Rb), `Sr` (Sr), `Y` (Y), `Zr` (Zr), `Nb` (Nb), `Mo` (Mo), `Tc` (Tc), `Ru` (Ru), `Rh` (Rh), `Pd` (Pd), `Ag` (Ag), `Cd` (Cd), `In` (In), `Sn` (Sn), `Sb` (Sb), `Te` (Te), `I` (I), `Cs` (Cs), `Ba` (Ba), `La` (La), `Ce` (Ce), `Pr` (Pr), `Nd` (Nd), `Sm` (Sm), `Eu` (Eu), `Gd` (Gd), `Tb` (Tb), `Dy` (Dy), `Ho` (Ho), `Er` (Er), `Tm` (Tm), `Yb` (Yb), `Lu` (Lu), `Hf` (Hf), `Ta` (Ta), `W` (W), `Re` (Re), `Os` (Os), `Ir` (Ir), `Pt` (Pt), `Au` (Au), `Hg` (Hg), `Tl` (Tl), `Pb` (Pb), `Bi` (Bi) | none | none | Point defects | Element substituted on every inequivalent site and placed at the interstitial sites. |
| **NEB images** (`neb_images`) |  | int | 3 … 11 | 5 | 7 | Migration barriers | Intermediate images along each migration path. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Maximum minimization steps** (`relax_steps`) | minimize | int | 100 … 100000 | 10000 | 10000 | all properties | Upper limit on conjugate-gradient iterations per minimization. |
| **Volume range** (`eos_strain`) |  | float (±fraction) | 0.02 … 0.15 | 0.06 | 0.06 | Equation of state | Volumes span ±this fraction of the relaxed volume. |
| **Largest normal strain** (`elastic_strain`) |  | float | 0.003 … 0.02 | 0.01 | 0.01 | Elastic tensor | Normal strains of ±this value and half of it (shear strains 6x). |
| **Displacement amplitude** (`phonon_displacement`) |  | float (Å) | 0.001 … 0.05 | 0.01 | 0.01 | Phonons, Quasi-harmonic thermodynamics, Lattice thermal conductivity | Atomic displacement used to compute force constants. |
| **Volume range** (`qha_strain`) |  | float (±fraction) | 0.01 … 0.08 | 0.03 | 0.03 | Quasi-harmonic thermodynamics | Volumes span ±this fraction of the relaxed volume. |
| **q-point mesh** (`kappa_mesh`) |  | int | 5 … 31 | 11 | 15 | Lattice thermal conductivity | Uniform q-point mesh (n x n x n) for the Boltzmann equation. |
| **Correlation time** (`gk_correlation_ps`) |  | float (ps) | 1 … 200 | 20 | 20 | Lattice thermal conductivity | Length of the heat-flux autocorrelation integrated for κ. |
| **Heat-flux sampling interval** (`gk_sample`) | fix ave/time | int (steps) | 1 … 50 | 5 | 5 | Lattice thermal conductivity | Steps between heat-flux samples. |
| **Green-Kubo supercell width** (`gk_min_length`) |  | float (Å) | 15 … 100 | 30 | 40 | Lattice thermal conductivity | The heat-flux run uses a supercell at least this wide. |
| **Pressure** (`md_pressure`) | fix npt | float (GPa) | -10 … 500 | 0 | 0 | Molecular dynamics | Target pressure of NPT runs. |
| **MD supercell width** (`md_min_length`) |  | float (Å) | 10 … 100 | 25 | 30 | Molecular dynamics | The run uses a supercell at least this wide. |
| **Equilibration fraction** (`md_equilibration`) |  | float | 0.0 … 0.8 | 0.2 | 0.2 | Molecular dynamics | Leading fraction of the trajectory left out of the averages, g(r) and diffusion. |
| **Trajectory interval** (`md_dump_every`) | dump | int (steps) | 10 … 10000 | 100 | 100 | Molecular dynamics | Steps between saved frames (g(r), MSD and diffusion use these frames). |
| **Vacuum** (`slab_vacuum`) |  | float (Å) | 10 … 30 | 15 | 15 | Surface energy, work function and adsorption | Vacuum between periodic images of the slab. |
| **Interstitial sites** (`defect_max_interstitials`) |  | int | 0 … 4 | 1 | 2 | Point defects | Number of largest empty spaces tried as interstitial sites. |
| **NEB force convergence** (`neb_fmax`) |  | float (eV/Å) | 0.01 … 0.2 | 0.05 | 0.03 | Migration barriers | The band is optimized until all perpendicular forces fall below this value. |
