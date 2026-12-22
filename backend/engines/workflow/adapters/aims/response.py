"""Dielectric response, Born charges, infrared modes, piezoelectricity, polarization and
optics with FHI-aims.

``aims_dielectric`` (primitive cell, the request's k-points, insulators only):

* **ε∞** from density-functional perturbation theory (``DFPT dielectric``, LDA/GGA
  functionals).
* **Born effective charges** from the Berry-phase polarization (``output polarization``
  along the three reciprocal directions) of cells with each atom displaced by
  ±``phonon_displacement`` along x, y and z: Z*_κ,αβ = Ω/e ∂P_α/∂u_κβ, charge neutrality
  imposed.
* **Γ phonons** from the forces of the same displaced cells (force constants at q = 0
  are exact in the primitive cell): frequencies, mode effective charges and relative
  **infrared intensities**, ε_ion and **ε₀** = ε∞ + ε_ion.
* **Piezoelectric tensor** (non-centrosymmetric structures): proper clamped-ion part
  from strained Berry-phase polarizations plus the internal-relaxation part Z*·K⁻¹·Λ,
  e_iJ in C/m².

``aims_polarization``: Berry-phase polarization of the cell and the polarization quantum
eR/Ω.

``aims_optics``: independent-particle dielectric function ε(ω) from the Kohn-Sham states
(``compute_dielectric``, Lorentzian broadening ``optics_broadening``) on the denser
``dos_k_density`` mesh, averaged over x, y and z, with the refractive index, extinction,
reflectivity, absorption and optical conductivity.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.aims.engine import (
    RUNNER,
    as_structure,
    base_document,
    ground_state,
    hybrid,
    k_grid,
    make_input,
    read_result,
)
from backend.engines.workflow.adapters.analysis.dielectric import (
    EA2_TO_C_M2,
    centrosymmetric,
    dielectric_gamma_modes,
    fractional_dipole,
    ionic_dielectric,
    ir_document,
    optical_modes,
    polarization_quantum,
    require_insulator,
    rounded,
    strained,
    wrapped_difference,
)
from backend.engines.workflow.adapters.analysis.structures import primitive

PIEZO_STRAIN = 0.005
BERRY_MIN_POINTS = 10


def berry_outputs(structure, settings: dict) -> list[str]:
    """``output polarization i n1 n2 n3`` for the three reciprocal directions (denser
    along i)."""
    grid = k_grid(as_structure(structure), float(settings["k_density"]))
    lines = []
    for i in range(3):
        n = list(grid)
        n[i] = max(2 * n[i], BERRY_MIN_POINTS)
        lines.append(f"polarization {i + 1} {n[0]} {n[1]} {n[2]}")
    return lines


def berry_options(structure, settings: dict) -> dict:
    return {
        "spin": False,
        "smearing": 0.01,
        "outputs": berry_outputs(structure, settings),
    }


def cell_dipole(result: dict, structure, name: str) -> np.ndarray:
    """Cell dipole d = P·Ω (e·Å) from FHI-aims' Cartesian Berry-phase polarization
    (C/m²)."""
    p = result.get("polarization_c_per_m2")
    if p is None:
        raise RuntimeError(
            f"FHI-aims printed no Berry-phase polarization in {name} (output"
            " polarization)."
        )
    return np.asarray(p, dtype=float) / EA2_TO_C_M2 * as_structure(structure).volume


def displacement_response(
    prim, settings: dict, delta: float
) -> tuple[np.ndarray, np.ndarray]:
    """(Born charges n x 3 x 3 as Z[κ][α=polarization][β=displacement], force
    constants 3n x 3n eV/Å²)."""
    n = len(prim)
    born = np.zeros((n, 3, 3))
    phi = np.zeros((3 * n, 3 * n))
    for k in range(n):
        for beta in range(3):
            runs = {}
            for sign in (1, -1):
                cell = prim.copy()
                shift = np.zeros(3)
                shift[beta] = sign * delta
                cell.translate_sites([k], shift, frac_coords=False, to_unit_cell=False)
                name = f"disp_{k + 1:03d}{'xyz'[beta]}{'p' if sign > 0 else 'm'}"
                result = ground_state(
                    cell, settings, name, **berry_options(cell, settings)
                )
                runs[sign] = (cell, result)
            d_plus = cell_dipole(runs[1][1], runs[1][0], "displacement +")
            d_minus = cell_dipole(runs[-1][1], runs[-1][0], "displacement -")
            born[k, :, beta] = wrapped_difference(
                d_plus, d_minus, prim.lattice.matrix
            ) / (2 * delta)
            df = np.asarray(runs[1][1]["forces"], float) - np.asarray(
                runs[-1][1]["forces"], float
            )
            phi[3 * k + beta, :] = -df.reshape(-1) / (2 * delta)
    born -= born.mean(axis=0)  # acoustic sum rule for the charges
    phi = (phi + phi.T) / 2
    for k in range(n):  # acoustic sum rule for the force constants
        block = sum(phi[3 * k : 3 * k + 3, 3 * j : 3 * j + 3] for j in range(n))
        phi[3 * k : 3 * k + 3, 3 * k : 3 * k + 3] -= block
    return born, phi


def piezo_tensor(
    prim, settings: dict, born, w2, vecs, masses, problems: list[str]
) -> tuple[np.ndarray, np.ndarray]:
    """(total, clamped-ion) proper piezoelectric tensors e_iJ (3x6, C/m²) from
    strained Berry-phase cells."""
    a0 = np.asarray(prim.lattice.matrix, dtype=float)
    n = len(prim)
    clamped, ionic = np.zeros((3, 6)), np.zeros((3, 6))
    inv_sqrt_m = np.repeat(1.0 / np.sqrt(np.asarray(masses, dtype=float)), 3)
    optical = [m for m in optical_modes(w2) if w2[m] > 1e-6]
    for j in range(6):
        runs = {}
        for sign in (1, -1):
            cell = strained(prim, j, sign * PIEZO_STRAIN)
            runs[sign] = (
                cell,
                ground_state(
                    cell,
                    settings,
                    f"piezo_{j + 1}{'p' if sign > 0 else 'm'}",
                    **berry_options(cell, settings),
                ),
            )
        f_plus = fractional_dipole(
            cell_dipole(runs[1][1], runs[1][0], "strain +"), runs[1][0].lattice.matrix
        )
        f_minus = fractional_dipole(
            cell_dipole(runs[-1][1], runs[-1][0], "strain -"),
            runs[-1][0].lattice.matrix,
        )
        df = f_plus - f_minus
        df -= np.round(df)
        clamped[:, j] = (df @ a0) / prim.volume / (2 * PIEZO_STRAIN) * EA2_TO_C_M2
        lam = np.asarray(runs[1][1]["forces"], dtype=float) - np.asarray(
            runs[-1][1]["forces"], dtype=float
        )
        lam = (lam / (2 * PIEZO_STRAIN)).reshape(-1)
        u = np.zeros_like(lam)
        for m in optical:
            e = vecs[:, m] * inv_sqrt_m
            u += e * (e @ lam) / w2[m]
        ionic[:, j] = (
            np.einsum("kab,kb->a", born, u.reshape(n, 3)) / prim.volume * EA2_TO_C_M2
        )
    return clamped + ionic, clamped


@job
def aims_dielectric(structure: dict, settings: dict) -> dict:
    if hybrid(settings) or settings.get("vdw"):
        raise ValueError(
            "FHI-aims' DFPT dielectric response is implemented for LDA and GGA"
            " functionals without dispersion corrections; choose PBE or PBEsol for the"
            " dielectric property."
        )
    prim = primitive(structure)
    problems: list[str] = []
    dfpt = ground_state(
        prim,
        settings,
        "dfpt_dielectric",
        forces=False,
        spin=False,
        smearing=0.01,
        extra={"DFPT": "dielectric"},
    )
    require_insulator(dfpt, "The dielectric response")
    if dfpt.get("dielectric_tensor") is None:
        raise RuntimeError(
            "FHI-aims printed no DFPT dielectric tensor (DFPT dielectric)."
        )
    eps_inf = np.asarray(dfpt["dielectric_tensor"], dtype=float)
    eps_inf = (eps_inf + eps_inf.T) / 2
    masses = [site.specie.atomic_mass for site in prim]
    born, phi = displacement_response(
        prim, settings, float(settings["phonon_displacement"])
    )
    w2, vecs, s = dielectric_gamma_modes(phi, born, masses)
    eps_ion = ionic_dielectric(w2, s, prim.volume, problems)
    eps0 = eps_inf + eps_ion
    dielectric = {
        "epsilon_electronic": rounded(eps_inf),
        "epsilon_ionic": rounded(eps_ion),
        "epsilon_total": rounded(eps0),
        "epsilon_poly": round(float(np.trace(eps0) / 3), 4),
        "born_charges": rounded(born),
    }
    if centrosymmetric(prim):
        dielectric["piezo_note"] = (
            "Centrosymmetric structure: the piezoelectric tensor vanishes by symmetry."
        )
    else:
        total, clamped = piezo_tensor(prim, settings, born, w2, vecs, masses, problems)
        dielectric["piezo_c_per_m2"] = rounded(total)
        dielectric["piezo_clamped_c_per_m2"] = rounded(clamped)
    dielectric["warnings"] = problems
    dielectric["method"] = (
        "FHI-aims: ε∞ from DFPT (electric-field perturbation); Born charges from"
        " Berry-phase polarizations of displaced cells; Γ phonons from the forces of"
        " the same cells; ε_ion from the mode effective charges; proper piezoelectric"
        " tensor from strained Berry-phase polarizations plus internal relaxation"
        " (relaxed ions)."
    )
    ir = ir_document(w2, s)
    ir["notes"] = [
        (
            "Γ frequencies from finite displacements of the primitive cell with"
            " FHI-aims forces; infrared intensities from the mode effective charges"
            " (Berry-phase Born charges), normalized to the strongest mode."
        ),
        "Raman activities need the polarizability derivatives; not computed.",
    ]
    return base_document(prim, dielectric=dielectric, vibrational_spectra=ir)


@job
def aims_polarization(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    result = ground_state(
        prim, settings, "berry", forces=False, **berry_options(prim, settings)
    )
    require_insulator(result, "The Berry-phase polarization")
    d = cell_dipole(result, prim, "berry")
    frac = fractional_dipole(d, prim.lattice.matrix)
    frac -= np.round(frac)  # branch nearest to zero
    p = frac @ np.asarray(prim.lattice.matrix) / prim.volume * EA2_TO_C_M2
    return base_document(
        prim,
        dielectric={
            "polarization_c_per_m2": [round(float(v), 6) for v in p],
            "polarization_quantum_c_per_m2": polarization_quantum(prim),
            "polarization_reduced": [round(float(v), 6) for v in frac],
            "polarization_as_printed_c_per_m2": result.get("polarization_c_per_m2"),
            "bandgap_ev": result.get("bandgap"),
            "method": (
                "Berry phase (FHI-aims output polarization along the three reciprocal"
                " directions). The absolute value is defined modulo the polarization"
                " quantum (branch nearest to zero shown); the spontaneous polarization"
                " is the difference to a centrosymmetric reference structure."
            ),
        },
    )


# --- optics ---------------------------------------------------------------------------


def read_dielectric_files(
    work: Path,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """(ω eV, ε₁, ε₂) averaged over the diagonal components FHI-aims wrote
    (``dielectric*`` files)."""
    files = sorted(
        p
        for p in Path(work).iterdir()
        if p.is_file()
        and "dielectric" in p.name.lower()
        and p.suffix in (".out", ".dat")
    )
    diagonal = [
        p
        for p in files
        if re.search(r"(?:^|[_.])(x_x|y_y|z_z|xx|yy|zz)(?:[_.]|$)", p.name)
    ]
    chosen, curves = diagonal or files, []
    for path in chosen:
        try:
            data = np.atleast_2d(np.loadtxt(path, comments="#"))
        except ValueError:
            continue
        if data.shape[1] >= 3 and len(data) > 2:
            curves.append(data[:, :3])
    if not curves:
        raise FileNotFoundError(
            "No such file: FHI-aims wrote no dielectric-function file"
            " (compute_dielectric)."
        )
    n = min(len(c) for c in curves)
    avg = np.mean([c[:n] for c in curves], axis=0)
    return avg[:, 0], avg[:, 1], avg[:, 2], [p.name for p in chosen]


@job
def aims_optics(structure: dict, settings: dict) -> dict:
    from backend.engines.workflow.adapters.analysis.optics import (
        optical_constants,
        transitions,
    )

    s = as_structure(structure)
    width, e_max = float(settings["optics_broadening"]), float(
        settings["optics_max_energy"]
    )
    n_omega = int(round(e_max / 0.01))
    inp = make_input(
        s,
        settings,
        forces=False,
        kpoints=float(settings["dos_k_density"]),
        extra={
            "compute_dielectric": f"{e_max:g} {n_omega}",
            "dielectric_broadening": f"lorentzian {width:g}",
        },
    )
    work = RUNNER.aims(inp, "optics")
    gs = read_result(work, s)
    energy, eps1, eps2, names = read_dielectric_files(work)
    derived = optical_constants(energy, eps1, eps2)

    def rounded(values, digits=5):
        return [round(float(v), digits) for v in values]

    return base_document(
        s,
        optics={
            "energy_ev": rounded(energy, 4),
            "real": rounded(eps1),
            "imaginary": rounded(eps2),
            **{
                key: rounded(values, 6 if key == "reflectivity" else 5)
                for key, values in derived.items()
            },
            "transitions": transitions(energy, eps2),
            "kohn_sham_gap_ev": gs.get("bandgap"),
            "broadening_ev": width,
            "max_energy_ev": e_max,
            "files": names,
            "method": (
                "Independent-particle (RPA without local fields) dielectric function"
                " from the FHI-aims Kohn-Sham states (compute_dielectric), Lorentzian"
                f" broadening {width:g} eV, average of the diagonal components. No"
                " excitonic effects; semi-local functionals underestimate the onset."
            ),
        },
    )
