# FHI-aims property engines

The FHI-aims program computes material properties in two ways:

- **atomate2 stages** for relaxation, static, band structure, phonons, elastic constants and the equation of state.
- **Property engines**: Python jobs (`backend/engines/workflow/adapters/aims/`) that run FHI-aims directly on the
  compute node and read `aims.out` and the files FHI-aims writes (DOS, cube, band and dielectric files).

Each engine starts from the relaxed structure and is one jobflow job. Every property starts as `testing` in the
catalog; validate it on the cluster before setting it to `validated`.

The engines write `control.in` and `geometry.in` themselves (`aims/engine.py`):

- The species blocks are the administrator's species defaults (`AIMS_SPECIES_DIR/<light|intermediate|tight>/`),
  the same files the atomate2 stages use.
- Only the settings in `aims_settings` reach `control.in`; users cannot add keywords.
- All runs are scalar-relativistic (atomic ZORA) with Gaussian occupation smearing of 0.01 eV, FHI-aims' default.

## Methods

| Method | Functional | Notes |
|---|---|---|
| pbe, pbesol | PBE, PBEsol | – |
| pbe_ts | PBE + Tkatchenko-Scheffler | `vdw_correction_hirshfeld` |
| pbe_mbd | PBE + MBD@rsSCS | `many_body_dispersion` |
| pbe0 | PBE0 | hybrid with k-points (RI-LVL) |
| hse06 | HSE06 | `xc hse06 0.11`, `hse_unit bohr-1` |

FHI-aims runs hybrids with k-points, so every property except `dielectric` is offered with every method. The DFPT
dielectric response is implemented for LDA and GGA only, so `dielectric` is not offered with hybrids or dispersion
corrections.

## Properties

| Group | Catalog property | Stage | Engine | Results | Needs |
|---|---|---|---|---|---|
| A Structural | relaxation, eos | relax, eos_* | atomate2 | structure, E(V), B₀ | – |
| A Structural | formation_energy | energetics | `basic.aims_energetics` | total, cohesive and formation energy | – |
| B Electronic | static, band_structure | static, bands | atomate2 | energy, bands, gaps | – |
| B Electronic | dos, pdos | dos | `electronic.aims_dos` | total DOS, element- and l-projected DOS, Hirshfeld and Mulliken charges | – |
| B Electronic | charge_density | charge | `electronic.aims_charge` | density, spin density, Hartree potential, ELF (cubes, planar averages), charges | – |
| B Electronic | spin_orbit_bands | soc_bands | `electronic.aims_soc_bands` | spin-orbit bands, gap with and without SOC | – |
| C Mechanical | elastic | elastic_* | atomate2 | Cij, moduli | – |
| D Phonons | phonons | phonon_* | atomate2 | dispersion, DOS, thermodynamics | phonopy |
| E Thermodynamic | thermal_expansion | qha | `basic.aims_qha` | quasi-harmonic G, V(T), α, B(T), Cp | phonopy |
| E Thermodynamic | molecular_dynamics | md | `dynamics.aims_md` | T and E traces, g(r), coordination, MSD, diffusion | – |
| F Optical | optics | optics | `response.aims_optics` | independent-particle ε(ω), n, k, R, α, σ₁ | – |
| F Optical | gw | gw | `correlated.aims_gw` | G₀W₀ gap, band-edge shifts, quasiparticle bands | – |
| G Electrical | dielectric | dielectric | `response.aims_dielectric` | ε∞ (DFPT), Born charges, Γ modes, IR, ε_ion, ε₀, piezoelectric tensor | – |
| G Electrical | polarization | polarization | `response.aims_polarization` | Berry-phase polarization and its quantum | – |
| G Electrical | transport | transport | `electronic.aims_transport` | σ, S, κₑ, power factor, carriers, mobility (constant τ) | BoltzTraP2 |
| H Defects | point_defects | defects | `defects.aims_defects` | charged defects, levels, complexes | – |
| H Defects | migration_barrier | migration | `defects.aims_migration` | CI-NEB vacancy migration barriers | – |
| I Magnetic | magnetism | magnetic | `correlated.aims_magnetic` | NM/FM/AFM energies, moments, ground state, J₁ | – |
| J Advanced | dft_u | hubbard | `correlated.aims_hubbard` | DFT+U against U = 0: gaps and moments | – |
| – | surfaces | surface | `basic.aims_surface` | surface energy, work function, adsorption | – |

The formation energy, surfaces and quasi-harmonic engines use the program-independent analyses of
`adapters/property_kit.py`. These are the same fits and documents as the Quantum ESPRESSO, ABINIT and CP2K engines.
The defect and NEB analysis is the ABINIT engine's (`abinit.defects`). A missing requirement fails only its own
stage, and the error names the missing program, file or package.

### Notes on the methods

- **Free atoms and molecules** (cohesive energies, references) are non-periodic FHI-aims runs: no lattice vectors
  and no k-points. Atoms start from Hund's-rule moments (`default_initial_moment hund`), and O₂ is a triplet.
- **Work function**: one slab run with `use_dipole_correction`. FHI-aims prints the work function of the upper and
  lower surfaces.
- **Dielectric response**:
  - ε∞ comes from DFPT (`DFPT dielectric`).
  - The Born charges are Berry-phase polarization differences of cells with each atom displaced by
    ±`phonon_displacement` (6N runs). The forces of the same cells give the Γ-point force constants, which are exact
    in the primitive cell, so no extra phonon calculation is needed.
  - The piezoelectric tensor uses ±0.5 % strains (12 runs) and is computed for non-centrosymmetric structures only.
- **Spin-orbit bands**: one SCF with `include_spin_orbit non_self_consistent` and `output band` along the
  high-symmetry path. FHI-aims writes the spin-orbit bands (`band1xxx.out`) and the scalar-relativistic bands of the
  same run (`band1xxx.out.no_soc`).
- **GW**: `qpe_calc gw_expt` (periodic G₀W₀) with band output on the path. FHI-aims writes the Kohn-Sham
  (`band1xxx.out`) and quasiparticle (`GW_band1xxx.out`) energies; the gaps and shifts come from these files.
- **Molecular dynamics**: NVT with the Bussi-Donadio-Parrinello thermostat (100 fs), or NVE. FHI-aims has no
  barostat, so NPT is not offered.

### Not available with FHI-aims

- **BSE and TDDFT for crystals.** FHI-aims' BSE and linear-response TDDFT target molecules and clusters. Use the
  ABINIT `bse` property, or the CP2K `optics` property (TDDFPT).
- **Magnetic anisotropy.** Spin-orbit coupling is applied in second variation after the SCF and is not
  self-consistent; reliable MAE needs fully self-consistent non-collinear runs. Use ABINIT or VASP.
- **Raman intensities.** These need polarizability derivatives at displaced geometries. Not computed; use the VASP `raman_ir` property.
- **Lattice thermal conductivity.** This would need third-order force constants (phono3py) from hundreds of
  all-electron supercells. Not offered; use the Quantum ESPRESSO, VASP or LAMMPS programs.
- **DMFT.** Not in FHI-aims.

## What the administrator provides

All of these are site decisions. The platform never guesses them.

1. **FHI-aims in the worker environment.** Set `AIMS_CMD` in the atomate2 settings. It must write `aims.out`, and it
   may include the MPI launcher, for example `srun aims.x > aims.out`. The atomate2 stages and the property engines
   use the same command.
2. **Species defaults.** Set `AIMS_SPECIES_DIR` (pymatgen settings or the job environment) to the
   `species_defaults` root. It must contain `light`, `intermediate` and `tight`, directly or under
   `defaults_2020/`.
3. **Python packages.** Install phonopy (phonons, quasi-harmonic) and, only if transport is offered, BoltzTraP2.
4. **Load the new catalog entries**, then restart the backend and the Runner:

   ```bash
   python backend/manage.py seed_catalog                 # inserts the new FHI-aims properties and methods; edits are kept
   python backend/manage.py seed_catalog --program aims --fields parameter_schema,estimation_model
   ```

`scripts/deploy/check_cluster_side.py` reports all of the above, read-only, in its "FHI-aims property engines"
section. It never starts FHI-aims.

## Check on the cluster before validating

Some FHI-aims output formats were implemented from the manual and ASE's test outputs, not from runs on this
cluster. Run each property once on a known material and compare with the reference before setting it to
`validated`:

| What | Check with |
|---|---|
| `*_l_proj_dos_raw.dat` and `KS_DOS_total_raw.dat` (absolute energies; spin files `_spin_up`/`_spin_dn`) | pdos of Si; the DOS must integrate to the electron count |
| Cube units (density in bohr⁻³, Hartree potential in eV) and the cube grid keywords | charge_density of Si: ∫ρ = electrons per cell |
| `Work function ("upper"/"lower" slab surface)` lines | Al(111): about 4.2 eV with PBE |
| Cartesian Berry-phase polarization in C/m² for three `output polarization` lines | Born charges of GaAs (about 2.1) |
| `band1xxx.out.no_soc` written next to the spin-orbit bands | GaAs: split-off gap at Γ ≈ 0.34 eV |
| `GW_band1xxx.out` files | Si: G₀W₀@PBE gap ≈ 1.1–1.2 eV |
| Dielectric-function file names and columns (`compute_dielectric`) | Si: ε∞ from optics ≈ 12–13 |
| `Complete information for previous time-step` blocks and `Conserved quantity` | NVE drift of Si at 300 K |

## Scientific scope and limitations

- **All-electron with numeric orbitals.** Converge the basis level (light → tight) for the quantity reported; light
  is for screening.
- **Phonons and QHA.** No LO-TO correction in the dispersion; the dielectric property gives the Born charges and
  ε∞.
- **Dielectric and polarization.** These need an insulator; the engines stop if the ground state is metallic.
- **Optics.** Independent-particle RPA without local fields or excitons. The onset follows the Kohn-Sham gap.
- **DFT+U.** One U (and J) applies to all d or f species. Energies with different U cannot be compared.
- **Defects.** Charged-defect corrections assume an isotropic dielectric constant and a point charge. The
  migration NEB runs in a neutral cell.
- **Transport.** The relaxation time τ is constant, and the run is closed-shell.

## Cost

The adapter (`aims/adapter.py`) estimates core-hours per stage as one SCF of the stage's cell, scaled by the number
of FHI-aims calculations the engine performs (`calculations_per_stage`):

- **Dielectric:** DFPT, 6N displacements and 12 strains.
- **QHA:** phonopy's displacements in the supercell at each volume, plus the relaxations.
- **MD:** about 0.3 SCF per step.
- **Defects:** every defect and charge state.
- **GW:** about 40 SCFs.

These numbers are uncalibrated starting points. Tune `stage_core_hours` from `sacct` data after validation.

## Tests

`tests/backend/test_aims_properties.py` renders `control.in` and `geometry.in` for every run and runs the ground
states and relaxations with ASE's EMT potential in place of FHI-aims. For the dielectric engines, a rigid-ion model
supplies the Berry-phase polarization and a fixed DFPT tensor, so the tests check that the engines recover known
Born charges, ε_ion and polarization. The parsers are tested on ASE's FHI-aims test outputs (single point,
relaxation, polarization, DFPT, MD) and on hand-written DOS, cube, band and dielectric files. These tests check the
inputs, the numerics and the result documents, not FHI-aims itself.
