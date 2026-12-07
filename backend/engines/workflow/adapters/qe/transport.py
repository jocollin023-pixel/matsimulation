"""Electronic transport from the dense-mesh band energies (compute nodes; BoltzTraP2).

``qe_transport``
    Reads the eigenvalues of the uniform non-SCF run (the DOS stage), interpolates the bands with BoltzTraP2
    and solves the Boltzmann equation in the constant relaxation-time approximation (τ = ``transport_tau``):
    electrical conductivity σ, Seebeck coefficient S, electronic thermal conductivity κₑ, power factor S²σ,
    carrier concentration and mobility μ = σ/(n e), as functions of temperature at the intrinsic Fermi level
    and of the chemical potential (doping) at 300 K.

    BoltzTraP2 is an optional package installed in the worker environment by an administrator. Scattering by
    phonons (electron-phonon coupling, EPW) is not computed: τ is a single constant chosen by the user, so σ,
    κₑ and μ scale with it while S does not.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

E_CHARGE = 1.602176634e-19
HARTREE_EV = 27.211386245988
INTERPOLATION_FACTOR = 5          # interpolated k-points per input k-point
DOS_POINTS = 4000
MU_WINDOW_EV = 1.0                # chemical potentials E_F ± 1 eV
MU_POINTS = 81
REFERENCE_T = 300.0


def _boltztrap():
    try:
        from BoltzTraP2 import bandlib, fite, sphere, units
    except ImportError as exc:
        from backend.engines.workflow.adapters.qe.tools import ToolMissing
        raise ToolMissing("Transport properties need BoltzTraP2, which is not installed in the worker environment "
                          "(an administrator installs it; see docs/qe-properties.md).") from exc
    return bandlib, fite, sphere, units


def band_data(nscf_dir: str, efermi: float | None, spin_polarized: bool):
    """(atoms, fractional k-points, bands in eV (nbands x nk), Fermi level in eV, electrons, dosweight)."""
    from backend.engines.workflow.adapters.qe import qepy_runner
    from backend.engines.workflow.adapters.qe.jobs import NSCF_LOG, electrons

    log = Path(nscf_dir) / NSCF_LOG
    atoms = qepy_runner.read_log(log)
    calc = atoms.calc
    kpts = np.asarray(calc.get_ibz_k_points(), dtype=float)
    spins = (0, 1) if spin_polarized else (0,)
    bands = np.concatenate([np.asarray([calc.get_eigenvalues(kpt=k, spin=s) for k in range(len(kpts))]).T
                            for s in spins])
    nelect = electrons(log)
    if nelect is None:
        raise RuntimeError(f"The number of electrons is missing from {log.name}.")
    fermi = efermi if efermi is not None else float(calc.get_fermi_level())
    return atoms, kpts, bands, fermi, nelect, 1.0 if spin_polarized else 2.0


def _trace(tensor) -> np.ndarray:
    return np.trace(tensor, axis1=-2, axis2=-1) / 3.0


@job
def qe_transport(structure: dict, settings: dict, nscf_dir: str, efermi: float | None) -> dict:
    _boltztrap()
    atoms, kpts, bands, fermi, nelect, dosweight = band_data(nscf_dir, efermi, settings["spin_polarized"])
    return {"transport": boltzmann(atoms, kpts, bands, fermi, nelect, dosweight, float(settings["transport_tau"]),
                                   float(settings["transport_t_max"])),
            "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}


def boltzmann(atoms, kpts, bands, fermi: float, nelect: float, dosweight: float, tau: float, t_max: float) -> dict:
    """Constant relaxation-time transport (BoltzTraP2) from band energies in eV (nbands x nk) on the irreducible
    k-points ``kpts`` (fractional) of ``atoms``; shared by the QE and ABINIT engines."""
    bandlib, fite, sphere, units = _boltztrap()

    class Data:                                     # BoltzTraP2's "custom loader" interface
        def __init__(self):
            self.atoms, self.kpoints, self.magmom, self.mommat = atoms, kpts, None, None
            self.ebands = bands / HARTREE_EV
            self.fermi, self.nelect, self.dosweight = fermi / HARTREE_EV, nelect, dosweight

        def get_lattvec(self):
            return self.atoms.get_cell().T * units.Angstrom

    data = Data()
    equivalences = sphere.get_equivalences(data.atoms, data.magmom, len(kpts) * INTERPOLATION_FACTOR)
    coeffs = fite.fitde3D(data, equivalences)
    eband, vvband, _ = fite.getBTPbands(equivalences, coeffs, data.get_lattvec())
    epsilon, dos, vvdos, _ = bandlib.BTPDOS(eband, vvband, npts=DOS_POINTS)
    temps = np.arange(100.0, t_max + 1e-6, 50.0)
    volume = atoms.get_volume() * units.Angstrom ** 3
    volume_cm3 = atoms.get_volume() * 1e-24

    def solve(mus_ev, ts):
        mur = np.asarray(mus_ev) / HARTREE_EV
        n, l0, l1, l2, _ = bandlib.fermiintegrals(epsilon, dos, vvdos, mur=mur, Tr=ts, dosweight=dosweight)
        sigma, seebeck, kappa, _ = bandlib.calc_Onsager_coefficients(l0, l1, l2, mur, ts, volume)
        carriers = n + nelect                                       # per cell; > 0: holes, < 0: electrons
        s = _trace(sigma) * tau                                     # S/m
        conc = carriers / volume_cm3                                # cm⁻³
        with np.errstate(divide="ignore", invalid="ignore"):
            mobility = np.where(np.abs(conc) > 1e10, s / 100.0 / (np.abs(conc) * E_CHARGE), np.nan)   # cm²/(V·s)
        seeb = _trace(seebeck) * 1e6                                # μV/K
        return {"conductivity_s_per_m": s, "seebeck_uv_per_k": seeb, "kappa_e_w_per_mk": _trace(kappa) * tau,
                "power_factor_uw_per_cmk2": (seeb * 1e-6) ** 2 * s * 1e4, "carriers_per_cm3": conc,
                "mobility_cm2_per_vs": mobility}

    def rows(values: dict, index) -> dict:
        return {k: [None if not np.isfinite(x) else float(f"{x:.6g}") for x in v[index]] for k, v in values.items()}

    vs_t = solve([fermi], temps)
    mus = np.linspace(fermi - MU_WINDOW_EV, fermi + MU_WINDOW_EV, MU_POINTS)
    vs_mu = solve(mus, np.array([REFERENCE_T]))
    return {
        "temperature_k": temps.tolist(), "vs_temperature": rows(vs_t, (slice(None), 0)),
        "mu_ev": [round(float(m - fermi), 4) for m in mus], "reference_temperature_k": REFERENCE_T,
        "vs_mu": rows(vs_mu, (0, slice(None))), "tau_s": tau, "efermi_ev": round(fermi, 4),
        "notes": ["Constant relaxation-time approximation (BoltzTraP2): σ, κₑ and the mobility scale with τ; the "
                  "Seebeck coefficient does not. Electron-phonon scattering is not computed.",
                  "Carrier concentration: positive for holes, negative for electrons, relative to the neutral "
                  "crystal; μ is the chemical potential relative to the Fermi level."]}
