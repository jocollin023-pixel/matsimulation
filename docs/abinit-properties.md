# ABINIT property engines

The ABINIT program computes material properties with **property engines**: Python jobs
(`backend/engines/workflow/adapters/abinit/`) that run `abinit`, and where needed `mrgddb`, `anaddb` and
`optic`, directly on the compute node. They read every result file (GSR, DEN, VHA, FATBANDS, DDB, PHBST,
PHDOS, OPTIC, SIGRES, MDF, HIST) with **abipy**. Relaxation, static, band structure and DOS use atomate2's
ABINIT makers. Each engine starts from the relaxed structure and is one jobflow job. Every property starts
as `testing` in the catalog; validate it on the cluster before setting it to `validated`.

Inputs are built with abipy's factories (`scf_input`, `ebands_input`, `g0w0_with_ppmodel_inputs`,
`bse_with_mdf_inputs`) from the method's PseudoDojo table, with netCDF output (`iomode 3`).

## Properties

| Group | Catalog property | Stage | Engine | Results | Needs |
|---|---|---|---|---|---|
| A Structural | relaxation | relax | atomate2 `RelaxMaker` | structure, convergence, geometry | – |
| A Structural | eos | eos | `mechanics.abinit_eos` | E(V), P(V), H = E + PV, V₀, B₀, B₀′, equilibrium structure | – |
| A Structural | formation_energy | energetics | `energetics.abinit_energetics` | total, cohesive and formation energy, pressure | – |
| B Electronic | static, band_structure, dos | static, nscf_line, nscf_uniform | atomate2 makers | energy, bands, gaps, effective masses, DOS | – |
| B Electronic | pdos | pdos | `electronic.abinit_pdos` | element- and l-projected DOS (prtdos 3, FATBANDS), charges in atomic spheres | – |
| B Electronic | charge_density | charge | `electronic.abinit_charge` | density, spin density, Hartree, local and Kohn-Sham potentials, ELF (cube files, planar averages) | – |
| C Mechanical | elastic | elastic | `mechanics.abinit_elastic` | Cij (stress-strain, relaxed ions), K, G, E, ν, anisotropy, Born stability | – |
| C Mechanical | dielectric | dielectric | `dfpt.abinit_dielectric` | DFPT strain response: relaxed-ion elastic tensor | – |
| D Phonons | phonons | phonons | `dfpt.abinit_phonons` | DFPT dispersion and DOS (anaddb), Γ modes, LO-TO splitting, stability, ZPE | – |
| E Thermodynamic | phonons | phonons | `dfpt.abinit_phonons` | harmonic F, S, Cv, U(T) | – |
| E Thermodynamic | thermal_expansion | qha | `dfpt.abinit_qha` | quasi-harmonic G, H, S, V(T), α, B(T), Cv, Cp (abipy QHA) | – |
| F Optical | optics | optics | `optics.abinit_optics` | independent-particle ε₁, ε₂ (DDK + optic), n, k, R, α, σ₁, EELS, transitions | `optic` |
| G Electrical | dielectric | dielectric | `dfpt.abinit_dielectric` | ε∞, ε₀, Born charges, piezoelectric tensor, IR intensities | `mrgddb`, `anaddb` |
| G Electrical | polarization | polarization | `dfpt.abinit_polarization` | Berry-phase polarization and its quantum | – |
| G Electrical | transport | transport | `optics.abinit_transport` | σ, S, κₑ, power factor, carriers, mobility (constant τ) | BoltzTraP2 |
| H Defects | point_defects | defects | `defects.abinit_defects` | see "Defects" below | – |
| H Defects | migration_barrier | migration | `defects.abinit_migration` | CI-NEB vacancy migration barriers | – |
| I Magnetic | magnetism | magnetic | `magnetism.abinit_magnetic` | NM/FM/AFM energies, moments, ground state, J₁, spin density | – |
| I Magnetic | magnetic_anisotropy | magnetic_anisotropy | `magnetism.abinit_magnetic_anisotropy` | MAE, easy and hard axes | `fr_pseudos` |
| I Magnetic | spin_orbit_bands | soc_bands | `magnetism.abinit_soc_bands` | spinor bands, SOC gap change | `fr_pseudos` |
| J Advanced | gw | gw | `excited.abinit_gw` | G₀W₀ quasiparticle gap, corrections, Z, band-edge shifts, QP bands | – |
| J Advanced | bse | bse | `excited.abinit_bse` | excitonic ε(ω), first exciton peak, exciton binding estimate | – |
| J Advanced | dft_u | hubbard | `hubbard.abinit_hubbard` | DFT+U against U = 0: gaps, band edges, moments | `paw_pseudos` |
| – | surfaces | surface | `surfaces.abinit_surface` | surface energy, work function, adsorption | – |

The engines' module docstrings give the methods in detail. A missing requirement fails only its own stage,
and the error names the missing program, package or setting. The catalog records requirements in each
property's `requires` field.

### Defects (group H)

`abinit_defects` builds a supercell at least `defect_min_length` wide and generates:

- vacancies on every inequivalent site
- self-interstitials in the largest empty spaces
- with a dopant: substitutions, dopant interstitials and dopant-vacancy pairs

Every cell is relaxed at fixed lattice and spin-polarized.

- **Charged defects.** These are computed for insulating hosts (gap > 0.05 eV) in the charge states −q … +q
  (`defect_charges`). The formation energy is E_f(q, E_F) = E(q) − E(host) − Σnμ + q(E_VBM + ΔV + E_F) + E_corr.
  - E_corr is the point-charge image correction −q²E_Madelung/ε, with ε = `defect_dielectric`.
  - ΔV is the alignment of the planar-averaged Hartree potentials far from the defect.
- **Levels.** The engine reports:
  - thermodynamic transition levels ε(q/q′)
  - the lowest formation energy against E_F across the gap
  - vertical (optical) levels, computed as q′ at the relaxed geometry of q, with the Franck-Condon shift
  - Kohn-Sham defect levels relative to the host VBM
- **Other results.** The engine also reports:
  - magnetic moments of the defect cells
  - the density difference ρ(defect) − ρ(host) of neutral defects (cube files)
  - binding energies of dopant-vacancy pairs, E_b = E_f(A) + E_f(B) − E_f(AB)
- **Chemical potentials.** They are the elemental reference phases (element-rich limit).

### Not implemented: TDDFT and DMFT

- **TDDFT.** ABINIT's linear-response TDDFT (Casida, `iscf -1`) is restricted to isolated systems: one
  molecule or cluster in a large box, at Γ, with an LDA kernel. It does not apply to the periodic crystals
  this platform calculates. For optical excitations of solids the platform offers the independent-particle
  spectrum (optics) and the Bethe-Salpeter equation (bse), which includes the excitonic effects that
  adiabatic TDDFT kernels miss in solids.
- **DMFT.** ABINIT's DFT+DMFT needs several things that cannot be automated safely:
  - an external impurity solver (TRIQS/CT-HYB, or ABINIT's own CT-QMC build)
  - a careful choice of the correlated orbitals and projections
  - temperature, U and J
  - many charge self-consistency iterations, whose analytic continuation of the Green's function
    (maximum entropy) needs expert judgement

  DFT+U (dft_u) is the static, automated approximation that is offered. DMFT stays an expert workflow, run
  by hand outside the platform.

## What the administrator provides

All of these are site decisions. The platform never guesses them.

1. **ABINIT and abipy in the worker environment.** `abinit`, `mrgddb`, `anaddb` and `optic` come from one
   ABINIT build with netCDF support:
   - The atomate2 settings give `ABINIT_CMD`, `ABINIT_MRGDDB_CMD`, `ABINIT_ANADDB_CMD` and
     `ABINIT_MPIRUN_CMD` (for example `srun`).
   - `optic` is found next to `abinit`, or through `ABINIT_OPTIC_CMD` in the environment.
   - Without `ABINIT_MPIRUN_CMD` the engines run ABINIT serially.
2. **PseudoDojo tables.** Install the tables the methods use (`abips.py install ONCVPSP-PBE-SR-PDv0.4`, and
   the PBEsol table).
3. **Optional per-method tables.** Set these in a method's `program_settings` on the Catalog admin page,
   as a PseudoDojo table name or a list of files:
   - `fr_pseudos`: fully relativistic norm-conserving pseudopotentials, needed for magnetic anisotropy and
     spin-orbit bands.
   - `paw_pseudos`: PAW datasets (for example JTH), needed for DFT+U.
4. **Optional Python packages.** BoltzTraP2 is needed for transport, and only if transport is offered.
5. **Load the new catalog entries**, then restart the backend and the Runner:

   ```bash
   python backend/manage.py seed_catalog                 # inserts the new ABINIT properties; edits are kept
   python backend/manage.py seed_catalog --program abinit --fields parameter_schema,estimation_model
   ```

`scripts/deploy/check_cluster_side.py` reports all of the above, read-only, in its "ABINIT property
engines" section.

## Scientific scope and limitations

- **Cost.** GW, BSE, DFPT (phonons, dielectric, QHA) and charged defects are the most expensive engines.
  The plan shows the estimate before submission. Start with the quick profile on a small cell.
- **GW.** The calculation is one-shot G₀W₀ with a plasmon-pole model starting from GGA, so it is not
  self-consistent. Converge `gw_nband_factor` and `gw_ecuteps` before trusting absolute gaps.
- **BSE.** The model dielectric function needs ε∞ (`bse_epsinf`, from the dielectric property), and a
  scissor (`bse_scissor`) opens the gap to the quasiparticle gap (from the gw property). The exciton
  binding is an estimate: the red shift of the first absorption peak, limited by the k-mesh and the
  broadening.
- **DFT+U.** One U (and J) applies to all d or f species. Energies with different U cannot be compared
  with each other.
- **Optics.** The spectrum is interband only, independent particles, with no local fields or Drude term.
- **Defects.** Charged-defect corrections assume an isotropic dielectric constant and a point charge,
  using a Makov-Payne-type correction rather than the full Freysoldt scheme. Use a large supercell.
- **Migration.** The vacancy mechanism hops to the nearest neighbour, with at most two inequivalent sites.
  The NEB runs in a neutral cell.
- **Transport.** The relaxation time τ is constant, so electron-phonon scattering is not computed.
- **Magnetism.** Collinear orderings are tried within a doubled cell. J₁ comes from energy mapping.

## Cost

The adapter (`abinit/adapter.py`) estimates core-hours per stage as one SCF of the stage's cell, scaled
by the number of ABINIT calculations the engine performs (`calculations_per_stage`):

- DFPT counts the irreducible q-points and perturbations.
- Defects count every defect and charge state.
- GW and BSE apply factors relative to one SCF.

These numbers are uncalibrated starting points. Tune `stage_core_hours` from `sacct` data after
validation.

## Tests

`tests/backend/test_abinit_properties.py` builds every input with abipy from real pseudopotential files.
It runs the ground states and relaxations with ASE's EMT potential in place of ABINIT. File
post-processing uses abipy's own reference outputs (Ni GSR/DEN/FATBANDS, AlAs DDB/PHBST, GaAs OPTIC,
Si QHA, Si SIGRES, Si MDF), read through the engines' abipy readers. These tests check the inputs, the
numerics and the result documents, not ABINIT itself. Run each property on the cluster on a known
material before validating it.
