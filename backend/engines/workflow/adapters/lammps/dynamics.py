"""Molecular dynamics and lattice thermal conductivity with LAMMPS (compute nodes).

``lammps_md``
    A supercell at least ``md_min_length`` wide, Gaussian velocities at ``md_temperature`` (zero total momentum and
    angular momentum), ``md_steps`` steps of ``md_timestep`` fs: NVT (Nosé-Hoover chain, damping 100 steps), NPT
    (Nosé-Hoover, isotropic, ``md_pressure``, damping 1000 steps) or NVE. Thermo output every 10 steps (time,
    temperature, potential, kinetic and conserved energy, volume) and unwrapped positions every ``md_dump_every``
    steps; the analysis (averages, drift, g(r), coordination, MSD and diffusion) is the CP2K engine's
    :func:`md_document`.

``lammps_thermal_conductivity`` (``kappa_method``):

* ``green_kubo``: equilibrium MD in a supercell at least ``gk_min_length`` wide: NVT equilibration, then NVE with
  the heat flux J = Σ eᵢvᵢ − Σ Sᵢvᵢ (``compute heat/flux`` with ``centroid/stress/atom``, correct for many-body
  potentials) sampled every ``gk_sample`` steps. κ_αα = 1/(V k_B T²) ∫₀^τ ⟨J_α(0)J_α(t)⟩ dt with the
  autocorrelation from FFTs, the running integral reported up to ``gk_correlation_ps`` and κ taken as the mean of its
  second half (plateau).
* ``bte``: phonon Boltzmann equation in the relaxation-time approximation (phono3py) with second- and third-order
  force constants from LAMMPS forces (the Quantum ESPRESSO engine's method), κ(T) from 100 K to ``thermal_t_max``.

Interatomic potentials have no electrons: both give the lattice (phonon) part only.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.cp2k.dynamics import md_document
from backend.engines.workflow.adapters.lammps.engine import (
    LOG_NAME,
    RUNNER,
    TRAJ_DUMP,
    ToolMissing,
    as_structure,
    base_document,
    frame_structure,
    make_job,
    read_dump,
    supercell,
    thermo,
    thermo_blocks,
)

KB_EV = 8.617333262e-5
GK_UNIT_W_MK = 1.602176634e3           # eV/(Å·ps·K) -> W/(m·K)
BAR_PER_GPA = 1e4
HEAT_FLUX_FILE = "heatflux.dat"
GK_EQUILIBRATION = 20000
MAX_SERIES = 2000


def _thermostat(settings: dict, dt_ps: float) -> str:
    t = float(settings["md_temperature"])
    ensemble = str(settings["md_ensemble"]).upper()
    if ensemble == "NVT":
        return f"fix integrate all nvt temp {t:g} {t:g} {100 * dt_ps:g}"
    if ensemble == "NPT_I":
        p = float(settings["md_pressure"]) * BAR_PER_GPA
        return f"fix integrate all npt temp {t:g} {t:g} {100 * dt_ps:g} iso {p:g} {p:g} {1000 * dt_ps:g}"
    if ensemble == "NVE":
        return "fix integrate all nve"
    raise ValueError(f"Unknown ensemble {ensemble} (NVT, NPT_I or NVE).")


def md_job(structure, settings: dict):
    dt_ps = float(settings["md_timestep"]) / 1000.0
    t = float(settings["md_temperature"])
    every = int(settings["md_dump_every"])
    body = [f"timestep {dt_ps:g}",
            f"velocity all create {t:g} {int(settings['md_seed'])} mom yes rot yes dist gaussian",
            _thermostat(settings, dt_ps),
            "thermo_style custom step time temp pe ke etotal econserve press vol",
            f"thermo_modify format float %22.14g norm no", "thermo 10",
            f"dump traj all custom {every} {TRAJ_DUMP} id type xu yu zu",
            "dump_modify traj sort id format float %18.10g",
            f"run {int(settings['md_steps'])}"]
    job_ = make_job(structure, settings, "md", body=body)
    job_.cell = str(settings["md_ensemble"]).upper() == "NPT_I"
    return job_


def md_energies(table: dict[str, list[float]]) -> dict:
    n = len(table.get("Step", []))
    if not n:
        raise RuntimeError("log.lammps has no molecular-dynamics thermo output.")
    conserved = table.get("Econserve") or table.get("TotEng")
    return {"step": np.asarray(table["Step"]), "time_fs": np.asarray(table["Time"]) * 1000.0,
            "temperature_k": np.asarray(table["Temp"]), "potential_ev": np.asarray(table["PotEng"]),
            "kinetic_ev": np.asarray(table["KinEng"]), "conserved_ev": np.asarray(conserved)}


@job
def lammps_md(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    sc, n_cells = supercell(s, float(settings["md_min_length"]))
    job_ = md_job(sc, settings)
    work = Path(RUNNER.lammps(job_, "md"))
    frames = read_dump(work / TRAJ_DUMP)
    prism = job_.prism()
    structures = [frame_structure(f, job_, prism, keys=("xu", "yu", "zu")) for f in frames]
    positions = np.asarray([[site.coords for site in st] for st in structures])
    cells = np.asarray([st.lattice.matrix for st in structures])
    symbols = [site.specie.symbol for site in structures[0]]
    dt = float(settings["md_timestep"]) * int(settings["md_dump_every"])     # fs between frames
    md = md_document(symbols, positions, cells, md_energies(thermo(work / LOG_NAME)), dt, settings)
    ensemble = str(settings["md_ensemble"]).upper()
    md["timestep_fs"] = float(settings["md_timestep"])
    md["method"] = (f"Classical MD (LAMMPS, {settings['pair_style']} {settings['potential_file']}, {ensemble}"
                    f"{', Nosé-Hoover' if ensemble != 'NVE' else ''}) in a {n_cells}-cell supercell; the first "
                    f"{float(settings['md_equilibration']):.0%} of the run is discarded as equilibration. Diffusion "
                    "coefficients from the Einstein relation (linear fit of the mean-square displacement).")
    md["supercell_cells"] = n_cells
    return base_document(structures[-1], md=md)


# --- thermal conductivity ----------------------------------------------------------------------------

def heat_flux_job(structure, settings: dict):
    dt_ps = float(settings["md_timestep"]) / 1000.0
    t = float(settings["md_temperature"])
    sample = int(settings["gk_sample"])
    body = [f"timestep {dt_ps:g}",
            f"velocity all create {t:g} {int(settings['md_seed'])} mom yes rot yes dist gaussian",
            f"fix equilibrate all nvt temp {t:g} {t:g} {100 * dt_ps:g}", "thermo 1000",
            f"run {GK_EQUILIBRATION}", "unfix equilibrate", "fix integrate all nve",
            "compute keatom all ke/atom", "compute peatom all pe/atom",
            "compute stressatom all centroid/stress/atom NULL virial",
            "compute flux all heat/flux keatom peatom stressatom",
            f"fix heat all ave/time {sample} 1 {sample} c_flux[1] c_flux[2] c_flux[3] file {HEAT_FLUX_FILE} "
            "format %22.14g",
            "thermo_style custom step temp pe ke etotal press vol", "thermo 1000",
            f"run {int(settings['gk_steps'])}"]
    return make_job(structure, settings, "heat_flux", body=body)


def autocorrelation(x: np.ndarray, n_lags: int) -> np.ndarray:
    """⟨x(0)x(t)⟩ for t = 0 … n_lags−1 (unbiased, via FFT)."""
    n = len(x)
    f = np.fft.rfft(x - 0.0, n=2 * n)
    acf = np.fft.irfft(f * np.conj(f))[:n_lags]
    return acf / (n - np.arange(n_lags))


def green_kubo(flux: np.ndarray, dt_ps: float, volume: float, temperature: float, correlation_ps: float) -> dict:
    """Running κ (W/(m·K)) per Cartesian direction from the heat-flux series J·V (eV·Å/ps), sampled every ``dt_ps``."""
    n_lags = max(2, min(len(flux) // 2, int(round(correlation_ps / dt_ps))))
    prefactor = dt_ps / (volume * KB_EV * temperature ** 2) * GK_UNIT_W_MK
    running = []
    for axis in range(3):
        acf = autocorrelation(np.asarray(flux[:, axis], dtype=float), n_lags)
        integral = np.concatenate([[0.0], np.cumsum((acf[1:] + acf[:-1]) / 2)])     # trapezoid
        running.append(integral * prefactor)
    running = np.asarray(running)
    half = running[:, n_lags // 2:]
    kappa = half.mean(axis=1)
    spread = half.std(axis=1)
    time = np.arange(n_lags) * dt_ps
    step = max(1, n_lags // MAX_SERIES)
    return {"kappa_w_per_mk": kappa.tolist(), "plateau_std_w_per_mk": spread.tolist(),
            "time_ps": np.round(time[::step], 5).tolist(),
            "running_w_per_mk": {c: np.round(running[i, ::step], 5).tolist() for i, c in enumerate("xyz")}}


def read_heat_flux(path: Path) -> np.ndarray:
    data = np.atleast_2d(np.loadtxt(path, comments="#"))
    return data[:, 1:4]


def _green_kubo_document(s, settings: dict) -> dict:
    sc, n_cells = supercell(s, float(settings["gk_min_length"]))
    work = Path(RUNNER.lammps(heat_flux_job(sc, settings), "heat_flux"))
    flux = read_heat_flux(work / HEAT_FLUX_FILE)
    blocks = thermo_blocks(work / LOG_NAME)
    production = blocks[-1] if blocks else {}
    temperature = float(np.mean(production["Temp"])) if "Temp" in production else float(settings["md_temperature"])
    dt_ps = float(settings["md_timestep"]) / 1000.0 * int(settings["gk_sample"])
    gk = green_kubo(flux, dt_ps, sc.volume, temperature, float(settings["gk_correlation_ps"]))
    kx, ky, kz = gk["kappa_w_per_mk"]
    problems = []
    if min(kx, ky, kz) <= 0 or max(gk["plateau_std_w_per_mk"]) > 0.3 * max(abs(kx), abs(ky), abs(kz), 1e-9):
        problems.append("The Green-Kubo integral has no clear plateau: run longer (gk_steps) or use a larger cell.")
    return {"thermal_conductivity": {
        "temperature_k": [round(temperature, 2)],
        "kappa_w_per_mk": [[round(kx, 4), round(ky, 4), round(kz, 4), 0.0, 0.0, 0.0]],
        "kappa_average_w_per_mk": [round((kx + ky + kz) / 3, 4)],
        "components": ["xx", "yy", "zz", "yz", "xz", "xy"], "green_kubo": gk, "supercell_cells": n_cells,
        "n_atoms": len(sc), "warnings": problems,
        "method": f"Green-Kubo equilibrium MD (LAMMPS, {settings['pair_style']} {settings['potential_file']}): NVT "
                  f"equilibration, NVE production of {int(settings['gk_steps'])} steps, heat flux with centroid "
                  "atomic stresses; κ from the plateau of the running integral of the flux autocorrelation. Lattice "
                  "(phonon) conductivity only."},
        "structure": s.as_dict()}


def _bte_document(s, settings: dict) -> dict:
    from pymatgen.io.phonopy import get_phonopy_structure

    from backend.engines.workflow.adapters import property_kit as kit
    from backend.engines.workflow.adapters.lammps.basic import lammps_ops
    from backend.engines.workflow.adapters.qe.phonons import SYMPREC, _phono3py, primitive, supercell_matrix

    try:
        Phono3py = _phono3py()
    except Exception as exc:  # noqa: BLE001 - ToolMissing of the QE helper, named for LAMMPS
        raise ToolMissing("The phonon Boltzmann method needs phono3py, which is not installed in the worker "
                          "environment (see docs/lammps-properties.md).") from exc
    prim = primitive(s.as_dict())
    matrix = supercell_matrix(prim, float(settings["kappa_min_length"]))
    ph3 = Phono3py(get_phonopy_structure(prim), supercell_matrix=matrix, primitive_matrix="P", symprec=SYMPREC)
    ph3.generate_displacements(distance=float(settings["phonon_displacement"]) * 3)
    cells = ph3.supercells_with_displacements
    ph3.forces = kit.displaced_forces_fn(lammps_ops(settings))(cells, settings, "ph3")
    ph3.produce_fc3()
    ph3.produce_fc2()
    mesh = int(settings["kappa_mesh"])
    ph3.mesh_numbers = [mesh, mesh, mesh]
    ph3.init_phph_interaction()
    temps = np.arange(100.0, float(settings["thermal_t_max"]) + 1e-6, 50.0)
    ph3.run_thermal_conductivity(temperatures=temps)
    kappa = np.asarray(ph3.thermal_conductivity.kappa, dtype=float)[0]
    return {"thermal_conductivity": {
        "temperature_k": temps.tolist(),
        "kappa_w_per_mk": [[round(float(x), 4) for x in row] for row in kappa],
        "kappa_average_w_per_mk": [round(float(row[:3].mean()), 4) for row in kappa],
        "components": ["xx", "yy", "zz", "yz", "xz", "xy"],
        "supercell_matrix": matrix, "q_mesh": [mesh] * 3, "n_displacements": len(cells),
        "method": "Phonon Boltzmann equation in the relaxation-time approximation (phono3py) with second- and "
                  f"third-order force constants from LAMMPS forces ({settings['pair_style']} "
                  f"{settings['potential_file']})."},
        "structure": prim.as_dict()}


@job
def lammps_thermal_conductivity(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    method = str(settings.get("kappa_method") or "green_kubo")
    doc = _bte_document(s, settings) if method == "bte" else _green_kubo_document(s, settings)
    return {**doc, "program": "lammps", "dir_name": str(Path.cwd())}
