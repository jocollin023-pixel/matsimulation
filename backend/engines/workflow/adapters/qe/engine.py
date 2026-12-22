"""pw.x building blocks for the Quantum ESPRESSO property engines (runs on the compute
nodes).

Every property engine (equation of state, elastic constants, phonons, defects, surfaces,
...) is a sequence of pw.x calculations on different structures. This module is the one
place that turns an ASE ``Atoms`` object plus the request's settings into a pw.x run:

* :func:`pw_calculator`: writes ``pw_<name>.in`` and returns the pw.x ASE calculator
  (:mod:`pw_runner`, a subprocess per evaluation; tests swap in a cheap ASE calculator).
* :func:`single_point`: energy, forces, stress (and magnetization) of one structure.
* :func:`relax`: positions (optionally also the cell) relaxed with ASE's BFGS, every
  force/stress from pw.x.
* :func:`release`: called after each structure (a no-op for subprocess calculators).

Units follow ASE: eV, Å, eV/Å, and stress in eV/Å³ (positive = tensile, physical sign).
Helpers convert to GPa where an engine reports pressures or elastic constants.
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

from backend.engines.workflow.adapters.analysis.structures import as_structure
from backend.engines.workflow.adapters.qe import inputs, pw_runner

MAX_SPECIES_LABELS = (
    10  # ASE names species of one element with different moments Fe, Fe1, Fe2, ...
)


def atoms_of(structure: dict):
    from pymatgen.io.ase import AseAtomsAdaptor

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return AseAtomsAdaptor.get_atoms(as_structure(structure))


def structure_of(atoms) -> dict:
    from pymatgen.io.ase import AseAtomsAdaptor

    plain = atoms.copy()
    plain.calc = None
    plain.set_constraint()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return AseAtomsAdaptor.get_structure(plain).as_dict()


def _merge(data: dict, extra: dict | None) -> dict:
    for namelist, values in (extra or {}).items():
        data.setdefault(namelist, {}).update(
            {k: v for k, v in values.items() if v is not None}
        )
        for k in [k for k, v in values.items() if v is None]:
            data[namelist].pop(k, None)
    return data


def pseudopotential_map(
    atoms, settings: dict, family: str | None = None
) -> tuple[Path, dict[str, str]]:
    """(library directory, {species label: UPF file}) for every element of ``atoms``,
    including the numbered species labels ASE uses for atoms of one element with
    different starting moments.
    """
    directory = inputs.pseudo_dir(family or settings["pseudo_family"])
    files = inputs.pseudopotentials(
        sorted(set(atoms.get_chemical_symbols())), directory
    )
    labelled = dict(files)
    for el, name in files.items():
        labelled.update({f"{el}{i}": name for i in range(1, MAX_SPECIES_LABELS)})
    return directory, labelled


MAGNETIC_START = (
    0.6  # starting_magnetization (fraction of the valence charge) of magnetic elements
)
DEFAULT_START = 0.1  # other elements of a spin-polarized run


def seed_magnetization(atoms, settings: dict) -> None:
    """Give a spin-polarized run non-zero starting moments (pw.x stays non-magnetic when
    every starting_magnetization is 0). Moments set by an engine (antiferromagnetic
    orderings) are kept.
    """
    if not settings.get("spin_polarized") or any(atoms.get_initial_magnetic_moments()):
        return
    from backend.engines.workflow.adapters.staged import MAGNETIC_ELEMENTS

    atoms.set_initial_magnetic_moments(
        [
            MAGNETIC_START if el in MAGNETIC_ELEMENTS else DEFAULT_START
            for el in atoms.get_chemical_symbols()
        ]
    )


def pw_calculator(
    atoms,
    settings: dict,
    name: str,
    *,
    calculation: str = "scf",
    family: str | None = None,
    extra: dict | None = None,
    kspacing: float | None = None,
    kpts=None,
    nbnd: int | None = None,
    explicit_kpoints=None,
):
    """pw.x calculator for ``atoms``: writes ``pw_<name>.in`` in the job directory, logs
    to ``pw_<name>.out``.

    ``extra`` overrides namelist entries ({"system": {...}, "control": {...}}; a None
    value removes one). Without ``kpts``/``explicit_kpoints`` the SCF k-point spacing of
    the settings is used.
    """
    path = write_input(
        atoms,
        settings,
        name,
        calculation=calculation,
        family=family,
        extra=extra,
        kspacing=kspacing,
        kpts=kpts,
        nbnd=nbnd,
        explicit_kpoints=explicit_kpoints,
    )
    return pw_runner.calculator(path, log_path(name))


def write_input(
    atoms,
    settings: dict,
    name: str,
    *,
    calculation: str = "scf",
    family: str | None = None,
    extra: dict | None = None,
    kspacing: float | None = None,
    kpts=None,
    nbnd: int | None = None,
    explicit_kpoints=None,
) -> Path:
    """Write ``pw_<name>.in`` (see :func:`pw_calculator`) without starting pw.x; for
    non-SCF runs."""
    seed_magnetization(atoms, settings)
    directory, pseudos = pseudopotential_map(atoms, settings, family)
    data = _merge(
        inputs.input_data(settings, calculation, pseudo_directory=directory, nbnd=nbnd),
        extra,
    )
    if kpts is None and explicit_kpoints is None:
        kspacing = kspacing or settings["kspacing"]
    return inputs.write_pw_input(
        Path.cwd() / f"pw_{name}.in",
        atoms,
        data,
        pseudos,
        kspacing=kspacing,
        kpts=kpts,
        explicit_kpoints=explicit_kpoints,
    )


def log_path(name: str) -> Path:
    return Path.cwd() / f"pw_{name}.out"


def release(calc) -> None:
    pw_runner.release(calc)


def single_point(atoms, settings: dict, name: str, **options) -> dict:
    """Energy (eV), forces (eV/Å), stress (eV/Å³, 3x3) and magnetization of one
    structure."""
    work = atoms.copy()
    work.calc = pw_calculator(work, settings, name, **options)
    try:
        energy = float(work.get_potential_energy())
        forces = work.get_forces().tolist()
        stress = work.get_stress(voigt=False).tolist() if work.pbc.all() else None
    finally:
        release(work.calc)
    return {
        "energy": energy,
        "forces": forces,
        "stress": stress,
        "n_atoms": len(work),
        "magnetization": magnetization(log_path(name)),
    }


def relax(
    atoms,
    settings: dict,
    name: str,
    *,
    cell: bool = False,
    fmax: float | None = None,
    steps: int | None = None,
    fixed: list[int] | None = None,
    **options,
):
    """Relax positions (and the cell when ``cell``); returns (relaxed atoms, final
    single-point result, steps).

    Atoms listed in ``fixed`` stay in place (slab bottoms, defect references). Raises
    RuntimeError when the optimizer does not converge, with the same wording as the
    relaxation stage."""
    from ase.constraints import FixAtoms
    from ase.filters import FrechetCellFilter
    from ase.optimize import BFGS

    fmax = fmax or settings["relax_fmax"]
    steps = steps or settings["relax_steps"]
    work = atoms.copy()
    if fixed:
        work.set_constraint(FixAtoms(indices=list(fixed)))
    work.calc = pw_calculator(work, settings, name, **options)
    history: list[dict] = []
    try:
        if (len(work) == 1 and not cell) or (
            fixed is not None and len(fixed) >= len(work) and not cell
        ):
            converged = True  # nothing can move
        else:
            target = FrechetCellFilter(work) if cell else work
            optimizer = BFGS(target, logfile=str(Path.cwd() / f"relax_{name}.log"))
            optimizer.attach(
                lambda: history.append(
                    {
                        "energy": float(work.get_potential_energy()),
                        "forces": work.get_forces().tolist(),
                    }
                )
            )
            converged = optimizer.run(fmax=fmax, steps=steps)
        if not converged:
            raise RuntimeError(
                f"Geometry optimization did not converge: NSW {steps} ionic steps"
                f" reached (fmax {fmax} eV/Å) for {name}."
            )
        result = {
            "energy": float(work.get_potential_energy()),
            "forces": work.get_forces().tolist(),
            "stress": work.get_stress(voigt=False).tolist() if work.pbc.all() else None,
            "n_atoms": len(work),
            "magnetization": magnetization(log_path(name)),
        }
    finally:
        release(work.calc)
    work.calc = None
    return work, result, history


_TOTAL_MAG = re.compile(r"total magnetization\s*=\s*(-?\d+\.\d+)")
_ABS_MAG = re.compile(r"absolute magnetization\s*=\s*(-?\d+\.\d+)")
_SITE_MAG = re.compile(
    r"atom\s+(\d+)\s+\(R=.*?\)\s+charge=\s*(-?\d+\.\d+)\s+magn=\s*(-?\d+\.\d+)"
)
_SITE_MAG_OLD = re.compile(
    r"atom:\s+(\d+)\s+charge:\s*(-?\d+\.\d+)\s+magn:\s*(-?\d+\.\d+)"
)


def magnetization(log: Path) -> dict | None:
    """Total and absolute magnetization (μB/cell) and per-site moments (μB) of a
    spin-polarized pw.x run, from the last SCF iteration of the log; None for
    non-magnetic runs or missing logs.
    """
    text = log.read_text(errors="replace") if log.exists() else ""
    totals = _TOTAL_MAG.findall(text)
    if not totals:
        return None
    absolute = _ABS_MAG.findall(text)
    # site moments: the last block printed (one line per atom)
    sites = _SITE_MAG.findall(text) or _SITE_MAG_OLD.findall(text)
    per_site: dict[int, float] = {}
    for idx, _charge, magn in sites:
        per_site[int(idx)] = float(magn)  # later blocks overwrite earlier ones
    return {
        "total_mu_b": float(totals[-1]),
        "absolute_mu_b": float(absolute[-1]) if absolute else None,
        "site_moments_mu_b": [per_site[i] for i in sorted(per_site)] or None,
    }
