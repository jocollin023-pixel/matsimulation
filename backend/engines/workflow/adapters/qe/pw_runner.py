"""The only module that starts pw.x (runs on the compute nodes).

pw.x is a separate process. Each evaluation writes a pw.x input, runs

    $QE_MPI_COMMAND pw.x -input pw_<name>.in   >  pw_<name>.out

in the job directory and reads energy, forces, stress, the Fermi level and the
eigenvalues back from the output with ASE's ``espresso-out`` reader. ``QE_MPI_COMMAND``
(for example ``mpirun`` or ``srun``) is set by the site's ``programs/qe.sh``. Without
it, pw.x runs serially. ``QE_BIN_DIR`` or the job's ``PATH`` locates ``pw.x`` (see
:mod:`.tools`).

Entry points (the property engines and the jobs use only these):

* :func:`calculator`: an ASE calculator for one pw.x input. When ASE moves atoms or
  changes the cell (BFGS relaxations), the CELL_PARAMETERS and ATOMIC_POSITIONS cards of
  the input are replaced and pw.x runs again. Every other setting of the input stays as
  written.
* :func:`run_nscf`: one non-self-consistent run (``calculation = 'bands' | 'nscf'``)
  that reads the charge density of a previous SCF from ``<outdir>/<prefix>.save``.
* :func:`read_log`: the last image of a pw.x output as ASE Atoms with a single-point
  calculator.
* :func:`release`: kept for the engines' structure; a subprocess calculator holds
  nothing.

Tests replace :func:`calculator`, :func:`run_nscf` and :func:`read_log`. This module
needs a QE build to run.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import subprocess
from pathlib import Path

import numpy as np

from backend.engines.workflow.adapters.errors import log_tail

LOG_TAIL = 40
_CARD = re.compile(r"^\s*(CELL_PARAMETERS|ATOMIC_POSITIONS)\b", re.IGNORECASE)
_NEXT_CARD = re.compile(
    r"^\s*(ATOMIC_SPECIES|ATOMIC_POSITIONS|K_POINTS|CELL_PARAMETERS|OCCUPATIONS|CONSTRAINTS|"
    r"ATOMIC_FORCES|HUBBARD|ADDITIONAL_K_POINTS|SOLVENTS|&)",
    re.IGNORECASE,
)


def _command() -> list[str]:
    from backend.engines.workflow.adapters.qe import tools

    return [*shlex.split(os.environ.get(tools.MPI_ENV, "")), tools.executable("pw.x")]


def run_pw(input_path: Path, log_path: Path) -> Path:
    """Run pw.x on ``input_path`` in its directory; RuntimeError with the end of the
    log on failure."""
    input_path, log_path = Path(input_path), Path(log_path)
    with open(log_path, "w") as log:
        proc = subprocess.run(
            [*_command(), "-input", input_path.name],
            cwd=input_path.parent,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    tail = log_path.read_text(errors="replace")[-6000:]
    if proc.returncode != 0 or "JOB DONE" not in tail:
        raise RuntimeError(
            f"pw.x failed (exit code {proc.returncode}). End of {log_path.name}:\n"
            f"{log_tail(log_path, LOG_TAIL)}"
        )
    if "convergence NOT achieved" in tail:
        raise RuntimeError(
            f"pw.x: SCF convergence NOT achieved ({log_path.name}). Raise"
            " electron_maxstep, lower mixing_beta or use smearing."
        )
    return log_path


def read_log(log_path: Path):
    """Last image of a pw.x output log as ASE Atoms with a single-point calculator
    (energy, forces, stress, Fermi level, eigenvalues per k-point and spin)."""
    from ase.io import read

    return read(str(log_path), format="espresso-out", index=-1)


def run_nscf(input_path: Path, log_path: Path) -> None:
    """Non-SCF diagonalization on the k-points of ``input_path`` from the saved SCF
    density."""
    run_pw(input_path, log_path)


def update_geometry(text: str, atoms) -> str:
    """The pw.x input ``text`` with CELL_PARAMETERS and ATOMIC_POSITIONS replaced by
    ``atoms`` (Å).

    The species labels of the original ATOMIC_POSITIONS lines are kept (same atom
    order), and so are their trailing fixed-coordinate flags (``0 0 0``), so labelled
    magnetic species and constraints survive."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        m = _CARD.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        card = m.group(1).upper()
        j = i + 1
        while j < len(lines) and lines[j].strip() and not _NEXT_CARD.match(lines[j]):
            j += 1
        block = lines[i + 1 : j]
        if card == "CELL_PARAMETERS":
            out.append("CELL_PARAMETERS angstrom")
            out.extend(
                " ".join(f"{x:.10f}" for x in row) for row in np.asarray(atoms.cell)
            )
        else:
            if len(block) != len(atoms):
                raise ValueError(
                    f"ATOMIC_POSITIONS has {len(block)} lines for {len(atoms)} atoms"
                )
            out.append("ATOMIC_POSITIONS angstrom")
            for old, pos in zip(block, atoms.positions):
                parts = old.split()
                flags = parts[4:7] if len(parts) >= 7 else []
                out.append(" ".join([parts[0], *(f"{x:.10f}" for x in pos), *flags]))
        i = j
    return "\n".join(out) + "\n"


try:
    from ase.calculators.calculator import Calculator, all_changes
except ImportError:  # the web backend never runs pw.x; ASE is a worker dependency
    Calculator, all_changes = object, ()


class PwCalculator(Calculator):
    """ASE calculator that reruns pw.x on a template input with the current geometry."""

    implemented_properties = ["energy", "free_energy", "forces", "stress"]

    def __init__(self, input_path: Path, log_path: Path, **kwargs):
        super().__init__(**kwargs)
        self.input_path = Path(input_path)
        self.log_path = Path(log_path)
        self.template = self.input_path.read_text()
        self.runs = 0

    def calculate(self, atoms=None, properties=("energy",), system_changes=all_changes):
        super().calculate(atoms, properties, system_changes)
        self.input_path.write_text(update_geometry(self.template, self.atoms))
        run_pw(self.input_path, self.log_path)
        self.runs += 1
        result = read_log(self.log_path).calc
        self.results = {
            "energy": float(result.get_potential_energy()),
            "free_energy": float(result.get_potential_energy()),
            "forces": np.asarray(result.get_forces(), dtype=float),
        }
        # molecules and slabs may have no stress in the output (tstress off)
        with contextlib.suppress(Exception):
            self.results["stress"] = np.asarray(result.get_stress(), dtype=float)
        self.fermi_level = getattr(result, "get_fermi_level", lambda: None)()

    def get_fermi_level(self):
        return getattr(self, "fermi_level", None)


def calculator(input_path: Path, log_path: Path):
    """ASE calculator running pw.x with ``input_path`` (rewritten with the current
    geometry per run)."""
    return PwCalculator(input_path, log_path)


def release(calc) -> None:  # noqa: ARG001 - each pw.x run is a finished process
    return None
