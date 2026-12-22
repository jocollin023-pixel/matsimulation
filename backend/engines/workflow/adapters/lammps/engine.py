"""LAMMPS building blocks for the property engines (runs on the compute nodes).

LAMMPS evaluates classical interatomic potentials (EAM, Finnis-Sinclair, Tersoff,
Stillinger-Weber), so every property is a sequence of fast LAMMPS runs. This module is
the one place that turns a pymatgen ``Structure`` plus the request's settings into a
LAMMPS data file and input script, runs LAMMPS and reads ``log.lammps`` and the dump
files:

* :func:`make_job`      a :class:`LammpsJob`: the structure (written with ASE's
  ``write_lammps_data`` as a triclinic box in LAMMPS' orientation), the method's
  potential and one of the run kinds below. Only commands written here reach the input;
  users cannot add any.
* :data:`RUNNER`        runs atomate2's ``LAMMPS_CMD`` (default ``lmp``), prefixed by
  ``LAMMPS_MPICMD`` when set (:class:`LammpsRunner`); tests swap in a stand-in, exactly
  as for the other programs.
* :func:`ground_state`  energy, forces and stress (``run 0``).
* :func:`relax`         conjugate-gradient minimization (``min_modify norm max``), with
  ``fix box/relax tri`` cycles for the cell; atoms in ``fixed`` are held with ``fix
  setforce``.
* :func:`md_job`        NVT (Nosé-Hoover), NPT (Nosé-Hoover, isotropic) or NVE molecular
  dynamics with a thermo log and an unwrapped-coordinate trajectory.

Potentials come from the method (``pair_style`` and the potential file); LAMMPS finds
the file in the directory named by ``LAMMPS_POTENTIALS``, which the administrator sets
to the potentials directory of the LAMMPS installation (docs/modeling
program/lammps-properties.md).

Units: LAMMPS ``metal`` units (eV, Å, ps, bar). Results use eV, Å, eV/Å and eV/Å³ with
the physical sign (positive = tensile), rotated back from LAMMPS' box orientation to the
structure's own frame, like the other engines.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import (
    as_structure,
)
from backend.engines.workflow.adapters.analysis.units import EV_PER_A3_TO_GPA
from backend.engines.workflow.adapters.errors import (
    ToolMissing,
    log_tail,
)

BAR_TO_EV_A3 = 1e-4 / EV_PER_A3_TO_GPA
DATA_NAME, INPUT_NAME, LOG_NAME, FINAL_DUMP, TRAJ_DUMP = (
    "data.lmp",
    "in.lammps",
    "log.lammps",
    "final.dump",
    "traj.dump",
)
PAIR_STYLES = ("eam", "eam/alloy", "eam/fs", "tersoff", "sw")
ALLOWED_METHOD_KEYS = ("pair_style", "potential_file", "elements")
ISOLATED_BOX = 30.0  # Å: free atoms and molecules in a periodic box this wide
BOX_RELAX_CYCLES = 3
THERMO_EVERY = 10
FLOAT = "%22.14g"


# --- settings -------------------------------------------------------------------------


def _opt(parameters: dict, key: str, default, kind=float):
    value = parameters.get(key)
    return kind(default) if value in (None, "") else kind(value)


def lammps_settings(parameters: dict, method_settings: dict) -> dict:
    """The stage-independent settings every LAMMPS engine job receives
    (JSON-serializable)."""
    p = parameters

    def none_if(value):
        """None for an unset choice ("" or "none")."""
        return None if value in (None, "", "none") else value

    method = {
        k: v for k, v in (method_settings or {}).items() if k in ALLOWED_METHOD_KEYS
    }
    style = method.get("pair_style")
    if style not in PAIR_STYLES:
        raise ValueError(
            f"Unsupported LAMMPS pair style {style!r} (supported:"
            f" {', '.join(PAIR_STYLES)})."
        )
    if not re.fullmatch(r"[\w.+-]+", str(method.get("potential_file") or "")):
        raise ValueError(
            "The LAMMPS method needs a plain potential file name (no directories)."
        )
    return {
        "pair_style": style,
        "potential_file": method["potential_file"],
        "potential_elements": list(method.get("elements") or []),
        "max_force": _opt(p, "relax_fmax", 1e-3),
        "relax_steps": _opt(p, "relax_steps", 10000, int),
        "relax_cell": bool(p.get("relax_cell", True)),
        # structural / mechanical
        "eos_points": _opt(p, "eos_points", 9, int),
        "eos_strain": _opt(p, "eos_strain", 0.08),
        "elastic_strain": _opt(p, "elastic_strain", 0.005),
        "reference_box": ISOLATED_BOX,
        # surfaces
        "surface_miller": p.get("surface_miller") or "1 1 1",
        "slab_thickness": _opt(p, "slab_thickness", 15.0),
        "slab_vacuum": _opt(p, "slab_vacuum", 15.0),
        "adsorbate": None,
        # phonons, thermodynamics, thermal conductivity
        "phonon_min_length": _opt(p, "phonon_min_length", 15.0),
        "phonon_displacement": _opt(p, "phonon_displacement", 0.01),
        "thermal_t_max": _opt(p, "thermal_t_max", 1000.0),
        "qha_points": _opt(p, "qha_points", 7, int),
        "qha_strain": _opt(p, "qha_strain", 0.04),
        "kappa_method": p.get("kappa_method") or "green_kubo",
        "kappa_min_length": _opt(p, "kappa_min_length", 12.0),
        "kappa_mesh": _opt(p, "kappa_mesh", 15, int),
        "gk_steps": _opt(p, "gk_steps", 500000, int),
        "gk_correlation_ps": _opt(p, "gk_correlation_ps", 20.0),
        "gk_sample": _opt(p, "gk_sample", 5, int),
        "gk_min_length": _opt(p, "gk_min_length", 30.0),
        # molecular dynamics
        "md_ensemble": p.get("md_ensemble") or "NVT",
        "md_temperature": _opt(p, "md_temperature", 300.0),
        "md_steps": _opt(p, "md_steps", 50000, int),
        "md_timestep": _opt(p, "md_timestep", 1.0),
        "md_pressure": _opt(p, "md_pressure", 0.0),
        "md_min_length": _opt(p, "md_min_length", 25.0),
        "md_equilibration": _opt(p, "md_equilibration", 0.2),
        "md_dump_every": _opt(p, "md_dump_every", 100, int),
        "md_seed": _opt(p, "md_seed", 4928459, int),
        # defects
        "defect_min_length": _opt(p, "defect_min_length", 15.0),
        "defect_dopant": none_if(p.get("defect_dopant")),
        "defect_max_interstitials": _opt(p, "defect_max_interstitials", 2, int),
        "defect_charges": 0,
        "defect_dielectric": 1.0,
        "neb_images": _opt(p, "neb_images", 7, int),
        "neb_fmax": _opt(p, "neb_fmax", 0.02),
    }


def check_elements(structure, settings: dict) -> None:
    allowed = settings.get("potential_elements") or []
    missing = sorted(
        {site.specie.symbol for site in as_structure(structure)} - set(allowed)
    )
    if allowed and missing:
        raise ValueError(
            f"The potential {settings['potential_file']} has no parameters for "
            f"{', '.join(missing)} (it covers {', '.join(allowed)})."
        )


# --- input ----------------------------------------------------------------------------


@dataclass
class LammpsJob:
    """One LAMMPS run: structure (ASE frame), type order, script body and the box
    rotation."""

    structure: object
    kind: str  # "single", "relax", "md", "heat_flux"
    types: list[str]
    body: list[str]
    settings: dict
    cell: bool = False
    fixed: list[int] = field(default_factory=list)
    max_force: float = 1e-3

    def prism(self):
        from ase.calculators.lammps import Prism

        return Prism(np.asarray(self.structure.lattice.matrix, dtype=float))

    def pair_lines(self) -> list[str]:
        style, path = self.settings["pair_style"], self.settings["potential_file"]
        if style == "eam":
            if len(self.types) != 1:
                raise ValueError(
                    "pair_style eam (funcfl) files describe one element; use an"
                    " eam/alloy potential for alloys."
                )
            return ["pair_style eam", f"pair_coeff 1 1 {path}"]
        return [f"pair_style {style}", f"pair_coeff * * {path} {' '.join(self.types)}"]

    def script(self) -> str:
        lines = [
            "# input written by the platform's LAMMPS engine",
            "units metal",
            "atom_style atomic",
            "atom_modify map yes",
            "boundary p p p",
            f"read_data {DATA_NAME}",
            *self.pair_lines(),
            "neighbor 2.0 bin",
            "neigh_modify delay 0 every 1 check yes",
            (
                "thermo_style custom step pe ke etotal temp press vol pxx pyy pzz pxy"
                " pxz pyz"
            ),
            f"thermo_modify format float {FLOAT} norm no",
            *self.body,
        ]
        return "\n".join(lines) + "\n"

    def write(self, work: Path) -> None:
        from ase.io.lammpsdata import write_lammps_data
        from pymatgen.io.ase import AseAtomsAdaptor

        work.mkdir(parents=True, exist_ok=True)
        atoms = AseAtomsAdaptor.get_atoms(self.structure)
        with open(work / DATA_NAME, "w") as fd:
            write_lammps_data(
                fd,
                atoms,
                specorder=self.types,
                prismobj=self.prism(),
                force_skew=True,
                masses=True,
                units="metal",
                atom_style="atomic",
            )
        (work / INPUT_NAME).write_text(self.script())


FINAL = (
    f"write_dump all custom {FINAL_DUMP} id type x y z fx fy fz modify sort id format"
    f" float {FLOAT}"
)


def _minimize(settings: dict, max_force: float) -> list[str]:
    steps = int(settings["relax_steps"])
    return [
        f"thermo {THERMO_EVERY}",
        "min_style cg",
        "min_modify norm max",
        f"minimize 0.0 {max_force:g} {steps} {10 * steps}",
    ]


def make_job(
    structure,
    settings: dict,
    kind: str = "single",
    *,
    cell: bool = False,
    fixed: list[int] | None = None,
    max_force: float | None = None,
    body: list[str] | None = None,
) -> LammpsJob:
    s = as_structure(structure)
    check_elements(s, settings)
    types = sorted({site.specie.symbol for site in s})
    tol = float(max_force or settings["max_force"])
    fixed = sorted(set(fixed or []))
    lines: list[str] = []
    if fixed:
        lines += [
            f"group frozen id {' '.join(str(i + 1) for i in fixed)}",
            "fix freeze frozen setforce 0.0 0.0 0.0",
        ]
    if body is not None:
        lines += body
    elif kind == "single":
        lines += ["run 0"]
    elif kind == "relax":
        if cell:
            for _ in range(BOX_RELAX_CYCLES):
                lines += [
                    "fix relaxbox all box/relax tri 0.0 vmax 0.001",
                    *_minimize(settings, tol),
                    "unfix relaxbox",
                ]
        lines += _minimize(settings, tol)
    if kind in ("single", "relax"):
        lines.append(FINAL)
    return LammpsJob(
        structure=s,
        kind=kind,
        types=types,
        body=lines,
        settings=settings,
        cell=cell,
        fixed=fixed,
        max_force=tol,
    )


def isolated(element_or_molecule, settings: dict):
    """Periodic cubic box ``ISOLATED_BOX`` wide around an atom or ASE molecule (as a
    pymatgen Structure)."""
    from ase import Atoms
    from pymatgen.io.ase import AseAtomsAdaptor

    atoms = (
        Atoms(element_or_molecule, positions=[[0, 0, 0]])
        if isinstance(element_or_molecule, str)
        else element_or_molecule.copy()
    )
    atoms.set_cell([ISOLATED_BOX] * 3)
    atoms.center()
    atoms.pbc = True
    return AseAtomsAdaptor.get_structure(atoms)


# --- running --------------------------------------------------------------------------


def command() -> list[str]:
    """argv that starts LAMMPS (atomate2's LAMMPS_MPICMD + LAMMPS_CMD)."""
    try:
        from atomate2 import SETTINGS

        cmd = getattr(SETTINGS, "LAMMPS_CMD", None) or "lmp"
        mpi = getattr(SETTINGS, "LAMMPS_MPICMD", None) or ""
    except Exception:  # noqa: BLE001 - atomate2 absent on a worker
        cmd, mpi = "lmp", ""
    argv = shlex.split(cmd)
    exe = argv[0] if argv else "lmp"
    if not (Path(exe).is_file() or shutil.which(exe)):
        raise ToolMissing(
            f"No such file: LAMMPS ({exe}) was not found on the compute node (set"
            " LAMMPS_CMD in the atomate2 configuration, e.g. 'lmp' or"
            " '/opt/lammps/bin/lmp', or add LAMMPS to PATH)."
        )
    return [*shlex.split(mpi), *argv]


def check_potential(settings: dict) -> None:
    directory = os.environ.get("LAMMPS_POTENTIALS")
    if not directory:
        raise ToolMissing(
            "LAMMPS_POTENTIALS is not set on the compute node: it must name the"
            " directory with the potential files (the potentials/ directory of the"
            " LAMMPS installation)."
        )
    if not (Path(directory) / settings["potential_file"]).is_file():
        raise ToolMissing(
            f"No such file: the potential {settings['potential_file']} is not in"
            f" {directory} (LAMMPS_POTENTIALS)."
        )


class LammpsRunner:
    """Runs LAMMPS in a sub-directory of the job directory (one per calculation)."""

    def lammps(self, job: LammpsJob, name: str) -> Path:
        check_potential(job.settings)
        work = Path.cwd() / name
        job.write(work)
        argv = [*command(), "-in", INPUT_NAME, "-log", LOG_NAME, "-screen", "none"]
        with (
            open(work / "lammps.stdout", "w") as out,
            open(work / "lammps.stderr", "w") as err,
        ):
            proc = subprocess.run(argv, cwd=work, stdout=out, stderr=err, check=False)
        log = work / LOG_NAME
        done = (
            log.exists()
            and "Total wall time" in log.read_text(errors="replace")[-3000:]
        )
        if proc.returncode != 0 or not done:
            raise RuntimeError(
                f"LAMMPS failed in {name} (exit code {proc.returncode}). End of"
                f" {LOG_NAME}:\n{log_tail(log)}"
            )
        return work

    # results of single points and minimizations (tests replace these two)
    def ground_state(self, job: LammpsJob, name: str) -> dict:
        return read_result(self.lammps(job, name), job)

    def relax(self, job: LammpsJob, name: str) -> tuple[dict, dict, list[dict]]:
        work = self.lammps(job, name)
        result = read_result(work, job)
        history = [
            {"energy": e, "forces": None}
            for e in thermo(work / LOG_NAME).get("PotEng", [])
        ]
        return result["structure"], result, history


RUNNER = LammpsRunner()


# --- reading log.lammps and dumps -----------------------------------------------------


def thermo_blocks(path: Path) -> list[dict[str, np.ndarray]]:
    """Every thermo table of ``log.lammps`` as {column: values} (a table ends at its
    first non-numeric line)."""
    blocks, header, rows = [], None, []

    def close():
        if header and rows:
            blocks.append(
                {
                    h: np.asarray([r[i] for r in rows], dtype=float)
                    for i, h in enumerate(header)
                }
            )

    for line in Path(path).read_text(errors="replace").splitlines():
        parts = line.split()
        if parts and parts[0] == "Step":
            close()
            header, rows = parts, []
            continue
        if header is None:
            continue
        try:
            row = [float(x) for x in parts]
        except ValueError:
            row = None
        if row is not None and len(row) == len(header):
            rows.append(row)
            continue
        close()
        header, rows = None, []
    close()
    return blocks


def thermo(path: Path) -> dict[str, list[float]]:
    """All thermo tables of a log concatenated column by column."""
    out: dict[str, list[float]] = {}
    for block in thermo_blocks(path):
        for key, values in block.items():
            out.setdefault(key, []).extend(values.tolist())
    return out


def _box(lines: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """(LAMMPS cell matrix rows a, b, c; origin) from the three BOX BOUNDS lines of a
    dump."""
    vals = [[float(x) for x in ln.split()] for ln in lines]
    if len(vals[0]) == 3:
        (xlo_b, xhi_b, xy), (ylo_b, yhi_b, xz), (zlo, zhi, yz) = vals
    else:
        (xlo_b, xhi_b), (ylo_b, yhi_b), (zlo, zhi) = vals
        xy = xz = yz = 0.0
    xlo, xhi = xlo_b - min(0.0, xy, xz, xy + xz), xhi_b - max(0.0, xy, xz, xy + xz)
    ylo, yhi = ylo_b - min(0.0, yz), yhi_b - max(0.0, yz)
    cell = np.array(
        [[xhi - xlo, 0, 0], [xy, yhi - ylo, 0], [xz, yz, zhi - zlo]], dtype=float
    )
    return cell, np.array([xlo, ylo, zlo])


def read_dump(path: Path) -> list[dict]:
    """Frames of a text dump: {step, cell, origin, ids, types, columns {name: array}}
    (sorted by id)."""
    lines = Path(path).read_text().splitlines()
    frames, i = [], 0
    while i < len(lines):
        if not lines[i].startswith("ITEM: TIMESTEP"):
            i += 1
            continue
        step = int(lines[i + 1].split()[0])
        n = int(lines[i + 3].split()[0])
        cell, origin = _box(lines[i + 5 : i + 8])
        names = lines[i + 8].split()[2:]
        data = np.array(
            [[float(x) for x in ln.split()] for ln in lines[i + 9 : i + 9 + n]]
        )
        order = np.argsort(data[:, names.index("id")])
        data = data[order]
        frames.append(
            {
                "step": step,
                "cell": cell,
                "origin": origin,
                "ids": data[:, names.index("id")].astype(int),
                "types": data[:, names.index("type")].astype(int),
                "columns": {name: data[:, k] for k, name in enumerate(names)},
            }
        )
        i += 9 + n
    return frames


def frame_structure(frame: dict, job: LammpsJob, prism=None, keys=("x", "y", "z")):
    """pymatgen Structure (structure's own frame) of a dump frame of ``job``."""
    from pymatgen.core import Lattice, Structure

    prism = prism or job.prism()
    cell = (
        prism.update_cell(frame["cell"])
        if job.cell
        else np.asarray(job.structure.lattice.matrix)
    )
    rot = prism.rot_mat
    lmp = np.column_stack([frame["columns"][k] for k in keys]) - frame["origin"]
    positions = lmp @ rot.T
    species = [job.types[t - 1] for t in frame["types"]]
    return Structure(Lattice(cell), species, positions, coords_are_cartesian=True)


def read_result(work: Path, job: LammpsJob) -> dict:
    """Energy, forces, stress and structure of a single point or minimization (last
    thermo row, final dump)."""
    table = thermo(Path(work) / LOG_NAME)
    if not table.get("PotEng"):
        raise RuntimeError("log.lammps has no thermo output (PotEng).")
    prism = job.prism()
    frame = read_dump(Path(work) / FINAL_DUMP)[-1]
    structure = frame_structure(frame, job, prism)
    forces = (
        np.column_stack([frame["columns"][k] for k in ("fx", "fy", "fz")])
        @ prism.rot_mat.T
    )
    p = {k: table[k][-1] for k in ("Pxx", "Pyy", "Pzz", "Pxy", "Pxz", "Pyz")}
    pressure_lmp = np.array(
        [
            [p["Pxx"], p["Pxy"], p["Pxz"]],
            [p["Pxy"], p["Pyy"], p["Pyz"]],
            [p["Pxz"], p["Pyz"], p["Pzz"]],
        ]
    )
    stress = -prism.tensor2_to_ase(pressure_lmp) * BAR_TO_EV_A3  # physical sign, eV/Å³
    return {
        "energy": float(table["PotEng"][-1]),
        "forces": forces.tolist(),
        "stress": stress.tolist(),
        "n_atoms": len(structure),
        "structure": structure.as_dict(),
        "dir_name": str(work),
        "efermi": None,
        "bandgap": None,
        "charges": {},
        "magnetization": None,
    }


# --- the operations every engine needs ------------------------------------------------


def ground_state(structure, settings: dict, name: str, **_) -> dict:
    """Energy, forces and stress of one structure."""
    return RUNNER.ground_state(make_job(structure, settings, "single"), name)


def relax(
    structure,
    settings: dict,
    name: str,
    *,
    cell: bool = False,
    fixed: list[int] | None = None,
    max_force: float | None = None,
    **_,
) -> tuple[dict, dict, list[dict]]:
    """Minimize positions (and the cell when ``cell``); returns (structure dict,
    final result, history)."""
    s = as_structure(structure)
    if fixed is not None and len(set(fixed)) >= len(s) and not cell:
        return s.as_dict(), ground_state(s, settings, name), []
    job = make_job(s, settings, "relax", cell=cell, fixed=fixed, max_force=max_force)
    relaxed, result, history = RUNNER.relax(job, name)
    movable = [i for i in range(len(s)) if i not in set(job.fixed)]
    max_f = max(
        (float(np.linalg.norm(result["forces"][i])) for i in movable), default=0.0
    )
    if max_f > max(10 * job.max_force, 0.05):
        raise RuntimeError(
            f"Minimization did not converge for {name} (max force {max_f:.2e} eV/Å)."
        )
    return relaxed, result, history


def base_document(structure, **extra) -> dict:
    return {
        "structure": as_structure(structure).as_dict(),
        "program": "lammps",
        "dir_name": str(Path.cwd()),
        **extra,
    }


def task_document(
    structure, result: dict, history: list[dict] | None = None, **extra
) -> dict:
    """Summary-shaped document (``output`` with energy, forces, stress, structure and
    ionic steps)."""
    s = as_structure(result.get("structure") or structure)
    stress_kbar = (
        None
        if result.get("stress") is None
        else (-np.asarray(result["stress"]) * EV_PER_A3_TO_GPA * 10).round(4).tolist()
    )
    return base_document(
        s,
        output={
            "energy": result["energy"],
            "energy_per_atom": result["energy"] / len(s),
            "structure": s.as_dict(),
            "forces": result["forces"],
            "stress": stress_kbar,
            "bandgap": None,
            "efermi": None,
            "ionic_steps": [{"energy": h["energy"]} for h in (history or [])],
        },
        **extra,
    )
