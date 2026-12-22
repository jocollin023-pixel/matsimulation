"""ABINIT building blocks for the property engines (runs on the compute nodes).

Every ABINIT property engine (equation of state, DFPT phonons, optics, defects, GW, ...)
is a sequence of ABINIT runs. This module is the one place that turns a pymatgen
``Structure`` plus the request's settings into an ABINIT input (abipy ``AbinitInput``
from the abipy factories), runs the ABINIT executables and reads the results back with
abipy:

* :func:`make_input`      ground-state input (abipy ``scf_input``) with the request's
  cutoff, k-points, spin, smearing and pseudopotentials; ``extra`` adds or removes
  ABINIT variables.
* :data:`RUNNER`          runs ``abinit``, ``mrgddb``, ``anaddb`` and ``optic``
  (:class:`AbinitRunner`); tests swap in a stand-in, exactly as the QE engines swap pw.x
  for EMT.
* :func:`ground_state`    energy, forces, stress, Fermi level, gap and magnetic moments
  of one structure (GSR.nc and DEN.nc through abipy).
* :func:`relax`           ABINIT's own optimizer (``ionmov 22``; ``optcell 2`` for the
  cell), history from HIST.nc.

Executables come from the same settings atomate2 already uses for the ABINIT stages
(``ABINIT_CMD``, ``ABINIT_MPIRUN_CMD``, ``ABINIT_MRGDDB_CMD``, ``ABINIT_ANADDB_CMD`` in
atomate2's configuration or environment); ``optic`` is looked up next to ``abinit``
unless ``ABINIT_OPTIC_CMD`` is set. A missing program fails the stage with a message
naming it (docs/modeling program/abinit-properties.md).

Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the
physical sign (positive = tensile), like the QE engines, so that the shared analysis
helpers work for both programs.
"""

from __future__ import annotations

import os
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
EV_A_TO_HA_BOHR = BOHR_A / HA_EV  # force conversion eV/Å -> Ha/Bohr
DEFAULT_PSEUDOS = "ONCVPSP-PBE-SR-PDv0.4:standard"
OUTDIR, INDIR, TMPDIR = "outdata", "indata", "tmpdata"
PREFIXES = {
    "indata_prefix": f'"{INDIR}/in"',
    "outdata_prefix": f'"{OUTDIR}/out"',
    "tmpdata_prefix": f'"{TMPDIR}/tmp"',
}
INPUT_NAME, LOG_NAME, OUTPUT_NAME = "run.abi", "run.log", "run.abo"
MAGNETIC_SPINAT = 3.0  # μB starting moment of magnetic elements in spin-polarized runs
DEFAULT_SPINAT = 0.2  # μB starting moment of the other elements


class PseudopotentialError(RuntimeError):
    pass


# --- settings -------------------------------------------------------------------------


def _opt(parameters: dict, key: str, default, kind=float):
    value = parameters.get(key)
    return kind(default) if value in (None, "") else kind(value)


def abinit_settings(parameters: dict, method_settings: dict) -> dict:
    """The stage-independent settings every ABINIT engine job receives
    (JSON-serializable)."""
    p = parameters

    def none_if(value):
        """None for an unset choice ("" or "none")."""
        return None if value in (None, "", "none") else value

    return {
        "pseudos": method_settings.get("pseudos", DEFAULT_PSEUDOS),
        # optional tables an administrator configures per method (never guessed): fully
        # relativistic norm-conserving pseudopotentials (spin-orbit coupling, magnetic
        # anisotropy) and PAW datasets (DFT+U)
        "fr_pseudos": method_settings.get("fr_pseudos"),
        "paw_pseudos": method_settings.get("paw_pseudos"),
        "ecut": _opt(p, "ecut", 40),
        "kppa": _opt(p, "kppa", 1000, int),
        "spin_mode": p.get("spin_mode") or "unpolarized",
        "smearing": p.get("smearing") or "fermi_dirac:0.1 eV",
        "tolmxf": _opt(p, "tolmxf", 5e-5),
        "tolvrs": _opt(p, "tolvrs", 1e-10),
        "ntime": _opt(p, "relax_steps", 100, int),
        "nstep": _opt(p, "nstep", 100, int),
        "band_ndivsm": _opt(p, "band_ndivsm", 15, int),
        "dos_kppa": _opt(p, "dos_kppa", 3000, int),
        # structural / thermodynamic engines
        "eos_points": _opt(p, "eos_points", 7, int),
        "eos_strain": _opt(p, "eos_strain", 0.06),
        "reference_box": _opt(p, "reference_box", 12.0),
        "elastic_strain": _opt(p, "elastic_strain", 0.01),
        # surfaces (shared choice lists with QE)
        "surface_miller": p.get("surface_miller") or "1 1 1",
        "slab_thickness": _opt(p, "slab_thickness", 10.0),
        "slab_vacuum": _opt(p, "slab_vacuum", 15.0),
        "adsorbate": none_if(p.get("adsorbate")),
        # DFPT, thermodynamics
        "ph_ngqpt": _opt(p, "ph_ngqpt", 4, int),
        "thermal_t_max": _opt(p, "thermal_t_max", 1000.0),
        "qha_points": _opt(p, "qha_points", 5, int),
        "qha_strain": _opt(p, "qha_strain", 0.03),
        # optics, transport
        "optics_nband_factor": _opt(p, "optics_nband_factor", 3.0),
        "optics_broadening": _opt(p, "optics_broadening", 0.1),
        "optics_max_energy": _opt(p, "optics_max_energy", 20.0),
        "transport_tau": _opt(p, "transport_tau_fs", 10.0) * 1e-15,
        "transport_t_max": _opt(p, "transport_t_max", 800.0),
        # defects
        "defect_min_length": _opt(p, "defect_min_length", 8.0),
        "defect_dopant": none_if(p.get("defect_dopant")),
        "defect_max_interstitials": _opt(p, "defect_max_interstitials", 1, int),
        "defect_charges": _opt(p, "defect_charges", 2, int),
        "defect_dielectric": _opt(p, "defect_dielectric", 10.0),
        "neb_images": _opt(p, "neb_images", 5, int),
        "neb_fmax": _opt(p, "neb_fmax", 0.05),
        # excited states and correlation
        "gw_nband_factor": _opt(p, "gw_nband_factor", 4.0),
        "gw_ecuteps": _opt(p, "gw_ecuteps", 6.0),
        "gw_ecutsigx": _opt(p, "gw_ecutsigx", 0.0),
        "bse_nband_above": _opt(p, "bse_nband_above", 4, int),
        "bse_nband_below": _opt(p, "bse_nband_below", 4, int),
        "bse_scissor": _opt(p, "bse_scissor", 0.0),
        "bse_epsinf": _opt(p, "bse_epsinf", 12.0),
        "hubbard_u": _opt(p, "hubbard_u", 4.0),
        "hubbard_j": _opt(p, "hubbard_j", 0.0),
    }


# --- executables ----------------------------------------------------------------------


def _atomate2_settings():
    try:
        from atomate2 import SETTINGS

        return SETTINGS
    except Exception:  # noqa: BLE001 - atomate2 absent on a worker: plain names on PATH
        return None


def command(program: str) -> list[str]:
    """argv prefix that starts ``program`` ("abinit", "mrgddb", "anaddb", "optic")."""
    s = _atomate2_settings()
    names = {
        "abinit": getattr(s, "ABINIT_CMD", None) or "abinit",
        "mrgddb": getattr(s, "ABINIT_MRGDDB_CMD", None) or "mrgddb",
        "anaddb": getattr(s, "ABINIT_ANADDB_CMD", None) or "anaddb",
    }
    if program == "optic":
        configured = os.environ.get("ABINIT_OPTIC_CMD")
        if configured:
            names["optic"] = configured
        else:
            abinit = names["abinit"]
            sibling = Path(abinit).with_name("optic")
            names["optic"] = (
                str(sibling) if os.sep in abinit and sibling.exists() else "optic"
            )
    argv = shlex.split(names[program])
    exe = argv[0]
    if not (Path(exe).is_file() or shutil.which(exe)):
        setting = {
            "abinit": "ABINIT_CMD",
            "mrgddb": "ABINIT_MRGDDB_CMD",
            "anaddb": "ABINIT_ANADDB_CMD",
            "optic": "ABINIT_OPTIC_CMD",
        }[program]
        raise ToolMissing(
            f"No such file: ABINIT program {program} ({exe}) was not found on the"
            f" compute node (set {setting} in the atomate2 configuration or"
            " environment, or add it to PATH)."
        )
    return argv


def mpi_prefix() -> list[str]:
    s = _atomate2_settings()
    cmd = getattr(s, "ABINIT_MPIRUN_CMD", None) or os.environ.get("ABINIT_MPIRUN_CMD")
    return shlex.split(cmd) if cmd else []


# --- pseudopotentials -----------------------------------------------------------------


def pseudo_table(spec):
    """PseudoTable from a PseudoDojo table name ("ONCVPSP-PBE-SR-PDv0.4:standard"), one
    file or a list of files (atomate2's own resolution, so the engines use exactly the
    pseudopotentials of the atomate2 stages).
    """
    from atomate2.abinit.sets.base import as_pseudo_table

    if not spec:
        raise PseudopotentialError(
            "No pseudopotential table is configured for this method."
        )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return as_pseudo_table(spec)
    except (KeyError, RuntimeError, ValueError, FileNotFoundError) as exc:
        raise PseudopotentialError(
            f"Pseudopotentials '{spec}' are not available on the compute node: {exc} "
            "(install the PseudoDojo table with `abips.py install`, see the HPC "
            "administrator)."
        ) from exc


def pseudos_for(settings: dict, key: str = "pseudos", what: str | None = None):
    spec = settings.get(key)
    if not spec:
        names = {
            "fr_pseudos": "fully relativistic pseudopotentials ('fr_pseudos')",
            "paw_pseudos": "PAW datasets ('paw_pseudos')",
        }
        raise ValueError(
            f"{what or 'This property'} needs {names.get(key, key)}: an administrator"
            " must set them in the method's program settings (a PseudoDojo table name"
            " or a list of files)."
        )
    return pseudo_table(spec)


def valences(
    structure, settings: dict, pseudo_key: str = "pseudos"
) -> dict[str, float | None]:
    """Valence charge (Z_val) of each element's pseudopotential."""
    table = pseudos_for(settings, pseudo_key)
    out = {}
    for el in sorted({site.specie.symbol for site in as_structure(structure)}):
        found = table.pseudos_with_symbols([el])
        out[el] = float(found[0].Z_val) if found else None
    return out


# --- inputs ---------------------------------------------------------------------------


def seed_moments(structure, settings: dict, moments=None) -> list[list[float]] | None:
    """spinat (μB along z) of a spin-polarized run; explicit ``moments`` (orderings)
    win."""
    from backend.engines.workflow.adapters.staged import MAGNETIC_ELEMENTS

    if moments is not None:
        return [[0.0, 0.0, float(m)] for m in moments]
    if settings.get("spin_mode") != "polarized":
        return None
    return [
        [
            0.0,
            0.0,
            (
                MAGNETIC_SPINAT
                if site.specie.symbol in MAGNETIC_ELEMENTS
                else DEFAULT_SPINAT
            ),
        ]
        for site in structure
    ]


def make_input(
    structure,
    settings: dict,
    *,
    kppa: int | None = None,
    charge: float = 0.0,
    spin_mode: str | None = None,
    moments=None,
    nband: int | None = None,
    smearing: str | None = None,
    pseudo_key: str = "pseudos",
    extra: dict | None = None,
):
    """Ground-state ``AbinitInput`` (abipy ``scf_input``) for ``structure`` with the
    request's settings.

    ``extra`` sets further ABINIT variables (a None value removes one). ``moments``
    are starting moments (μB, collinear along z) for magnetic orderings; ``charge``
    is the extra charge of the cell (+1 = one electron removed). Output files are
    netCDF (``iomode 3``) so that abipy can read them."""
    from abipy.abio.factories import scf_input

    # abipy rebinds the __class__ of the structure it is given
    s = as_structure(structure).copy()
    spin = spin_mode or ("polarized" if moments is not None else settings["spin_mode"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        inp = scf_input(
            s,
            pseudos_for(settings, pseudo_key),
            kppa=kppa or settings["kppa"],
            ecut=settings["ecut"],
            nband=nband,
            spin_mode=spin,
            smearing=smearing or settings["smearing"],
            charge=charge,
        )
    inp.set_vars(
        tolvrs=settings["tolvrs"], nstep=settings["nstep"], iomode=3, **PREFIXES
    )
    spinat = seed_moments(s, {**settings, "spin_mode": spin}, moments)
    if spinat is not None and spin == "polarized":
        inp.set_vars(spinat=spinat)
    for key, value in (extra or {}).items():
        if value is None:
            inp.pop(key, None)
        else:
            inp[key] = value
    return inp


def multi_input(inputs: list):
    """A multi-dataset input from single-dataset AbinitInputs (same structure and
    pseudopotentials)."""
    from abipy.abio.inputs import MultiDataset

    return MultiDataset.from_inputs(inputs)


def input_text(inp) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if hasattr(inp, "to_string"):
            try:
                return inp.to_string(with_pseudos=True)
            except TypeError:  # AnaddbInput / OpticInput take no pseudos
                return inp.to_string()
        return str(inp)


# --- running --------------------------------------------------------------------------


def find_output(work: Path, suffix: str, *, required: bool = True) -> Path | None:
    """The newest file of ``work`` (recursively) whose name ends with ``suffix``
    (e.g. "_GSR.nc", "_DDB")."""
    hits = sorted(
        (p for p in Path(work).rglob(f"*{suffix}") if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    if not hits and required:
        raise FileNotFoundError(
            f"No such file: ABINIT produced no *{suffix} file in {work}."
        )
    return hits[-1] if hits else None


def _link(source: Path, target: Path) -> None:
    if target.exists() or target.is_symlink():
        target.unlink()
    try:
        target.symlink_to(Path(source).resolve())
    except OSError:  # no symlinks (Windows test machines): copy
        shutil.copy2(source, target)


class AbinitRunner:
    """Runs the ABINIT executables in a sub-directory of the job directory (one per
    calculation)."""

    def abinit(self, inp, name: str, *, inputs: dict[str, Path] | None = None) -> Path:
        """Run ``abinit run.abi`` in ``./<name>``. ``inputs`` links files into indata
        (e.g. {"in_DEN": path})."""
        work = Path.cwd() / name
        for d in (INDIR, OUTDIR, TMPDIR):
            (work / d).mkdir(parents=True, exist_ok=True)
        for target, source in (inputs or {}).items():
            _link(Path(source), work / INDIR / target)
        (work / INPUT_NAME).write_text(input_text(inp))
        argv = [*mpi_prefix(), *command("abinit"), INPUT_NAME]
        with open(work / LOG_NAME, "w") as log, open(work / "run.err", "w") as err:
            proc = subprocess.run(argv, cwd=work, stdout=log, stderr=err, check=False)
        abo = work / OUTPUT_NAME
        done = (
            abo.exists()
            and "Calculation completed" in abo.read_text(errors="replace")[-20000:]
        )
        if proc.returncode != 0 or not done:
            raise RuntimeError(
                f"ABINIT failed in {name} (exit code {proc.returncode}). End of"
                f" {LOG_NAME}:\n{log_tail(work / LOG_NAME)}"
            )
        return work

    def mrgddb(self, ddbs: list[Path], name: str) -> Path:
        """Merge DDB files; returns the merged file (a single DDB is used as it is)."""
        if len(ddbs) == 1:
            return Path(ddbs[0])
        work = Path.cwd() / name
        work.mkdir(parents=True, exist_ok=True)
        out = work / "out_DDB"
        (work / "mrgddb.in").write_text(
            "\n".join(
                [str(out), "Merged by the platform", str(len(ddbs)), *map(str, ddbs)]
            )
            + "\n"
        )
        with open(work / "mrgddb.in") as stdin, open(work / "mrgddb.log", "w") as log:
            proc = subprocess.run(
                command("mrgddb"),
                cwd=work,
                stdin=stdin,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        if proc.returncode != 0 or not out.exists():
            raise RuntimeError(
                "mrgddb failed (exit code"
                f" {proc.returncode}):\n{log_tail(work / 'mrgddb.log')}"
            )
        return out

    def anaddb(self, anaddb_inp, ddb: Path, name: str) -> Path:
        """Run anaddb on ``ddb`` (files file on stdin, as abipy's AnaddbTask);
        returns the work directory with anaddb.nc, out_PHBST.nc, out_PHDOS.nc, ..."""
        work = Path.cwd() / name
        (work / OUTDIR).mkdir(parents=True, exist_ok=True)
        (work / "anaddb.abi").write_text(input_text(anaddb_inp))
        files = [
            str(work / "anaddb.abi"),
            str(work / "anaddb.abo"),
            str(ddb),
            str(work / "dummy_MD"),
            str(work / "dummy_GKK"),
            str(work / OUTDIR / "out"),
            str(work / "dummy_DDK"),
        ]
        (work / "anaddb.files").write_text("\n".join(files) + "\n")
        with (
            open(work / "anaddb.files") as stdin,
            open(work / "anaddb.log", "w") as log,
        ):
            proc = subprocess.run(
                command("anaddb"),
                cwd=work,
                stdin=stdin,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        if proc.returncode != 0:
            raise RuntimeError(
                "anaddb failed (exit code"
                f" {proc.returncode}):\n{log_tail(work / 'anaddb.log')}"
            )
        return work

    def optic(self, optic_text: str, name: str) -> Path:
        """Run optic with an input text that already names the WFK and DDK files;
        returns the work directory."""
        work = Path.cwd() / name
        (work / OUTDIR).mkdir(parents=True, exist_ok=True)
        (work / "optic.abi").write_text(optic_text)
        (work / "optic.files").write_text(
            "\n".join(
                [
                    str(work / "optic.abi"),
                    str(work / "optic.abo"),
                    str(work / OUTDIR / "out"),
                ]
            )
            + "\n"
        )
        with open(work / "optic.files") as stdin, open(work / "optic.log", "w") as log:
            proc = subprocess.run(
                [*mpi_prefix(), *command("optic")],
                cwd=work,
                stdin=stdin,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        if proc.returncode != 0:
            raise RuntimeError(
                "optic failed (exit code"
                f" {proc.returncode}):\n{log_tail(work / 'optic.log')}"
            )
        return work

    # results of plain ground-state runs and relaxations (tests replace these two with
    # EMT)
    def ground_state(self, inp, name: str) -> dict:
        return read_ground_state(self.abinit(inp, name))

    def relax(self, inp, name: str) -> tuple[dict, dict, list[dict]]:
        work = self.abinit(inp, name)
        return read_relaxation(work)


RUNNER = AbinitRunner()


# --- reading results with abipy -------------------------------------------------------


def abiopen(path):
    from abipy.abilab import abiopen as _open

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _open(str(path))


def gap_of(ebands) -> float | None:
    """Fundamental gap (eV) of abipy ElectronBands: 0 for metals."""
    try:
        if ebands.is_metal:  # bands cross the Fermi level (abipy)
            return 0.0
        gaps = [float(t.energy) for t in ebands.fundamental_gaps]
    except Exception:  # noqa: BLE001
        return None
    return max(0.0, min(gaps)) if gaps else None


def band_edges(ebands) -> dict:
    """Highest occupied and lowest empty Kohn-Sham levels (eV, both spins) of abipy
    ElectronBands."""
    try:
        return {
            "vbm": float(max(h.eig for h in ebands.homos)),
            "cbm": float(min(lu.eig for lu in ebands.lumos)),
        }
    except Exception:  # noqa: BLE001 - e.g. not enough bands for a LUMO
        return {"vbm": None, "cbm": None}


def site_moments(den_path: Path | None) -> dict | None:
    """Total/absolute magnetization (μB/cell) and per-site moments (μB, abipy sphere
    integration of DEN.nc)."""
    if den_path is None or not Path(den_path).exists():
        return None
    with abiopen(den_path) as ncfile:
        den = ncfile.density
        if den.nspden != 2:  # collinear spin only (nspden 4 = non-collinear)
            return None
        # datar holds (up, down) in e/Å³: integrals are mean x cell volume
        m = np.asarray(den.datar[0], dtype=float) - np.asarray(
            den.datar[1], dtype=float
        )
        total = float(m.mean() * den.structure.volume)
        absolute = float(np.abs(m).mean() * den.structure.volume)
        mz = None
        try:
            frame = den.integrate_in_spheres(out=False)
            mz = [float(x) for x in frame["mz"]]
        except Exception:  # noqa: BLE001 - sphere integration is informative only
            pass
    return {"total_mu_b": total, "absolute_mu_b": absolute, "site_moments_mu_b": mz}


def read_ground_state(work: Path) -> dict:
    """Energy (eV), forces (eV/Å), stress (eV/Å³, physical sign), Fermi level, gap,
    structure and moments."""
    gsr = find_output(work, "_GSR.nc")
    with abiopen(gsr) as g:
        # GPa -> eV/Å³
        stress = np.asarray(g.cart_stress_tensor, dtype=float) / EV_PER_A3_TO_GPA
        result = {
            "energy": float(g.energy),
            "forces": np.asarray(g.cart_forces, dtype=float).tolist(),
            "stress": stress.tolist(),
            "n_atoms": len(g.structure),
            "efermi": float(g.ebands.fermie),
            "bandgap": gap_of(g.ebands),
            "nelect": float(g.nelect),
            "nsppol": int(g.nsppol),
            "structure": g.structure.as_dict(),
            "dir_name": str(work),
            "gsr": str(gsr),
            **band_edges(g.ebands),
        }
    result["magnetization"] = (
        site_moments(find_output(work, "_DEN.nc", required=False))
        if result["nsppol"] == 2
        else None
    )
    return result


def read_relaxation(work: Path) -> tuple[dict, dict, list[dict]]:
    """(final structure, final ground-state result, history [{energy, forces}]) of an
    ionmov relaxation."""
    result = read_ground_state(work)
    history: list[dict] = []
    hist = find_output(work, "_HIST.nc", required=False)
    if hist is not None:
        with abiopen(hist) as h:
            forces = (
                h.reader.read_cart_forces(unit="eV ang^-1")
                if hasattr(h.reader, "read_cart_forces")
                else None
            )
            for i, e in enumerate(h.etotals):
                history.append(
                    {
                        "energy": float(e),
                        "forces": (
                            None
                            if forces is None
                            else np.asarray(forces[i], dtype=float).tolist()
                        ),
                    }
                )
    return result["structure"], result, history


# --- the two operations every engine needs --------------------------------------------


def ground_state(structure, settings: dict, name: str, **options) -> dict:
    """Energy, forces, stress, Fermi level, gap and magnetic moments of one structure
    (``make_input`` options)."""
    return RUNNER.ground_state(make_input(structure, settings, **options), name)


def relax(
    structure,
    settings: dict,
    name: str,
    *,
    cell: bool = False,
    fixed: list[int] | None = None,
    tolmxf: float | None = None,
    **options,
) -> tuple[dict, dict, list[dict]]:
    """Relax positions (and the cell when ``cell``) with ABINIT's BFGS (ionmov 22).

    Returns (relaxed structure dict, final result, history). Atoms in ``fixed``
    (0-based) stay in place. Raises RuntimeError when the remaining force is above the
    threshold (same wording as the relaxation stage).
    """
    s = as_structure(structure)
    tol = float(tolmxf or settings["tolmxf"])
    movable = [i for i in range(len(s)) if i not in set(fixed or [])]
    extra = dict(options.pop("extra", None) or {})
    if movable or cell:
        extra.update(
            {
                "ionmov": 22,
                "ntime": settings["ntime"],
                "tolmxf": tol,
                "optcell": 2 if cell else 0,
            }
        )
        if cell:
            extra.update({"ecutsm": 0.5, "dilatmx": 1.1})
        if fixed:
            extra.update({"natfix": len(fixed), "iatfix": [i + 1 for i in fixed]})
    relaxed, result, history = RUNNER.relax(
        make_input(s, settings, extra=extra, **options), name
    )
    max_force = max(
        (
            float(np.linalg.norm(f))
            for i, f in enumerate(result["forces"])
            if i in set(movable)
        ),
        default=0.0,
    )
    if movable and max_force * EV_A_TO_HA_BOHR > 2.0 * tol:
        raise RuntimeError(
            f"Geometry optimization did not converge: {settings['ntime']} ionic steps"
            f" reached (max force {max_force * EV_A_TO_HA_BOHR:.2e} Ha/Bohr > tolmxf"
            f" {tol:g}) for {name}."
        )
    return relaxed, result, history


GAMMA_ONLY = {"ngkpt": [1, 1, 1], "nshiftk": 1, "shiftk": [[0.0, 0.0, 0.0]]}


def isolated_options(moments=None) -> dict:
    """make_input options for an atom or a molecule in a box: Γ only, spin-polarized,
    small Gaussian smearing, no symmetry (so that the spin state may break it)."""
    return {
        "kppa": 1,
        "spin_mode": "polarized",
        "smearing": "gaussian:0.05 eV",
        "moments": moments,
        "extra": {**GAMMA_ONLY, "nsym": 1, "chksymbreak": 0},
    }


def base_document(structure, **extra) -> dict:
    return {
        "structure": as_structure(structure).as_dict(),
        "program": "abinit",
        "dir_name": str(Path.cwd()),
        **extra,
    }
