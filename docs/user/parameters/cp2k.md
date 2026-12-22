# CP2K: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/cp2k/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

Gaussian and plane-wave DFT (GPW) for periodic systems; efficient for large cells.

Installed program: Installed on the HPC cluster with its basis-set and pseudopotential data (see the HPC administrator).

Structures are limited to 500 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Optimize atomic positions and cell parameters (CP2K CELL_OPT). | relax | always | testing |
| **Static total energy** (`static`) | Single-point self-consistent energy, forces and stress. | static | optional | testing |
| **Band structure** (`band_structure`) | Electronic bands along the high-symmetry k-path. | static, nscf_line | optional | testing |
| **Density of states** (`dos`) | Total and projected DOS from a dense uniform k-point mesh. | static, nscf_uniform | optional | testing |
| **Projected DOS and charges** (`pdos`) | Density of states projected on elements and angular momenta (s, p, d, f) from the Γ-point orbitals of a supercell, with Hirshfeld and Mulliken charges. | pdos | optional | testing |
| **Charge density and potential** (`charge_density`) | Electron and spin density, Hartree potential and electron localization function (cube files and planar averages), Hirshfeld charges and charge transfer. | charge | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion and DOS from finite displacements (phonopy) with CP2K forces, Γ frequencies, dynamical stability and the harmonic F, S, Cv and U. | phonons | always | testing |
| **Quasi-harmonic thermodynamics** (`thermal_expansion`) | Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp from phonons at several volumes (phonopy QHA). | qha | always | testing |
| **Molecular dynamics** (`molecular_dynamics`) | Ab initio molecular dynamics at a set temperature (NVT, NPT or NVE): temperature and energy traces, radial distribution functions, coordination numbers, mean-square displacements and self-diffusion coefficients. | md | optional | testing |
| **Elastic tensor** (`elastic`) | Elastic constants Cij from stress-strain with CP2K's analytical stress (relaxed ions); bulk, shear and Young's moduli, Poisson's ratio, anisotropy index and the Born mechanical-stability test. | elastic | always | testing |
| **Equation of state** (`eos`) | Energy-volume curve with positions relaxed at each volume; equilibrium volume, lattice parameters and structure, bulk modulus B₀ and B₀′, pressure and enthalpy H = E + PV at every volume. | eos | always | testing |
| **Formation and cohesive energy** (`formation_energy`) | Total, cohesive and formation energy per atom with isolated atoms and elemental reference phases computed at the same settings; stability against the elements. | energetics | optional | testing |
| **Magnetic ordering** (`magnetism`) | Non-magnetic, ferromagnetic and antiferromagnetic configurations (unrestricted Kohn-Sham): energies, moments, magnetic ground state, J₁ estimate and spin density. | magnetic | optional | testing |
| **Optical properties** (`optics`) | Excitation energies and oscillator strengths from linear-response TDDFT (TDDFPT, Γ-point supercell; hybrids with ADMM), optical gap and the absorption spectrum, refractive index, reflectivity and optical conductivity built from the excitations. | optics | optional | testing |
| **Dielectric, Born charges and piezoelectricity** (`dielectric`) | ε∞ and Born effective charges from finite periodic electric fields (Berry phase), Γ phonons and infrared intensities, ionic and static dielectric tensors ε0 and the relaxed-ion piezoelectric tensor (finite differences in a Γ-point supercell). | dielectric | always | testing |
| **Electronic transport** (`transport`) | Electrical conductivity, Seebeck coefficient, electronic thermal conductivity, power factor and mobility in the constant relaxation-time approximation (BoltzTraP2). | transport | optional | testing |
| **Electric polarization** (`polarization`) | Berry-phase electric polarization of an insulator (Γ-point supercell) and the polarization quantum. | polarization | optional | testing |
| **Point defects** (`point_defects`) | Vacancies, interstitials, substitutions and dopant-vacancy complexes in a Γ-point supercell: formation energies of every charge state with image and alignment corrections, transition and optical levels, Kohn-Sham levels, moments and density differences. | defects | always | testing |
| **Migration barriers** (`migration_barrier`) | Vacancy-mediated migration barriers from climbing-image nudged elastic band calculations. | migration | always | testing |
| **Surface energy, work function and adsorption** (`surfaces`) | Surface energy of a facet, its work function and, optionally, adsorption energies of an adsorbate at the top, bridge and hollow sites. | surface | always | testing |
| **DFT+U (Hubbard correction)** (`dft_u`) | DFT+U (Dudarev, Mulliken projectors) on the d or f shell against U = 0: band gap and magnetic moments (Γ-point supercell). | hubbard | optional | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **PBE** (`pbe`) | GGA | Standard GGA functional with GTH-PBE pseudopotentials and DZVP-MOLOPT basis sets. | ×1.0 |
| **PBE-D3(BJ)** (`pbe_d3`) | GGA + dispersion | PBE with Grimme's D3 dispersion correction (Becke-Johnson damping) for layered, molecular and adsorption systems. | ×1.0 |
| **PBE0** (`pbe0`) | Hybrid | PBE0 hybrid (25 % exact exchange, truncated Coulomb operator) with the auxiliary density matrix method (ADMM); Γ point only, so use supercells at least ~12 Å wide. | ×8.0 |
| **HSE06** (`hse06`) | Hybrid | HSE06 screened hybrid with ADMM; better band gaps than PBE. Γ point only, so use supercells at least ~12 Å wide. | ×8.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Density cutoff (`cutoff`) | 350 | 500 | 700 | 900 |
| Relative cutoff (`rel_cutoff`) | 40 | 50 | 60 | 70 |
| SCF convergence (`eps_scf`) | 1e-05 | 1e-06 | 1e-07 | 1e-08 |
| k-point density (`kpoint_density`) | 30 | 64 | 150 | 300 |
| Band path density (`band_line_density`) | 15 | 20 | 30 | 40 |
| DOS k-point density (`dos_kpoint_density`) | 150 | 300 | 600 | 1000 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Density cutoff** (`cutoff`) | CUTOFF | float (Ry) | 200 … 1500 | 500 | 600 | all properties | Plane-wave cutoff of the finest multigrid for the electron density. |
| **k-point density** (`kpoint_density`) | KPOINTS | int (k-points/Å⁻³) | 10 … 1000 | 64 | 100 | all properties | Reciprocal-space density of the SCF k-point mesh. Large cells need few k-points. |
| **Fermi-Dirac smearing** (`smearing`) | SMEAR | bool |  | no | no | all properties | Use electronic smearing (needed for metals; disables orbital transformation). |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy, Band structure, Density of states, Formation and cohesive energy, Projected DOS and charges, Charge density and potential, Electric polarization, Molecular dynamics, Magnetic ordering, DFT+U (Hubbard correction), Optical properties, Electronic transport | Relax the structure before the property calculation. Phonons, elastic and equation-of-state calculations always relax first. |
| **Volumes** (`eos_points`) |  | int | 5 … 15 | 7 | 9 | Equation of state | Number of cell volumes on the energy-volume curve. |
| **Facet (Miller indices)** (`surface_miller`) |  | choice | `1 0 0` ((100)), `1 1 0` ((110)), `1 1 1` ((111)), `0 0 1` ((001)), `1 0 1` ((101)), `2 1 0` ((210)), `2 1 1` ((211)) | 1 1 1 | 1 1 1 | Surface energy, work function and adsorption | Surface orientation, relative to the conventional standard cell. |
| **Slab thickness** (`slab_thickness`) |  | float (Å) | 6 … 30 | 10 | 12 | Surface energy, work function and adsorption | Minimum slab thickness. |
| **Adsorbate** (`adsorbate`) |  | choice | `none` (None), `H` (H atom), `O` (O atom), `N` (N atom), `OH` (OH), `CO` (CO), `H2O` (H₂O) | none | none | Surface energy, work function and adsorption | Adsorbate placed at the top, bridge and hollow sites (none: surface only). |
| **Supercell minimum length** (`phonon_min_length`) |  | float (Å) | 8 … 25 | 10 | 15 | Phonons, Quasi-harmonic thermodynamics | Minimum supercell edge length for finite displacements. Larger is more accurate and costly. |
| **Highest temperature** (`thermal_t_max`) |  | float (K) | 100 … 3000 | 1000 | 1000 | Phonons, Quasi-harmonic thermodynamics | Thermodynamic properties are reported from 0 K up to this temperature. |
| **Volumes** (`qha_points`) |  | int | 5 … 11 | 5 | 7 | Quasi-harmonic thermodynamics | Cell volumes at which phonons are computed for the quasi-harmonic approximation. |
| **Ensemble** (`md_ensemble`) | ENSEMBLE | choice | `NVT` (NVT (CSVR thermostat)), `NPT_I` (NPT, isotropic cell), `NVE` (NVE (no thermostat)) | NVT | NVT | Molecular dynamics | Thermodynamic ensemble of the molecular dynamics run. |
| **Temperature** (`md_temperature`) | TEMPERATURE | float (K) | 10 … 5000 | 300 | 300 | Molecular dynamics | Target temperature (and of the initial velocities). |
| **Steps** (`md_steps`) | STEPS | int | 100 … 100000 | 2000 | 5000 | Molecular dynamics | Number of MD steps; each costs about one SCF. |
| **Time step** (`md_timestep`) | TIMESTEP | float (fs) | 0.1 … 5.0 | 1.0 | 1.0 | Molecular dynamics | Integration time step; use 0.5 fs with hydrogen. |
| **Supercell minimum length** (`defect_min_length`) |  | float (Å) | 6 … 20 | 8 | 10 | Point defects, Migration barriers | Minimum width of the defect supercell; larger reduces defect-defect interaction. |
| **Dopant** (`defect_dopant`) |  | choice | `none` (None (intrinsic defects only)), `H` (H), `Li` (Li), `Be` (Be), `B` (B), `C` (C), `N` (N), `O` (O), `F` (F), `Na` (Na), `Mg` (Mg), `Al` (Al), `Si` (Si), `P` (P), `S` (S), `Cl` (Cl), `K` (K), `Ca` (Ca), `Sc` (Sc), `Ti` (Ti), `V` (V), `Cr` (Cr), `Mn` (Mn), `Fe` (Fe), `Co` (Co), `Ni` (Ni), `Cu` (Cu), `Zn` (Zn), `Ga` (Ga), `Ge` (Ge), `As` (As), `Se` (Se), `Br` (Br), `Rb` (Rb), `Sr` (Sr), `Y` (Y), `Zr` (Zr), `Nb` (Nb), `Mo` (Mo), `Tc` (Tc), `Ru` (Ru), `Rh` (Rh), `Pd` (Pd), `Ag` (Ag), `Cd` (Cd), `In` (In), `Sn` (Sn), `Sb` (Sb), `Te` (Te), `I` (I), `Cs` (Cs), `Ba` (Ba), `La` (La), `Ce` (Ce), `Pr` (Pr), `Nd` (Nd), `Sm` (Sm), `Eu` (Eu), `Gd` (Gd), `Tb` (Tb), `Dy` (Dy), `Ho` (Ho), `Er` (Er), `Tm` (Tm), `Yb` (Yb), `Lu` (Lu), `Hf` (Hf), `Ta` (Ta), `W` (W), `Re` (Re), `Os` (Os), `Ir` (Ir), `Pt` (Pt), `Au` (Au), `Hg` (Hg), `Tl` (Tl), `Pb` (Pb), `Bi` (Bi) | none | none | Point defects | Element substituted on every inequivalent site and placed at the interstitial sites. |
| **Defect charge states** (`defect_charges`) |  | int (±q) | 0 … 3 | 2 | 2 | Point defects | Charge states −q … +q of every defect in an insulating host (metals: neutral only). Each charge state is one more relaxation per defect. |
| **NEB images** (`neb_images`) |  | int | 3 … 11 | 5 | 7 | Migration barriers | Intermediate images along each migration path. |
| **Hubbard U** (`hubbard_u`) |  | float (eV) | 0 … 12 | 4 | 4 | DFT+U (Hubbard correction) | On-site Coulomb U on the d shell of transition metals and the f shell of lanthanides and actinides. |
| **Relaxation time τ** (`transport_tau_fs`) |  | float (fs) | 0.1 … 1000 | 10 | 10 | Electronic transport | Constant carrier relaxation time; σ, κₑ and the mobility scale with it. |
| **Excited states** (`tddfpt_states`) | NSTATES | int | 1 … 200 | 10 | 20 | Optical properties | Number of TDDFT excitations computed; the spectrum covers energies up to the highest one. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Relative cutoff** (`rel_cutoff`) | REL_CUTOFF | float (Ry) | 30 … 100 | 50 | 60 | all properties | Cutoff that decides which multigrid level each Gaussian is mapped onto. |
| **SCF convergence** (`eps_scf`) | EPS_SCF | float | 1e-09 … 0.0001 | 1e-06 | 1e-07 | all properties | Target accuracy of the self-consistent field loop. |
| **Force convergence** (`max_force`) | MAX_FORCE | float (Ha/Bohr) | 1e-05 … 0.003 | 0.00045 | 0.0003 | all properties | Geometry optimizations inside the property engines stop when every force is below this value. |
| **Maximum relaxation steps** (`relax_steps`) | MAX_ITER | int | 10 … 1000 | 200 | 200 | all properties | Upper limit on optimizer steps of the relaxations inside property engines. |
| **Band path density** (`band_line_density`) |  | int (k-points/Å⁻¹) | 10 … 100 | 20 | 20 | Band structure | Number of k-points per reciprocal ångström along the high-symmetry path. |
| **DOS k-point density** (`dos_kpoint_density`) | KPOINTS | int (k-points/Å⁻³) | 50 … 3000 | 300 | 500 | Density of states, Electronic transport | Denser uniform mesh used for the DOS calculation and the transport band energies. |
| **Volume range** (`eos_strain`) |  | float (±fraction) | 0.02 … 0.15 | 0.06 | 0.06 | Equation of state | Volumes span ±this fraction of the relaxed volume. |
| **Largest normal strain** (`elastic_strain`) |  | float | 0.003 … 0.02 | 0.01 | 0.01 | Elastic tensor | Normal strains of ±this value and half of it (shear strains 6x). |
| **Box for atoms and molecules** (`reference_box`) |  | float (Å) | 8 … 20 | 12 | 14 | Formation and cohesive energy, Surface energy, work function and adsorption, Point defects | Edge of the vacuum box of isolated atoms and reference molecules. |
| **Γ-point supercell width** (`gamma_min_length`) |  | float (Å) | 8 … 30 | 12 | 15 | Projected DOS and charges, Dielectric, Born charges and piezoelectricity, Electric polarization, DFT+U (Hubbard correction), Optical properties | CP2K's orbital projections, Berry phase and periodic electric field work at the Γ point only: these properties run in a supercell at least this wide. |
| **Empty states per cell** (`pdos_nlumo`) | NLUMO | int | 0 … 200 | 20 | 20 | Projected DOS and charges | Unoccupied orbitals (per cell of the structure) in the projected DOS. |
| **Vacuum** (`slab_vacuum`) |  | float (Å) | 10 … 30 | 15 | 15 | Surface energy, work function and adsorption | Vacuum between periodic images of the slab. |
| **Displacement amplitude** (`phonon_displacement`) |  | float (Å) | 0.005 … 0.05 | 0.01 | 0.01 | Phonons, Quasi-harmonic thermodynamics, Dielectric, Born charges and piezoelectricity | Atomic displacement used to compute force constants. |
| **Volume range** (`qha_strain`) |  | float (±fraction) | 0.01 … 0.08 | 0.03 | 0.03 | Quasi-harmonic thermodynamics | Volumes span ±this fraction of the relaxed volume. |
| **Pressure (NPT)** (`md_pressure`) | PRESSURE | float (GPa) | -10 … 500 | 0.0 | 0.0 | Molecular dynamics | Target pressure of the NPT ensemble. |
| **MD supercell width** (`md_min_length`) |  | float (Å) | 6 … 30 | 10 | 12 | Molecular dynamics | The run uses a Γ-point supercell at least this wide. |
| **Equilibration fraction** (`md_equilibration`) |  | float | 0.0 … 0.8 | 0.2 | 0.2 | Molecular dynamics | Leading fraction of the trajectory left out of the averages, g(r) and diffusion. |
| **Interstitial sites** (`defect_max_interstitials`) |  | int | 0 … 4 | 1 | 2 | Point defects | Number of largest empty spaces tried as interstitial sites. |
| **Dielectric constant (corrections)** (`defect_dielectric`) |  | float | 1 … 100 | 10 | 10 | Point defects | Static dielectric constant ε0 of the host for the point-charge image correction of charged defects (take it from the dielectric property). |
| **NEB force convergence** (`neb_fmax`) |  | float (eV/Å) | 0.01 … 0.2 | 0.05 | 0.03 | Migration barriers | The band is optimized until all perpendicular forces fall below this value. |
| **Hund's J** (`hubbard_j`) |  | float (eV) | 0 … 3 | 0 | 0 | DFT+U (Hubbard correction) | On-site exchange J (U_eff = U − J). |
| **Broadening** (`optics_broadening`) |  | float (eV) | 0.01 … 0.5 | 0.1 | 0.1 | Optical properties | Gaussian broadening of the interband (and Drude) transitions. |
| **Highest temperature** (`transport_t_max`) |  | float (K) | 200 … 1500 | 800 | 800 | Electronic transport | Transport coefficients from 100 K up to this temperature. |
