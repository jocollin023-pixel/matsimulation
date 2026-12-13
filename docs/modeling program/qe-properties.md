# Quantum ESPRESSO property engines

The QE program computes material properties with **property engines**: Python jobs
(`backend/engines/workflow/adapters/qe/`) that run pw.x through QEpy, sometimes QE's
post-processing programs, and sometimes phonopy, phono3py or BoltzTraP2. One catalog property maps
to one or more stages, and each stage is one jobflow job. Stages share the relaxed structure. Every
property starts as `testing` in the catalog. Validate it on the cluster before setting it to `validated`.

## Properties

| Catalog property | Stages | Engine | Results | Needs (besides QEpy) |
|---|---|---|---|---|
| relaxation | relax | `jobs.qe_relax` | structure, convergence, geometry (bonds, angles, coordination) | – |
| static | static | `jobs.qe_scf` | energy, forces, stress, moments (spin-polarized) | – |
| band_structure | static, nscf_line | `jobs.qe_nscf_bands` | bands; VBM/CBM, direct and indirect gaps, effective masses, band widths | – |
| dos | static, nscf_uniform | `jobs.qe_nscf_dos` | total DOS, states at E_F | – |
| pdos | + pdos | `electronic.qe_pdos` | atom- and orbital-projected DOS, Löwdin charges | projwfc.x |
| charge_density | static, charge | `electronic.qe_charge` | density, density difference, potential, ELF, spin density (cube + planar averages), charge transfer | pp.x, projwfc.x |
| eos | eos | `mechanics.qe_eos` | E(V), P(V), V0, B0, B0′, equilibrium structure | – |
| elastic | elastic | `mechanics.qe_elastic` | Cij, K, G, E, ν, anisotropy, Born stability | – |
| formation_energy | static, energetics | `energetics.qe_energetics` | total, cohesive, formation energy, pressure | – |
| magnetism | magnetic | `magnetism.qe_magnetic` | NM/FM/AFM energies, ground state, moments | – |
| magnetic_anisotropy | magnetic_anisotropy | `magnetism.qe_magnetic_anisotropy` | MAE, easy/hard axis | fully relativistic pseudopotentials |
| phonons | phonons | `phonons.qe_phonons` | dispersion, DOS, Γ modes, dynamical stability, Cv, S, F | phonopy |
| thermal_expansion | qha | `phonons.qe_qha` | G(T), V(T), α(T), B(T), Cp(T) | phonopy |
| thermal_conductivity | thermal_conductivity | `phonons.qe_thermal_conductivity` | κ_L(T) | phono3py |
| optics | optics | `optics.qe_optics` | ε₁, ε₂, n, k, R, α, σ₁, onset, transitions | epsilon.x, norm-conserving pseudopotentials |
| raman_ir | dfpt | `dfpt.qe_dfpt` | Γ frequencies, IR intensities, Raman activities, ε∞, Born charges | ph.x, dynmat.x (Raman: norm-conserving) |
| point_defects | defects | `defects.qe_defects` | vacancy, interstitial, substitution formation energies | – |
| migration_barrier | migration | `defects.qe_migration` | CI-NEB vacancy migration barriers | – |
| surfaces | surface | `surfaces.qe_surface` | surface energy, work function, adsorption energies | pp.x (work function) |
| transport | static, nscf_uniform, transport | `transport.qe_transport` | σ, S, κₑ, S²σ, carrier concentration, mobility | BoltzTraP2 |

A missing requirement fails only its own stage, and the error names the missing program, package or setting.
Other stages of the same calculation still finish. The catalog records the requirements in each property's
`requires` field.

## What the administrator provides

All of these are site decisions. The platform never guesses them.

1. **QEpy and pseudopotentials**: see [HPC-environment.md](../../HPC-environment.md), "Quantum ESPRESSO".
   `QE_PSEUDO_DIR` holds one folder per family.
2. **QE post-processing programs** from the same QE build that QEpy was compiled from. Either set
   `QE_BIN_DIR` to its `bin` directory in `exec_config.qe`, or put them on `PATH`. `QE_MPI_COMMAND`
   (for example `srun`) runs the parallel programs under MPI. Without it they run serially.
3. **Optional pseudopotential families** in a method's `program_settings` (Catalog admin page):
   - `fr_pseudo_family`: fully relativistic library, needed for magnetic anisotropy.
   - `nc_pseudo_family`: norm-conserving library, needed for optics (epsilon.x) and Raman.
4. **Optional Python packages** in the worker environment, only for the properties you offer:
   `phono3py` (thermal conductivity) and `BoltzTraP2` (transport). `phonopy` is already in
   `requirements/worker.txt`.
5. Load the new catalog entries, then restart the backend and the Runner:

   ```bash
   python backend/manage.py seed_catalog                 # inserts the new QE properties; edits are kept
   python backend/manage.py seed_catalog --program qe --fields parameter_schema,estimation_model
   ```

   The second command refreshes only the QE program's parameter list and cost model, which contain the
   new parameters. Everything else an administrator changed (enabled, exec_config, pricing, validation
   status, method settings) is kept. Avoid `--update` here: it overwrites whole documents of every program.

`scripts/deploy/check_cluster_side.py` reports all of the above, read-only, in its "Quantum ESPRESSO
property engines" section.

## Scientific scope and limitations

- **Defects** are neutral. Chemical potentials are those of the elemental reference phases (element-rich
  limit). Charged defects need finite-size corrections and are not computed.
- **Migration** uses the vacancy mechanism with a nearest-neighbour hop, at most two inequivalent sites.
  Each NEB force evaluation is a fresh pw.x run, because QEpy holds one instance per process.
- **Surfaces**: one facet per calculation, from a fixed list. Symmetric, non-polar terminations are
  preferred, and a warning appears otherwise. No dipole correction is applied, so use enough vacuum for
  one-sided adsorbates.
- **Optics**: independent-particle approximation, without local-field or excitonic effects. Not
  spin-polarized.
- **Raman and IR**: insulators only (ph.x `epsil`). Raman only with norm-conserving pseudopotentials.
- **Thermal**: harmonic and quasi-harmonic at zero pressure. κ_L uses the relaxation-time approximation.
- **Transport**: constant relaxation time τ (a user parameter). Electron-phonon scattering (EPW) is not
  implemented: σ, κₑ and the mobility scale with τ, while S does not.
- **Magnetism**: collinear orderings within a doubled cell. Non-collinear and long-period orderings are not
  searched.

## Cost

The adapter (`qe/adapter.py`) estimates core-hours per stage as one SCF of the stage's cell, scaled by
the number of pw.x runs the engine performs (`calculations_per_stage`). Supercell stages (phonons, QHA,
κ_L, defects, migration) use the supercell size, and surfaces use about 4x the bulk cell. These numbers
are uncalibrated starting points. Tune `stage_core_hours` from `sacct` data after validation.

## Tests

`tests/backend/test_qe_properties.py` runs every engine with ASE's EMT potential in place of pw.x
(Cu, Au, O). Fake outputs stand in for projwfc.x, pp.x, epsilon.x, ph.x and dynmat.x. These tests
check the numerics, input files, parsers and result documents. They do not check pw.x itself, so run
each property on the cluster on a known material before validating it.
