"""Optical properties with pw.x and epsilon.x (compute nodes).

``qe_optics``
    Independent-particle (RPA without local fields) dielectric function from epsilon.x: an SCF run, a non-SCF
    run on the full uniform mesh (``nosym``/``noinv``, ``optics_nbnd_factor`` x the occupied bands) and
    epsilon.x with Gaussian broadening ``optics_broadening`` up to ``optics_max_energy``. Derived from ε(ω):
    refractive index n, extinction coefficient k, normal-incidence reflectivity R, absorption coefficient α,
    optical conductivity σ₁, the static (electronic) ε∞, the absorption onset and the main interband
    transitions (peaks of ε₂).

    epsilon.x works with norm-conserving pseudopotentials only and without spin polarization: an
    administrator configures a norm-conserving library as ``nc_pseudo_family`` in the method's program
    settings. Excitonic and local-field effects are not included (they need BSE/TDDFT codes).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.qe import inputs, qepy_runner, tools
from backend.engines.workflow.adapters.qe.engine import atoms_of, log_path, single_point, write_input

HBAR_EV_S = 6.582119569e-16
EPSILON0 = 8.8541878128e-12               # F/m
HC_EV_CM = 1.23984198e-4                  # h·c in eV·cm
ENERGY_STEP_EV = 0.02
ONSET_FRACTION = 0.01                     # ε₂ above 1 % of its maximum
PEAK_FRACTION = 0.1                       # transitions: local maxima of ε₂ above 10 % of the maximum
MAX_PEAKS = 8


def require_nc_family(settings: dict, what: str) -> str:
    family = settings.get("nc_pseudo_family")
    if not family:
        raise ValueError(f"{what} needs norm-conserving pseudopotentials: an administrator must set "
                         "'nc_pseudo_family' in the method's program settings (a library in $QE_PSEUDO_DIR).")
    return family


def read_epsilon(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(energies, [xx, yy, zz] columns) of an epsilon.x ``eps{r,i}_<prefix>.dat`` file."""
    rows = [list(map(float, line.split()[:4])) for line in path.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]
    data = np.asarray(rows, dtype=float)
    return data[:, 0], data[:, 1:4]


def optical_constants(energy, eps1, eps2) -> dict:
    """n, k, R, α (cm⁻¹) and σ₁ (S/cm) from the dielectric function."""
    energy, eps1, eps2 = (np.asarray(x, dtype=float) for x in (energy, eps1, eps2))
    modulus = np.sqrt(eps1 ** 2 + eps2 ** 2)
    n = np.sqrt(np.maximum((modulus + eps1) / 2, 0.0))
    k = np.sqrt(np.maximum((modulus - eps1) / 2, 0.0))
    reflectivity = ((n - 1) ** 2 + k ** 2) / ((n + 1) ** 2 + k ** 2)
    absorption = 4 * np.pi * k * energy / HC_EV_CM
    conductivity = EPSILON0 * (energy / HBAR_EV_S) * eps2 / 100.0            # S/m -> S/cm
    return {"refractive_index": n, "extinction_coefficient": k, "reflectivity": reflectivity,
            "absorption_cm-1": absorption, "conductivity_s_per_cm": conductivity}


def transitions(energy, eps2) -> dict:
    energy, eps2 = np.asarray(energy, dtype=float), np.asarray(eps2, dtype=float)
    top = float(eps2.max()) if eps2.size else 0.0
    if top <= 0:
        return {"onset_ev": None, "peaks": []}
    above = np.where(eps2 > ONSET_FRACTION * top)[0]
    interior = np.arange(1, len(eps2) - 1)
    maxima = interior[(eps2[interior] >= eps2[interior - 1]) & (eps2[interior] > eps2[interior + 1])
                      & (eps2[interior] > PEAK_FRACTION * top)]
    best = sorted(maxima, key=lambda i: -eps2[i])[:MAX_PEAKS]
    return {"onset_ev": round(float(energy[above[0]]), 3) if above.size else None,
            "peaks": [{"energy_ev": round(float(energy[i]), 3), "eps2": round(float(eps2[i]), 3)}
                      for i in sorted(best)]}


def _electrons(log: Path) -> float | None:
    from backend.engines.workflow.adapters.qe.jobs import electrons
    return electrons(log)


@job
def qe_optics(structure: dict, settings: dict) -> dict:
    family = require_nc_family(settings, "The dielectric function (epsilon.x)")
    s = {**settings, "spin_polarized": False}
    atoms = atoms_of(structure)
    single_point(atoms, s, "opt_scf", family=family)
    nelec = _electrons(log_path("opt_scf"))
    nbnd = max(16, int(round(float(settings["optics_nbnd_factor"]) * nelec / 2)) + 4) if nelec else None
    path = write_input(atoms_of(structure), s, "opt_nscf", calculation="nscf", family=family,
                       kspacing=settings["dos_kspacing"], nbnd=nbnd,
                       extra={"system": {"nosym": True, "noinv": True}})
    qepy_runner.run_nscf(path, log_path("opt_nscf"))
    width, emax = float(settings["optics_broadening"]), float(settings["optics_max_energy"])
    text = tools.namelist("inputpp", {"outdir": f"./{inputs.OUTDIR}/", "prefix": inputs.PREFIX,
                                      "calculation": "eps"}) + \
        tools.namelist("energy_grid", {"smeartype": "gauss", "intersmear": width, "intrasmear": width,
                                       "wmin": 0.0, "wmax": emax, "nw": int(round(emax / ENERGY_STEP_EV)),
                                       "shift": 0.0})
    tools.run("epsilon.x", text, "epsilon")
    energy, real = read_epsilon(Path.cwd() / f"epsr_{inputs.PREFIX}.dat")
    _, imag = read_epsilon(Path.cwd() / f"epsi_{inputs.PREFIX}.dat")
    eps1, eps2 = real.mean(axis=1), imag.mean(axis=1)
    derived = optical_constants(energy, eps1, eps2)
    first = int(np.argmin(energy))

    def rounded(values, digits=5):
        return [round(float(v), digits) for v in values]

    return {"optics": {
        "energy_ev": rounded(energy, 4), "real": rounded(eps1), "imaginary": rounded(eps2),
        "components": {axis: {"real": rounded(real[:, i]), "imaginary": rounded(imag[:, i])}
                       for i, axis in enumerate(("xx", "yy", "zz"))},
        **{key: rounded(values, 6 if key == "reflectivity" else 5) for key, values in derived.items()},
        "eps_static": {"xx": round(float(real[first, 0]), 4), "yy": round(float(real[first, 1]), 4),
                       "zz": round(float(real[first, 2]), 4), "average": round(float(eps1[first]), 4)},
        "n_static": round(float(derived["refractive_index"][first]), 4),
        "transitions": transitions(energy, eps2),
        "broadening_ev": width, "pseudo_family": family,
        "method": "Independent-particle dielectric function (epsilon.x), no local-field or excitonic effects; "
                  "intraband (Drude) term included for metals.",
    }, "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}
