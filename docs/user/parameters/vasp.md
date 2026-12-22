# VASP: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/vasp/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

Vienna Ab initio Simulation Package: plane-wave DFT with PAW pseudopotentials.

Installed program: Installed and licensed on the HPC cluster (see the HPC administrator).

Structures are limited to 200 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Relax atomic positions and lattice to the minimum-energy structure. | relax | always | testing |
| **Static total energy** (`static`) | Single-point self-consistent energy, forces and stress. | static | optional | testing |
| **Band structure** (`band_structure`) | Electronic bands along the high-symmetry k-path (static SCF + non-SCF line mode). | static, nscf_line | optional | testing |
| **Density of states** (`dos`) | Total and projected DOS from a dense uniform non-SCF calculation. | static, nscf_uniform | optional | testing |
| **Projected DOS and charges** (`pdos`) | Density of states projected on elements and orbitals (s, p, d, f; LORBIT = 11) on a dense mesh, with Bader charges when the bader program is installed. | pdos | optional | testing |
| **Charge density and potential** (`charge_density`) | Electron density, spin density, electrostatic potential (LVHAR) and electron localization function (cube files and planar averages), Bader charges and moments. | charge | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion, phonon DOS and harmonic thermodynamics (finite displacements, phonopy). | phonon_displacement, phonon_analysis | always | testing |
| **Quasi-harmonic thermodynamics** (`thermal_expansion`) | Quasi-harmonic G(T), V(T), thermal expansion, bulk modulus B(T) and Cp from phonons at several volumes (phonopy QHA with VASP forces). | qha | always | testing |
| **Lattice thermal conductivity** (`thermal_conductivity`) | Lattice thermal conductivity κ(T) from second- and third-order force constants with VASP forces (phono3py, relaxation-time approximation). | thermal_conductivity | always | testing |
| **Infrared and Raman spectra** (`raman_ir`) | Γ-point modes from linear response (IBRION = 8) with infrared intensities from the Born charges and Raman activities from ε∞ of mode-displaced cells; ε∞, ε0 and Born charges. | dfpt | always | testing |
| **Molecular dynamics** (`molecular_dynamics`) | Born-Oppenheimer molecular dynamics (NVT, NPT or NVE) in a supercell: temperature and energy traces, radial distribution functions, coordination, mean-square displacement and diffusion coefficients. | md | optional | testing |
| **Elastic tensor** (`elastic`) | Elastic constants, bulk and shear moduli from strained, relaxed structures (stress-strain fit). | elastic_deformation, elastic_analysis | always | testing |
| **Equation of state** (`eos`) | Energy-volume curve from six fixed-volume relaxations; equilibrium volume and bulk modulus. | eos_deformation, eos_analysis | always | testing |
| **Formation and cohesive energy** (`formation_energy`) | Total, cohesive and formation energy per atom with isolated atoms and elemental reference phases computed at the same settings; stability against the elements. | energetics | optional | testing |
| **Magnetic ordering** (`magnetism`) | Non-magnetic, ferromagnetic and antiferromagnetic configurations: energies, site moments, magnetic ground state and J₁ estimate. | magnetic | optional | testing |
| **Magnetic anisotropy** (`magnetic_anisotropy`) | Magnetic anisotropy energy from the magnetic force theorem: spin-orbit runs (vasp_ncl) from the collinear density with the moments along [001], [100], [110] and [111]. | magnetic_anisotropy | optional | testing |
| **Spin-orbit band structure** (`spin_orbit_bands`) | Band structure with spin-orbit coupling (LSORBIT, vasp_ncl) compared with the scalar-relativistic bands from the same density. | soc_bands | optional | testing |
| **Optical properties** (`optics`) | Frequency-dependent dielectric function (LOPTICS) and absorption from a dense non-SCF run. | static, nscf_optics | optional | testing |
| **Dielectric, Born charges and piezoelectricity** (`dielectric`) | Static dielectric tensor, Born effective charges and piezoelectric tensor from DFPT (LEPSILON) on the relaxed structure. | dielectric | always | testing |
| **Electronic transport** (`transport`) | Electrical conductivity, Seebeck coefficient, electronic thermal conductivity, power factor and mobility in the constant relaxation-time approximation (BoltzTraP2). | transport | optional | testing |
| **Electric polarization** (`polarization`) | Berry-phase electric polarization (LCALCPOL) of an insulator and the polarization quantum. | polarization | optional | testing |
| **Point defects** (`point_defects`) | Vacancies, interstitials, substitutions and dopant-vacancy complexes in a supercell: formation energies of every charge state with image and alignment corrections, transition and optical levels, Kohn-Sham levels, moments and density differences. | defects | always | testing |
| **Migration barriers** (`migration_barrier`) | Vacancy-mediated migration barriers from climbing-image nudged elastic band calculations. | migration | always | testing |
| **Surface energy, work function and adsorption** (`surfaces`) | Surface energy of a relaxed slab, work function from the dipole-corrected electrostatic potential (LVHAR) and adsorption energies at the top, bridge and hollow sites. | surface | always | testing |
| **Quasiparticle gap (GW)** (`gw`) | One-shot G₀W₀ (ALGO = EVGW0): quasiparticle band gap, band-edge shifts, renormalization factors and quasiparticle corrections on the k-point mesh. | gw | optional | testing |
| **Excitons and optical absorption (BSE)** (`bse`) | Bethe-Salpeter equation on top of G₀W₀ (ALGO = BSE): excitonic dielectric function, first excitonic peak and exciton binding estimate. | bse | optional | testing |
| **DFT+U (Hubbard correction)** (`dft_u`) | Dudarev DFT+U (LDAUTYPE = 2, U_eff = U − J on the d or f shell) against U = 0: band gap and magnetic moments. | hubbard | optional | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **PBE** (`pbe`) | GGA | Standard GGA functional. Robust default; underestimates band gaps. | ×1.0 |
| **PBEsol** (`pbesol`) | GGA | GGA revised for solids; better lattice constants than PBE. | ×1.0 |
| **r²SCAN** (`r2scan`) | meta-GGA | Regularized SCAN meta-GGA; more accurate energetics, about 3x the cost of PBE. | ×3.0 |
| **HSE06** (`hse06`) | hybrid | Screened hybrid functional; accurate band gaps, typically 20-50x the cost of PBE. | ×25.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Plane-wave cutoff (`encut`) | 400 | 520 | 600 | 700 |
| k-point spacing (`kspacing`) | 0.4 | 0.25 | 0.2 | 0.15 |
| Electronic convergence (`ediff`) | 0.0001 | 1e-05 | 1e-06 | 1e-07 |
| Force convergence (`ediffg`) | -0.1 | -0.05 | -0.02 | -0.01 |
| Smearing width (`sigma`) | 0.1 | 0.05 | 0.05 | 0.03 |
| Band path density (`band_line_density`) | 15 | 20 | 30 | 40 |
| DOS k-point spacing (`dos_kspacing`) | 0.3 | 0.2 | 0.15 | 0.1 |
| Supercell minimum length (`phonon_min_length`) | 10 | 12 | 15 | 18 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Plane-wave cutoff** (`encut`) | ENCUT | float (eV) | 300 … 1000 | 520 | 520 | all properties | Kinetic-energy cutoff of the plane-wave basis. Higher is more accurate and more costly. |
| **k-point spacing** (`kspacing`) | KSPACING | float (Å⁻¹) | 0.1 … 0.6 | 0.25 | 0.22 | all properties | Maximum spacing between k-points in the SCF mesh. Smaller is denser and more costly. |
| **Spin polarization** (`ispin`) | ISPIN | choice | `1` (Non-spin-polarized), `2` (Spin-polarized) | 2 | 2 | all properties | Spin-polarized calculations are needed for magnetic materials and cost more. |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy, Band structure, Density of states, Optical properties, Projected DOS and charges, Charge density and potential, Formation and cohesive energy, Magnetic ordering, Magnetic anisotropy, Molecular dynamics, Electric polarization, Spin-orbit band structure, Electronic transport, Quasiparticle gap (GW), Excitons and optical absorption (BSE), DFT+U (Hubbard correction) | Relax the structure before the property calculation. Phonons always relax first. |
| **Supercell minimum length** (`phonon_min_length`) |  | float (Å) | 8 … 25 | 12 | 15 | Phonons, Quasi-harmonic thermodynamics | Minimum supercell edge length for finite displacements. Larger is more accurate and costly. |
| **Facet (Miller indices)** (`surface_miller`) |  | choice | `1 0 0` ((100)), `1 1 0` ((110)), `1 1 1` ((111)), `0 0 1` ((001)), `1 0 1` ((101)), `2 1 0` ((210)), `2 1 1` ((211)) | 1 1 1 | 1 1 1 | Surface energy, work function and adsorption | Surface orientation, relative to the conventional standard cell. |
| **Slab thickness** (`slab_thickness`) |  | float (Å) | 6 … 30 | 10 | 12 | Surface energy, work function and adsorption | Minimum slab thickness. |
| **Adsorbate** (`adsorbate`) |  | choice | `none` (None), `H` (H atom), `O` (O atom), `N` (N atom), `OH` (OH), `CO` (CO), `H2O` (H₂O) | none | none | Surface energy, work function and adsorption | Adsorbate placed at the top, bridge and hollow sites (none: surface only). |
| **Highest temperature** (`thermal_t_max`) |  | float (K) | 100 … 3000 | 1000 | 1000 | Quasi-harmonic thermodynamics, Lattice thermal conductivity | Thermodynamic properties are reported from 0 K up to this temperature. |
| **Volumes** (`qha_points`) |  | int | 5 … 11 | 5 | 7 | Quasi-harmonic thermodynamics | Cell volumes at which phonons are computed for the quasi-harmonic approximation. |
| **Supercell minimum length (third order)** (`kappa_min_length`) |  | float (Å) | 6 … 15 | 8 | 10 | Lattice thermal conductivity | Minimum supercell width for third-order force constants; the cost grows very fast. |
| **Ensemble** (`md_ensemble`) | MDALGO | choice | `NVT` (NVT (Nosé-Hoover thermostat)), `NPT_I` (NPT (Parrinello-Rahman, Langevin)), `NVE` (NVE (no thermostat)) | NVT | NVT | Molecular dynamics | Thermodynamic ensemble of the molecular dynamics run. |
| **Temperature** (`md_temperature`) | TEBEG | float (K) | 10 … 5000 | 300 | 300 | Molecular dynamics | Target temperature (and of the initial velocities). |
| **Steps** (`md_steps`) | NSW | int | 100 … 100000 | 2000 | 5000 | Molecular dynamics | Number of MD steps; each costs a fraction of an SCF. |
| **Time step** (`md_timestep`) | POTIM | float (fs) | 0.1 … 5.0 | 1.0 | 1.0 | Molecular dynamics | Integration time step; use 0.5 fs with hydrogen. |
| **Supercell minimum length** (`defect_min_length`) |  | float (Å) | 6 … 20 | 8 | 10 | Point defects, Migration barriers | Minimum width of the defect supercell; larger reduces defect-defect interaction. |
| **Dopant** (`defect_dopant`) |  | choice | `none` (None (intrinsic defects only)), `H` (H), `Li` (Li), `Be` (Be), `B` (B), `C` (C), `N` (N), `O` (O), `F` (F), `Na` (Na), `Mg` (Mg), `Al` (Al), `Si` (Si), `P` (P), `S` (S), `Cl` (Cl), `K` (K), `Ca` (Ca), `Sc` (Sc), `Ti` (Ti), `V` (V), `Cr` (Cr), `Mn` (Mn), `Fe` (Fe), `Co` (Co), `Ni` (Ni), `Cu` (Cu), `Zn` (Zn), `Ga` (Ga), `Ge` (Ge), `As` (As), `Se` (Se), `Br` (Br), `Rb` (Rb), `Sr` (Sr), `Y` (Y), `Zr` (Zr), `Nb` (Nb), `Mo` (Mo), `Tc` (Tc), `Ru` (Ru), `Rh` (Rh), `Pd` (Pd), `Ag` (Ag), `Cd` (Cd), `In` (In), `Sn` (Sn), `Sb` (Sb), `Te` (Te), `I` (I), `Cs` (Cs), `Ba` (Ba), `La` (La), `Ce` (Ce), `Pr` (Pr), `Nd` (Nd), `Sm` (Sm), `Eu` (Eu), `Gd` (Gd), `Tb` (Tb), `Dy` (Dy), `Ho` (Ho), `Er` (Er), `Tm` (Tm), `Yb` (Yb), `Lu` (Lu), `Hf` (Hf), `Ta` (Ta), `W` (W), `Re` (Re), `Os` (Os), `Ir` (Ir), `Pt` (Pt), `Au` (Au), `Hg` (Hg), `Tl` (Tl), `Pb` (Pb), `Bi` (Bi) | none | none | Point defects | Element substituted on every inequivalent site and placed at the interstitial sites. |
| **Defect charge states** (`defect_charges`) |  | int (±q) | 0 … 3 | 2 | 2 | Point defects | Charge states −q … +q of every defect in an insulating host (metals: neutral only). Each charge state is one more relaxation per defect. |
| **NEB images** (`neb_images`) |  | int | 3 … 11 | 5 | 7 | Migration barriers | Intermediate images along each migration path. |
| **Hubbard U** (`hubbard_u`) |  | float (eV) | 0 … 12 | 4 | 4 | DFT+U (Hubbard correction) | On-site Coulomb U on the d shell of transition metals and the f shell of lanthanides and actinides. |
| **Relaxation time τ** (`transport_tau_fs`) |  | float (fs) | 0.1 … 1000 | 10 | 10 | Electronic transport | Constant carrier relaxation time; σ, κₑ and the mobility scale with it. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Electronic convergence** (`ediff`) | EDIFF | float (eV) | 1e-08 … 0.001 | 1e-05 | 1e-05 | all properties | Energy change that stops the electronic self-consistency loop. |
| **Force convergence** (`ediffg`) | EDIFFG | float (eV/Å) | -0.2 … -0.001 | -0.05 | -0.02 | all properties | Geometry optimization stops when all forces are below this magnitude (negative = forces). Used whenever the structure is relaxed first. |
| **Smearing method** (`ismear`) | ISMEAR | choice | `-5` (Tetrahedron (Blöchl)), `0` (Gaussian), `1` (Methfessel-Paxton) | 0 | 0 | all properties | How electronic occupations are smeared. Gaussian is safe for most systems. |
| **Smearing width** (`sigma`) | SIGMA | float (eV) | 0.01 … 0.3 | 0.05 | 0.05 | all properties | Width of the smearing function. |
| **Band path density** (`band_line_density`) |  | int (k-points/Å⁻¹) | 10 … 100 | 20 | 20 | Band structure, Spin-orbit band structure | Number of k-points per reciprocal ångström along the high-symmetry path. |
| **DOS k-point spacing** (`dos_kspacing`) | KSPACING | float (Å⁻¹) | 0.05 … 0.4 | 0.2 | 0.15 | Density of states, Optical properties, Projected DOS and charges, Electronic transport | Denser uniform mesh for the DOS, optics, projected DOS and transport calculations. |
| **Displacement amplitude** (`phonon_displacement`) |  | float (Å) | 0.005 … 0.05 | 0.01 | 0.01 | Phonons, Quasi-harmonic thermodynamics, Lattice thermal conductivity, Infrared and Raman spectra | Atomic displacement for force constants and for the Raman finite differences. |
| **Maximum volume strain** (`eos_max_strain`) |  | float | 0.02 … 0.15 | 0.05 | 0.05 | Equation of state | Linear strain range ±x applied to the lattice for the six equation-of-state volumes. |
| **Box for atoms and molecules** (`reference_box`) |  | float (Å) | 8 … 20 | 12 | 14 | Formation and cohesive energy, Surface energy, work function and adsorption, Point defects | Edge of the vacuum box of isolated atoms and reference molecules. |
| **Vacuum** (`slab_vacuum`) |  | float (Å) | 10 … 30 | 15 | 15 | Surface energy, work function and adsorption | Vacuum between periodic images of the slab. |
| **Volume range** (`qha_strain`) |  | float (±fraction) | 0.01 … 0.08 | 0.03 | 0.03 | Quasi-harmonic thermodynamics | Volumes span ±this fraction of the relaxed volume. |
| **q-point mesh** (`kappa_mesh`) |  | int | 5 … 31 | 11 | 15 | Lattice thermal conductivity | Uniform q-point mesh (n x n x n) for the Boltzmann equation. |
| **Raman activities** (`dfpt_raman`) | LEPSILON | bool |  | yes | yes | Infrared and Raman spectra | Compute Raman activities from ε∞ of cells displaced along every optical mode (two LEPSILON runs per mode); off: infrared only. |
| **Pressure** (`md_pressure`) | PSTRESS | float (GPa) | 0 … 100 | 0 | 0 | Molecular dynamics | Target pressure of NPT runs. |
| **MD supercell width** (`md_min_length`) |  | float (Å) | 4 … 30 | 8 | 10 | Molecular dynamics | The run uses a supercell at least this wide. |
| **Equilibration fraction** (`md_equilibration`) |  | float | 0.0 … 0.8 | 0.2 | 0.2 | Molecular dynamics | Leading fraction of the trajectory left out of the averages, g(r) and diffusion. |
| **Interstitial sites** (`defect_max_interstitials`) |  | int | 0 … 4 | 1 | 2 | Point defects | Number of largest empty spaces tried as interstitial sites. |
| **Dielectric constant (corrections)** (`defect_dielectric`) |  | float | 1 … 100 | 10 | 10 | Point defects | Static dielectric constant ε0 of the host for the point-charge image correction of charged defects (take it from the dielectric property). |
| **NEB force convergence** (`neb_fmax`) |  | float (eV/Å) | 0.01 … 0.2 | 0.05 | 0.03 | Migration barriers | The band is optimized until all perpendicular forces fall below this value. |
| **Hund's J** (`hubbard_j`) |  | float (eV) | 0 … 3 | 0 | 0 | DFT+U (Hubbard correction) | On-site exchange J (U_eff = U − J). |
| **Highest temperature** (`transport_t_max`) |  | float (K) | 200 … 1500 | 800 | 800 | Electronic transport | Transport coefficients from 100 K up to this temperature. |
| **GW bands (x occupied)** (`gw_nbands_factor`) | NBANDS | int | 2 … 20 | 4 | 8 | Quasiparticle gap (GW), Excitons and optical absorption (BSE) | Number of bands of the GW steps as a multiple of the occupied bands. |
| **GW frequency points** (`gw_frequency_points`) | NOMEGA | int | 10 … 200 | 50 | 64 | Quasiparticle gap (GW), Excitons and optical absorption (BSE) | Frequency points of the full-frequency screened interaction. |
| **BSE valence bands** (`bse_nbands_occupied`) | NBANDSO | int | 1 … 40 | 4 | 6 | Excitons and optical absorption (BSE) | Occupied bands in the electron-hole basis. |
| **BSE conduction bands** (`bse_nbands_empty`) | NBANDSV | int | 1 … 60 | 8 | 10 | Excitons and optical absorption (BSE) | Empty bands in the electron-hole basis. |
| **Spectrum upper limit** (`bse_max_energy`) | OMEGAMAX | float (eV) | 5 … 60 | 20 | 20 | Excitons and optical absorption (BSE) | Upper end of the excitonic spectrum. |
| **Spectral broadening** (`bse_broadening`) | CSHIFT | float (eV) | 0.01 … 0.5 | 0.1 | 0.1 | Excitons and optical absorption (BSE) | Lorentzian broadening of the excitonic dielectric function. |
