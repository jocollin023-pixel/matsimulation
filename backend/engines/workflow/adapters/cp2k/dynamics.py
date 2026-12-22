"""Born-Oppenheimer molecular dynamics with CP2K and its analysis (compute nodes).

``cp2k_md`` runs ``md_steps`` steps of ``md_timestep`` fs in a Γ-point supercell at
least ``md_min_length`` wide, starting from Maxwell-Boltzmann velocities at
``md_temperature``:

* NVT: canonical sampling through velocity rescaling (CSVR thermostat, time constant 100
  fs);
* NPT_I: isotropic cell fluctuations at ``md_pressure`` (GPa) with the CSVR thermostat;
* NVE: microcanonical (energy conservation test).

The first ``md_equilibration`` fraction of the trajectory is discarded. From the rest
(:func:`md_document`): temperature, potential, kinetic and conserved energies versus
time, their means and fluctuations, the drift of the conserved quantity, the volume and
density (NPT), radial distribution functions g(r) of every element pair with the
first-peak positions and coordination numbers, mean-square displacements per element and
the self-diffusion coefficients D = MSD/6t (Einstein relation, linear fit), and the
final structure.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.dynamics import md_document
from backend.engines.workflow.adapters.analysis.structures import supercell_with_count
from backend.engines.workflow.adapters.cp2k.engine import (
    PROJECT,
    RUNNER,
    as_structure,
    base_document,
    find_output,
    make_input,
    read_cells,
    read_frames,
)

GPA_TO_BAR = 1e4
THERMOSTAT_TIMECON_FS = 100.0
BAROSTAT_TIMECON_FS = 1000.0
ENER_COLUMNS = (
    "step",
    "time_fs",
    "kinetic_ha",
    "temperature_k",
    "potential_ha",
    "conserved_ha",
)
HA_EV = 27.211386245988


def md_input(structure, settings: dict):
    ensemble = str(settings["md_ensemble"]).upper()
    motion = {
        "ensemble": ensemble,
        "temperature": float(settings["md_temperature"]),
        "timestep": float(settings["md_timestep"]),
        "nsteps": int(settings["md_steps"]),
        "thermostat": "CSVR",
    }
    overrides: dict = {
        "MOTION": {"MD": {"THERMOSTAT": {"CSVR": {"TIMECON": THERMOSTAT_TIMECON_FS}}}}
    }
    if ensemble == "NPT_I":
        overrides["MOTION"]["MD"]["BAROSTAT"] = {
            "PRESSURE": float(settings["md_pressure"]) * GPA_TO_BAR,
            "TIMECON": BAROSTAT_TIMECON_FS,
        }
        overrides["FORCE_EVAL"] = {"STRESS_TENSOR": "ANALYTICAL"}
    return make_input(
        structure,
        settings,
        run_type="MD",
        kpoints="gamma",
        extra={"activate_motion": motion},
        overrides=overrides,
    )


def read_energies(path: Path) -> dict:
    """Columns of CP2K's ``.ener`` file (energies converted to eV)."""
    data = np.atleast_2d(np.loadtxt(path))
    out = {key: data[:, i] for i, key in enumerate(ENER_COLUMNS)}
    for key in ("kinetic", "potential", "conserved"):
        out[f"{key}_ev"] = out.pop(f"{key}_ha") * HA_EV
    return out


@job
def cp2k_md(structure: dict, settings: dict) -> dict:
    from pymatgen.core import Lattice, Structure

    s = as_structure(structure)
    sc, n_cells = supercell_with_count(s, float(settings["md_min_length"]))
    work = Path(RUNNER.cp2k(md_input(sc, settings), "md"))
    frames = read_frames(find_output(work, f"{PROJECT}-pos-1.xyz"))
    energies = read_energies(find_output(work, f"{PROJECT}-1.ener"))
    cell_file = find_output(work, f"{PROJECT}-1.cell", required=False)
    symbols = frames[0][0]
    positions = np.asarray([f[1] for f in frames])
    if cell_file is not None:
        cells = np.asarray(read_cells(cell_file))
        if len(cells) != len(positions):
            cells = np.asarray(
                [cells[min(i, len(cells) - 1)] for i in range(len(positions))]
            )
    else:
        cells = np.repeat(np.asarray(sc.lattice.matrix)[None], len(positions), axis=0)
    dt = float(settings["md_timestep"])
    if len(energies["time_fs"]) > 1 and len(positions) > 1:
        dt = float(energies["time_fs"][-1] - energies["time_fs"][0]) / (
            len(positions) - 1
        )
    md = md_document(symbols, positions, cells, energies, dt, settings)
    final = Structure(
        Lattice(cells[-1]), symbols, positions[-1], coords_are_cartesian=True
    )
    md["supercell_cells"] = n_cells
    return base_document(final, md=md)
