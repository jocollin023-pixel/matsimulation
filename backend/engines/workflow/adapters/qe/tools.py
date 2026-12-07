"""Quantum ESPRESSO post-processing executables and pseudopotential files (compute nodes).

QEpy embeds pw.x only. Properties that need QE's other programs run them as separate processes:

| program      | used for                                                           |
|--------------|--------------------------------------------------------------------|
| projwfc.x    | projected DOS (atoms, orbitals) and Löwdin charges                 |
| pp.x         | electron density, electrostatic potential, ELF, spin density (cube) |
| epsilon.x    | independent-particle dielectric function (optics)                  |
| ph.x         | DFPT at Γ: Born charges, dielectric tensor, Raman tensors          |
| dynmat.x     | IR and Raman intensities from the Γ dynamical matrix               |

Where they are is a site decision, never guessed here: ``$QE_BIN_DIR`` (the ``bin`` directory of the QE build
that QEpy was compiled from) or the job's ``PATH``. ``$QE_MPI_COMMAND`` (for example ``srun`` or
``mpirun -np 16``) is put in front of the parallel programs when set; otherwise they run serially. A missing
program fails the stage with a message naming it (see docs/qe-properties.md).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from backend.engines.workflow.adapters.errors import ToolMissing  # noqa: F401 - re-exported

BIN_ENV = "QE_BIN_DIR"
MPI_ENV = "QE_MPI_COMMAND"
SERIAL = {"dynmat.x"}                      # tiny post-processing programs never need MPI
LOG_TAIL = 30


def executable(name: str) -> str:
    base = os.environ.get(BIN_ENV)
    if base and (Path(base) / name).is_file():
        return str(Path(base) / name)
    found = shutil.which(name)
    if found:
        return found
    raise ToolMissing(f"No such file: Quantum ESPRESSO program {name} was not found on the compute node "
                      f"(set {BIN_ENV} to the bin directory of the QE build, or add it to PATH).")


def run(name: str, input_text: str, stem: str, *, cwd: Path | None = None) -> Path:
    """Run ``name`` with ``<stem>.in`` (written from ``input_text``) in ``cwd``; returns ``<stem>.out``.
    Raises RuntimeError with the end of the log when the program fails."""
    cwd = cwd or Path.cwd()
    infile, outfile = cwd / f"{stem}.in", cwd / f"{stem}.out"
    infile.write_text(input_text)
    prefix = [] if name in SERIAL else shlex.split(os.environ.get(MPI_ENV, ""))
    with open(outfile, "w") as log:
        proc = subprocess.run([*prefix, executable(name), "-input", infile.name], cwd=cwd, stdout=log,
                              stderr=subprocess.STDOUT, check=False)
    if proc.returncode != 0 or "JOB DONE" not in outfile.read_text(errors="replace")[-4000:]:
        tail = "\n".join(outfile.read_text(errors="replace").splitlines()[-LOG_TAIL:])
        raise RuntimeError(f"{name} failed (exit code {proc.returncode}). End of {outfile.name}:\n{tail}")
    return outfile


def namelist(name: str, values: dict) -> str:
    """A Fortran namelist block: strings quoted, booleans as .true./.false."""
    def fmt(v):
        if isinstance(v, bool):
            return ".true." if v else ".false."
        if isinstance(v, str):
            return f"'{v}'"
        return repr(v) if isinstance(v, float) else str(v)
    body = "\n".join(f"  {k} = {fmt(v)}" for k, v in values.items() if v is not None)
    return f"&{name}\n{body}\n/\n"


# --- pseudopotential files (UPF v1 and v2) ----------------------------------------------------------

def upf_valence(path: Path) -> float | None:
    text = Path(path).read_text(errors="replace")[:20000]
    m = re.search(r'z_valence\s*=\s*"\s*([-+0-9.eEdD]+)', text)
    if m:
        return float(m.group(1).replace("d", "e").replace("D", "e"))
    m = re.search(r"([-+0-9.eEdD]+)\s+Z valence", text)
    return float(m.group(1).replace("d", "e").replace("D", "e")) if m else None


def _block(text: str, tag: str) -> list[float] | None:
    m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", text, re.S)
    if not m:
        return None
    return [float(x.replace("d", "e").replace("D", "e")) for x in m.group(1).split()]


def upf_atomic_density(path: Path):
    """(r in bohr, 4πr²ρ_atom(r) in e/bohr) of a UPF file, or None when the file has no atomic density."""
    import numpy as np

    text = Path(path).read_text(errors="replace")
    r, rho = _block(text, "PP_R"), _block(text, "PP_RHOATOM")
    if not r or not rho or len(r) != len(rho):
        return None
    return np.asarray(r), np.asarray(rho)


def is_norm_conserving(path: Path) -> bool:
    text = Path(path).read_text(errors="replace")
    m = re.search(r'pseudo_type\s*=\s*"\s*(\w+)', text[:20000])
    if m:                                                       # UPF v2
        return m.group(1).upper() in ("NC", "SL")
    # UPF v1: the pseudo-type line of the header ("NC", "US" or "PAW"), or augmentation data in the file
    return not (re.search(r"^\s*(US|PAW)\s", text[:5000], re.M) or "<PP_PAW" in text or "<PP_QIJ" in text)
