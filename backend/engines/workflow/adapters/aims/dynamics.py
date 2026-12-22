"""Born-Oppenheimer molecular dynamics with FHI-aims (compute nodes).

``aims_md``
    A supercell at least ``md_min_length`` wide, Maxwell-Boltzmann velocities at
    ``md_temperature``
    (``MD_MB_init``), ``md_steps`` steps of ``md_timestep`` fs: NVT with the
    Bussi-Donadio-Parrinello stochastic
    velocity-rescaling thermostat (``NVT_parrinello``, relaxation time 100 fs) or NVE.
    FHI-aims has no barostat
    of its own, so NPT is not offered. Every step's free energy, temperature, kinetic
    energy, conserved
    quantity and positions are read from ``aims.out``; the analysis (averages, drift,
    g(r), coordination, MSD and
    diffusion coefficients) is :func:`analysis.dynamics.md_document`.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.aims.engine import (
    OUTPUT_NAME,
    RUNNER,
    as_structure,
    base_document,
    make_input,
)
from backend.engines.workflow.adapters.analysis.dynamics import md_document
from backend.engines.workflow.adapters.analysis.structures import supercell_with_count

THERMOSTAT_TAU_PS = 0.1
ENSEMBLES = {"NVT": "NVT_parrinello", "NVE": "NVE"}
_NUM = r"([-+]?\d+\.?\d*(?:[EeDd][-+]?\d+)?)"


def md_keywords(settings: dict) -> dict:
    ensemble = str(settings["md_ensemble"]).upper()
    if ensemble not in ENSEMBLES:
        raise ValueError(
            f"FHI-aims molecular dynamics supports NVT and NVE, not {ensemble}."
        )
    t, steps = float(settings["md_temperature"]), int(settings["md_steps"])
    dt_ps = float(settings["md_timestep"]) / 1000
    run = f"{steps * dt_ps:.6f} {ENSEMBLES[ensemble]}"
    if ensemble == "NVT":
        run += f" {t:g} {THERMOSTAT_TAU_PS:g}"
    return {
        "MD_run": run,
        "MD_time_step": f"{dt_ps:.6f}",
        "MD_MB_init": f"{t:g}",
        "MD_clean_rotations": ".false.",
        "MD_restart": ".false.",
        "output_level": "MD_light",
    }


def _value(block: str, label: str) -> float | None:
    hit = re.search(r"\|\s+" + re.escape(label) + r"[^:]*:\s*" + _NUM, block)
    return float(hit.group(1).replace("D", "E")) if hit else None


def read_md(path: Path) -> tuple[list[str], np.ndarray, list[np.ndarray | None], dict]:
    """(symbols, positions frames x atoms x 3, lattice per frame or None, energies
    for :func:`md_document`)."""
    text = Path(path).read_text(errors="replace")
    blocks = text.split("Complete information for previous time-step:")[1:]
    rows = {
        k: []
        for k in (
            "step",
            "time_fs",
            "temperature_k",
            "potential_ev",
            "kinetic_ev",
            "conserved_ev",
        )
    }
    frames, cells, symbols = [], [], []
    for block in blocks:
        step = _value(block, "Time step number")
        time_ps = _value(block, "Simulation time")
        energy = _value(block, "Electronic free energy")
        if step is None or time_ps is None or energy is None:
            continue
        kinetic = _value(block, "Nuclear kinetic energy") or 0.0
        conserved = _value(block, "Conserved quantity")
        total = _value(block, "Total energy (el.+nuc.)")
        structure_part = block.split("as used in the preceding time step:")[-1]
        positions, names, lattice = [], [], []
        for line in structure_part.splitlines()[1:]:
            parts = line.split()
            if not parts:
                if positions:
                    break
                continue
            if parts[0] == "atom" and len(parts) >= 5:
                positions.append([float(x) for x in parts[1:4]])
                names.append(parts[4])
            elif parts[0] == "lattice_vector" and len(parts) >= 4:
                lattice.append([float(x) for x in parts[1:4]])
            elif parts[0] in ("velocity", "x", "y") or parts[0].startswith("-"):
                continue
            elif positions:
                break
        if not positions:
            continue
        rows["step"].append(int(step))
        rows["time_fs"].append(time_ps * 1000.0)
        rows["temperature_k"].append(_value(block, "Temperature (nuclei)") or 0.0)
        rows["potential_ev"].append(energy)
        rows["kinetic_ev"].append(kinetic)
        rows["conserved_ev"].append(
            conserved
            if conserved is not None
            else (total if total is not None else energy + kinetic)
        )
        frames.append(positions)
        cells.append(np.asarray(lattice) if len(lattice) == 3 else None)
        symbols = names
    if not frames:
        raise RuntimeError(
            "aims.out has no molecular-dynamics steps ('Complete information for"
            " previous time-step')."
        )
    return (
        symbols,
        np.asarray(frames, dtype=float),
        cells,
        {k: np.asarray(v) for k, v in rows.items()},
    )


@job
def aims_md(structure: dict, settings: dict) -> dict:
    from pymatgen.core import Lattice, Structure

    s = as_structure(structure)
    sc, n_cells = supercell_with_count(s, float(settings["md_min_length"]))
    inp = make_input(sc, settings, forces=True, extra=md_keywords(settings))
    work = Path(RUNNER.aims(inp, "md"))
    symbols, positions, frame_cells, energies = read_md(work / OUTPUT_NAME)
    base = np.asarray(sc.lattice.matrix)
    cells = np.asarray([c if c is not None else base for c in frame_cells])
    dt = float(settings["md_timestep"])
    if len(energies["time_fs"]) > 1:
        dt = float(energies["time_fs"][-1] - energies["time_fs"][0]) / (
            len(energies["time_fs"]) - 1
        )
    md = md_document(symbols, positions, cells, energies, dt, settings)
    md["target_pressure_gpa"] = None
    ensemble = str(settings["md_ensemble"]).upper()
    md["method"] = (
        "Born-Oppenheimer MD (FHI-aims,"
        f" {ensemble}{', Bussi-Donadio-Parrinello thermostat' if ensemble == 'NVT' else ''})"
        f" in a {n_cells}-cell supercell; the first"
        f" {float(settings['md_equilibration']):.0%} of the run is discarded as"
        " equilibration. Diffusion coefficients from the Einstein relation (linear fit"
        " of the mean-square displacement)."
    )
    md["supercell_cells"] = n_cells
    final = Structure(
        Lattice(cells[-1]), symbols, positions[-1], coords_are_cartesian=True
    )
    return base_document(final, md=md)
