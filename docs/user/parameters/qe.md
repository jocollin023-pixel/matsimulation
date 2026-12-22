# Quantum ESPRESSO: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/qe/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

Plane-wave pseudopotential DFT (pw.x).

Installed program: Quantum ESPRESSO (pw.x, projwfc.x, pp.x, ph.x) and the SSSP pseudopotentials, installed on the HPC cluster (see the HPC administrator).

Structures are limited to 200 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Optimize atomic positions and cell parameters. | relax | always | testing |
| **Static total energy** (`static`) | Single-point self-consistent energy, forces and stress. | static | optional | testing |
| **Band structure** (`band_structure`) | Electronic bands along the high-symmetry path; VBM, CBM, direct and indirect gaps, effective masses and band dispersion. | static, nscf_line | optional | testing |
| **Density of states** (`dos`) | Total and projected DOS from a dense uniform k-point mesh. | static, nscf_uniform | optional | testing |
| **Equation of state** (`eos`) | Energy-volume curve with positions relaxed at each volume; equilibrium volume and structure, bulk modulus B₀ and B₀′, and the pressure at every volume. | eos | always | testing |
| **Elastic tensor** (`elastic`) | Elastic constants Cij from stress-strain; bulk, shear and Young's moduli, Poisson's ratio and the Born mechanical-stability test. | elastic | always | testing |
| **Formation and cohesive energy** (`formation_energy`) | Total, cohesive and formation energy per atom with isolated atoms and elemental reference phases computed at the same settings; stability against the elements. | static, energetics | optional | testing |
| **Projected DOS and charges** (`pdos`) | Density of states projected on atoms and orbitals (s, p, d, f), Löwdin charges and charge transfer. | static, nscf_uniform, pdos | optional | testing |
| **Charge density and potential** (`charge_density`) | Electron density, charge-density difference, electrostatic potential, electron localization function and spin density (cube files and planar averages), Löwdin charge transfer. | static, charge | optional | testing |
| **Magnetic ordering** (`magnetism`) | Magnetic moments and energies of the non-magnetic, ferromagnetic and antiferromagnetic states; FM/AFM energy differences and the magnetic ground state. | magnetic | optional | testing |
| **Magnetic anisotropy** (`magnetic_anisotropy`) | Magnetic anisotropy energy from spin-orbit-coupled calculations with the moments along [001], [100], [110] and [111]; easy and hard axes. | magnetic_anisotropy | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion and DOS, frequencies and modes at Γ, dynamical stability, and the harmonic heat capacity, vibrational entropy and Helmholtz free energy (finite displacements, phonopy). | phonons | always | testing |
| **Quasi-harmonic thermodynamics** (`thermal_expansion`) | Gibbs free energy, thermal expansion, temperature-dependent volume and bulk modulus and the constant-pressure heat capacity from phonons at several volumes (quasi-harmonic approximation). | qha | always | testing |
| **Lattice thermal conductivity** (`thermal_conductivity`) | Lattice thermal conductivity κ(T) from third-order force constants (phono3py, relaxation-time approximation). | thermal_conductivity | always | testing |
| **Optical properties** (`optics`) | Dielectric function, absorption, reflectivity, refractive index, extinction coefficient, optical conductivity and interband transitions. | optics | optional | testing |
| **Infrared and Raman spectra** (`raman_ir`) | Γ-point phonon modes with infrared intensities and Raman activities, Born effective charges and the electronic dielectric tensor (density-functional perturbation theory). | dfpt | always | testing |
| **Point defects** (`point_defects`) | Formation energies of neutral vacancies, interstitials and substitutional dopants in a supercell, with relaxed positions. | defects | always | testing |
| **Migration barriers** (`migration_barrier`) | Vacancy-mediated migration barriers from climbing-image nudged elastic band calculations. | migration | always | testing |
| **Surface energy, work function and adsorption** (`surfaces`) | Surface energy of a facet, its work function and, optionally, adsorption energies of an adsorbate at the top, bridge and hollow sites. | surface | always | testing |
| **Electronic transport** (`transport`) | Electrical conductivity, Seebeck coefficient, electronic thermal conductivity, power factor and mobility in the constant relaxation-time approximation (BoltzTraP2). | static, nscf_uniform, transport | optional | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **PBE** (`pbe`) | GGA | PBE with the SSSP efficiency pseudopotentials. | ×1.0 |
| **PBE (SSSP precision)** (`pbe_precision`) | GGA | PBE with the SSSP precision pseudopotentials (higher cutoffs advised). | ×1.3 |
| **PBEsol** (`pbesol`) | GGA | PBEsol (better lattice constants of solids) on the SSSP efficiency pseudopotentials. | ×1.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Wavefunction cutoff (`ecutwfc`) | 35 | 45 | 60 | 80 |
| Charge-density cutoff (`ecutrho`) | 280 | 360 | 480 | 640 |
| k-point spacing (`kspacing`) | 0.35 | 0.25 | 0.18 | 0.12 |
| SCF convergence (`conv_thr`) | 1e-06 | 1e-08 | 1e-09 | 1e-10 |
| Force convergence (`relax_fmax`) | 0.05 | 0.02 | 0.01 | 0.005 |
| Band path density (`band_line_density`) | 15 | 20 | 30 | 40 |
| DOS k-point spacing (`dos_kspacing`) | 0.2 | 0.12 | 0.08 | 0.06 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Wavefunction cutoff** (`ecutwfc`) | ecutwfc | float (Ry) | 20 … 200 | 45 | 50 | all properties | Kinetic-energy cutoff of the plane-wave basis. Check the pseudopotentials' recommendation. |
| **k-point spacing** (`kspacing`) |  | float (Å⁻¹) | 0.05 … 1.0 | 0.25 | 0.2 | all properties | Largest spacing between k-points of the SCF mesh (2π included). Smaller is denser. |
| **Marzari-Vanderbilt smearing** (`smearing`) | occupations | bool |  | yes | yes | all properties | Fractional occupations (needed for metals; harmless for most insulators). |
| **Spin-polarized** (`spin_polarized`) | nspin | bool |  | no | no | all properties | Collinear spin polarization (nspin = 2) for magnetic systems. |
| **Force convergence** (`relax_fmax`) |  | float (eV/Å) | 0.001 … 0.2 | 0.02 | 0.01 | all properties | The relaxation stops when all forces (and the cell stress) fall below this value. |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy, Band structure, Density of states, Formation and cohesive energy, Projected DOS and charges, Charge density and potential, Magnetic ordering, Magnetic anisotropy, Optical properties, Electronic transport | Relax the structure before the property calculation. Phonons, elastic and equation-of-state calculations always relax first. |
| **Volumes** (`eos_points`) |  | int | 5 … 15 | 7 | 9 | Equation of state | Number of cell volumes on the energy-volume curve. |
| **Supercell minimum length** (`phonon_min_length`) |  | float (Å) | 8 … 25 | 10 | 15 | Phonons, Quasi-harmonic thermodynamics | Minimum supercell edge length for finite displacements. Larger is more accurate and costly. |
| **Highest temperature** (`thermal_t_max`) |  | float (K) | 100 … 3000 | 1000 | 1000 | Phonons, Quasi-harmonic thermodynamics, Lattice thermal conductivity | Thermodynamic properties are reported from 0 K up to this temperature. |
| **Volumes** (`qha_points`) |  | int | 5 … 11 | 5 | 7 | Quasi-harmonic thermodynamics | Cell volumes at which phonons are computed for the quasi-harmonic approximation. |
| **Supercell minimum length (third order)** (`kappa_min_length`) |  | float (Å) | 6 … 15 | 8 | 10 | Lattice thermal conductivity | Minimum supercell width for third-order force constants; the cost grows very fast. |
| **Supercell minimum length** (`defect_min_length`) |  | float (Å) | 6 … 20 | 8 | 10 | Point defects, Migration barriers | Minimum width of the defect supercell; larger reduces defect-defect interaction. |
| **Dopant** (`defect_dopant`) |  | choice | `none` (None (intrinsic defects only)), `H` (H), `Li` (Li), `Be` (Be), `B` (B), `C` (C), `N` (N), `O` (O), `F` (F), `Na` (Na), `Mg` (Mg), `Al` (Al), `Si` (Si), `P` (P), `S` (S), `Cl` (Cl), `K` (K), `Ca` (Ca), `Sc` (Sc), `Ti` (Ti), `V` (V), `Cr` (Cr), `Mn` (Mn), `Fe` (Fe), `Co` (Co), `Ni` (Ni), `Cu` (Cu), `Zn` (Zn), `Ga` (Ga), `Ge` (Ge), `As` (As), `Se` (Se), `Br` (Br), `Rb` (Rb), `Sr` (Sr), `Y` (Y), `Zr` (Zr), `Nb` (Nb), `Mo` (Mo), `Tc` (Tc), `Ru` (Ru), `Rh` (Rh), `Pd` (Pd), `Ag` (Ag), `Cd` (Cd), `In` (In), `Sn` (Sn), `Sb` (Sb), `Te` (Te), `I` (I), `Cs` (Cs), `Ba` (Ba), `La` (La), `Ce` (Ce), `Pr` (Pr), `Nd` (Nd), `Sm` (Sm), `Eu` (Eu), `Gd` (Gd), `Tb` (Tb), `Dy` (Dy), `Ho` (Ho), `Er` (Er), `Tm` (Tm), `Yb` (Yb), `Lu` (Lu), `Hf` (Hf), `Ta` (Ta), `W` (W), `Re` (Re), `Os` (Os), `Ir` (Ir), `Pt` (Pt), `Au` (Au), `Hg` (Hg), `Tl` (Tl), `Pb` (Pb), `Bi` (Bi) | none | none | Point defects | Element substituted on every inequivalent site and placed at the interstitial sites. |
| **NEB images** (`neb_images`) |  | int | 3 … 11 | 5 | 7 | Migration barriers | Intermediate images along each migration path. |
| **Facet (Miller indices)** (`surface_miller`) |  | choice | `1 0 0` ((100)), `1 1 0` ((110)), `1 1 1` ((111)), `0 0 1` ((001)), `1 0 1` ((101)), `2 1 0` ((210)), `2 1 1` ((211)) | 1 1 1 | 1 1 1 | Surface energy, work function and adsorption | Surface orientation, relative to the conventional standard cell. |
| **Slab thickness** (`slab_thickness`) |  | float (Å) | 6 … 30 | 10 | 12 | Surface energy, work function and adsorption | Minimum slab thickness. |
| **Adsorbate** (`adsorbate`) |  | choice | `none` (None), `H` (H atom), `O` (O atom), `N` (N atom), `OH` (OH), `CO` (CO), `H2O` (H₂O) | none | none | Surface energy, work function and adsorption | Adsorbate placed at the top, bridge and hollow sites (none: surface only). |
| **Relaxation time τ** (`transport_tau_fs`) |  | float (fs) | 0.1 … 1000 | 10 | 10 | Electronic transport | Constant carrier relaxation time; σ, κₑ and the mobility scale with it. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Charge-density cutoff** (`ecutrho`) | ecutrho | float (Ry) | 80 … 1600 | 360 | 400 | all properties | Cutoff for the charge density: 4 x ecutwfc for norm-conserving, 8-12 x for ultrasoft/PAW. |
| **Smearing width** (`degauss`) | degauss | float (Ry) | 0.001 … 0.05 | 0.01 | 0.01 | all properties | Width of the occupation smearing. |
| **SCF convergence** (`conv_thr`) | conv_thr | float (Ry) | 1e-12 … 1e-05 | 1e-08 | 1e-09 | all properties | Estimated energy error at which the self-consistent loop stops. |
| **Maximum relaxation steps** (`relax_steps`) |  | int | 10 … 1000 | 100 | 150 | all properties | Upper limit on ionic steps of a relaxation. |
| **Band path density** (`band_line_density`) |  | int (k-points/Å⁻¹) | 5 … 100 | 20 | 20 | Band structure | Number of k-points per reciprocal ångström along the high-symmetry path. |
| **DOS k-point spacing** (`dos_kspacing`) |  | float (Å⁻¹) | 0.03 … 0.5 | 0.12 | 0.1 | Density of states, Projected DOS and charges, Optical properties, Electronic transport | Denser uniform mesh used for the density of states. |
| **Volume range** (`eos_strain`) |  | float (±fraction) | 0.02 … 0.15 | 0.06 | 0.06 | Equation of state | Volumes span ±this fraction of the relaxed volume. |
| **Largest normal strain** (`elastic_strain`) |  | float | 0.003 … 0.02 | 0.01 | 0.01 | Elastic tensor | Normal strains of ±this value and half of it (shear strains 6x). |
| **Box for atoms and molecules** (`reference_box`) |  | float (Å) | 8 … 20 | 12 | 14 | Formation and cohesive energy, Point defects, Surface energy, work function and adsorption | Edge of the vacuum box of isolated atoms and reference molecules. |
| **Displacement amplitude** (`phonon_displacement`) |  | float (Å) | 0.005 … 0.05 | 0.01 | 0.01 | Phonons, Quasi-harmonic thermodynamics, Lattice thermal conductivity | Atomic displacement used to compute force constants. |
| **Volume range** (`qha_strain`) |  | float (±fraction) | 0.01 … 0.08 | 0.03 | 0.03 | Quasi-harmonic thermodynamics | Volumes span ±this fraction of the relaxed volume. |
| **q-point mesh** (`kappa_mesh`) |  | int | 5 … 31 | 11 | 15 | Lattice thermal conductivity | Uniform q-point mesh (n x n x n) for the Boltzmann equation. |
| **Bands (x occupied)** (`optics_nbnd_factor`) |  | float | 1.5 … 6 | 3 | 3 | Optical properties | Empty bands for the transitions: this multiple of the occupied bands. |
| **Broadening** (`optics_broadening`) |  | float (eV) | 0.01 … 0.5 | 0.1 | 0.1 | Optical properties | Gaussian broadening of the interband (and Drude) transitions. |
| **Highest photon energy** (`optics_max_energy`) |  | float (eV) | 5 … 60 | 20 | 20 | Optical properties | The spectra are computed from 0 up to this photon energy. |
| **Interstitial sites** (`defect_max_interstitials`) |  | int | 0 … 4 | 1 | 2 | Point defects | Number of largest empty spaces tried as interstitial sites. |
| **NEB force convergence** (`neb_fmax`) |  | float (eV/Å) | 0.01 … 0.2 | 0.05 | 0.03 | Migration barriers | The band is optimized until all perpendicular forces fall below this value. |
| **Vacuum** (`slab_vacuum`) |  | float (Å) | 10 … 30 | 15 | 15 | Surface energy, work function and adsorption | Vacuum between periodic images of the slab. |
| **Highest temperature** (`transport_t_max`) |  | float (K) | 200 … 1500 | 800 | 800 | Electronic transport | Transport coefficients from 100 K up to this temperature. |
