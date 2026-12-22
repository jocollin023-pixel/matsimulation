"""Electronic transport from CP2K band energies (compute nodes; BoltzTraP2).

``cp2k_transport``
    One closed-shell SCF with the request's k-point mesh whose ``BAND_STRUCTURE`` print
    evaluates the Kohn-Sham
    energies at the irreducible k-points of a dense Γ-centred mesh
    (``dos_kpoint_density``; one
    ``KPOINT_SET`` of special points, no points in between). The energies (CP2K ``.bs``
    file) are interpolated
    with BoltzTraP2 and the Boltzmann equation is solved in the constant relaxation-time
    approximation
    (:func:`analysis.transport.boltzmann`): σ, S, κₑ, power factor, carriers and
    mobility versus T and μ.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.cp2k.engine import (
    OUTPUT_NAME,
    RUNNER,
    ToolMissing,
    as_structure,
    base_document,
    make_input,
    read_result,
)

BANDS_FILE = "TRANSPORT.bs"
EXTRA_BANDS = 12
SYMPREC = 1e-3


def dense_mesh(structure, density: int) -> list[int]:
    from pymatgen.io.vasp.inputs import Kpoints

    return [
        int(n)
        for n in Kpoints.automatic_density_by_vol(structure, int(density)).kpts[0]
    ]


def irreducible_kpoints(structure, mesh) -> np.ndarray:
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    points = SpacegroupAnalyzer(structure, symprec=SYMPREC).get_ir_reciprocal_mesh(
        mesh=tuple(mesh)
    )
    return np.asarray([k for k, _ in points], dtype=float)


def transport_input(structure, settings: dict, kpoints: np.ndarray):
    from pymatgen.io.cp2k.inputs import BandStructure, KpointSet

    input_set = make_input(
        structure, settings, run_type="ENERGY", extra={"spin_polarized": False}
    )
    path = [
        (f"K{i + 1}", [round(float(x), 8) for x in k]) for i, k in enumerate(kpoints)
    ]
    band = BandStructure(
        [KpointSet(npoints=0, kpoints=path, units="B_VECTOR")],
        filename=BANDS_FILE,
        added_mos=EXTRA_BANDS,
    )
    input_set.cp2k_input["FORCE_EVAL"]["DFT"]["PRINT"].insert(band)
    return input_set


def read_bands_file(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(fractional k-points (nk x 3), energies in eV (nbands x nk)) of a closed-shell
    CP2K ``.bs`` file."""
    kpts, blocks, current = [], [], None
    for line in Path(path).read_text().splitlines():
        if line.startswith("#"):
            parts = line.split()
            if len(parts) > 1 and parts[1] == "Point":
                kpts.append([float(x) for x in parts[-4:-1]])
                current = []
                blocks.append(current)
            continue
        values = line.split()
        if values and current is not None:
            current.append(float(values[1]))
    n_bands = min(len(b) for b in blocks)
    return np.asarray(kpts), np.asarray([b[:n_bands] for b in blocks]).T


def electrons(text: str) -> float | None:
    """Number of electrons of the first SCF (closed shell)."""
    head = text.split("SCF WAVEFUNCTION OPTIMIZATION")[0]
    hits = re.findall(r"Number of electrons:\s+(\d+)", head)
    return float(sum(int(h) for h in hits)) if hits else None


@job
def cp2k_transport(structure: dict, settings: dict) -> dict:
    try:  # fail before any CP2K run when BoltzTraP2 is missing
        import BoltzTraP2  # noqa: F401
    except ImportError as exc:
        raise ToolMissing(
            "Transport properties need BoltzTraP2, which is not installed in the worker"
            " environment (an administrator installs it; see docs/modeling"
            " program/cp2k-properties.md)."
        ) from exc
    from pymatgen.io.ase import AseAtomsAdaptor

    from backend.engines.workflow.adapters.analysis.transport import boltzmann

    s = as_structure(structure)
    mesh = dense_mesh(s, settings["dos_kpoint_density"])
    work = Path(
        RUNNER.cp2k(
            transport_input(s, settings, irreducible_kpoints(s, mesh)), "transport"
        )
    )
    text = (work / OUTPUT_NAME).read_text(errors="replace")
    kpts, bands = read_bands_file(work / BANDS_FILE)
    nelect = electrons(text)
    if nelect is None:
        raise RuntimeError(
            "The number of electrons is missing from cp2k.out of the transport run."
        )
    gs = read_result(work, s)
    occupied = int(round(nelect / 2))
    fermi = gs.get("efermi")
    if fermi is None:  # insulator without smearing: mid-gap
        fermi = (
            float((bands[occupied - 1].max() + bands[occupied].min()) / 2)
            if len(bands) > occupied
            else 0.0
        )
    data = boltzmann(
        AseAtomsAdaptor.get_atoms(s),
        kpts,
        bands,
        fermi,
        nelect,
        2.0,
        float(settings["transport_tau"]),
        float(settings["transport_t_max"]),
    )
    data["bandgap_ev"] = gs.get("bandgap")
    data["k_mesh"] = mesh
    return base_document(s, transport=data)
