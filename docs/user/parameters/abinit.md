# ABINIT: properties, methods and input parameters

> Generated from `backend/engines/workflow/adapters/abinit/catalog.py` by `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand.

Open-source plane-wave DFT with norm-conserving PseudoDojo pseudopotentials.

Installed program: Installed on the HPC cluster with abipy and the PseudoDojo tables (see the HPC administrator).

Structures are limited to 150 atoms for this program.

## Properties

Each property is one or more workflow stages. Stages shared by several selected properties (for example the relaxation) run only once. A property in status `testing` can only be run by administrators, as a test calculation, until it is validated on this cluster.

| Property | What it computes | Stages | Relaxation first | Status |
|---|---|---|---|---|
| **Geometry optimization** (`relaxation`) | Relax atomic positions and lattice to the minimum-energy structure. | relax | always | testing |
| **Static total energy** (`static`) | Single-point self-consistent energy, forces and stress. | static | optional | testing |
| **Band structure** (`band_structure`) | Electronic bands along the high-symmetry k-path. | static, nscf_line | optional | testing |
| **Density of states** (`dos`) | Total and projected DOS from a dense uniform k-point mesh. | static, nscf_uniform | optional | testing |
| **Projected DOS and charges** (`pdos`) | Density of states projected on elements and angular momenta (s, p, d, f) from ABINIT's atomic-sphere projections (prtdos 3, abipy), electrons in atomic spheres. | pdos | optional | testing |
| **Charge density and potential** (`charge_density`) | Electron density, spin density, electrostatic (Hartree + local) and Kohn-Sham potentials and the electron localization function (cube files and planar averages, abipy), electrons in atomic spheres. | charge | optional | testing |
| **Phonons** (`phonons`) | Phonon dispersion and DOS from density-functional perturbation theory (DFPT, anaddb), frequencies and eigenvectors at Γ, LO-TO splitting of polar insulators, dynamical stability, zero-point energy and the harmonic F, S, Cv and U. | phonons | always | testing |
| **Quasi-harmonic thermodynamics** (`thermal_expansion`) | Quasi-harmonic G(T), H(T), S(T), V(T), thermal expansion, bulk modulus B(T), Cv and Cp from DFPT phonon DOS at several volumes (abipy QHA). | qha | always | testing |
| **Elastic tensor** (`elastic`) | Elastic constants Cij from stress-strain (relaxed ions); bulk, shear and Young's moduli, Poisson's ratio, anisotropy index and the Born mechanical-stability test. | elastic | always | testing |
| **Equation of state** (`eos`) | Energy-volume curve with positions relaxed at each volume; equilibrium volume, lattice parameters and structure, bulk modulus B₀ and B₀′, pressure and enthalpy H = E + PV at every volume. | eos | always | testing |
| **Formation and cohesive energy** (`formation_energy`) | Total, cohesive and formation energy per atom with isolated atoms and elemental reference phases computed at the same settings; stability against the elements. | energetics | optional | testing |
| **Magnetic ordering** (`magnetism`) | Non-magnetic, ferromagnetic and antiferromagnetic states: moments, energies, ground state, spin density and the nearest-neighbour exchange J₁ by energy mapping. | magnetic | optional | testing |
| **Magnetic anisotropy** (`magnetic_anisotropy`) | Magnetic anisotropy energy from spin-orbit-coupled calculations with the moments along [001], [100], [110] and [111]; easy and hard axes. | magnetic_anisotropy | optional | testing |
| **Spin-orbit band structure** (`spin_orbit_bands`) | Band structure with spin-orbit coupling (non-collinear spinors) compared with the scalar-relativistic bands: SOC splittings and the change of the gap. | soc_bands | optional | testing |
| **Optical properties** (`optics`) | Independent-particle dielectric tensor ε1, ε2 (DDK + optic): absorption, refractive index n, extinction k, reflectivity, optical conductivity, EELS loss function and interband transitions. | optics | optional | testing |
| **Dielectric, Born charges and piezoelectricity** (`dielectric`) | Electronic and static dielectric tensors, Born effective charges, piezoelectric and relaxed-ion elastic tensors and infrared-active modes (density-functional perturbation theory). | dielectric | always | testing |
| **Electronic transport** (`transport`) | Electrical conductivity, Seebeck coefficient, electronic thermal conductivity, power factor and mobility in the constant relaxation-time approximation (BoltzTraP2). | transport | optional | testing |
| **Electric polarization** (`polarization`) | Berry-phase electric polarization of an insulator and the polarization quantum. | polarization | optional | testing |
| **Point defects** (`point_defects`) | Vacancies, interstitials, substitutional dopants and dopant-vacancy complexes in a supercell (relaxed, spin-polarized): formation energies of the charge states with image-charge and potential-alignment corrections, formation energy versus Fermi level, charge-transition and optical (vertical) levels, Kohn-Sham defect states, magnetic moments, defect density difference and binding energies. | defects | always | testing |
| **Migration barriers** (`migration_barrier`) | Vacancy-mediated migration barriers from climbing-image nudged elastic band calculations. | migration | always | testing |
| **Surface energy, work function and adsorption** (`surfaces`) | Surface energy of a facet, its work function and, optionally, adsorption energies of an adsorbate at the top, bridge and hollow sites. | surface | always | testing |
| **Quasiparticle gap (GW)** (`gw`) | One-shot G₀W₀ quasiparticle energies: corrected band gap, band-edge shifts, renormalization factors and the quasiparticle band structure. | gw | optional | testing |
| **Excitons and optical absorption (BSE)** (`bse`) | Optical absorption with electron-hole interaction from the Bethe-Salpeter equation: excitonic dielectric function, first excitonic peak and exciton binding estimate. | bse | optional | testing |
| **DFT+U (Hubbard correction)** (`dft_u`) | Ground state with a Hubbard U on the d or f shell compared with plain DFT: band gap, band edges and magnetic moments. | hubbard | optional | testing |

## Methods (exchange-correlation and pseudopotentials)

| Method | Category | Description | Relative cost |
|---|---|---|---|
| **PBE** (`pbe`) | GGA | PBE with PseudoDojo ONCVPSP v0.4 (standard) pseudopotentials. | ×1.0 |
| **PBEsol** (`pbesol`) | GGA | PBEsol with PseudoDojo ONCVPSP v0.4 (standard) pseudopotentials; better lattice constants. | ×1.0 |

## Profiles

A profile sets every parameter at once. Only the **Custom** profile lets you change single parameters (it starts from Standard).

| Parameter | Quick | Standard | Accurate | High accuracy |
|---|---|---|---|---|
| Plane-wave cutoff (`ecut`) | 30 | 40 | 48 | 55 |
| k-points per atom (`kppa`) | 500 | 1000 | 2000 | 4000 |
| Force convergence (`tolmxf`) | 0.0001 | 5e-05 | 2e-05 | 1e-05 |
| Band path divisions (`band_ndivsm`) | 10 | 15 | 20 | 30 |
| DOS k-points per atom (`dos_kppa`) | 1500 | 3000 | 6000 | 10000 |

## Parameters

*Keyword* is the name in the program's own input file (empty when the platform uses the value itself, for example to build the k-point mesh). *Advanced* parameters are folded away on the Submit page.

### Main parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Plane-wave cutoff** (`ecut`) | ecut | float (Ha) | 15 … 80 | 40 | 42 | all properties | Kinetic-energy cutoff of the plane-wave basis (1 Ha = 27.2 eV). |
| **k-points per atom** (`kppa`) | kppa | int | 100 … 20000 | 1000 | 1500 | all properties | k-points per reciprocal atom of the SCF Monkhorst-Pack mesh. |
| **Spin polarization** (`spin_mode`) | nsppol | choice | `unpolarized` (Non-spin-polarized), `polarized` (Spin-polarized) | polarized | polarized | all properties | Spin-polarized calculations are needed for magnetic materials and cost more. |
| **Optimize geometry first** (`relax_first`) |  | bool |  | yes | yes | Static total energy, Band structure, Density of states, Formation and cohesive energy, Projected DOS and charges, Charge density and potential, Electric polarization, Optical properties, Electronic transport, Magnetic ordering, Magnetic anisotropy, Spin-orbit band structure, Quasiparticle gap (GW), Excitons and optical absorption (BSE), DFT+U (Hubbard correction) | Relax the structure before the property calculation. Phonons, elastic and equation-of-state calculations always relax first. |
| **Volumes** (`eos_points`) |  | int | 5 … 15 | 7 | 9 | Equation of state | Number of cell volumes on the energy-volume curve. |
| **Facet (Miller indices)** (`surface_miller`) |  | choice | `1 0 0` ((100)), `1 1 0` ((110)), `1 1 1` ((111)), `0 0 1` ((001)), `1 0 1` ((101)), `2 1 0` ((210)), `2 1 1` ((211)) | 1 1 1 | 1 1 1 | Surface energy, work function and adsorption | Surface orientation, relative to the conventional standard cell. |
| **Slab thickness** (`slab_thickness`) |  | float (Å) | 6 … 30 | 10 | 12 | Surface energy, work function and adsorption | Minimum slab thickness. |
| **Adsorbate** (`adsorbate`) |  | choice | `none` (None), `H` (H atom), `O` (O atom), `N` (N atom), `OH` (OH), `CO` (CO), `H2O` (H₂O) | none | none | Surface energy, work function and adsorption | Adsorbate placed at the top, bridge and hollow sites (none: surface only). |
| **Phonon q-mesh** (`ph_ngqpt`) | ngqpt | int (n x n x n) | 2 … 12 | 4 | 6 | Phonons, Quasi-harmonic thermodynamics, Dielectric, Born charges and piezoelectricity | Γ-centred q-point mesh of the DFPT calculations; force constants are Fourier interpolated from it. The cost grows with the number of irreducible q-points. |
| **Highest temperature** (`thermal_t_max`) |  | float (K) | 100 … 3000 | 1000 | 1000 | Phonons, Quasi-harmonic thermodynamics | Thermodynamic properties are reported from 0 K up to this temperature. |
| **Volumes** (`qha_points`) |  | int | 5 … 11 | 5 | 7 | Quasi-harmonic thermodynamics | Cell volumes at which phonons are computed for the quasi-harmonic approximation. |
| **Relaxation time τ** (`transport_tau_fs`) |  | float (fs) | 0.1 … 1000 | 10 | 10 | Electronic transport | Constant carrier relaxation time; σ, κₑ and the mobility scale with it. |
| **Supercell minimum length** (`defect_min_length`) |  | float (Å) | 6 … 20 | 8 | 10 | Point defects, Migration barriers | Minimum width of the defect supercell; larger reduces defect-defect interaction. |
| **Dopant** (`defect_dopant`) |  | choice | `none` (None (intrinsic defects only)), `H` (H), `Li` (Li), `Be` (Be), `B` (B), `C` (C), `N` (N), `O` (O), `F` (F), `Na` (Na), `Mg` (Mg), `Al` (Al), `Si` (Si), `P` (P), `S` (S), `Cl` (Cl), `K` (K), `Ca` (Ca), `Sc` (Sc), `Ti` (Ti), `V` (V), `Cr` (Cr), `Mn` (Mn), `Fe` (Fe), `Co` (Co), `Ni` (Ni), `Cu` (Cu), `Zn` (Zn), `Ga` (Ga), `Ge` (Ge), `As` (As), `Se` (Se), `Br` (Br), `Rb` (Rb), `Sr` (Sr), `Y` (Y), `Zr` (Zr), `Nb` (Nb), `Mo` (Mo), `Tc` (Tc), `Ru` (Ru), `Rh` (Rh), `Pd` (Pd), `Ag` (Ag), `Cd` (Cd), `In` (In), `Sn` (Sn), `Sb` (Sb), `Te` (Te), `I` (I), `Cs` (Cs), `Ba` (Ba), `La` (La), `Ce` (Ce), `Pr` (Pr), `Nd` (Nd), `Sm` (Sm), `Eu` (Eu), `Gd` (Gd), `Tb` (Tb), `Dy` (Dy), `Ho` (Ho), `Er` (Er), `Tm` (Tm), `Yb` (Yb), `Lu` (Lu), `Hf` (Hf), `Ta` (Ta), `W` (W), `Re` (Re), `Os` (Os), `Ir` (Ir), `Pt` (Pt), `Au` (Au), `Hg` (Hg), `Tl` (Tl), `Pb` (Pb), `Bi` (Bi) | none | none | Point defects | Element substituted on every inequivalent site and placed at the interstitial sites. |
| **Defect charge states** (`defect_charges`) | charge | int (±q) | 0 … 3 | 2 | 2 | Point defects | Charge states −q … +q of every defect in an insulating host (metals: neutral only). Each charge state is one more relaxation per defect. |
| **NEB images** (`neb_images`) |  | int | 3 … 11 | 5 | 7 | Migration barriers | Intermediate images along each migration path. |
| **GW bands (x occupied)** (`gw_nband_factor`) | nband | float | 2 … 20 | 4 | 6 | Quasiparticle gap (GW) | Bands in the screening and the self-energy: this multiple of the occupied bands. Quasiparticle gaps converge slowly with it. |
| **Screening cutoff** (`gw_ecuteps`) | ecuteps | float (Ha) | 1 … 30 | 6 | 8 | Quasiparticle gap (GW), Excitons and optical absorption (BSE) | Plane-wave cutoff of the dielectric matrix (GW) and of the BSE screened interaction. |
| **Occupied bands in the e-h basis** (`bse_nband_below`) | bs_loband | int | 1 … 20 | 4 | 4 | Excitons and optical absorption (BSE) | Highest occupied bands included in the electron-hole basis. |
| **Empty bands in the e-h basis** (`bse_nband_above`) | nband | int | 1 … 20 | 4 | 6 | Excitons and optical absorption (BSE) | Lowest empty bands included in the electron-hole basis. |
| **Scissor shift** (`bse_scissor`) | mbpt_sciss | float (eV) | 0 … 10 | 0 | 0 | Excitons and optical absorption (BSE) | Opens the Kohn-Sham gap to the quasiparticle gap (take the gap correction of the GW property). |
| **ε∞ of the model screening** (`bse_epsinf`) | mdf_epsinf | float | 1 … 100 | 12 | 12 | Excitons and optical absorption (BSE) | Electronic dielectric constant of the model dielectric function (take ε∞ from the dielectric property). |
| **Hubbard U** (`hubbard_u`) | upawu | float (eV) | 0 … 12 | 4 | 4 | DFT+U (Hubbard correction) | On-site Coulomb U on the d shell of transition metals and the f shell of lanthanides and actinides. |

### Advanced parameters

| Parameter | Keyword | Type / unit | Allowed | Default | Recommended | Used for | Meaning |
|---|---|---|---|---|---|---|---|
| **Smearing** (`smearing`) | occopt | choice | `fermi_dirac:0.1 eV` (Fermi-Dirac, 0.1 eV), `gaussian:0.05 eV` (Gaussian, 0.05 eV), `nosmearing` (None (insulators)) | fermi_dirac:0.1 eV | fermi_dirac:0.1 eV | all properties | Occupation smearing; needed for metals. |
| **Force convergence** (`tolmxf`) | tolmxf | float (Ha/Bohr) | 1e-06 … 0.001 | 5e-05 | 2e-05 | all properties | Geometry optimization stops when all forces are below this value. |
| **Maximum relaxation steps** (`relax_steps`) | ntime | int | 10 … 1000 | 100 | 150 | all properties | Upper limit on ionic steps of the relaxations inside property engines. |
| **Band path divisions** (`band_ndivsm`) | ndivsm | int | 5 … 50 | 15 | 20 | Band structure | Number of divisions of the smallest segment of the high-symmetry path. |
| **DOS k-points per atom** (`dos_kppa`) | kppa | int | 500 … 50000 | 3000 | 5000 | Density of states, Projected DOS and charges, Optical properties, Electronic transport | Denser uniform mesh used for the DOS calculation. |
| **Volume range** (`eos_strain`) |  | float (±fraction) | 0.02 … 0.15 | 0.06 | 0.06 | Equation of state | Volumes span ±this fraction of the relaxed volume. |
| **Largest normal strain** (`elastic_strain`) |  | float | 0.003 … 0.02 | 0.01 | 0.01 | Elastic tensor | Normal strains of ±this value and half of it (shear strains 6x). |
| **Box for atoms and molecules** (`reference_box`) |  | float (Å) | 8 … 20 | 12 | 14 | Formation and cohesive energy, Surface energy, work function and adsorption, Point defects | Edge of the vacuum box of isolated atoms and reference molecules. |
| **Vacuum** (`slab_vacuum`) |  | float (Å) | 10 … 30 | 15 | 15 | Surface energy, work function and adsorption | Vacuum between periodic images of the slab. |
| **Volume range** (`qha_strain`) |  | float (±fraction) | 0.01 … 0.08 | 0.03 | 0.03 | Quasi-harmonic thermodynamics | Volumes span ±this fraction of the relaxed volume. |
| **Bands (x occupied)** (`optics_nband_factor`) | nband | float | 1.5 … 6 | 3 | 3 | Optical properties | Empty bands for the transitions: this multiple of the occupied bands. |
| **Broadening** (`optics_broadening`) |  | float (eV) | 0.01 … 0.5 | 0.1 | 0.1 | Optical properties | Gaussian broadening of the interband (and Drude) transitions. |
| **Highest photon energy** (`optics_max_energy`) |  | float (eV) | 5 … 60 | 20 | 20 | Optical properties | The spectra are computed from 0 up to this photon energy. |
| **Highest temperature** (`transport_t_max`) |  | float (K) | 200 … 1500 | 800 | 800 | Electronic transport | Transport coefficients from 100 K up to this temperature. |
| **Interstitial sites** (`defect_max_interstitials`) |  | int | 0 … 4 | 1 | 2 | Point defects | Number of largest empty spaces tried as interstitial sites. |
| **Dielectric constant (corrections)** (`defect_dielectric`) |  | float | 1 … 100 | 10 | 10 | Point defects | Static dielectric constant ε0 of the host for the point-charge image correction of charged defects (take it from the dielectric property). |
| **NEB force convergence** (`neb_fmax`) |  | float (eV/Å) | 0.01 … 0.2 | 0.05 | 0.03 | Migration barriers | The band is optimized until all perpendicular forces fall below this value. |
| **Exchange cutoff** (`gw_ecutsigx`) | ecutsigx | float (Ha) | 0 … 120 | 0 | 0 | Quasiparticle gap (GW) | Cutoff of the exchange part of the self-energy; 0 = the wavefunction cutoff. |
| **Hund's J** (`hubbard_j`) | jpawu | float (eV) | 0 … 3 | 0 | 0 | DFT+U (Hubbard correction) | On-site exchange J (U_eff = U − J). |
