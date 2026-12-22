# DFT basics for platform users

This page explains the physics behind the choices on the Submit page: what density functional theory (DFT)
computes, what the main input parameters control, how to converge them, and how the programs differ. It is a
practical summary, not a textbook. The references at the end go deeper.

## 1. What DFT computes

A solid is a many-body quantum system of nuclei and electrons. In the Born–Oppenheimer approximation the nuclei
are fixed, and the task is the electronic ground state for given atomic positions.

**Hohenberg–Kohn theorems.** The ground-state energy is a functional of the electron density n(**r**) alone,
and the true density minimizes it.

**Kohn–Sham equations.** The interacting electrons are replaced by non-interacting ones moving in an effective
potential that gives the same density:

    [ −½∇² + v_ext(r) + v_H[n](r) + v_xc[n](r) ] ψ_i(r) = ε_i ψ_i(r),      n(r) = Σ_i f_i |ψ_i(r)|²

- v_ext is the potential of the nuclei (or pseudopotentials).
- v_H is the classical electrostatic (Hartree) potential of the density.
- v_xc is the exchange-correlation potential, the only approximated part.

Because the potential depends on the density, the equations are solved iteratively until the density stops
changing. This is the **self-consistent field (SCF)** loop. Its convergence threshold is `conv_thr`
(QE), `toldfe` (ABINIT), `EPS_SCF` (CP2K) or `EDIFF` (VASP).

What comes out:

- the total energy
- the forces on the atoms and the stress on the cell (derivatives of the energy)
- the Kohn–Sham eigenvalues ε_i, used for band structures and DOS
- the density itself

Almost every property on the platform is built from these quantities, evaluated for one or many structures.

## 2. Exchange-correlation functionals (the *method*)

| Family | Examples | Good for | Known limits |
|---|---|---|---|
| LDA | PZ, PW92 | Simple metals, as a reference | Overbinds: lattice constants about 1–2 % too small |
| GGA | **PBE**, PBEsol | The default for solids. PBEsol gives better lattice constants and phonons. | Band gaps too small (about 30–50 %). Weak van der Waals binding is missing. |
| GGA + dispersion | PBE-D3 | Layered materials, molecules on surfaces, molecular crystals | An empirical correction |
| meta-GGA | SCAN, r²SCAN | Better energetics than GGA at moderate extra cost | Numerically harder |
| Hybrid | PBE0, **HSE06** | Band gaps, defect levels | 10–100× the cost of GGA |
| DFT+U | PBE+U | Localized d/f electrons (transition-metal oxides) | U is a parameter; results depend on it |
| GW / BSE | (ABINIT) | Quasiparticle gaps, optical spectra with excitons | Very expensive; small cells only |

Rule of thumb: relax and screen with PBE or PBEsol. Use HSE06 or GW for band gaps that must be quantitative.
Use DFT+U or hybrids for strongly correlated d/f systems, and add dispersion when layers or molecules are bound
by van der Waals forces.

## 3. Basis sets and pseudopotentials

The Kohn–Sham orbitals are expanded in a basis, and the core electrons are usually replaced by a
pseudopotential.

**Plane waves** (Quantum ESPRESSO, ABINIT, VASP):

- The basis is all plane waves with kinetic energy below the **cutoff**: `ecutwfc` in QE (Ry), `ecut` in ABINIT
  (Ha), `ENCUT` in VASP (eV).
- It is systematic: a higher cutoff always means more accuracy, and costs roughly cutoff^1.5.
- Ultrasoft and PAW pseudopotentials also need a density cutoff: `ecutrho`, typically 8–12 × `ecutwfc` in QE.
- The recommended cutoff depends on the pseudopotential. The SSSP library used for QE publishes tested values
  per element.

**Gaussians plus plane waves** (CP2K, GPW):

- Orbitals are atom-centred Gaussians (basis sets such as DZVP-MOLOPT); the density lives on plane-wave grids.
- `CUTOFF` and `REL_CUTOFF` set those grids.
- It is efficient for large cells and molecules. Basis-set quality (DZVP, TZV2P) matters as well as the cutoff.

**Numeric atom-centred orbitals** (FHI-aims):

- All-electron, with *light*, *intermediate* and *tight* species defaults.
- Accurate for heavy elements and core properties.

**Pseudopotential families.**

- Pseudopotentials must match the functional: PBE pseudopotentials with PBE.
- Norm-conserving pseudopotentials (PseudoDojo, used by ABINIT) need higher cutoffs but are required by some
  response methods (Raman, some optics).
- Ultrasoft and PAW (SSSP, VASP PAW) are softer.
- The platform picks the family through the method you select.

## 4. k-points: sampling the Brillouin zone

In a periodic crystal, integrals over the Brillouin zone are replaced by sums over a mesh of k-points
(Monkhorst–Pack). The platform sets the mesh from a **k-point spacing** Δk (Å⁻¹, 2π included) or a density, so
that cells of different sizes get comparable sampling:

    N_i = max(1, ceil(|b_i| / Δk))         (b_i: reciprocal lattice vectors)

- Smaller spacing means a denser mesh, more accuracy and a higher cost. Cost is roughly linear in the number of
  irreducible k-points.
- **Insulators and semiconductors** converge quickly: 0.25–0.3 Å⁻¹ is often enough.
- **Metals** need denser meshes (0.15–0.2 Å⁻¹) and smearing, because the Fermi surface cuts through bands.
- Large supercells need few k-points. A cell more than 20 Å across can often use the Γ point alone.
- A **DOS** needs a denser uniform mesh than the SCF (`dos_kspacing`).
- **Band structures** use a path through the high-symmetry points instead of a mesh (`band_line_density`
  points per Å⁻¹).

## 5. Occupations and smearing

Metals have partially filled bands. A small fictitious electronic temperature (**smearing**) makes the SCF
converge and the k-sums smooth.

- Methods: Gaussian, Marzari–Vanderbilt ("cold", `mv`), Methfessel–Paxton for metals, Fermi–Dirac.
- Width: `degauss` (Ry, QE), `tsmear` (Ha, ABINIT), `SIGMA` (eV, VASP). Typical values are 0.005–0.02 Ry.
- Too large a width distorts energies and forces; too small a width needs more k-points.
- For insulators use fixed occupations or a very small width.

## 6. Spin

- **Spin polarization** (collinear) is needed for magnetic materials: Fe, Co, Ni, many oxides, radicals and
  defects with unpaired electrons. It roughly doubles the cost.
- The initial moments decide which magnetic state the SCF finds. The *Magnetic ordering* property compares the
  non-magnetic, ferromagnetic and antiferromagnetic states.
- **Spin–orbit coupling** (non-collinear) is needed for heavy elements, for band splittings in topological and
  Rashba materials, and for magnetic anisotropy. It needs fully relativistic pseudopotentials and costs about
  4–8× a collinear run.

## 7. Geometry optimization

Forces and stress drive the atoms and the cell towards equilibrium.

- Thresholds: `relax_fmax` (eV/Å, the platform's QE relaxations use ASE's BFGS optimizer on pw.x), `EDIFFG` in
  VASP, `tolmxf` in ABINIT.
- 0.01–0.02 eV/Å is fine for most properties. Phonons and elastic constants need tighter forces and well
  converged stress, so a higher cutoff.
- Cell relaxations need a higher cutoff than fixed-cell ones (Pulay stress). The profiles take care of this.
- Most properties start from the relaxed structure. *Relax first* can be switched off in the Custom profile if
  your structure is already relaxed with the same settings.

## 8. From ground state to properties

| Property | How it is obtained |
|---|---|
| Band structure | Non-self-consistent run on a k-path using the SCF density. The band gap and effective masses come from the eigenvalues. |
| DOS / projected DOS | Non-self-consistent run on a dense mesh. Projections on atomic orbitals give the PDOS and Löwdin charges. |
| Equation of state | Energies at several volumes fitted to Birch–Murnaghan: V₀, B₀, B₀′. |
| Elastic constants | Stress–strain fits for small strains: Cij, then bulk, shear and Young's moduli, Poisson ratio and the Born stability test. |
| Phonons | Finite displacements in a supercell (phonopy). Forces give the force constants, then dispersion, DOS, heat capacity and free energy. Imaginary frequencies signal an unstable structure. |
| Thermal expansion | Phonons at several volumes (quasi-harmonic approximation): Gibbs energy, α(T), C_p. |
| Thermal conductivity | Third-order force constants (phono3py). Expensive: large supercells, many displacements. |
| Formation energy | Total energy minus the elemental references computed with the same settings. |
| Defects | Supercell with a vacancy, substitution or interstitial, relaxed. Formation energies need chemical potentials; charged defects need corrections. |
| Surfaces | A slab with vacuum: surface energy, work function, adsorption energies. Needs enough vacuum and slab thickness. |
| Optics / dielectric | Response to an electric field: dielectric tensor, absorption. GW/BSE add many-body effects. |
| Molecular dynamics | Atoms moved with DFT or force-field forces at a temperature: diffusion, RDF, melting. Long runs and big cells. |
| Transport | Boltzmann transport on interpolated bands (BoltzTraP2): Seebeck coefficient, conductivity over τ. |

<a id="convergence"></a>
## 9. Convergence: how to trust a number

DFT numbers are converged with respect to the numerical parameters, not exact. Before you report a value:

1. **Cutoff.** Run the property at 3–4 cutoffs, for example 40, 50, 60 and 70 Ry in QE. Stop when the quantity
   you care about changes less than your tolerance. Typical tolerances:
   - 1 meV/atom for energy differences
   - 0.01 eV for band gaps
   - 1 GPa for elastic constants
2. **k-points.** Do the same with the k-spacing (for example 0.3, 0.25, 0.2 and 0.15 Å⁻¹). Metals need more
   points than insulators.
3. **Smearing** (metals): check that the result does not depend on the width, or extrapolate to zero.
4. **Supercell size** (phonons, defects, surfaces): increase the supercell or slab until the property stops
   changing.
5. **SCF threshold and force threshold**: tighten them for phonons and elastic constants.

Energy *differences* (formation energies, reaction energies, phase stability) converge faster than absolute
energies, provided all structures use the same cutoff, pseudopotentials and comparable k-spacing. Never mix
methods or profiles in one comparison.

The *Quick* profile is meant for checking a workflow, not for reporting numbers. *Standard* is converged for
typical semiconductors and simple metals. Use *Accurate* or a converged *Custom* set for publication.

## 10. Which program?

| Program | Choose it for | Notes |
|---|---|---|
| **Quantum ESPRESSO** | General plane-wave DFT, phonons, magnetism, spectroscopy-related properties | Open source; SSSP pseudopotentials |
| **ABINIT** | Response properties (phonons by DFPT, dielectric, piezo, polarization), GW and BSE | Open source; PseudoDojo norm-conserving pseudopotentials |
| **CP2K** | Large cells, liquids, interfaces, molecular dynamics, hybrid functionals on big systems | Gaussian/plane-wave; efficient at the Γ point |
| **VASP** | Widely used PAW code with mature workflows (atomate2) | Licensed; only for licensed groups |
| **FHI-aims** | All-electron accuracy, heavy elements, hybrids | Numeric orbitals |
| **ML force fields** | Fast screening, pre-relaxation, long MD on large cells | MACE, CHGNet, M3GNet; about DFT-PBE accuracy where trained |
| **LAMMPS** | Classical MD with EAM, Tersoff and similar potentials | Millions of atoms, long times; no electrons |

The [parameter reference](parameters/README.md) lists every property, method, profile and input parameter of
each program, with the program's own keyword, the units and the allowed range.

## 11. Units used on the platform

| Quantity | Unit on the Submit page | Conversions |
|---|---|---|
| Energy cutoff | as the program expects (QE: Ry, ABINIT: Ha, VASP/CP2K: eV/Ry, as labelled) | 1 Ha = 2 Ry = 27.211 eV |
| k-point spacing | Å⁻¹, 2π included (VASP KSPACING convention) | — |
| Smearing width | as labelled (Ry, Ha or eV) | 1 Ry = 13.606 eV |
| Force threshold | eV/Å | 1 Ry/bohr = 25.71 eV/Å |
| Stress / pressure | GPa (results) | 1 GPa = 10 kbar |

## 12. Further reading

- R. M. Martin, *Electronic Structure: Basic Theory and Practical Methods*, Cambridge University Press.
- D. Sholl and J. A. Steckel, *Density Functional Theory: A Practical Introduction*, Wiley.
- J. Hafner, "Ab-initio simulations of materials using VASP", *J. Comput. Chem.* 29, 2044 (2008).
- G. Prandini et al., "Precision and efficiency in solid-state pseudopotential calculations" (SSSP),
  *npj Comput. Mater.* 4, 72 (2018).
- K. Lejaeghere et al., "Reproducibility in density functional theory calculations of solids", *Science* 351,
  aad3000 (2016).
- The manuals: [Quantum ESPRESSO](https://www.quantum-espresso.org/documentation/),
  [ABINIT](https://docs.abinit.org/), [CP2K](https://manual.cp2k.org/), [VASP wiki](https://www.vasp.at/wiki/),
  [phonopy](https://phonopy.github.io/phonopy/).
