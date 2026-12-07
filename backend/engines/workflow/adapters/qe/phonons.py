"""Phonons, harmonic and quasi-harmonic thermodynamics, lattice thermal conductivity with pw.x (compute nodes).

All three engines use finite displacements: pw.x computes the forces of displaced supercells, phonopy (or
phono3py) builds the force constants. Calculations use the standard primitive cell of the input structure so
that the band path, the DOS and the per-cell thermodynamics refer to one cell.

``qe_phonons``
    Supercell with every edge at least ``phonon_min_length`` (diagonal multiple of the primitive cell),
    displacements of ``phonon_displacement``; phonon dispersion along the high-symmetry path, phonon DOS,
    frequencies and modes at Γ, dynamical stability (imaginary frequencies), and the harmonic heat capacity,
    vibrational entropy and Helmholtz free energy up to ``thermal_t_max``. The document has the shape of
    atomate2's PhononBSDOSDoc, so the platform's phonon normalizer reads it unchanged.

``qe_qha``
    Quasi-harmonic approximation at zero pressure: ``qha_points`` volumes spanning ±``qha_strain`` of the
    relaxed volume, positions relaxed and phonons computed at each, combined by phonopy's QHA: Gibbs free
    energy G(T), equilibrium volume V(T), volumetric thermal expansion α(T), isothermal bulk modulus B(T) and
    the constant-pressure heat capacity Cp(T).

``qe_thermal_conductivity``
    Lattice thermal conductivity κ(T) from third-order force constants in the relaxation-time approximation
    (phono3py, an optional package that must be installed in the worker environment). Costly: hundreds of
    supercell calculations even for small cells.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.qe.engine import atoms_of, relax, single_point, structure_of

THZ_TO_CM = 33.35641
IMAGINARY_TOLERANCE_THZ = 0.1     # numerical noise near Γ stays below this
MESH_LENGTH = 40.0                # phonopy's length-based q-point mesh for DOS and thermodynamics (Å)
DOS_MESH_DENSITY = 100.0
LINE_DENSITY = 20.0
T_STEP = 10.0
SYMPREC = 0.01


def primitive(structure: dict):
    """Standard primitive cell (the cell the band path is defined for)."""
    from pymatgen.core import Structure
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    s = Structure.from_dict(structure)
    try:
        return SpacegroupAnalyzer(s, symprec=SYMPREC).get_primitive_standard_structure()
    except Exception:  # noqa: BLE001 - symmetry search failure: use the cell as given
        return s


def supercell_matrix(structure, min_length: float) -> list[list[int]]:
    """Diagonal multiples so that every perpendicular width of the supercell is at least ``min_length``."""
    m = structure.lattice.matrix
    volume = abs(np.linalg.det(m))
    widths = [volume / np.linalg.norm(np.cross(m[(i + 1) % 3], m[(i + 2) % 3])) for i in range(3)]
    n = [max(1, math.ceil(min_length / w - 1e-6)) for w in widths]
    return [[n[0], 0, 0], [0, n[1], 0], [0, 0, n[2]]]


def _ase(cell):
    from ase import Atoms
    return Atoms(symbols=list(cell.symbols), cell=np.asarray(cell.cell), scaled_positions=cell.scaled_positions,
                 pbc=True)


def displaced_forces(cells, settings: dict, prefix: str) -> np.ndarray:
    """pw.x forces of every displaced supercell, drift (net force) removed."""
    out = []
    for i, cell in enumerate(cells, start=1):
        if cell is None:                         # phono3py skips pairs beyond a cutoff
            out.append(None)
            continue
        forces = np.asarray(single_point(_ase(cell), settings, f"{prefix}_{i:04d}")["forces"])
        out.append(forces - forces.mean(axis=0))
    n_atoms = next(len(f) for f in out if f is not None)
    return np.asarray([np.zeros((n_atoms, 3)) if f is None else f for f in out])


def force_constants(structure, settings: dict, prefix: str = "ph", forces=None):
    """(phonopy object with force constants, supercell matrix, number of displacements).

    ``forces(cells, settings, prefix)`` computes the forces of the displaced supercells (default: pw.x); the
    other programs' engines pass their own."""
    from phonopy import Phonopy
    from pymatgen.io.phonopy import get_phonopy_structure

    matrix = supercell_matrix(structure, float(settings["phonon_min_length"]))
    phonon = Phonopy(get_phonopy_structure(structure), supercell_matrix=matrix, primitive_matrix="P",
                     symprec=SYMPREC)
    phonon.generate_displacements(distance=float(settings["phonon_displacement"]))
    cells = phonon.supercells_with_displacements
    phonon.forces = (forces or displaced_forces)(cells, settings, prefix)
    phonon.produce_force_constants()
    phonon.symmetrize_force_constants()
    return phonon, matrix, len(cells)


def harmonic_thermo(phonon, t_max: float) -> dict:
    """phonopy's harmonic thermodynamics per mole of cells (kJ/mol, J/(K·mol))."""
    phonon.run_mesh(MESH_LENGTH)
    phonon.run_thermal_properties(t_min=0.0, t_max=t_max, t_step=T_STEP, exclude_gamma_acoustic=True)
    return phonon.get_thermal_properties_dict()


def gamma_modes(phonon) -> list[dict]:
    """Frequencies at Γ grouped into degenerate sets; the three lowest are the acoustic modes."""
    phonon.run_qpoints([[0.0, 0.0, 0.0]], with_eigenvectors=True)
    freqs = np.asarray(phonon.get_qpoints_dict()["frequencies"][0], dtype=float)
    modes, i = [], 0
    while i < len(freqs):
        j = i
        while j + 1 < len(freqs) and abs(freqs[j + 1] - freqs[i]) < 1e-3 * max(1.0, abs(freqs[i])) + 1e-3:
            j += 1
        modes.append({"modes": f"{i + 1}" if i == j else f"{i + 1}-{j + 1}", "degeneracy": j - i + 1,
                      "frequency_thz": round(float(freqs[i]), 4), "frequency_cm-1": round(float(freqs[i]) * THZ_TO_CM, 2),
                      "kind": "acoustic" if j < 3 else "optical"})
        i = j + 1
    return modes


@job
def qe_phonons(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    phonon, matrix, n_disp = force_constants(prim, settings)
    return phonon_document(prim, phonon, matrix, n_disp, float(settings["thermal_t_max"]), "qe")


def phonon_document(prim, phonon, matrix, n_disp: int, t_max: float, program: str) -> dict:
    """atomate2 PhononBSDOSDoc-shaped result of finite-displacement force constants."""
    from pymatgen.io.phonopy import get_phonon_band_structure_symm_line_from_fc, get_phonon_dos_from_fc

    fc = phonon.force_constants
    bs = get_phonon_band_structure_symm_line_from_fc(prim, matrix, fc, line_density=LINE_DENSITY, symprec=SYMPREC)
    dos = get_phonon_dos_from_fc(prim, matrix, fc, mesh_density=DOS_MESH_DENSITY)
    thermo = harmonic_thermo(phonon, t_max)
    bands = np.asarray(bs.bands, dtype=float)
    lowest = float(bands.min())
    imaginary = bool(bs.has_imaginary_freq(tol=IMAGINARY_TOLERANCE_THZ))
    free = np.asarray(thermo["free_energy"], dtype=float) * 1000.0             # kJ/mol -> J/mol
    temps = np.asarray(thermo["temperatures"], dtype=float)
    entropy = np.asarray(thermo["entropy"], dtype=float)
    phonon.save(filename="phonopy_params.yaml", settings={"force_constants": True})
    return {
        "phonon_bandstructure": bs.as_dict(), "phonon_dos": dos.as_dict(), "has_imaginary_modes": imaginary,
        "temperatures": temps.tolist(), "free_energies": free.tolist(), "entropies": entropy.tolist(),
        "heat_capacities": list(map(float, thermo["heat_capacity"])),
        "internal_energies": (free + temps * entropy).tolist(),
        "gamma_modes": gamma_modes(phonon),
        "stability": {"dynamically_stable": not imaginary, "min_frequency_thz": round(lowest, 4),
                      "tolerance_thz": IMAGINARY_TOLERANCE_THZ},
        "supercell_matrix": matrix, "n_displacements": n_disp, "n_atoms_primitive": len(prim),
        "structure": prim.as_dict(), "program": program, "dir_name": str(Path.cwd()),
    }


@job
def qe_qha(structure: dict, settings: dict) -> dict:
    from pymatgen.core import Structure

    prim = primitive(structure)
    n, span = int(settings["qha_points"]), float(settings["qha_strain"])
    t_max = float(settings["thermal_t_max"])
    volumes, energies, free, cv, entropy, temps = [], [], [], [], [], None
    for i, factor in enumerate(np.linspace(1 - span, 1 + span, n), start=1):
        atoms = atoms_of(prim.as_dict())
        atoms.set_cell(atoms.cell * factor ** (1.0 / 3.0), scale_atoms=True)
        relaxed, result, _ = relax(atoms, settings, f"qha_v{i}")
        cell = Structure.from_dict(structure_of(relaxed))
        phonon, _, _ = force_constants(cell, settings, prefix=f"qha_v{i}_ph")
        # one more temperature step than reported: phonopy's QHA drops the last one
        thermo = harmonic_thermo(phonon, t_max + 2 * T_STEP)
        volumes.append(float(relaxed.get_volume()))
        energies.append(result["energy"])
        free.append(thermo["free_energy"])
        cv.append(thermo["heat_capacity"])
        entropy.append(thermo["entropy"])
        temps = np.asarray(thermo["temperatures"], dtype=float)
    return qha_document(prim, volumes, energies, free, cv, entropy, temps, n, span, t_max, "qe")


def qha_document(prim, volumes, energies, free, cv, entropy, temps, n: int, span: float, t_max: float,
                 program: str) -> dict:
    """phonopy QHA (Vinet) at P = 0 from the harmonic thermodynamics at each volume."""
    from phonopy import PhonopyQHA

    qha = PhonopyQHA(volumes=volumes, electronic_energies=energies, temperatures=temps,
                     free_energy=np.asarray(free).T, cv=np.asarray(cv).T, entropy=np.asarray(entropy).T,
                     eos="vinet", t_max=t_max)
    n_t = len(qha.thermal_expansion)
    t = temps[:n_t]

    def first(values, digits):
        return [round(float(v), digits) for v in np.asarray(values, dtype=float)[:n_t]]

    alpha = np.asarray(qha.thermal_expansion, dtype=float)[:n_t]
    return {"thermal": {
        "temperature_k": [round(float(v), 2) for v in t],
        "gibbs_free_energy_ev": first(qha.gibbs_temperature, 6),
        "volume_a3": first(qha.volume_temperature, 5),
        "thermal_expansion_per_k": [float(f"{v:.6e}") for v in alpha],
        "linear_thermal_expansion_per_k": [float(f"{v / 3:.6e}") for v in alpha],
        "bulk_modulus_gpa": first(qha.bulk_modulus_temperature, 3),
        "heat_capacity_p": first(qha.heat_capacity_P_numerical, 4),
        "volumes_a3": [round(v, 5) for v in volumes], "electronic_energies_ev": [round(e, 6) for e in energies],
        "n_atoms": len(prim), "pressure_gpa": 0.0,
        "units": {"gibbs_free_energy": "eV/cell", "heat_capacity_p": "J/(K·mol)", "volume": "Å³/cell"},
        "method": f"Quasi-harmonic approximation (phonopy, Vinet EOS) from {n} volumes within ±{span:.0%} of the "
                  "relaxed volume, positions relaxed at each.",
    }, "structure": prim.as_dict(), "program": program, "dir_name": str(Path.cwd())}


def _phono3py():
    try:
        from phono3py import Phono3py
    except ImportError as exc:
        from backend.engines.workflow.adapters.qe.tools import ToolMissing
        raise ToolMissing("Lattice thermal conductivity needs phono3py, which is not installed in the worker "
                          "environment (an administrator installs it; see docs/qe-properties.md).") from exc
    return Phono3py


@job
def qe_thermal_conductivity(structure: dict, settings: dict) -> dict:
    from pymatgen.io.phonopy import get_phonopy_structure

    Phono3py = _phono3py()
    prim = primitive(structure)
    matrix = supercell_matrix(prim, float(settings["kappa_min_length"]))
    ph3 = Phono3py(get_phonopy_structure(prim), supercell_matrix=matrix, primitive_matrix="P", symprec=SYMPREC)
    ph3.generate_displacements(distance=float(settings["phonon_displacement"]) * 3)
    cells = ph3.supercells_with_displacements
    ph3.forces = displaced_forces(cells, settings, "ph3")
    ph3.produce_fc3()
    ph3.produce_fc2()
    mesh = int(settings["kappa_mesh"])
    ph3.mesh_numbers = [mesh, mesh, mesh]
    ph3.init_phph_interaction()
    temps = np.arange(100.0, float(settings["thermal_t_max"]) + 1e-6, 50.0)
    ph3.run_thermal_conductivity(temperatures=temps)
    kappa = np.asarray(ph3.thermal_conductivity.kappa, dtype=float)[0]      # (temperatures, 6), W/(m·K)
    return {"thermal_conductivity": {
        "temperature_k": temps.tolist(),
        "kappa_w_per_mk": [[round(float(x), 4) for x in row] for row in kappa],
        "kappa_average_w_per_mk": [round(float(row[:3].mean()), 4) for row in kappa],
        "components": ["xx", "yy", "zz", "yz", "xz", "xy"],
        "supercell_matrix": matrix, "q_mesh": [mesh] * 3, "n_displacements": len(cells),
        "method": "Phonon Boltzmann equation in the relaxation-time approximation (phono3py) with third-order "
                  "force constants from pw.x forces.",
    }, "structure": prim.as_dict(), "program": "qe", "dir_name": str(Path.cwd())}
