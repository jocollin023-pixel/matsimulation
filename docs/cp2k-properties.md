# CP2K property engines

The CP2K program computes material properties with **property engines**: Python jobs
(`backend/engines/workflow/adapters/cp2k/`) that run CP2K directly on the compute node and read its output,
cube, `.pdos`, trajectory and band files. Relaxation, static, band structure and DOS use atomate2's CP2K makers.
Each engine starts from the relaxed structure and is one jobflow job. Every property starts as `testing` in the
catalog; validate it on the cluster before setting it to `validated`.

Inputs are built with atomate2's own CP2K input generator (`StaticSetGenerator`, pymatgen `DftSet`), so the
engines use the same MOLOPT-UZH basis sets, GTH pseudopotentials, cutoffs and method settings as the atomate2
stages. Only the settings in `cp2k_settings` (`cp2k/engine.py`) reach the input; users cannot add sections.

## Methods

| Method | Functional | Notes |
|---|---|---|
| pbe | PBE | – |
| pbe_d3 | PBE + D3(BJ) | `PAIR_POTENTIAL`, needs `dftd3.dat` from the CP2K data directory |
| pbe0 | PBE0 with ADMM | Γ point only; truncated Coulomb radius from the cell |
| hse06 | HSE06 with ADMM | Γ point only |

Hybrids run at the Γ point, so the plan warns when the cell is narrower than about 10 Å. The band-structure and
uniform-DOS stages need k-points and are not offered with hybrids.

## The Γ point

CP2K's orbital projections, Berry phase, periodic electric field, TDDFT, DFT+U (Mulliken projectors) and the
defect and MD runs use the Γ point of a supercell. The engines build a diagonal supercell whose widths reach a
length parameter, then report per cell of the input structure:

| Parameter | Used by |
|---|---|
| `gamma_min_length` | pdos, dielectric, polarization, dft_u, optics |
| `phonon_min_length` | phonons, thermal_expansion (k-points scaled down with the supercell) |
| `md_min_length` | molecular_dynamics |
| `defect_min_length` | point_defects, migration_barrier |

## Properties

| Group | Catalog property | Stage | Engine | Results | Needs |
|---|---|---|---|---|---|
| A Structural | relaxation | relax | atomate2 `CellOptMaker` | structure, convergence | – |
| A Structural | eos | eos | `mechanics.cp2k_eos` | E(V), P(V), H = E + PV, V₀, B₀, B₀′ | – |
| A Structural | formation_energy | energetics | `energetics.cp2k_energetics` | total, cohesive and formation energy, pressure | – |
| B Electronic | static, band_structure, dos | static, nscf_line, nscf_uniform | atomate2 makers | energy, bands, gaps, DOS | – |
| B Electronic | pdos | pdos | `electronic.cp2k_pdos` | element- and l-projected DOS, Hirshfeld and Mulliken charges | – |
| B Electronic | charge_density | charge | `electronic.cp2k_charge` | density, spin density, Hartree potential, ELF (cubes, planar averages) | – |
| C Mechanical | elastic | elastic | `mechanics.cp2k_elastic` | Cij (stress-strain, relaxed ions), moduli, Born stability | – |
| D Phonons | phonons | phonons | `vibrations.cp2k_phonons` | dispersion, DOS, Γ modes, stability, harmonic F, S, Cv | phonopy |
| E Thermodynamic | thermal_expansion | qha | `vibrations.cp2k_qha` | quasi-harmonic G, V(T), α, B(T), Cp | phonopy |
| E Thermodynamic | molecular_dynamics | md | `dynamics.cp2k_md` | T and E traces, g(r), coordination, MSD, diffusion | – |
| F Optical | optics | optics | `excited.cp2k_tddfpt` | TDDFT excitations, optical gap, ε(ω), n, k, R, α, σ₁ | – |
| G Electrical | dielectric | dielectric | `response.cp2k_dielectric` | ε∞, Born charges, Γ modes, IR, ε_ion, ε₀, piezoelectric tensor | phonopy |
| G Electrical | polarization | polarization | `response.cp2k_polarization` | Berry-phase polarization and its quantum | – |
| G Electrical | transport | transport | `transport.cp2k_transport` | σ, S, κₑ, power factor, carriers, mobility (constant τ) | BoltzTraP2 |
| H Defects | point_defects | defects | `defects.cp2k_defects` | charged defects, levels, complexes (see below) | – |
| H Defects | migration_barrier | migration | `defects.cp2k_migration` | CI-NEB vacancy migration barriers | – |
| I Magnetic | magnetism | magnetic | `magnetism.cp2k_magnetic` | NM/FM/AFM energies, moments, ground state, J₁, spin density | – |
| J Advanced | dft_u | hubbard | `magnetism.cp2k_hubbard` | DFT+U against U = 0: gaps and moments | – |
| – | surfaces | surface | `surfaces.cp2k_surface` | surface energy, work function (dipole correction), adsorption | – |

The engines' module docstrings give the methods in detail. A missing requirement fails only its own stage,
and the error names the missing program or package.

### Dielectric response without DFPT

CP2K has no phonon perturbation theory, so `cp2k_dielectric` uses finite differences in one Γ-point
supercell of an insulator:

- **ε∞**: Berry-phase dipole under periodic fields ±E (`PERIODIC_EFIELD`, 5·10⁻⁴ a.u.) along x, y and z,
  with the ions clamped.
- **Born charges**: forces under the same fields, Z*_κ,αβ = ∂F_κβ/∂(eE_α), with the charge-neutrality sum rule
  imposed.
- **Γ phonons**: displacements in the same supercell (phonopy). They give the mode effective charges, the
  relative infrared intensities and ε_ion = (e²/ε₀Ω) Σ S Sᵀ/ω².
- **ε₀** = ε∞ + ε_ion.
- **Piezoelectric tensor** (non-centrosymmetric structures only): the proper clamped-ion part from strained
  Berry-phase dipoles, plus the internal-relaxation part Z*·K⁻¹·Λ.

### Defects (group H)

`cp2k_defects` uses the same analysis as the ABINIT engine (`abinit.defects.defect_study`): vacancies,
interstitials, substitutions and dopant-vacancy complexes, charge states −q … +q for insulators, the
point-charge image correction with ε = `defect_dielectric`, Hartree-potential alignment, transition and
optical levels, Kohn-Sham levels, density differences and binding energies. In CP2K, the cells carry
`CHARGE` with a neutralizing background, and every run is at the Γ point of the supercell. The band edges
come from the Γ-point eigenvalues and occupations in the `.pdos` files.

### Not available with CP2K

- **GW and BSE.** CP2K's GW is implemented for molecules and for periodic systems at the Γ point with
  resolution-of-identity basis sets that atomate2 does not provide. Use the ABINIT or VASP gw and bse properties.
- **Magnetic anisotropy and spin-orbit bands.** CP2K's GPW method has no spin-orbit coupling for periodic
  systems. Use ABINIT or VASP.
- **DMFT.** Not in CP2K.
- **NMR and EPR.** These need all-electron GAPW basis sets and localized orbitals, which are outside the
  pseudopotential setup used here. Not offered.
- **Raman intensities.** These need polarizability derivatives (finite fields at displaced geometries,
  hundreds of runs). Not computed; use the VASP `raman_ir` property.

## What the administrator provides

All of these are site decisions. The platform never guesses them.

1. **CP2K in the worker environment.**
   - Set `CP2K_CMD` in the atomate2 settings. It may include the MPI launcher, for example `srun cp2k.psmp`.
   - The atomate2 stages and the property engines use the same command.
   - The build needs **libint** for the hybrids (PBE0, HSE06) and hybrid TDDFT. libxc is recommended.
2. **CP2K data directory.** The D3 method reads `dftd3.dat`. CP2K finds its data directory by itself; set
   `CP2K_DATA_DIR` in the job environment if it does not.
3. **Python packages.** Install phonopy (phonons, quasi-harmonic, dielectric) and, only if transport is
   offered, BoltzTraP2.
4. **Load the new catalog entries**, then restart the backend and the Runner:

   ```bash
   python backend/manage.py seed_catalog                 # inserts the new CP2K properties and methods; edits are kept
   python backend/manage.py seed_catalog --program cp2k --fields parameter_schema,estimation_model
   ```

`scripts/deploy/check_cluster_side.py` reports all of the above, read-only, in its "CP2K property engines"
section. It runs `cp2k --version` only when `CP2K_CMD` does not start an MPI launcher.

## Check on the cluster before validating

Some CP2K output formats are parsed from documentation and hand-written examples, not from real runs. Run
each property once on a known material and compare with the reference before setting it to `validated`:

| What | Check with |
|---|---|
| Berry-phase dipole (`Dipole moment [Debye]`, MOMENTS PERIODIC) | polarization of a polar crystal against literature |
| Sign of `PERIODIC_EFIELD` | ε∞ of Si (≈ 12–13 with PBE); the engine warns if ε∞ < 1 |
| TDDFPT table (`TDDFPT|` lines) | optics of a small molecule-like cluster or LiF |
| `.bs` band file with `NPOINTS 0` (only the listed points) | transport of Si: number of k-points in the file |
| DFT+U at the Γ point (`PLUS_U_METHOD MULLIKEN`) | gap of NiO with U = 6 eV |
| `.pdos` band edges of charged cells | V_O in MgO: levels inside the gap |

## Scientific scope and limitations

- **Γ-point supercells.** Results converge with the supercell width parameters above. Check that they are
  converged, at least for the quantity reported.
- **Phonons.** There is no LO-TO correction in the phonon dispersion. The dielectric property gives the Born
  charges and ε∞.
- **Dielectric.** The calculation needs a gap and no smearing. The piezoelectric tensor is computed for
  non-centrosymmetric structures only (it vanishes by symmetry otherwise).
- **TDDFT.** The spectrum is built from the computed excitations only. It is reliable up to the highest state,
  and ε₁ misses the higher excitations. Semi-local kernels underestimate excitonic effects in solids; use a
  hybrid method.
- **Molecular dynamics.** Born-Oppenheimer dynamics with the CSVR thermostat (NVT, NPT_I) or NVE.
  - The run is short by design (thousands of steps).
  - Diffusion coefficients need runs long enough for MSD ≫ the vibrational amplitude. The fit R² is reported.
- **DFT+U.** One U (and J) applies to all d or f species. Energies with different U cannot be compared.
- **Defects.** Charged-defect corrections assume an isotropic dielectric constant and a point charge. The
  migration NEB runs in a neutral cell.
- **Transport.** The relaxation time τ is constant, and the run is closed-shell.

## Cost

The adapter (`cp2k/adapter.py`) estimates core-hours per stage as one SCF of the stage's cell (the Γ supercells
counted with their atoms and one k-point), scaled by the number of CP2K calculations the engine performs
(`calculations_per_stage`):

- **Phonons:** three displacements per atom, an upper bound.
- **Dielectric:** probe, ±fields, displacements and ±strains.
- **MD:** about 0.3 SCF per step.
- **Defects:** every defect and charge state.
- **TDDFT:** about 20 SCFs per 10 states.

These numbers are uncalibrated starting points. Tune `stage_core_hours` from `sacct` data after validation.

## Tests

`tests/backend/test_cp2k_properties.py` builds every input with atomate2's generator and runs the ground
states and relaxations with ASE's EMT potential in place of CP2K. For the Berry-phase engines, a rigid-ion
model supplies the dipoles and field forces, so the tests can check that the engines recover known ε∞, Born
charges, ε_ion and polarization. The MD analysis is tested on an EMT trajectory and on a random walk with a
known diffusion coefficient. Output parsers are tested on excerpts in both the old and the new CP2K formats.
These tests check the inputs, the numerics and the result documents, not CP2K itself.
