# LAMMPS property engines

LAMMPS computes material properties with classical interatomic potentials. Every LAMMPS stage is a **property
engine**: a Python job (`backend/engines/workflow/adapters/lammps/`) that runs LAMMPS on the compute node and reads
`log.lammps` and the dump files LAMMPS writes. No stage uses atomate2's LAMMPS flows.

Each stage starts from the relaxed structure and is one jobflow job. Every property starts as `testing` in the
catalog; validate it on the cluster before setting it to `validated`.

The engines write the data file and the input script themselves (`lammps/engine.py`):

- The structure becomes a triclinic box in LAMMPS' orientation (ASE's `write_lammps_data`). Results (positions,
  forces, stress, cells) are rotated back to the structure's own frame.
- Units are LAMMPS `metal` units (eV, Å, ps, bar). Stresses use the physical sign (positive = tensile), like the other
  programs.
- Only the commands written by the engine reach the input. A method contributes its pair style, potential file and
  element list; users cannot add commands.

## Methods

A method is a potential: its `pair_style`, its file and the elements it covers (`program_settings`). The default
methods use potential files distributed in the `potentials/` directory of LAMMPS:

| Method | Pair style | File | Elements |
|---|---|---|---|
| eam_al_mishin | eam/alloy | Al99.eam.alloy | Al |
| eam_cu_foiles | eam | Cu_u3.eam | Cu |
| eam_ni_foiles | eam | Ni_u3.eam | Ni |
| eam_nialh | eam/alloy | NiAlH_jea.eam.alloy | Ni, Al, H |
| fs_fe_mendelev | eam/fs | Fe_mm.eam.fs | Fe |
| sw_si | sw | Si.sw | Si |
| tersoff_si | tersoff | Si.tersoff | Si |
| tersoff_sic | tersoff | SiC.tersoff | Si, C |
| tersoff_gan | tersoff | GaN.tersoff | Ga, N |

- The supported pair styles are `eam`, `eam/alloy`, `eam/fs`, `tersoff` and `sw`.
- The potential file name must be a plain file name; LAMMPS finds it in `LAMMPS_POTENTIALS`.
- An administrator can add a method for any other file of these styles in **Admin > Catalog**, with the same three
  settings.
- A request is refused when the potential does not cover every element of the structure (or the dopant of a defect
  study). An `eam` (funcfl) file describes one element only.

## Properties

| Group | Catalog property | Stage | Engine | Results | Needs |
|---|---|---|---|---|---|
| A Structural | relaxation | relax | `basic.lammps_relax` | structure, energy, convergence | – |
| A Structural | static | static | `basic.lammps_static` | energy, forces, stress | – |
| A Structural | eos | eos | `basic.lammps_eos` | E(V), four EOS fits, B₀, H(P) | – |
| A Structural | formation_energy | energetics | `basic.lammps_energetics` | total, cohesive and formation energy | – |
| C Mechanical | elastic | elastic | `basic.lammps_elastic` | Cij (relaxed ions), moduli, Born stability | – |
| D Phonons | phonons | phonons | `basic.lammps_phonons` | dispersion, DOS, thermodynamics | phonopy |
| E Thermodynamic | thermal_expansion | qha | `basic.lammps_qha` | quasi-harmonic G, V(T), α, B(T), Cp | phonopy |
| E Thermodynamic | thermal_conductivity | thermal_conductivity | `dynamics.lammps_thermal_conductivity` | lattice κ (Green-Kubo at one T, or κ(T) from the phonon BTE) | phono3py for `bte` |
| E Thermodynamic | molecular_dynamics | md | `dynamics.lammps_md` | T and E traces, g(r), coordination, MSD, diffusion | – |
| H Defects | point_defects | defects | `defects.lammps_defects` | neutral defects, complexes, binding energies | – |
| H Defects | migration_barrier | migration | `defects.lammps_migration` | CI-NEB vacancy migration barriers | – |
| – | surfaces | surface | `basic.lammps_surface` | relaxed and unrelaxed surface energy | – |

The structural, mechanical, phonon, quasi-harmonic, formation-energy and surface engines run through
`adapters/property_kit.py`; the fits and documents, including the molecular-dynamics (`analysis/dynamics.py`) and
defect and NEB analyses (`analysis/defects.py`), come from the program-independent package `adapters/analysis/`, the
same as for the DFT engines. A missing requirement fails only its own stage, and the error names the missing
program, file or package.

### Notes on the methods

- **Relaxation:** three `fix box/relax tri` cycles followed by a conjugate-gradient minimization at fixed cell, with
  `min_modify norm max` so `relax_fmax` bounds every force component. Fixed-cell relaxations (EOS volumes, strained
  cells, defects, slabs) skip the box cycles.
- **Free atoms and molecules** (cohesive energies, references) sit in a periodic box 30 Å wide, far beyond any
  potential's cutoff. Reference crystals are ASE's standard structures, relaxed with the same potential.
- **Molecular dynamics:**
  - The run uses a supercell at least `md_min_length` wide, with Gaussian initial velocities and zero total linear
    and angular momentum.
  - NVT uses a Nosé-Hoover thermostat with 100-step damping. NPT is Nosé-Hoover and isotropic at `md_pressure`, with
    1000-step barostat damping. NVE has no thermostat.
  - The thermo log is written every 10 steps, and unwrapped positions every `md_dump_every` steps.
- **Thermal conductivity (`kappa_method`):**
  - `green_kubo`:
    1. 20 000 NVT steps, then `gk_steps` NVE steps in a supercell at least `gk_min_length` wide.
    2. The heat flux is computed with `compute heat/flux` from per-atom energies and `centroid/stress/atom` (the
       correct form for many-body potentials) and sampled every `gk_sample` steps.
    3. κ_αα = 1/(V k_B T²) ∫ ⟨J_α(0) J_α(t)⟩ dt, from the FFT autocorrelation and the running integral up to
       `gk_correlation_ps`. κ is the mean of the second half of the integral (the plateau).
    4. The document keeps the running integrals and warns when there is no clear plateau.
  - `bte`: the phonon Boltzmann equation in the relaxation-time approximation (phono3py), with second- and
    third-order force constants from LAMMPS forces. This is the same method as the Quantum ESPRESSO engine, and gives
    κ(T) from 100 K to `thermal_t_max`.
- **Defects:** interatomic potentials have no electrons, so every defect is neutral. There are no charge states,
  defect levels, image corrections or density differences.

### Not available with LAMMPS

- **Electronic properties** (band structure, DOS, charge density, optics, dielectric response, polarization,
  magnetism, electronic transport, GW/BSE, DFT+U): potentials have no electrons. Use a DFT program.
- **Charged defects:** use a DFT program.
- **Work functions:** reported as unavailable by the surface engine.
- **Reactive and charge-equilibration potentials** (ReaxFF, COMB, `qeq`) and **machine-learned potentials** (SNAP,
  PACE, MLIAP): not offered. They need extra input commands and LAMMPS packages that the engines do not write. The
  ML force fields program covers universal ML potentials.

## What the administrator provides

All of these are site decisions. The platform never guesses them (worksheet rows P13 and P14 in
`docs/project overview/deployment-variables.md`).

1. **LAMMPS in the worker environment.**
   - Add `exec_config.lammps` to the jobflow-remote project file (`deploy/jfremote/mp_prod.yaml`): the modules, the
     executable `ATOMATE2_LAMMPS_CMD` (for example `lmp`) and the MPI launcher `ATOMATE2_LAMMPS_MPICMD` (for
     example `srun`).
   - The engines start `<MPICMD> <CMD> -in in.lammps -log log.lammps -screen none` in a sub-directory per
     calculation.
   - The build needs the MANYBODY package (EAM, Tersoff, SW) and `compute heat/flux` with `centroid/stress/atom`
     support (any LAMMPS from 2020 on).
2. **Potentials directory.** Export `LAMMPS_POTENTIALS` in `exec_config.lammps` as the `potentials/` directory of
   the installation, or any directory holding the files of the offered methods. Disable the methods whose files are
   missing.
3. **Platform checkout on the workers.** The engines are Python jobs of this platform, so `PYTHONPATH` must reach
   the checkout, as for Quantum ESPRESSO.
4. **Python packages.** Install phonopy (phonons, quasi-harmonic). Install phono3py only if `kappa_method = bte` is
   offered.
5. **Load the new catalog entries**, then restart the backend and the Runner:

   ```bash
   python backend/manage.py seed_catalog                 # inserts LAMMPS, its properties and methods; edits are kept
   ```

   In **Admin > Catalog > LAMMPS**, set **jobflow-remote exec_config** to `lammps`.

`scripts/deploy/check_cluster_side.py` reports all of the above, read-only, in its "LAMMPS property engines" section:
the executable, the MPI launcher, `LAMMPS_POTENTIALS` and the files of the default methods, and the Python packages.
It never starts LAMMPS. `scripts/deploy/check_head_node.py` checks that `exec_config.lammps` exports the command and
the potentials directory.

## Check on the cluster before validating

The input and output formats were implemented from the LAMMPS manual, not from runs on this cluster. Run each
property once on a known material and compare it with the reference before setting it to `validated`:

| What | Check with |
|---|---|
| Thermo table parsing (`Step …` header lines, `econserve` keyword) and `write_dump` columns | relaxation of Al (Al99.eam.alloy): a = 4.05 Å, E_coh = 3.36 eV/atom |
| Rotation of skewed cells (primitive fcc, hexagonal) and `box/relax tri` cell read-back | relaxation of the primitive Al cell gives the same a as the cubic cell |
| Large tilt factors (LAMMPS before 22 Dec 2022 stops with "Triclinic box skew is too large") | relaxation of a hexagonal cell (GaN, tersoff_gan) |
| Elastic constants | Al (Mishin): C11 ≈ 114, C12 ≈ 62, C44 ≈ 32 GPa |
| Vacancy formation and migration | Al (Mishin): E_f ≈ 0.68 eV, E_m ≈ 0.65 eV |
| `heatflux.dat` columns of `fix ave/time` and the Green-Kubo units | Si (Stillinger-Weber) at 300 K: about 200–250 W/mK in large cells, which converges slowly; compare with the `bte` value |
| MD trajectory (`xu yu zu` dump) and NPT cell | NVE drift and the NPT volume of Al at 300 K |

## Scientific scope and limitations

- **The potential is the method.** Results are only as good as the potential's description of every phase and
  configuration involved: defects, surfaces, high temperature and formation energies against other phases.
- **Green-Kubo** is classical (no quantum statistics) and valid well above the Debye temperature. It converges
  slowly with run length and cell size; check the running integral. The BTE uses phonon quantum statistics but only
  three-phonon scattering.
- **Phonons and QHA** have no LO-TO splitting (no charges).
- **Defects** are neutral, at fixed lattice, with element-rich chemical potentials from the same potential.

## Cost

The adapter (`lammps/adapter.py`) counts the force evaluations of every stage: `minimize_steps` per minimization,
one per finite displacement, and the requested MD or Green-Kubo steps. It multiplies by the atoms of the cell and
by `atom_step_seconds` (2 µs per atom per step for EAM on one core, scaled by the potential's `cost_factor`), then
adds `stage_core_hours` as a fixed overhead per stage.

- Molecular dynamics and Green-Kubo stages use the whole allocation (LAMMPS with MPI). Every other stage runs as one
  process.
- These numbers are uncalibrated starting points. Tune `atom_step_seconds` and `stage_core_hours` from `sacct` data
  after validation.

## Tests

`tests/backend/test_lammps_properties.py` covers the engines without LAMMPS:

- **Inputs:** it writes the data file and input script for every run.
- **Single points and minimizations:** these run with ASE's EMT potential in place of LAMMPS, so the shared
  numerics (EOS, elastic, phonons, QHA, references, defects, NEB) run for real.
- **Log and dump parsing:** tested on hand-written files of a skewed cell, including the rotation of positions,
  forces and stress.
- **Dynamics:** the test writes the log, trajectory and heat-flux files in LAMMPS' formats. The Green-Kubo tests use
  an Ornstein-Uhlenbeck heat flux with a known integral, so they check the κ formula and its units.

These tests check the inputs, the numerics and the result documents, not LAMMPS itself.
