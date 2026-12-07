# VASP property engines

The VASP program computes material properties in two ways:

- **atomate2 stages** for relaxation, static, band structure, DOS, phonons, elastic constants, the equation of
  state, the dielectric tensor (DFPT) and optics. These are unchanged.
- **Property engines**: Python jobs (`backend/engines/workflow/adapters/vasp/`) that run VASP directly on the compute
  node and read vasprun.xml, OUTCAR and the files VASP writes (CHGCAR, LOCPOT, ELFCAR, AECCAR*).

Each engine starts from the relaxed structure and is one jobflow job. Every engine property starts as `testing` in
the catalog; validate it on the cluster before setting it to `validated`.

The engines write INCAR, POSCAR, KPOINTS and POTCAR themselves (`vasp/engine.py`):

- **POTCARs** are atomate2's choices (`_BASE_VASP_SET`, PBE_54), the same files the atomate2 stages use. They are
  read from `PMG_VASP_PSP_DIR`.
- **INCAR** is the request's settings (`ENCUT`, `KSPACING`, `EDIFF`, `EDIFFG`, `ISMEAR`, `SIGMA`, `ISPIN`) and the
  method's tags (`GGA`, `METAGGA`, `LHFCALC`, …), plus fixed engine defaults: `PREC = Accurate`, `LASPH`,
  `LREAL = False`, `KGAMMA`. Users cannot add tags.
- **Starting moments** are atomate2's `MAGMOM` defaults. **Charged cells** set `NELECT` from the POTCAR valences;
  VASP adds the compensating background.

## Methods

| Method | Functional | Notes |
|---|---|---|
| pbe, pbesol | PBE, PBEsol | every property |
| r2scan | r²SCAN | everything except `dielectric` and `raman_ir` (VASP's linear response needs LDA/GGA) |
| hse06 | HSE06 | static, band structure, DOS, optics, PDOS, charge density, formation energy, magnetism, polarization, transport, point defects, GW, BSE |

HSE06 is not offered for the properties that need non-self-consistent band paths (`ICHARG = 11`: spin-orbit bands,
magnetic anisotropy), linear response, or hundreds of supercell runs (phonons, QHA, thermal conductivity, MD,
migration, surfaces).

## Properties

| Group | Catalog property | Stage | Engine | Results | Needs |
|---|---|---|---|---|---|
| A Structural | relaxation, eos | relax, eos_* | atomate2 | structure, E(V), B₀ | – |
| A Structural | formation_energy | energetics | `basic.vasp_energetics` | total, cohesive and formation energy | – |
| B Electronic | static, band_structure, dos | static, bands, dos | atomate2 | energy, bands, DOS, gaps | – |
| B Electronic | pdos | pdos | `electronic.vasp_pdos` | CompleteDos (element- and orbital-projected), Bader charges | `bader` (optional) |
| B Electronic | charge_density | charge | `electronic.vasp_charge` | density, spin density, electrostatic potential, ELF (cubes, planar averages), Bader charges, moments | `bader` (optional) |
| B Electronic | spin_orbit_bands | soc_bands | `electronic.vasp_soc_bands` | spin-orbit bands, gap with and without SOC | `vasp_ncl` |
| C Mechanical | elastic | elastic_* | atomate2 | Cij, moduli | – |
| D Phonons | phonons | phonon_* | atomate2 | dispersion, DOS, thermodynamics | phonopy |
| D Phonons | raman_ir | dfpt | `response.vasp_dfpt` | Γ modes, IR intensities, Raman activities, ε∞, ε_ion, Born charges | phonopy |
| E Thermodynamic | thermal_expansion | qha | `basic.vasp_qha` | quasi-harmonic G, V(T), α, B(T), Cp | phonopy |
| E Thermodynamic | thermal_conductivity | thermal_conductivity | `basic.vasp_thermal_conductivity` | κ(T) from the phonon Boltzmann equation | phono3py |
| E Thermodynamic | molecular_dynamics | md | `dynamics.vasp_md` | T and E traces, g(r), coordination, MSD, diffusion | – |
| F Optical | optics | static, nscf_optics | atomate2 | independent-particle ε(ω) | – |
| F Optical | gw | gw | `correlated.vasp_gw` | G₀W₀ gap, band-edge shifts, QP table | – |
| F Optical | bse | bse | `correlated.vasp_bse` | excitonic ε(ω), first peak, exciton binding | – |
| G Electrical | dielectric | dielectric | atomate2 | ε∞, ε_ion, Born charges | – |
| G Electrical | polarization | polarization | `response.vasp_polarization` | Berry-phase polarization and its quantum | – |
| G Electrical | transport | transport | `electronic.vasp_transport` | σ, S, κₑ, power factor, carriers, mobility (constant τ) | BoltzTraP2 |
| H Defects | point_defects | defects | `defects.vasp_defects` | charged defects, levels, complexes | – |
| H Defects | migration_barrier | migration | `defects.vasp_migration` | CI-NEB vacancy migration barriers | – |
| I Magnetic | magnetism | magnetic | `correlated.vasp_magnetic` | NM/FM/AFM energies, moments, ground state, J₁ | – |
| I Magnetic | magnetic_anisotropy | magnetic_anisotropy | `correlated.vasp_magnetic_anisotropy` | energies along [001], [100], [110], [111], MAE | `vasp_ncl` |
| J Advanced | dft_u | hubbard | `correlated.vasp_hubbard` | DFT+U against U = 0: gaps and moments | – |
| – | surfaces | surface | `basic.vasp_surface` | surface energy, work function, adsorption | – |

The formation energy, surfaces, quasi-harmonic and thermal-conductivity engines use the program-independent
analyses of `adapters/property_kit.py`, the same as the Quantum ESPRESSO, FHI-aims and LAMMPS engines. The defect and
NEB analysis is the ABINIT engine's (`abinit.defects`), the infrared and MD analyses are the CP2K engine's. A missing
requirement fails only its own stage, and the error names the missing program, file or package.

### Notes on the methods

- **Free atoms and molecules** (cohesive energies, references) sit in a periodic box `reference_box` Å wide, slightly
  orthorhombic to break the symmetry, at the Γ point without symmetry. Atoms keep their Hund's-rule moment
  (`NUPDOWN`), and O₂ is a triplet.
- **Work function**: one slab run with `LVHAR`. The vacuum level is the planar-averaged electrostatic potential (LOCPOT)
  in the middle of the vacuum gap, on both sides of the slab. Asymmetric slabs and adsorbates use the dipole correction
  (`LDIPOL`, `IDIPOL = 3`).
- **Infrared and Raman** (`raman_ir`): one linear-response run in the primitive cell (`IBRION = 8`, `LEPSILON`) gives
  the Γ force constants (the Hessian of vasprun.xml), the Born charges and ε∞. The acoustic sum rule and charge
  neutrality are imposed. Raman activities (`dfpt_raman`) come from ε∞ of cells displaced by ±`phonon_displacement`
  along each optical mode (2 × (3N − 3) LEPSILON runs).
- **Spin-orbit bands**: a scalar-relativistic SCF, then two band paths from its CHGCAR (`ICHARG = 11`), without and
  with spin-orbit coupling (`LSORBIT`, `vasp_ncl`, twice the bands), so both gaps share one density.
- **Magnetic anisotropy**: the magnetic force theorem. A collinear SCF, then one non-self-consistent spin-orbit run per
  direction (`SAXIS`, moments along the axis); the MAE is the spread of the energies.
- **GW**: three runs sharing WAVECAR: SCF, exact diagonalization with `gw_nbands_factor` × the occupied bands and
  `LOPTICS`, then `ALGO = EVGW0` with `NELMGW = 1` (G₀W₀). The quasiparticle energies come from the last QP table of
  OUTCAR.
- **BSE**: the GW runs, then `ALGO = BSE` (Tamm-Dancoff) with `bse_nbands_occupied` and `bse_nbands_empty` bands. The
  exciton binding is the shift of the first peak against the RPA spectrum shifted by the GW gap correction.
- **Molecular dynamics**: a supercell at least `md_min_length` wide. NVT uses the Nosé-Hoover thermostat
  (`MDALGO = 2`); NPT_I uses the Parrinello-Rahman barostat with a Langevin thermostat (`MDALGO = 3`, `ISIF = 3`,
  `PSTRESS`) and ENCUT raised by 30 % against Pulay stress; NVE uses `MDALGO = 1` with `ANDERSEN_PROB = 0`.
- **DFT+U**: Dudarev's scheme (`LDAUTYPE = 2`) on the d or f shell of the correlated species, against the same run
  with U = 0.

## What the administrator provides

All of these are site decisions. The platform never guesses them.

1. **VASP executables.** `exec_config.vasp` in `deploy/jfremote/mp_prod.yaml` sets `ATOMATE2_VASP_CMD` (`vasp_std`)
   and `ATOMATE2_VASP_NCL_CMD` (`vasp_ncl`, needed for spin-orbit bands and magnetic anisotropy). The atomate2 stages
   and the engines use the same commands.
2. **POTCARs.** `PMG_VASP_PSP_DIR` with `POT_GGA_PAW_PBE_54`, as for the atomate2 stages.
3. **The platform checkout on the workers.** The engines are Python jobs of this platform, so `exec_config.vasp`
   exports `PYTHONPATH` to the checkout (H3), as for Quantum ESPRESSO and LAMMPS.
4. **Optional programs and packages.** phonopy (QHA, Raman/IR), phono3py (thermal conductivity), BoltzTraP2
   (transport) in the worker environment; the `bader` program on the compute nodes' PATH for Bader charges. Install
   only what the offered properties need.
5. **Load the new catalog entries**, then restart the backend and the Runner:

   ```bash
   python backend/manage.py seed_catalog                 # inserts the new VASP properties; edits are kept
   python backend/manage.py seed_catalog --program vasp --fields parameter_schema,estimation_model,supported_properties
   ```

`scripts/deploy/check_cluster_side.py` reports all of the above, read-only, in its "VASP property engines" section
(the POTCAR check is in "Job settings"). It never starts VASP.

## Check on the cluster before validating

The parsers were written from the VASP manual and pymatgen's test files, not from runs on this cluster. Run each
property once on a known material and compare with the reference before setting it to `validated`:

| What | Check with |
|---|---|
| Header of OUTCAR's `QP shifts <psi_nk\|` table (the KS and QP energy columns are found by name) for your VASP version | Si: G₀W₀@PBE gap ≈ 1.1–1.2 eV |
| BSE file names copied between steps (`WAVECAR`, `WAVEDER`, `W*.tmp`, `WFULL*.tmp`) and the BSE dielectric function in vasprun.xml | Si or LiF: exciton peak below the QP gap |
| Sign and units of the vasprun.xml Hessian (`IBRION = 8`; mass-weighted, negative) | Si: Γ optical mode ≈ 15.5 THz (517 cm⁻¹); GaAs: Born charge ≈ 2.1 |
| `p[elc]` and `p[ion]` lines of `LCALCPOL` in OUTCAR (e·Å) | polarization of tetragonal BaTiO₃ against the cubic reference |
| LOCPOT with `LVHAR` as the vacuum level | Al(111): work function ≈ 4.2 eV with PBE |
| CHGCAR/ELFCAR/AECCAR handling and Bader (with `bader` installed) | Si: ∫ρ = 8 electrons per cell; NaCl: Na charge ≈ +0.85 |
| Kinetic energy and `total` per MD step in vasprun.xml | NVE drift of Si at 300 K |
| `vasp_ncl` runs from a collinear CHGCAR (`ICHARG = 11`) | GaAs: split-off gap at Γ ≈ 0.34 eV; bcc Fe: MAE of a few µeV/atom |

## Scientific scope and limitations

- **PAW with plane waves.** Converge ENCUT and KSPACING for the quantity reported; the quick profile is for screening.
- **Phonons and QHA.** No LO-TO correction in the dispersion; `raman_ir` and `dielectric` give the Born charges and ε∞.
- **Linear response and polarization.** These need an insulator; the engines stop if the ground state is metallic.
- **GW and BSE.** One-shot G₀W₀@PBE on the SCF mesh; quasiparticle bands along a path are not interpolated. BSE uses
  the Tamm-Dancoff approximation with the bands chosen in the request.
- **Magnetic anisotropy.** The force theorem needs a dense k-mesh; MAEs of cubic metals are µeV and need checking for
  convergence.
- **DFT+U.** One U (and J) applies to all d or f species. Energies with different U cannot be compared.
- **Defects.** Charged-defect corrections assume an isotropic dielectric constant and a point charge. The migration NEB
  runs in a neutral cell.
- **Transport.** The relaxation time τ is constant, and the run is non-spin-polarized.

## Cost

The adapter (`vasp/adapter.py`) estimates core-hours per stage as one SCF of the stage's cell (the supercell for
MD, defects, migration and thermal conductivity), scaled by the number of VASP calculations the engine performs
(`calculations_per_stage`):

- **Raman/IR:** 3N for the Hessian, 3 for LEPSILON, and 2 × (3N − 3) LEPSILON runs for Raman.
- **QHA:** phonopy's displacements at each volume, plus the relaxations.
- **Thermal conductivity:** about 60 displaced supercells per inequivalent atom.
- **MD:** about 0.3 SCF per step.
- **Spin-orbit runs:** 4 SCFs each.
- **GW / BSE:** about 40 / 60 SCFs.

These numbers are uncalibrated starting points. Tune `stage_core_hours` from `sacct` data after validation.

## Tests

`tests/backend/test_vasp_properties.py` renders INCAR, POSCAR and KPOINTS for every run and runs the ground states
and relaxations with ASE's EMT potential in place of VASP. The Raman/IR engine is checked with an EMT Hessian of B2
NiAl, the parsers on pymatgen-written CHGCAR/LOCPOT/ELFCAR files and on hand-written OUTCAR excerpts (stress, Berry
phase, QP table). These tests check the inputs, the numerics and the result documents, not VASP itself.
