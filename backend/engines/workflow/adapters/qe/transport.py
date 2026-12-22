"""Electronic transport from the dense-mesh band energies (compute nodes; BoltzTraP2).

``qe_transport``
    Reads the eigenvalues of the uniform non-SCF run (the DOS stage), interpolates the
    bands with BoltzTraP2
    and solves the Boltzmann equation in the constant relaxation-time approximation (τ =
    ``transport_tau``):
    electrical conductivity σ, Seebeck coefficient S, electronic thermal conductivity
    κₑ, power factor S²σ,
    carrier concentration and mobility μ = σ/(n e), as functions of temperature at the
    intrinsic Fermi level
    and of the chemical potential (doping) at 300 K.

    BoltzTraP2 is an optional package installed in the worker environment by an
    administrator. Scattering by
    phonons (electron-phonon coupling, EPW) is not computed: τ is a single constant
    chosen by the user, so σ,
    κₑ and μ scale with it while S does not.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.transport import _boltztrap, boltzmann


def band_data(nscf_dir: str, efermi: float | None, spin_polarized: bool):
    """(atoms, fractional k-points, bands in eV (nbands x nk), Fermi level in eV,
    electrons, dosweight)."""
    from backend.engines.workflow.adapters.qe import pw_runner
    from backend.engines.workflow.adapters.qe.jobs import NSCF_LOG, electrons

    log = Path(nscf_dir) / NSCF_LOG
    atoms = pw_runner.read_log(log)
    calc = atoms.calc
    kpts = np.asarray(calc.get_ibz_k_points(), dtype=float)
    spins = (0, 1) if spin_polarized else (0,)
    bands = np.concatenate(
        [
            np.asarray(
                [calc.get_eigenvalues(kpt=k, spin=s) for k in range(len(kpts))]
            ).T
            for s in spins
        ]
    )
    nelect = electrons(log)
    if nelect is None:
        raise RuntimeError(f"The number of electrons is missing from {log.name}.")
    fermi = efermi if efermi is not None else float(calc.get_fermi_level())
    return atoms, kpts, bands, fermi, nelect, 1.0 if spin_polarized else 2.0


@job
def qe_transport(
    structure: dict, settings: dict, nscf_dir: str, efermi: float | None
) -> dict:
    _boltztrap()
    atoms, kpts, bands, fermi, nelect, dosweight = band_data(
        nscf_dir, efermi, settings["spin_polarized"]
    )
    return {
        "transport": boltzmann(
            atoms,
            kpts,
            bands,
            fermi,
            nelect,
            dosweight,
            float(settings["transport_tau"]),
            float(settings["transport_t_max"]),
        ),
        "structure": structure,
        "program": "qe",
        "dir_name": str(Path.cwd()),
    }
