"""CP2K building blocks for the property engines (runs on the compute nodes).

Every CP2K property engine (equation of state, elastic constants, phonons, defects,
molecular dynamics, ...) is a sequence of CP2K runs. This module is the one place that
turns a pymatgen ``Structure`` plus the request's settings into a CP2K input, runs CP2K
and reads the results:

* :func:`make_input`    input set from atomate2's own CP2K input generator
  (``StaticSetGenerator`` with the request's cutoffs, k-points, functional, hybrid and
  dispersion settings), so the engines use exactly the basis sets and GTH potentials of
  the atomate2 stages; options add run types, charge, multiplicity, moments and printed
  properties.
* :data:`RUNNER`        runs ``cp2k -i cp2k.inp -o cp2k.out`` (:class:`Cp2kRunner`);
  tests swap in a stand-in, exactly as the QE and ABINIT engines.
* :func:`ground_state`  energy, forces, stress, gap, Fermi level, Mulliken/Hirshfeld
  charges and spin moments.
* :func:`relax`         CP2K's own optimizer (GEO_OPT, CELL_OPT for the cell), final
  structure from the trajectory and cell files.

The command is atomate2's ``CP2K_CMD`` (configuration file or ``ATOMATE2_CP2K_CMD``),
the same one the atomate2 stages use; it may include the MPI launcher (``srun
cp2k.psmp``). A missing executable fails the stage with a message naming it
(docs/modeling program/cp2k-properties.md).

Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the
physical sign (positive = tensile; CP2K prints the opposite sign), like the QE and
ABINIT engines, so that the shared analysis helpers work for every program.
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import warnings
from pathlib import Path

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import as_structure
from backend.engines.workflow.adapters.analysis.units import BOHR_A, EV_PER_A3_TO_GPA
from backend.engines.workflow.adapters.errors import (
    ToolMissing,
    log_tail,
)

HA_EV = 27.211386245988
HA_BOHR_TO_EV_A = HA_EV / BOHR_A
DEBYE_EA = 0.20819433622  # 1 Debye in e·Å
INPUT_NAME, OUTPUT_NAME, PROJECT = "cp2k.inp", "cp2k.out", "CP2K"
ALLOWED_METHOD_KEYS = ("xc_functionals", "hybrid", "vdw")
DEFAULT_MAX_FORCE = 4.5e-4  # Ha/Bohr, CP2K's default geometry convergence


# --- settings -------------------------------------------------------------------------


def _opt(parameters: dict, key: str, default, kind=float):
    value = parameters.get(key)
    return kind(default) if value in (None, "") else kind(value)


def cp2k_settings(parameters: dict, method_settings: dict) -> dict:
    """The stage-independent settings every CP2K engine job receives
    (JSON-serializable)."""
    p = parameters

    def none_if(value):
        """None for an unset choice ("" or "none")."""
        return None if value in (None, "", "none") else value

    method = {
        k: v for k, v in (method_settings or {}).items() if k in ALLOWED_METHOD_KEYS
    }
    return {
        "xc_functionals": method.get("xc_functionals") or ["PBE"],
        "hybrid": method.get("hybrid"),  # e.g. {"hybrid_functional": "HSE06"}
        "vdw": method.get("vdw"),  # e.g. "DFTD3(BJ)"
        "cutoff": _opt(p, "cutoff", 500),
        "rel_cutoff": _opt(p, "rel_cutoff", 50),
        "eps_scf": _opt(p, "eps_scf", 1e-6),
        "kpoint_density": _opt(p, "kpoint_density", 64, int),
        "smearing": bool(p.get("smearing", False)),
        "max_force": _opt(p, "max_force", DEFAULT_MAX_FORCE),
        "relax_steps": _opt(p, "relax_steps", 200, int),
        "dos_kpoint_density": _opt(p, "dos_kpoint_density", 300, int),
        # structural / mechanical
        "eos_points": _opt(p, "eos_points", 7, int),
        "eos_strain": _opt(p, "eos_strain", 0.06),
        "elastic_strain": _opt(p, "elastic_strain", 0.01),
        "reference_box": _opt(p, "reference_box", 12.0),
        # electronic
        "gamma_min_length": _opt(p, "gamma_min_length", 12.0),
        "pdos_nlumo": _opt(p, "pdos_nlumo", 20, int),
        # surfaces
        "surface_miller": p.get("surface_miller") or "1 1 1",
        "slab_thickness": _opt(p, "slab_thickness", 10.0),
        "slab_vacuum": _opt(p, "slab_vacuum", 15.0),
        "adsorbate": none_if(p.get("adsorbate")),
        # phonons, thermodynamics, molecular dynamics
        "phonon_min_length": _opt(p, "phonon_min_length", 10.0),
        "phonon_displacement": _opt(p, "phonon_displacement", 0.01),
        "thermal_t_max": _opt(p, "thermal_t_max", 1000.0),
        "qha_points": _opt(p, "qha_points", 5, int),
        "qha_strain": _opt(p, "qha_strain", 0.03),
        "md_ensemble": p.get("md_ensemble") or "NVT",
        "md_temperature": _opt(p, "md_temperature", 300.0),
        "md_steps": _opt(p, "md_steps", 2000, int),
        "md_timestep": _opt(p, "md_timestep", 1.0),
        "md_pressure": _opt(p, "md_pressure", 0.0),
        "md_min_length": _opt(p, "md_min_length", 10.0),
        "md_equilibration": _opt(p, "md_equilibration", 0.2),
        # defects
        "defect_min_length": _opt(p, "defect_min_length", 10.0),
        "defect_dopant": none_if(p.get("defect_dopant")),
        "defect_max_interstitials": _opt(p, "defect_max_interstitials", 1, int),
        "defect_charges": _opt(p, "defect_charges", 2, int),
        "defect_dielectric": _opt(p, "defect_dielectric", 10.0),
        "neb_images": _opt(p, "neb_images", 5, int),
        "neb_fmax": _opt(p, "neb_fmax", 0.05),
        # correlation, excited states, transport
        "hubbard_u": _opt(p, "hubbard_u", 4.0),
        "hubbard_j": _opt(p, "hubbard_j", 0.0),
        "tddfpt_states": _opt(p, "tddfpt_states", 10, int),
        "optics_broadening": _opt(p, "optics_broadening", 0.1),
        "transport_tau": _opt(p, "transport_tau_fs", 10.0) * 1e-15,
        "transport_t_max": _opt(p, "transport_t_max", 800.0),
    }


def generator_settings(settings: dict, extra: dict | None = None) -> dict:
    """``user_input_settings`` of atomate2's CP2K input generators (DftSet keyword
    arguments and ``activate_*``/``print_*`` switches) for the request's settings."""
    out = {
        "cutoff": settings["cutoff"],
        "rel_cutoff": settings["rel_cutoff"],
        "eps_scf": settings["eps_scf"],
        "smearing": bool(settings["smearing"]),
        "xc_functionals": list(settings["xc_functionals"]),
    }
    if settings.get("hybrid"):
        out["activate_hybrid"] = dict(settings["hybrid"])
    if settings.get("vdw"):
        out["activate_vdw_potential"] = {
            "dispersion_functional": "PAIR_POTENTIAL",
            "potential_type": settings["vdw"],
        }
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = value
    return out


def hybrid_options(structure) -> dict:
    """Truncation radius of the exact exchange: at most half the smallest
    perpendicular width of the cell."""
    from pymatgen.io.cp2k.utils import get_truncated_coulomb_cutoff

    return {
        "cutoff_radius": float(
            min(8.0, get_truncated_coulomb_cutoff(as_structure(structure)))
        )
    }


def make_input(
    structure,
    settings: dict,
    *,
    run_type: str = "ENERGY_FORCE",
    kpoints: str | int | None = None,
    charge: float = 0,
    multiplicity: int = 0,
    moments=None,
    extra: dict | None = None,
    overrides: dict | None = None,
):
    """atomate2 ``Cp2kInputSet`` for ``structure``.

    ``kpoints``: None = the request's SCF density, an int = another reciprocal density,
    "gamma" = Γ only (no KPOINTS section, the fast Γ code path for supercells, slabs and
    molecules in a box). ``motion`` settings of GEO_OPT/CELL_OPT/MD runs go into
    ``extra["activate_motion"]``. ``moments`` (μB per site) become separate atomic kinds
    with MAGNETIZATION. ``overrides`` are nested section updates applied last.
    """
    from atomate2.cp2k.sets.core import StaticSetGenerator

    s = as_structure(structure).copy()
    if moments is not None:
        s.add_site_property("magmom", [float(m) for m in moments])
    elif "magmom" in s.site_properties:
        s.remove_site_property("magmom")
    # CP2K's ADMM hybrids run at the Γ point
    if kpoints == "gamma" or settings.get("hybrid"):
        kpoint_settings = None
    else:
        kpoint_settings = {
            "reciprocal_density": int(kpoints or settings["kpoint_density"])
        }
    user = generator_settings(
        settings,
        {"run_type": run_type, "multiplicity": int(multiplicity), **(extra or {})},
    )
    if "activate_hybrid" in user:
        user["activate_hybrid"] = {**hybrid_options(s), **user["activate_hybrid"]}
    if overrides:
        user["override_default_params"] = overrides
    generator = StaticSetGenerator(
        user_input_settings=user,
        user_kpoints_settings=kpoint_settings,
        sort_structure=False,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        input_set = generator.get_input_set(s)
        inp = input_set.cp2k_input
        inp["GLOBAL"]["RUN_TYPE"] = run_type
        inp["GLOBAL"]["PROJECT_NAME"] = PROJECT
        if charge:
            inp.set_charge(int(charge))
    return input_set


def input_text(input_set) -> str:
    return input_set.cp2k_input.get_str()


# --- running --------------------------------------------------------------------------


def command() -> list[str]:
    """argv prefix that starts CP2K (atomate2's CP2K_CMD, possibly with the MPI
    launcher)."""
    try:
        from atomate2 import SETTINGS

        cmd = getattr(SETTINGS, "CP2K_CMD", None) or "cp2k.psmp"
    except Exception:  # noqa: BLE001 - atomate2 absent on a worker: plain name on PATH
        cmd = "cp2k.psmp"
    argv = shlex.split(cmd)
    exe = next((a for a in argv if "cp2k" in Path(a).name), argv[-1])
    if not (Path(exe).is_file() or shutil.which(exe)):
        raise ToolMissing(
            f"No such file: CP2K ({exe}) was not found on the compute node (set"
            " CP2K_CMD in the atomate2 configuration, e.g. 'srun cp2k.psmp', or add"
            " CP2K to PATH)."
        )
    return argv


def find_output(work: Path, pattern: str, *, required: bool = True) -> Path | None:
    """The newest file of ``work`` matching the glob ``pattern`` (e.g.
    "*-ELECTRON_DENSITY-1_0.cube")."""
    hits = sorted(
        (p for p in Path(work).glob(pattern) if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    if not hits and required:
        raise FileNotFoundError(
            f"No such file: CP2K produced no {pattern} file in {work}."
        )
    return hits[-1] if hits else None


class Cp2kRunner:
    """Runs CP2K in a sub-directory of the job directory (one per calculation)."""

    def cp2k(self, input_set, name: str) -> Path:
        work = Path.cwd() / name
        input_set.write_input(work, make_dir=True, overwrite=True)
        argv = [*command(), "-i", INPUT_NAME, "-o", OUTPUT_NAME]
        with (
            open(work / "cp2k.stdout", "w") as out,
            open(work / "cp2k.stderr", "w") as err,
        ):
            proc = subprocess.run(argv, cwd=work, stdout=out, stderr=err, check=False)
        output = work / OUTPUT_NAME
        done = (
            output.exists()
            and "PROGRAM ENDED AT" in output.read_text(errors="replace")[-5000:]
        )
        if proc.returncode != 0 or not done:
            raise RuntimeError(
                f"CP2K failed in {name} (exit code {proc.returncode}). End of"
                f" {OUTPUT_NAME}:\n{log_tail(output)}"
            )
        return work

    # results of plain ground states and relaxations (tests replace these two with EMT)
    def ground_state(self, input_set, name: str) -> dict:
        work = self.cp2k(input_set, name)
        return read_result(work, input_set.cp2k_input.structure)

    def relax(self, input_set, name: str) -> tuple[dict, dict, list[dict]]:
        work = self.cp2k(input_set, name)
        return read_relaxation(work, input_set.cp2k_input.structure)


RUNNER = Cp2kRunner()


# --- reading CP2K output (CP2K 9 ... 2025 formats) ------------------------------------

_NUM = r"(-?\d+\.\d*(?:[EeDd][-+]?\d+)?)"
_ENERGY = re.compile(
    r"ENERGY\|\s+Total FORCE_EVAL \( \w+ \) energy \[(?:a\.u\.|hartree)\]:?\s+" + _NUM
)
_GAP = re.compile(r"HOMO\s*-\s*LUMO gap \[eV\]\s*:\s*" + _NUM)
_BAND_GAP = re.compile(r"Band gap\s*(?:\[eV\])?\s*:?\s*" + _NUM)
_FERMI = re.compile(
    r"Fermi [Ee]nergy\s*(\[eV\]|\[a\.u\.\]|\[hartree\])?\s*:?\s*" + _NUM
)


def _float(text: str) -> float:
    return float(text.replace("D", "E").replace("d", "e"))


def read_energy(text: str) -> float:
    hits = _ENERGY.findall(text)
    if not hits:
        raise RuntimeError(
            "CP2K output has no 'ENERGY| Total FORCE_EVAL' line (SCF not converged?)."
        )
    return _float(hits[-1]) * HA_EV


def read_forces(text: str, n_atoms: int) -> list[list[float]] | None:
    """Forces of the last force evaluation in eV/Å (old 'ATOMIC FORCES in [a.u.]' and
    new 'FORCES|' tables)."""
    lines = text.splitlines()
    starts = [
        i
        for i, line in enumerate(lines)
        if "ATOMIC FORCES in" in line or re.search(r"FORCES\|\s+Atomic forces", line)
    ]
    if not starts:
        return None
    rows = []
    for line in lines[starts[-1] + 1 :]:
        new = re.match(r"\s*FORCES\|\s+(\d+)\s+" + r"\s+".join([_NUM] * 3), line)
        old = re.match(
            r"\s*(\d+)\s+\d+\s+[A-Za-z]+\w*\s+" + r"\s+".join([_NUM] * 3) + r"\s*$",
            line,
        )
        hit = new or old
        if hit:
            rows.append([_float(x) * HA_BOHR_TO_EV_A for x in hit.groups()[1:4]])
            if len(rows) == n_atoms:
                break
        elif (
            rows or "SUM OF ATOMIC FORCES" in line or re.search(r"FORCES\|\s+Sum", line)
        ) and rows:
            break
    return rows if len(rows) == n_atoms else None


def read_stress(text: str) -> list[list[float]] | None:
    """Last stress tensor in eV/Å³, physical sign (CP2K prints GPa with the opposite
    sign)."""
    lines = text.splitlines()
    starts = [
        i
        for i, line in enumerate(lines)
        if re.search(r"STRESS\|\s+Analytical stress tensor \[GPa\]", line)
        or re.search(r"STRESS\|\s+Numerical stress tensor \[GPa\]", line)
        or re.match(r"\s*STRESS TENSOR \[GPa", line)
    ]
    if not starts:
        return None
    rows = []
    for line in lines[starts[-1] + 1 : starts[-1] + 8]:
        hit = re.match(
            r"\s*(?:STRESS\|\s+)?([xyzXYZ])\s+" + r"\s+".join([_NUM] * 3), line
        )
        if hit:
            rows.append([-_float(v) / EV_PER_A3_TO_GPA for v in hit.groups()[1:]])
        if len(rows) == 3:
            return rows
    return None


def read_band_edges(text: str) -> dict:
    """Gap (eV) and Fermi level (eV) of the last SCF; None when CP2K printed none."""
    gaps = _GAP.findall(text) or _BAND_GAP.findall(text)
    fermi = _FERMI.findall(text)
    efermi = None
    if fermi:
        unit, value = fermi[-1]
        efermi = _float(value) * (1.0 if unit == "[eV]" else HA_EV)
    gap = None
    if gaps:
        values = (
            [_float(g) for g in gaps[-2:]]
            if "UKS" in text[:20000]
            else [_float(gaps[-1])]
        )
        gap = max(0.0, min(values))
    return {"bandgap": gap, "efermi": efermi}


def _table(text: str, header: str, stop: str) -> list[list[str]]:
    """Rows (split) of the last table after ``header`` until a line containing
    ``stop``."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if header in line]
    if not starts:
        return []
    rows = []
    for line in lines[starts[-1] + 1 :]:
        if stop in line:
            break
        parts = line.split()
        if parts and parts[0].isdigit() and len(parts) >= 4:
            rows.append(parts)
    return rows


_DIPOLE = re.compile(
    r"Dipole moment \[Debye\]\s*\n\s*X=\s*"
    + _NUM
    + r"\s+Y=\s*"
    + _NUM
    + r"\s+Z=\s*"
    + _NUM
)


def read_dipole(text: str) -> list[float] | None:
    """Last cell dipole (MOMENTS print; Berry phase with PERIODIC) in e·Å; defined
    modulo e·(lattice vector)."""
    hits = _DIPOLE.findall(text)
    return [_float(v) * DEBYE_EA for v in hits[-1]] if hits else None


def read_charges(text: str) -> dict:
    """Mulliken and Hirshfeld net charges (e) and spin moments (μB) per atom of the
    last SCF."""
    out: dict = {}
    mull = _table(text, "Mulliken Population Analysis", "Total charge")
    if mull:
        nums = [[_float(x) for x in r[3:]] for r in mull]
        out["mulliken"] = [n[-2] if len(n) >= 4 else n[-1] for n in nums]
        if all(len(n) >= 4 for n in nums):
            out["mulliken_spin"] = [n[-1] for n in nums]
    hirsh = _table(text, "Hirshfeld Charges", "Total Charge")
    if hirsh:
        nums = [[_float(x) for x in r[3:]] for r in hirsh]
        out["hirshfeld"] = [n[-1] for n in nums]
        if all(len(n) >= 5 for n in nums):
            out["hirshfeld_spin"] = [n[-2] for n in nums]
    return out


def magnetization(charges: dict) -> dict | None:
    spins = charges.get("mulliken_spin") or charges.get("hirshfeld_spin")
    if not spins:
        return None
    return {
        "total_mu_b": float(sum(spins)),
        "absolute_mu_b": float(sum(abs(s) for s in spins)),
        "site_moments_mu_b": [float(s) for s in spins],
    }


def read_result(work: Path, structure) -> dict:
    """Energy, forces, stress, gap, Fermi level, charges and moments of a finished
    CP2K run."""
    s = as_structure(structure)
    text = (Path(work) / OUTPUT_NAME).read_text(errors="replace")
    charges = read_charges(text)
    forces = read_forces(text, len(s))
    return {
        "energy": read_energy(text),
        "forces": forces if forces is not None else [[0.0] * 3] * len(s),
        "stress": read_stress(text),
        "n_atoms": len(s),
        **read_band_edges(text),
        "charges": charges,
        "magnetization": magnetization(charges),
        "dipole": read_dipole(text),
        "structure": s.as_dict(),
        "dir_name": str(work),
    }


def read_frames(path: Path) -> list[tuple[list[str], np.ndarray, float | None]]:
    """(symbols, positions Å, energy eV) of every frame of a CP2K xyz trajectory."""
    lines = Path(path).read_text().splitlines()
    frames, i = [], 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        n = int(lines[i].split()[0])
        comment = lines[i + 1]
        energy = re.search(r"E\s*=\s*" + _NUM, comment)
        block = [ln.split() for ln in lines[i + 2 : i + 2 + n]]
        frames.append(
            (
                [b[0] for b in block],
                np.array([[float(x) for x in b[1:4]] for b in block]),
                _float(energy.group(1)) * HA_EV if energy else None,
            )
        )
        i += 2 + n
    return frames


def read_cells(path: Path) -> list[np.ndarray]:
    """Cell matrices (Å) of every step of a CP2K ``.cell`` file."""
    data = np.atleast_2d(np.loadtxt(path))
    return [row[2:11].reshape(3, 3) for row in data]


def read_relaxation(work: Path, structure) -> tuple[dict, dict, list[dict]]:
    """(final structure, final result, history [{energy}]) of a GEO_OPT/CELL_OPT run."""
    from pymatgen.core import Lattice, Structure

    s = as_structure(structure)
    result = read_result(work, s)
    traj = find_output(work, f"{PROJECT}-pos-1.xyz", required=False)
    history: list[dict] = []
    final = s
    if traj is not None:
        frames = read_frames(traj)
        history = [{"energy": e, "forces": None} for _, _, e in frames if e is not None]
        cell_file = find_output(work, f"{PROJECT}-1.cell", required=False)
        lattice = (
            Lattice(read_cells(cell_file)[-1]) if cell_file is not None else s.lattice
        )
        symbols, positions, _ = frames[-1]
        final = Structure(lattice, symbols, positions, coords_are_cartesian=True)
    result["structure"] = final.as_dict()
    return final.as_dict(), result, history


# --- the two operations every engine needs --------------------------------------------


def ground_state(structure, settings: dict, name: str, **options) -> dict:
    """Energy, forces, stress, gap, charges and moments of one structure
    (``make_input`` options)."""
    return RUNNER.ground_state(make_input(structure, settings, **options), name)


def relax(
    structure,
    settings: dict,
    name: str,
    *,
    cell: bool = False,
    fixed: list[int] | None = None,
    max_force: float | None = None,
    **options,
) -> tuple[dict, dict, list[dict]]:
    """Relax positions (and the cell when ``cell``) with CP2K's BFGS (GEO_OPT /
    CELL_OPT).

    Atoms in ``fixed`` (0-based) stay in place. Returns (relaxed structure dict,
    final result, history); raises RuntimeError when the remaining force is above
    twice the threshold."""
    s = as_structure(structure)
    tol = float(max_force or settings["max_force"])
    movable = [i for i in range(len(s)) if i not in set(fixed or [])]
    if not movable and not cell:
        result = ground_state(s, settings, name, **options)
        return s.as_dict(), result, []
    extra = dict(options.pop("extra", None) or {})
    extra["activate_motion"] = {
        "max_force": tol,
        "rms_force": tol * 2 / 3,
        "max_iter": settings["relax_steps"],
        "optimizer": "BFGS",
        "trust_radius": 0.1,
    }
    overrides = dict(options.pop("overrides", None) or {})
    if fixed:
        overrides = _merge(
            overrides,
            {
                "MOTION": {
                    "CONSTRAINT": {
                        "FIXED_ATOMS": {"LIST": " ".join(str(i + 1) for i in fixed)}
                    }
                }
            },
        )
    relaxed, result, history = RUNNER.relax(
        make_input(
            s,
            settings,
            run_type="CELL_OPT" if cell else "GEO_OPT",
            extra=extra,
            overrides=overrides or None,
            **options,
        ),
        name,
    )
    max_f = max(
        (
            float(np.linalg.norm(f))
            for i, f in enumerate(result["forces"])
            if i in set(movable)
        ),
        default=0.0,
    )
    if movable and max_f / HA_BOHR_TO_EV_A > 2.0 * tol and not cell:
        raise RuntimeError(
            f"Geometry optimization did not converge: {settings['relax_steps']} steps"
            f" reached (max force {max_f / HA_BOHR_TO_EV_A:.2e} Ha/Bohr > {tol:g}) for"
            f" {name}."
        )
    return relaxed, result, history


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = (
            _merge(out[k], v)
            if isinstance(v, dict) and isinstance(out.get(k), dict)
            else v
        )
    return out


def base_document(structure, **extra) -> dict:
    return {
        "structure": as_structure(structure).as_dict(),
        "program": "cp2k",
        "dir_name": str(Path.cwd()),
        **extra,
    }
