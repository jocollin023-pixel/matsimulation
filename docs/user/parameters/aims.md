# FHI-aims: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/aims/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

All-electron DFT with numeric atom-centred orbitals; accurate for heavy elements.

Installed program: Installed and licensed on the HPC cluster with its species defaults (see the HPC administrator).

Structures are limited to 200 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Relax atomic positions and lattice to the minimum-energy structure. | relax | always | testing |
| **Static total energy** (`static`) | Single-point self-consistent energy, forces and stress. | static | optional | testing |
| **Band structure** (`band_structure`) | Electronic bands along the high-symmetry k-path (SCF with band output). | bands | optional | testing |
| **Density of states** (`dos`) | Total density of states on a dense k-point mesh (FHI-aims output dos). | dos | optional | testing |
| **Projected DOS and charges** (`pdos`) | Density of states projected on elements and angular momenta (s, p, d, f; FHI-aims species_proj_dos), with Hirshfeld and Mulliken charges. | dos | optional | testing |
| **Charge density and potential** (`charge_density`) | All-electron density, spin density, Hartree potential and electron localization function (cube files and planar averages), Hirshfeld and Mulliken charges. | charge | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion, phonon DOS and harmonic thermodynamics (finite displacements, phonopy). | phonon_displacement, phonon_analysis | always | testing |
| **Quasi-harmonic thermodynamics** (`thermal_expansion`) | Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp from phonons at several volumes (phonopy QHA with FHI-aims forces). | qha | always | testing |
| **Molecular dynamics** (`molecular_dynamics`) | Born-Oppenheimer molecular dynamics (NVT or NVE) in a supercell: temperature and energy traces, radial distribution functions, coordination, mean-square displacement and diffusion coefficients. | md | optional | testing |
| **Elastic tensor** (`elastic`) | Elastic constants, bulk and shear moduli from strained, relaxed structures (stress-strain fit). | elastic_deformation, elastic_analysis | always | testing |
| **Equation of state** (`eos`) | Energy-volume curve from six fixed-volume calculations; equilibrium volume and bulk modulus. | eos_deformation, eos_analysis | always | testing |
| **Formation and cohesive energy** (`formation_energy`) | Total, cohesive and formation energy per atom with isolated atoms and elemental reference phases computed at the same settings; stability against the elements. | energetics | optional | testing |
| **Magnetic ordering** (`magnetism`) | Non-magnetic, ferromagnetic and antiferromagnetic configurations: energies, Mulliken moments, magnetic ground state and J₁ estimate. | magnetic | optional | testing |
| **Spin-orbit band structure** (`spin_orbit_bands`) | Band structure with spin-orbit coupling in second variation, compared with the scalar-relativistic bands of the same run. | soc_bands | optional | testing |
| **Optical properties** (`optics`) | Independent-particle dielectric function ε(ω) from the Kohn-Sham states (compute_dielectric): absorption, refractive index, extinction, reflectivity and optical conductivity. | optics | optional | testing |
| **Dielectric, Born charges and piezoelectricity** (`dielectric`) | ε∞ from DFPT, Born effective charges from Berry-phase polarizations of displaced cells, Γ phonons and infrared intensities, ionic and static dielectric tensors ε0 and the relaxed-ion piezoelectric tensor. | dielectric | always | testing |
| **Electronic transport** (`transport`) | Electrical conductivity, Seebeck coefficient, electronic thermal conductivity, power factor and mobility in the constant relaxation-time approximation (BoltzTraP2). | transport | optional | testing |
| **Electric polarization** (`polarization`) | Berry-phase electric polarization of an insulator and the polarization quantum. | polarization | optional | testing |
| **Point defects** (`point_defects`) | Vacancies, interstitials, substitutions and dopant-vacancy complexes in a supercell: formation energies of every charge state with image and alignment corrections, transition and optical levels, Kohn-Sham levels, moments and density differences. | defects | always | testing |
| **Migration barriers** (`migration_barrier`) | Vacancy-mediated migration barriers from climbing-image nudged elastic band calculations. | migration | always | testing |
| **Surface energy, work function and adsorption** (`surfaces`) | Surface energy of a relaxed slab, work function from FHI-aims' dipole-corrected vacuum levels and adsorption energies at the top, bridge and hollow sites. | surface | always | testing |
| **Quasiparticle gap (GW)** (`gw`) | Periodic one-shot G₀W₀ quasiparticle band gap, band-edge shifts and quasiparticle bands along the high-symmetry path. | gw | optional | testing |
| **DFT+U (Hubbard correction)** (`dft_u`) | DFT+U (plus_u on the d or f shell, U_eff = U − J) against U = 0: band gap and magnetic moments. | hubbard | optional | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **PBE** (`pbe`) | GGA | Standard GGA functional (scalar-relativistic atomic ZORA). | ×1.0 |
| **PBEsol** (`pbesol`) | GGA | GGA revised for solids; better lattice constants than PBE. | ×1.0 |
| **PBE+TS** (`pbe_ts`) | GGA + dispersion | PBE with the Tkatchenko-Scheffler dispersion correction (Hirshfeld-partitioned C6 coefficients) for layered, molecular and adsorption systems. | ×1.0 |
| **PBE+MBD** (`pbe_mbd`) | GGA + dispersion | PBE with many-body dispersion (MBD@rsSCS): collective screening beyond pairwise corrections. | ×1.1 |
| **PBE0** (`pbe0`) | Hybrid | PBE0 hybrid (25 % exact exchange) with k-points (resolution of identity, LVL). | ×6.0 |
| **HSE06** (`hse06`) | Hybrid | HSE06 screened hybrid (ω = 0.11 bohr⁻¹) with k-points; much better band gaps than PBE. | ×6.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Basis set (species defaults) (`basis`) | light | light | intermediate | tight |
| k-point density (`k_density`) | 3 | 5 | 7 | 9 |
| SCF density convergence (`sc_accuracy_rho`) | 0.0001 | 1e-05 | 1e-06 | 1e-07 |
| Force convergence (`relax_max_force`) | 0.01 | 0.001 | 0.0005 | 0.0001 |
| Band path density (`band_density`) | 15 | 20 | 30 | 40 |
| DOS k-point density (`dos_k_density`) | 6 | 10 | 14 | 18 |
| Supercell minimum length (`phonon_min_length`) | 10 | 12 | 15 | 18 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Basis set (species defaults)** (`basis`) | species_dir | choice | `light` (Light), `intermediate` (Intermediate), `tight` (Tight) | light | intermediate | all properties | Numeric atom-centred basis quality. Tight is converged but much more expensive. |
| **k-point density** (`k_density`) | k_grid | float (k-points/Å⁻¹) | 1 … 15 | 5 | 6 | all properties | Linear k-point density of the SCF mesh (points per reciprocal ångström). |
| **Spin polarization** (`spin`) | spin | choice | `none` (Non-spin-polarized), `collinear` (Collinear) | none | none | all properties | Collinear spin needs initial magnetic moments in the structure. |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy, Band structure, Density of states, Projected DOS and charges, Charge density and potential, Formation and cohesive energy, Electric polarization, Molecular dynamics, Magnetic ordering, DFT+U (Hubbard correction), Optical properties, Electronic transport, Spin-orbit band structure, Quasiparticle gap (GW) | Relax the structure before the property calculation. Phonons, elastic and equation-of-state calculations always relax first. |
| **Supercell minimum length** (`phonon_min_length`) |  | float (Å) | 8 … 25 | 12 | 15 | Phonons, Quasi-harmonic thermodynamics | Minimum supercell edge length for finite displacements. Larger is more accurate and costly. |
| **Facet (Miller indices)** (`surface_miller`) |  | choice | `1 0 0` ((100)), `1 1 0` ((110)), `1 1 1` ((111)), `0 0 1` ((001)), `1 0 1` ((101)), `2 1 0` ((210)), `2 1 1` ((211)) | 1 1 1 | 1 1 1 | Surface energy, work function and adsorption | Surface orientation, relative to the conventional standard cell. |
| **Slab thickness** (`slab_thickness`) |  | float (Å) | 6 … 30 | 10 | 12 | Surface energy, work function and adsorption | Minimum slab thickness. |
| **Adsorbate** (`adsorbate`) |  | choice | `none` (None), `H` (H atom), `O` (O atom), `N` (N atom), `OH` (OH), `CO` (CO), `H2O` (H₂O) | none | none | Surface energy, work function and adsorption | Adsorbate placed at the top, bridge and hollow sites (none: surface only). |
| **Highest temperature** (`thermal_t_max`) |  | float (K) | 100 … 3000 | 1000 | 1000 | Quasi-harmonic thermodynamics | Thermodynamic properties are reported from 0 K up to this temperature. |
| **Volumes** (`qha_points`) |  | int | 5 … 11 | 5 | 7 | Quasi-harmonic thermodynamics | Cell volumes at which phonons are computed for the quasi-harmonic approximation. |
| **Ensemble** (`md_ensemble`) | MD_run | choice | `NVT` (NVT (Bussi-Donadio-Parrinello thermostat)), `NVE` (NVE (no thermostat)) | NVT | NVT | Molecular dynamics | Thermodynamic ensemble of the molecular dynamics run (FHI-aims has no barostat). |
| **Temperature** (`md_temperature`) | MD_run | float (K) | 10 … 5000 | 300 | 300 | Molecular dynamics | Target temperature (and of the initial velocities). |
| **Steps** (`md_steps`) | MD_run | int | 100 … 100000 | 2000 | 5000 | Molecular dynamics | Number of MD steps; each costs about one SCF. |
| **Time step** (`md_timestep`) | MD_time_step | float (fs) | 0.1 … 5.0 | 1.0 | 1.0 | Molecular dynamics | Integration time step; use 0.5 fs with hydrogen. |
| **Supercell minimum length** (`defect_min_length`) |  | float (Å) | 6 … 20 | 8 | 10 | Point defects, Migration barriers | Minimum width of the defect supercell; larger reduces defect-defect interaction. |
| **Dopant** (`defect_dopant`) |  | choice | `none` (None (intrinsic defects only)), `H` (H), `Li` (Li), `Be` (Be), `B` (B), `C` (C), `N` (N), `O` (O), `F` (F), `Na` (Na), `Mg` (Mg), `Al` (Al), `Si` (Si), `P` (P), `S` (S), `Cl` (Cl), `K` (K), `Ca` (Ca), `Sc` (Sc), `Ti` (Ti), `V` (V), `Cr` (Cr), `Mn` (Mn), `Fe` (Fe), `Co` (Co), `Ni` (Ni), `Cu` (Cu), `Zn` (Zn), `Ga` (Ga), `Ge` (Ge), `As` (As), `Se` (Se), `Br` (Br), `Rb` (Rb), `Sr` (Sr), `Y` (Y), `Zr` (Zr), `Nb` (Nb), `Mo` (Mo), `Tc` (Tc), `Ru` (Ru), `Rh` (Rh), `Pd` (Pd), `Ag` (Ag), `Cd` (Cd), `In` (In), `Sn` (Sn), `Sb` (Sb), `Te` (Te), `I` (I), `Cs` (Cs), `Ba` (Ba), `La` (La), `Ce` (Ce), `Pr` (Pr), `Nd` (Nd), `Sm` (Sm), `Eu` (Eu), `Gd` (Gd), `Tb` (Tb), `Dy` (Dy), `Ho` (Ho), `Er` (Er), `Tm` (Tm), `Yb` (Yb), `Lu` (Lu), `Hf` (Hf), `Ta` (Ta), `W` (W), `Re` (Re), `Os` (Os), `Ir` (Ir), `Pt` (Pt), `Au` (Au), `Hg` (Hg), `Tl` (Tl), `Pb` (Pb), `Bi` (Bi) | none | none | Point defects | Element substituted on every inequivalent site and placed at the interstitial sites. |
| **Defect charge states** (`defect_charges`) |  | int (±q) | 0 … 3 | 2 | 2 | Point defects | Charge states −q … +q of every defect in an insulating host (metals: neutral only). Each charge state is one more relaxation per defect. |
| **NEB images** (`neb_images`) |  | int | 3 … 11 | 5 | 7 | Migration barriers | Intermediate images along each migration path. |
| **Hubbard U** (`hubbard_u`) |  | float (eV) | 0 … 12 | 4 | 4 | DFT+U (Hubbard correction) | On-site Coulomb U on the d shell of transition metals and the f shell of lanthanides and actinides. |
| **Relaxation time τ** (`transport_tau_fs`) |  | float (fs) | 0.1 … 1000 | 10 | 10 | Electronic transport | Constant carrier relaxation time; σ, κₑ and the mobility scale with it. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **SCF density convergence** (`sc_accuracy_rho`) | sc_accuracy_rho | float | 1e-08 … 0.001 | 1e-05 | 1e-06 | all properties | Convergence criterion for the electron density. |
| **Force convergence** (`relax_max_force`) | relax_geometry | float (eV/Å) | 0.0001 … 0.1 | 0.001 | 0.001 | all properties | Geometry optimization stops when all forces are below this value. |
| **Band path density** (`band_density`) |  | int (k-points/Å⁻¹) | 10 … 100 | 20 | 20 | Band structure, Spin-orbit band structure, Quasiparticle gap (GW) | Number of k-points per reciprocal ångström along the high-symmetry path. |
| **DOS k-point density** (`dos_k_density`) | k_grid | float (k-points/Å⁻¹) | 2 … 30 | 10 | 12 | Density of states, Projected DOS and charges, Optical properties, Electronic transport | Denser k-point mesh for the DOS, the dielectric function and the transport band energies. |
| **Displacement amplitude** (`phonon_displacement`) |  | float (Å) | 0.005 … 0.05 | 0.01 | 0.01 | Phonons, Quasi-harmonic thermodynamics, Dielectric, Born charges and piezoelectricity | Atomic displacement used to compute force constants. |
| **Maximum volume strain** (`eos_max_strain`) |  | float | 0.02 … 0.15 | 0.05 | 0.05 | Equation of state | Linear strain range ±x applied to the lattice for the six equation-of-state volumes. |
| **Box for atoms and molecules** (`reference_box`) |  | float (Å) | 8 … 20 | 12 | 14 | Formation and cohesive energy, Surface energy, work function and adsorption, Point defects | Edge of the vacuum box of isolated atoms and reference molecules. |
| **Vacuum** (`slab_vacuum`) |  | float (Å) | 10 … 30 | 15 | 15 | Surface energy, work function and adsorption | Vacuum between periodic images of the slab. |
| **Volume range** (`qha_strain`) |  | float (±fraction) | 0.01 … 0.08 | 0.03 | 0.03 | Quasi-harmonic thermodynamics | Volumes span ±this fraction of the relaxed volume. |
| **MD supercell width** (`md_min_length`) |  | float (Å) | 4 … 30 | 8 | 10 | Molecular dynamics | The run uses a supercell at least this wide. |
| **Equilibration fraction** (`md_equilibration`) |  | float | 0.0 … 0.8 | 0.2 | 0.2 | Molecular dynamics | Leading fraction of the trajectory left out of the averages, g(r) and diffusion. |
| **Interstitial sites** (`defect_max_interstitials`) |  | int | 0 … 4 | 1 | 2 | Point defects | Number of largest empty spaces tried as interstitial sites. |
| **Dielectric constant (corrections)** (`defect_dielectric`) |  | float | 1 … 100 | 10 | 10 | Point defects | Static dielectric constant ε0 of the host for the point-charge image correction of charged defects (take it from the dielectric property). |
| **NEB force convergence** (`neb_fmax`) |  | float (eV/Å) | 0.01 … 0.2 | 0.05 | 0.03 | Migration barriers | The band is optimized until all perpendicular forces fall below this value. |
| **Hund's J** (`hubbard_j`) |  | float (eV) | 0 … 3 | 0 | 0 | DFT+U (Hubbard correction) | On-site exchange J (U_eff = U − J). |
| **Broadening** (`optics_broadening`) |  | float (eV) | 0.01 … 0.5 | 0.1 | 0.1 | Optical properties | Gaussian broadening of the interband (and Drude) transitions. |
| **Highest photon energy** (`optics_max_energy`) |  | float (eV) | 5 … 60 | 20 | 20 | Optical properties | The spectra are computed from 0 up to this photon energy. |
| **Highest temperature** (`transport_t_max`) |  | float (K) | 200 … 1500 | 800 | 800 | Electronic transport | Transport coefficients from 100 K up to this temperature. |
| **GW frequency points** (`gw_frequency_points`) | frequency_points | int | 10 … 200 | 40 | 60 | Quasiparticle gap (GW) | Imaginary frequencies of the self-energy before analytic continuation. |
