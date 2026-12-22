"""Born-Oppenheimer molecular dynamics with VASP (compute nodes).

``vasp_md``
    A supercell at least ``md_min_length`` wide, ``md_steps`` steps of ``md_timestep``
    fs (``IBRION = 0``) with
    Maxwell-Boltzmann velocities at ``md_temperature`` (``TEBEG``), no symmetry:

* NVT: Nosé-Hoover thermostat (``MDALGO = 2``, ``SMASS = 0``: a period of about 40
  steps);
* NPT: Parrinello-Rahman barostat with a Langevin thermostat (``MDALGO = 3``, ``ISIF =
  3``, friction 10 ps⁻¹ on atoms and lattice, ``PSTRESS`` = ``md_pressure``); the
  plane-wave basis is set up for the starting cell, so ENCUT is raised by 30 % against
  Pulay stress;
* NVE: no thermostat (``MDALGO = 1`` with ``ANDERSEN_PROB = 0``).

    Every step's free energy, kinetic energy, conserved quantity, positions and cell are
    read from vasprun.xml;
    the analysis (averages, drift, g(r), coordination, MSD and diffusion coefficients)
    is
    :func:`analysis.dynamics.md_document`.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.dynamics import md_document
from backend.engines.workflow.adapters.analysis.structures import supercell_with_count
from backend.engines.workflow.adapters.analysis.units import KB_EV
from backend.engines.workflow.adapters.vasp.engine import (
    RUNNER,
    as_structure,
    base_document,
    make_input,
    species_groups,
    vasprun,
)

LANGEVIN_GAMMA = 10.0  # ps⁻¹
NPT_ENCUT_FACTOR = 1.3
GPA_TO_KBAR = 10.0
ENSEMBLES = ("NVT", "NPT_I", "NVE")


def md_tags(structure, settings: dict) -> dict:
    ensemble = str(settings["md_ensemble"]).upper()
    if ensemble not in ENSEMBLES:
        raise ValueError(
            f"VASP molecular dynamics supports NVT, NPT_I and NVE, not {ensemble}."
        )
    t = float(settings["md_temperature"])
    tags = {
        "IBRION": 0,
        "NSW": int(settings["md_steps"]),
        "POTIM": float(settings["md_timestep"]),
        "TEBEG": t,
        "TEEND": t,
        "ISYM": 0,
        "NBLOCK": 1,
        "LCHARG": False,
        "LWAVE": False,
        "MAXMIX": 40,
        "LREAL": "Auto",
        "LORBIT": None,
        "ISIF": 2,
    }
    if ensemble == "NVT":
        tags.update({"MDALGO": 2, "SMASS": 0})
    elif ensemble == "NVE":
        tags.update({"MDALGO": 1, "ANDERSEN_PROB": 0.0})
    else:
        tags.update(
            {
                "MDALGO": 3,
                "ISIF": 3,
                "LANGEVIN_GAMMA": [LANGEVIN_GAMMA] * len(species_groups(structure)),
                "LANGEVIN_GAMMA_L": LANGEVIN_GAMMA,
                "PMASS": 100.0,
                "PSTRESS": float(settings["md_pressure"]) * GPA_TO_KBAR,
                "ENCUT": round(float(settings["encut"]) * NPT_ENCUT_FACTOR, 1),
            }
        )
    return tags


def read_md(work: Path) -> tuple[list[str], np.ndarray, np.ndarray, dict]:
    """(symbols, positions frames x atoms x 3 Å, cells frames x 3 x 3, energies for
    :func:`md_document`)."""
    vr = vasprun(work, parse_eigen=False)
    steps = [s for s in vr.ionic_steps if s.get("structure") is not None]
    if not steps:
        raise RuntimeError("vasprun.xml has no molecular-dynamics steps.")
    dt = float(vr.parameters.get("POTIM") or vr.incar.get("POTIM") or 1.0)
    symbols = [site.specie.symbol for site in steps[0]["structure"]]
    n = len(symbols)
    dof = max(1, 3 * n - 3)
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
    frames, cells = [], []
    for i, step in enumerate(steps, start=1):
        structure = step["structure"]
        potential = float(step.get("e_fr_energy", step.get("e_0_energy", 0.0)))
        kinetic = float(step.get("kinetic") or 0.0)
        total = step.get("total")
        rows["step"].append(i)
        rows["time_fs"].append(i * dt)
        rows["temperature_k"].append(2.0 * kinetic / (dof * KB_EV))
        rows["potential_ev"].append(potential)
        rows["kinetic_ev"].append(kinetic)
        rows["conserved_ev"].append(
            float(total) if total is not None else potential + kinetic
        )
        frames.append(np.asarray(structure.cart_coords, dtype=float))
        cells.append(np.asarray(structure.lattice.matrix, dtype=float))
    return (
        symbols,
        np.asarray(frames),
        np.asarray(cells),
        {k: np.asarray(v) for k, v in rows.items()},
    )


@job
def vasp_md(structure: dict, settings: dict) -> dict:
    from pymatgen.core import Lattice, Structure

    s = as_structure(structure)
    sc, n_cells = supercell_with_count(s, float(settings["md_min_length"]))
    work = RUNNER.vasp(make_input(sc, settings, extra=md_tags(sc, settings)), "md")
    symbols, positions, cells, energies = read_md(work)
    dt = float(settings["md_timestep"])
    md = md_document(symbols, positions, cells, energies, dt, settings)
    ensemble = str(settings["md_ensemble"]).upper()
    thermostat = {
        "NVT": ", Nosé-Hoover thermostat",
        "NPT_I": ", Parrinello-Rahman barostat with Langevin thermostat",
        "NVE": "",
    }[ensemble]
    md["method"] = (
        f"Born-Oppenheimer MD (VASP, {ensemble}{thermostat}) in a {n_cells}-cell"
        f" supercell; the first {float(settings['md_equilibration']):.0%} of the run is"
        " discarded as equilibration. Diffusion coefficients from the Einstein"
        " relation (linear fit of the mean-square displacement)."
    )
    md["supercell_cells"] = n_cells
    final = Structure(
        Lattice(cells[-1]), symbols, positions[-1], coords_are_cartesian=True
    )
    return base_document(final, md=md)
