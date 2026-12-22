"""Finite-displacement phonons with phonopy: force constants from any force calculator,
dispersion, DOS, harmonic thermodynamics, Γ modes and the quasi-harmonic document.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import (
    SYMPREC,
    supercell_matrix,
)

THZ_TO_CM = 33.35641


IMAGINARY_TOLERANCE_THZ = 0.1  # numerical noise near Γ stays below this


MESH_LENGTH = 40.0  # phonopy's length-based q-point mesh for DOS and thermodynamics (Å)


DOS_MESH_DENSITY = 100.0


LINE_DENSITY = 20.0


T_STEP = 10.0


def force_constants(structure, settings: dict, prefix: str = "ph", *, forces):
    """(phonopy object with force constants, supercell matrix, number of displacements).

    ``forces(cells, settings, prefix)`` computes the forces of the displaced supercells
    (each program's engine passes its own: pw.x, CP2K, or
    ``property_kit.displaced_forces_fn`` for the others).
    """
    from phonopy import Phonopy
    from pymatgen.io.phonopy import get_phonopy_structure

    matrix = supercell_matrix(structure, float(settings["phonon_min_length"]))
    phonon = Phonopy(
        get_phonopy_structure(structure),
        supercell_matrix=matrix,
        primitive_matrix="P",
        symprec=SYMPREC,
    )
    phonon.generate_displacements(distance=float(settings["phonon_displacement"]))
    cells = phonon.supercells_with_displacements
    phonon.forces = forces(cells, settings, prefix)
    phonon.produce_force_constants()
    phonon.symmetrize_force_constants()
    return phonon, matrix, len(cells)


def harmonic_thermo(phonon, t_max: float) -> dict:
    """phonopy's harmonic thermodynamics per mole of cells (kJ/mol, J/(K·mol))."""
    phonon.run_mesh(MESH_LENGTH)
    phonon.run_thermal_properties(
        t_min=0.0, t_max=t_max, t_step=T_STEP, exclude_gamma_acoustic=True
    )
    return phonon.get_thermal_properties_dict()


def gamma_modes(phonon) -> list[dict]:
    """Frequencies at Γ grouped into degenerate sets; the three lowest are the
    acoustic modes."""
    phonon.run_qpoints([[0.0, 0.0, 0.0]], with_eigenvectors=True)
    freqs = np.asarray(phonon.get_qpoints_dict()["frequencies"][0], dtype=float)
    modes, i = [], 0
    while i < len(freqs):
        j = i
        while (
            j + 1 < len(freqs)
            and abs(freqs[j + 1] - freqs[i]) < 1e-3 * max(1.0, abs(freqs[i])) + 1e-3
        ):
            j += 1
        modes.append(
            {
                "modes": f"{i + 1}" if i == j else f"{i + 1}-{j + 1}",
                "degeneracy": j - i + 1,
                "frequency_thz": round(float(freqs[i]), 4),
                "frequency_cm-1": round(float(freqs[i]) * THZ_TO_CM, 2),
                "kind": "acoustic" if j < 3 else "optical",
            }
        )
        i = j + 1
    return modes


def phonon_document(
    prim, phonon, matrix, n_disp: int, t_max: float, program: str
) -> dict:
    """atomate2 PhononBSDOSDoc-shaped result of finite-displacement force constants."""
    from pymatgen.io.phonopy import (
        get_phonon_band_structure_symm_line_from_fc,
        get_phonon_dos_from_fc,
    )

    fc = phonon.force_constants
    bs = get_phonon_band_structure_symm_line_from_fc(
        prim, matrix, fc, line_density=LINE_DENSITY, symprec=SYMPREC
    )
    dos = get_phonon_dos_from_fc(prim, matrix, fc, mesh_density=DOS_MESH_DENSITY)
    thermo = harmonic_thermo(phonon, t_max)
    bands = np.asarray(bs.bands, dtype=float)
    lowest = float(bands.min())
    imaginary = bool(bs.has_imaginary_freq(tol=IMAGINARY_TOLERANCE_THZ))
    free = np.asarray(thermo["free_energy"], dtype=float) * 1000.0  # kJ/mol -> J/mol
    temps = np.asarray(thermo["temperatures"], dtype=float)
    entropy = np.asarray(thermo["entropy"], dtype=float)
    phonon.save(filename="phonopy_params.yaml", settings={"force_constants": True})
    return {
        "phonon_bandstructure": bs.as_dict(),
        "phonon_dos": dos.as_dict(),
        "has_imaginary_modes": imaginary,
        "temperatures": temps.tolist(),
        "free_energies": free.tolist(),
        "entropies": entropy.tolist(),
        "heat_capacities": list(map(float, thermo["heat_capacity"])),
        "internal_energies": (free + temps * entropy).tolist(),
        "gamma_modes": gamma_modes(phonon),
        "stability": {
            "dynamically_stable": not imaginary,
            "min_frequency_thz": round(lowest, 4),
            "tolerance_thz": IMAGINARY_TOLERANCE_THZ,
        },
        "supercell_matrix": matrix,
        "n_displacements": n_disp,
        "n_atoms_primitive": len(prim),
        "structure": prim.as_dict(),
        "program": program,
        "dir_name": str(Path.cwd()),
    }


def qha_document(
    prim,
    volumes,
    energies,
    free,
    cv,
    entropy,
    temps,
    n: int,
    span: float,
    t_max: float,
    program: str,
) -> dict:
    """phonopy QHA (Vinet) at P = 0 from the harmonic thermodynamics at each volume."""
    from phonopy import PhonopyQHA

    qha = PhonopyQHA(
        volumes=volumes,
        electronic_energies=energies,
        temperatures=temps,
        free_energy=np.asarray(free).T,
        cv=np.asarray(cv).T,
        entropy=np.asarray(entropy).T,
        eos="vinet",
        t_max=t_max,
    )
    n_t = len(qha.thermal_expansion)
    t = temps[:n_t]

    def first(values, digits):
        return [round(float(v), digits) for v in np.asarray(values, dtype=float)[:n_t]]

    alpha = np.asarray(qha.thermal_expansion, dtype=float)[:n_t]
    return {
        "thermal": {
            "temperature_k": [round(float(v), 2) for v in t],
            "gibbs_free_energy_ev": first(qha.gibbs_temperature, 6),
            "volume_a3": first(qha.volume_temperature, 5),
            "thermal_expansion_per_k": [float(f"{v:.6e}") for v in alpha],
            "linear_thermal_expansion_per_k": [float(f"{v / 3:.6e}") for v in alpha],
            "bulk_modulus_gpa": first(qha.bulk_modulus_temperature, 3),
            "heat_capacity_p": first(qha.heat_capacity_P_numerical, 4),
            "volumes_a3": [round(v, 5) for v in volumes],
            "electronic_energies_ev": [round(e, 6) for e in energies],
            "n_atoms": len(prim),
            "pressure_gpa": 0.0,
            "units": {
                "gibbs_free_energy": "eV/cell",
                "heat_capacity_p": "J/(K·mol)",
                "volume": "Å³/cell",
            },
            "method": (
                f"Quasi-harmonic approximation (phonopy, Vinet EOS) from {n} volumes"
                f" within ±{span:.0%} of the relaxed volume, positions relaxed at each."
            ),
        },
        "structure": prim.as_dict(),
        "program": program,
        "dir_name": str(Path.cwd()),
    }


def thermal_conductivity(
    structure, settings: dict, *, forces, source: str, missing: Exception
) -> dict:
    """Lattice thermal conductivity from the phonon Boltzmann equation (phono3py,
    relaxation-time approximation) in the primitive cell: second- and third-order force
    constants from ``forces(cells, settings, prefix)`` on a supercell at least
    ``kappa_min_length`` wide, κ(T) on a ``kappa_mesh``³ q-mesh from 100 K to
    ``thermal_t_max``. ``source`` names the force calculator in the method text;
    ``missing`` is raised when phono3py is not installed. Returns
    {"thermal_conductivity": section, "structure": primitive cell dict}.
    """
    try:
        from phono3py import Phono3py
    except ImportError as exc:
        raise missing from exc
    from pymatgen.io.phonopy import get_phonopy_structure

    from backend.engines.workflow.adapters.analysis.structures import (
        SYMPREC,
        as_structure,
        primitive,
    )

    prim = primitive(as_structure(structure).as_dict())
    matrix = supercell_matrix(prim, float(settings["kappa_min_length"]))
    ph3 = Phono3py(
        get_phonopy_structure(prim),
        supercell_matrix=matrix,
        primitive_matrix="P",
        symprec=SYMPREC,
    )
    ph3.generate_displacements(distance=float(settings["phonon_displacement"]) * 3)
    cells = ph3.supercells_with_displacements
    ph3.forces = forces(cells, settings, "ph3")
    ph3.produce_fc3()
    ph3.produce_fc2()
    mesh = int(settings["kappa_mesh"])
    ph3.mesh_numbers = [mesh, mesh, mesh]
    ph3.init_phph_interaction()
    temps = np.arange(100.0, float(settings["thermal_t_max"]) + 1e-6, 50.0)
    ph3.run_thermal_conductivity(temperatures=temps)
    # (temperatures, 6), W/(m·K)
    kappa = np.asarray(ph3.thermal_conductivity.kappa, dtype=float)[0]
    return {
        "thermal_conductivity": {
            "temperature_k": temps.tolist(),
            "kappa_w_per_mk": [[round(float(x), 4) for x in row] for row in kappa],
            "kappa_average_w_per_mk": [
                round(float(row[:3].mean()), 4) for row in kappa
            ],
            "components": ["xx", "yy", "zz", "yz", "xz", "xy"],
            "supercell_matrix": matrix,
            "q_mesh": [mesh] * 3,
            "n_displacements": len(cells),
            "method": (
                "Phonon Boltzmann equation in the relaxation-time approximation"
                " (phono3py) with second- and third-order force constants from"
                f" {source} forces."
            ),
        },
        "structure": prim.as_dict(),
    }
