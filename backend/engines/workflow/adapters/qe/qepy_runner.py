"""The only module that touches QEpy (next.md C5): pw.x runs in-process on the compute node.

QEpy (https://github.com/Quantum-MultiScale/QEpy) is Quantum ESPRESSO compiled as a Python
extension. It is installed in the HPC workflow environment only (see HPC-environment.md); the
web backend never imports this module. Two entry points are used:

* :func:`calculator`: ``qepy.calculator.QEpyCalculator``, an ASE calculator driving pw.x
  through ``qepy.driver.Driver``. SCF energies, forces and stress (in eV, eV/Å, eV/Å³) and the
  ionic loop of relaxations go through it, so unit handling is QEpy's/ASE's.
* :func:`run_nscf`: a non-self-consistent run (``calculation = 'bands' | 'nscf'``) reading the
  charge density of a previous SCF from ``<outdir>/<prefix>.save``.

Everything else (eigenvalues, the Fermi level) is read from the pw.x output log with ASE's
``espresso-out`` reader (:func:`read_log`), which is independent of QEpy internals.

**Verify on the cluster** with the smoke test in HPC-environment.md ("Quantum ESPRESSO"):
the keyword names below match QEpy's documented ``Driver``/``QEpyCalculator`` interface, but
this module cannot be exercised without a QE build, so tests replace it.
"""

from __future__ import annotations

from pathlib import Path


def _comm():
    """The MPI communicator when the job runs under srun/mpirun with mpi4py, else None (serial)."""
    try:
        from mpi4py import MPI
    except ImportError:
        return None
    return MPI.COMM_WORLD


def calculator(input_path: Path, log_path: Path):
    """ASE calculator running pw.x with ``input_path`` (structure updates go through QEpy)."""
    from qepy.calculator import QEpyCalculator

    return QEpyCalculator(inputfile=str(input_path), comm=_comm(), logfile=str(log_path))


def release(calc) -> None:
    """Stop the pw.x instance behind ``calc`` so that the next structure can start a new one (QEpy keeps a
    single instance per process). Calculators without a ``stop`` (test stand-ins) are left alone."""
    for target in (calc, getattr(calc, "driver", None), getattr(calc, "qepy", None)):
        stop = getattr(target, "stop", None)
        if callable(stop):
            stop()
            return


def run_nscf(input_path: Path, log_path: Path) -> None:
    """Non-SCF diagonalization on the k-points of ``input_path`` from the saved SCF density."""
    from qepy.driver import Driver

    driver = Driver(inputfile=str(input_path), comm=_comm(), logfile=str(log_path), task="nscf")
    try:
        if hasattr(driver, "non_scf"):
            driver.non_scf()
        else:  # older QEpy: electrons() performs the non-SCF step for calculation='bands'/'nscf'
            driver.scf()
    finally:
        driver.stop()


def read_log(log_path: Path):
    """Last image of a pw.x output log as ASE Atoms with a single-point calculator
    (energy, forces, stress, Fermi level, eigenvalues per k-point and spin)."""
    from ase.io import read

    return read(str(log_path), format="espresso-out", index=-1)
