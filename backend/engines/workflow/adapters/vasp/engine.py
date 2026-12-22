"""VASP building blocks for the property engines (runs on the compute nodes).

Every VASP property engine (formation energy, projected DOS, defects, molecular
dynamics, GW, ...) is a sequence of VASP runs. This module is the one place that turns a
pymatgen ``Structure`` (or ``Molecule``: placed in a box, Γ point only) plus the
request's settings into INCAR, POSCAR, KPOINTS and POTCAR, runs VASP and reads
``vasprun.xml`` and ``OUTCAR``:

* :func:`make_input`    a :class:`VaspInput`: the request's INCAR settings
  (``inputs.base_incar``: ENCUT, EDIFF, smearing, spin and the method's functional tags)
  plus run options (relaxation, charge, moments, spin-orbit coupling, k-points,
  outputs). Only tags set here reach INCAR; users cannot add any. POTCARs are atomate2's
  choices (``_BASE_VASP_SET``, PBE_54) from the administrator's ``PMG_VASP_PSP_DIR``,
  exactly those of the atomate2 stages.
* :data:`RUNNER`        runs atomate2's ``VASP_CMD`` (``VASP_NCL_CMD`` for spin-orbit
  runs) in a sub-directory per calculation (:class:`VaspRunner`); tests swap in a
  stand-in, as for the other engines.
* :func:`ground_state`  energy, forces, stress, band edges, Fermi level, moments and
  charges of one run.
* :func:`relax`         VASP's conjugate-gradient relaxation (IBRION = 2; ISIF = 3 for
  the cell).

Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the
physical sign (positive = tensile; VASP prints the opposite sign in kBar), like the
other engines, so the shared analyses work unchanged.
"""

from __future__ import annotations

import math
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from backend.engines.workflow.adapters.analysis.structures import as_structure
from backend.engines.workflow.adapters.analysis.units import EV_PER_A3_TO_GPA
from backend.engines.workflow.adapters.errors import (
    ToolMissing,
    log_tail,
)

KBAR_TO_EV_PER_A3 = 0.1 / EV_PER_A3_TO_GPA
OUTPUT_LOG = "vasp.out"
RELAX_NSW = 100
POTCAR_FUNCTIONAL = "PBE_54"
DEFAULT_MOMENT = 0.6  # μB, atomate2's default MAGMOM
MAGNETIC_START = 3.0  # μB on d/f sites for magnetic orderings
# Tags every engine run uses (atomate2's base set: accurate precision, aspherical PAW
# gradients).
ENGINE_INCAR = {
    "PREC": "Accurate",
    "LASPH": True,
    "LREAL": False,
    "NELM": 200,
    "LWAVE": False,
    "LCHARG": False,
    "KGAMMA": True,
    "LORBIT": 11,
}


# --- settings -------------------------------------------------------------------------


def _opt(parameters: dict, key: str, default, kind=float):
    value = parameters.get(key)
    return kind(default) if value in (None, "") else kind(value)


def vasp_settings(parameters: dict, method_settings: dict) -> dict:
    """The stage-independent settings every VASP engine job receives
    (JSON-serializable)."""
    from backend.engines.workflow.adapters.vasp.inputs import (
        ALLOWED_METHOD_KEYS,
        base_incar,
    )

    p = parameters

    def none_if(value):
        """None for an unset choice ("" or "none")."""
        return None if value in (None, "", "none") else value

    method = {
        k: v for k, v in (method_settings or {}).items() if k in ALLOWED_METHOD_KEYS
    }
    electronic = {
        "encut": _opt(p, "encut", 520),
        "kspacing": _opt(p, "kspacing", 0.25),
        "ediff": _opt(p, "ediff", 1e-5),
        "ismear": _opt(p, "ismear", 0, int),
        "sigma": _opt(p, "sigma", 0.05),
        "ispin": _opt(p, "ispin", 2, int),
    }
    incar = base_incar(electronic, {"program_settings": method})
    return {
        "incar": {k: v for k, v in incar.items() if v is not None},
        "method": method,
        # tags removed (GGA under a meta-GGA)
        "drop": [k for k, v in incar.items() if v is None],
        **electronic,
        "max_force": abs(_opt(p, "ediffg", -0.05)),
        "dos_kspacing": _opt(p, "dos_kspacing", 0.2),
        "band_line_density": _opt(p, "band_line_density", 20, int),
        # structural / energetics / surfaces
        "reference_box": _opt(p, "reference_box", 12.0),
        "surface_miller": p.get("surface_miller") or "1 1 1",
        "slab_thickness": _opt(p, "slab_thickness", 10.0),
        "slab_vacuum": _opt(p, "slab_vacuum", 15.0),
        "adsorbate": none_if(p.get("adsorbate")),
        # phonons, thermodynamics, molecular dynamics
        "phonon_min_length": _opt(p, "phonon_min_length", 12.0),
        "phonon_displacement": _opt(p, "phonon_displacement", 0.01),
        "thermal_t_max": _opt(p, "thermal_t_max", 1000.0),
        "qha_points": _opt(p, "qha_points", 5, int),
        "qha_strain": _opt(p, "qha_strain", 0.03),
        "kappa_min_length": _opt(p, "kappa_min_length", 8.0),
        "kappa_mesh": _opt(p, "kappa_mesh", 11, int),
        "dfpt_raman": bool(p.get("dfpt_raman", True)),
        "md_ensemble": p.get("md_ensemble") or "NVT",
        "md_temperature": _opt(p, "md_temperature", 300.0),
        "md_pressure": _opt(p, "md_pressure", 0.0),
        "md_steps": _opt(p, "md_steps", 2000, int),
        "md_timestep": _opt(p, "md_timestep", 1.0),
        "md_min_length": _opt(p, "md_min_length", 8.0),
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
        "transport_tau": _opt(p, "transport_tau_fs", 10.0) * 1e-15,
        "transport_t_max": _opt(p, "transport_t_max", 800.0),
        "gw_nbands_factor": _opt(p, "gw_nbands_factor", 4, int),
        "gw_frequency_points": _opt(p, "gw_frequency_points", 50, int),
        "bse_nbands_occupied": _opt(p, "bse_nbands_occupied", 4, int),
        "bse_nbands_empty": _opt(p, "bse_nbands_empty", 8, int),
        "bse_max_energy": _opt(p, "bse_max_energy", 20.0),
        "bse_broadening": _opt(p, "bse_broadening", 0.1),
    }


def hybrid(settings: dict) -> bool:
    return bool((settings.get("method") or {}).get("LHFCALC"))


def meta_gga(settings: dict) -> bool:
    return bool((settings.get("method") or {}).get("METAGGA"))


def periodic(structure) -> bool:
    return hasattr(structure, "lattice")


def boxed(molecule, size: float):
    """A molecule centred in a slightly orthorhombic box (no spurious symmetry),
    ``size`` Å wide."""
    from pymatgen.core import Lattice, Structure

    lengths = (size, size + 0.1, size + 0.2)
    center = np.asarray(molecule.center_of_mass)
    coords = np.asarray(molecule.cart_coords) - center + np.asarray(lengths) / 2
    return Structure(
        Lattice.orthorhombic(*lengths),
        [site.specie for site in molecule],
        coords,
        coords_are_cartesian=True,
    )


# --- input ----------------------------------------------------------------------------


def species_groups(structure) -> list[str]:
    """POSCAR species in order of appearance (consecutive runs; a species may
    repeat), POTCAR follows them."""
    from itertools import groupby

    return [key for key, _ in groupby(site.specie.symbol for site in structure)]


def potcar_symbols(structure) -> list[str]:
    from atomate2.vasp.sets.base import _BASE_VASP_SET

    mapping = _BASE_VASP_SET["POTCAR"]
    return [mapping.get(el, el) for el in species_groups(structure)]


def default_moments(structure) -> list[float]:
    """atomate2's default MAGMOM per element (5 μB on Fe, Mn, Ni, ...; 0.6
    otherwise)."""
    from atomate2.vasp.sets.base import _BASE_VASP_SET

    table = _BASE_VASP_SET["INCAR"].get("MAGMOM") or {}
    return [float(table.get(site.specie.symbol, DEFAULT_MOMENT)) for site in structure]


def line_kpoints(structure, density: float):
    """Explicit KPOINTS along the high-symmetry path (pymatgen HighSymmKpath,
    ``density`` points per Å⁻¹)."""
    from pymatgen.io.vasp.inputs import Kpoints
    from pymatgen.symmetry.bandstructure import HighSymmKpath

    kpath = HighSymmKpath(structure, symprec=1e-3)
    frac, labels = kpath.get_kpoints(line_density=density, coords_are_cartesian=False)
    labels = [label or None for label in labels]
    return Kpoints(
        comment="band path",
        num_kpts=len(frac),
        style=Kpoints.supported_modes.Reciprocal,
        kpts=[list(map(float, k)) for k in frac],
        kpts_weights=[1] * len(frac),
        labels=labels,
    )


@dataclass
class VaspInput:
    """INCAR tags, structure, k-points and options of one VASP run."""

    structure: object  # pymatgen Structure (molecules are already boxed)
    incar: dict
    kpoints: object = None  # None: KSPACING; list: Γ-centred grid; Kpoints object
    charge: float = 0.0
    ncl: bool = False
    fixed: list[int] = field(default_factory=list)

    def tag(self, key: str):
        return self.incar.get(key)

    def poscar(self) -> str:
        from pymatgen.io.vasp.inputs import Poscar

        selective = None
        if self.fixed:
            selective = [[i not in self.fixed] * 3 for i in range(len(self.structure))]
        return Poscar(self.structure, selective_dynamics=selective).get_str()

    def kpoints_text(self) -> str | None:
        from pymatgen.io.vasp.inputs import Kpoints

        if self.kpoints is None:
            return None
        if isinstance(self.kpoints, (list, tuple)):
            return str(Kpoints.gamma_automatic(tuple(int(k) for k in self.kpoints)))
        return str(self.kpoints)

    def incar_text(self, nelect: float | None = None) -> str:
        from pymatgen.io.vasp.inputs import Incar

        tags = dict(self.incar)
        if nelect is not None:
            tags["NELECT"] = nelect
        return Incar(tags).get_str(sort_keys=False)

    def write(self, work: Path, potcar: bool = True) -> None:
        work = Path(work)
        work.mkdir(parents=True, exist_ok=True)
        nelect = None
        if potcar:
            pot = make_potcar(self.structure)
            (work / "POTCAR").write_text(str(pot))
            if self.charge:
                zval = sum(
                    p.ZVAL * n for p, n in zip(pot, species_counts(self.structure))
                )
                nelect = float(zval) - float(self.charge)
        (work / "INCAR").write_text(self.incar_text(nelect))
        (work / "POSCAR").write_text(self.poscar())
        text = self.kpoints_text()
        if text:
            (work / "KPOINTS").write_text(text)


def species_counts(structure) -> list[int]:
    from itertools import groupby

    return [
        len(list(group))
        for _, group in groupby(site.specie.symbol for site in structure)
    ]


def make_potcar(structure):
    from pymatgen.io.vasp.inputs import Potcar

    try:
        return Potcar(potcar_symbols(structure), functional=POTCAR_FUNCTIONAL)
    # pymatgen raises several kinds when the library is missing
    except Exception as exc:  # noqa: BLE001
        raise ToolMissing(
            "No such file: the VASP POTCAR library is not configured on the compute"
            " node (set PMG_VASP_PSP_DIR in ~/.config/.pmgrc.yaml or the environment,"
            f" with the {POTCAR_FUNCTIONAL} POTCARs). {str(exc).splitlines()[0][:200]}"
        ) from exc


def make_input(
    structure,
    settings: dict,
    *,
    relax: str | None = None,
    fixed: list[int] | None = None,
    max_force: float | None = None,
    kpoints=None,
    charge: float = 0,
    moments=None,
    spin: bool | None = None,
    ncl: bool = False,
    smearing: tuple[int, float] | None = None,
    extra: dict | None = None,
) -> VaspInput:
    """VASP input for ``structure``.

    ``relax``: None (single point), "positions" (ISIF 2) or "cell" (ISIF 3).
    ``kpoints``: None = the request's KSPACING, a float = another KSPACING, a list =
    a Γ-centred grid, or a pymatgen ``Kpoints`` (band path). ``spin``: None = the
    request's ISPIN (polarized when ``moments`` are given). ``ncl``: non-collinear
    with spin-orbit coupling (``moments`` are then 3-vectors in the SAXIS frame).
    Molecules go into a box of ``reference_box`` Å with the Γ point. ``extra`` tags
    are applied last."""
    s = as_structure(structure)
    molecule = not periodic(s)
    if molecule:
        s = boxed(s, float(settings.get("reference_box") or 12.0))
    incar = {**ENGINE_INCAR, **settings["incar"]}
    for key in settings.get("drop") or []:
        incar.pop(key, None)
    if smearing is not None:
        incar["ISMEAR"], incar["SIGMA"] = int(smearing[0]), float(smearing[1])
    if ncl:
        incar.pop("ISPIN", None)
        incar.update({"LSORBIT": True, "GGA_COMPAT": False, "ISYM": -1})
        vectors = moments if moments is not None else [[0.0, 0.0, 0.0]] * len(s)
        incar["MAGMOM"] = [float(x) for v in vectors for x in v]
    else:
        polarized = (
            (int(settings.get("ispin") or 1) == 2 or moments is not None)
            if spin is None
            else spin
        )
        incar["ISPIN"] = 2 if polarized else 1
        if polarized:
            incar["MAGMOM"] = [
                float(m)
                for m in (moments if moments is not None else default_moments(s))
            ]
        else:
            incar.pop("MAGMOM", None)
    if molecule:
        kpoints = [1, 1, 1]
        incar.update({"ISYM": 0, "ISMEAR": 0, "SIGMA": 0.01})
    if kpoints is None:
        incar["KSPACING"] = float(settings["kspacing"])
    elif isinstance(kpoints, (int, float)) and not isinstance(kpoints, bool):
        incar["KSPACING"] = float(kpoints)
        kpoints = None
    else:
        incar.pop("KSPACING", None)
        incar.pop("KGAMMA", None)
    if relax:
        incar.update(
            {
                "IBRION": 2,
                "NSW": RELAX_NSW,
                "ISIF": 3 if relax == "cell" and not molecule else 2,
                "EDIFFG": -float(max_force or settings["max_force"]),
            }
        )
    else:
        incar.update({"IBRION": -1, "NSW": 0})
    for key, value in (extra or {}).items():
        if value is None:
            incar.pop(key, None)
        else:
            incar[key] = value
    return VaspInput(
        structure=s,
        incar=incar,
        kpoints=kpoints,
        charge=float(charge or 0),
        ncl=ncl,
        fixed=sorted(set(fixed or [])),
    )


# --- running --------------------------------------------------------------------------


def command(ncl: bool = False) -> str:
    """Shell command that runs VASP (atomate2's VASP_CMD, or VASP_NCL_CMD for
    spin-orbit runs)."""
    key = "VASP_NCL_CMD" if ncl else "VASP_CMD"
    default = "vasp_ncl" if ncl else "vasp_std"
    try:
        from atomate2 import SETTINGS

        cmd = getattr(SETTINGS, key, None) or default
    except Exception:  # noqa: BLE001 - atomate2 absent on a worker
        cmd = default
    argv = shlex.split(cmd.split(">")[0])
    if not argv:
        raise ToolMissing(
            f"{key} is empty (set it in the atomate2 configuration, e.g. 'srun"
            f" {default}')."
        )
    exe = next((a for a in reversed(argv) if "vasp" in Path(a).name.lower()), argv[-1])
    if not (Path(exe).is_file() or shutil.which(exe)):
        raise ToolMissing(
            f"No such file: VASP ({exe}) was not found on the compute node (set {key}"
            f" in the atomate2 configuration, e.g. 'srun {default}', or load the VASP"
            " module in the exec_config)."
        )
    return cmd


def finished(work: Path) -> bool:
    path = Path(work) / "vasprun.xml"
    if not path.exists():
        return False
    with open(path, "rb") as fd:
        fd.seek(0, 2)
        fd.seek(max(0, fd.tell() - 2000))
        return b"</modeling>" in fd.read()


class VaspRunner:
    """Runs VASP in a sub-directory of the job directory (one per calculation)."""

    def vasp(
        self,
        inp: VaspInput,
        name: str,
        *,
        copy_from: str | Path | None = None,
        files=(),
    ) -> Path:
        work = Path.cwd() / name
        cmd = command(inp.ncl)
        inp.write(work)
        for pattern in files:
            for src in sorted(Path(copy_from).glob(pattern)) if copy_from else []:
                shutil.copy(src, work / src.name)
        with open(work / OUTPUT_LOG, "w") as out:
            proc = subprocess.run(
                cmd,
                cwd=work,
                shell=True,
                stdout=out,
                stderr=subprocess.STDOUT,  # noqa: S602
                check=False,
            )
        if proc.returncode != 0 or not finished(work):
            raise RuntimeError(
                f"VASP failed in {name} (exit code {proc.returncode}). End of"
                f" {OUTPUT_LOG}:\n{log_tail(work / OUTPUT_LOG)}\nEnd of"
                f" OUTCAR:\n{log_tail(work / 'OUTCAR')}"
            )
        return work

    # results of plain ground states and relaxations (tests replace these two)
    def ground_state(self, inp: VaspInput, name: str) -> dict:
        return read_result(self.vasp(inp, name), inp.structure)

    def relax(self, inp: VaspInput, name: str) -> tuple[dict, dict, list[dict]]:
        return read_relaxation(self.vasp(inp, name), inp.structure)


RUNNER = VaspRunner()


# --- reading vasprun.xml and OUTCAR ---------------------------------------------------


def vasprun(work: Path, **options):
    import warnings

    from pymatgen.io.vasp.outputs import Vasprun

    kwargs = {
        "parse_dos": False,
        "parse_eigen": True,
        "parse_projected_eigen": False,
        "parse_potcar_file": False,
        "exception_on_bad_xml": False,
    }
    kwargs.update(options)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Vasprun(str(Path(work) / "vasprun.xml"), **kwargs)


def outcar(work: Path):
    import warnings

    from pymatgen.io.vasp.outputs import Outcar

    path = Path(work) / "OUTCAR"
    if not path.exists():
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return Outcar(str(path))
    except Exception:  # noqa: BLE001 - OUTCAR sections are optional extras
        return None


def physical_stress(kbar) -> list[list[float]] | None:
    """VASP stress (kBar, positive = compressive) as the physical stress in eV/Å³
    (positive = tensile)."""
    if kbar is None:
        return None
    return (-np.asarray(kbar, dtype=float) * KBAR_TO_EV_PER_A3).tolist()


def step_energy(step: dict) -> float:
    for key in ("e_0_energy", "e_fr_energy", "e_wo_entrp"):
        if step.get(key) is not None:
            return float(step[key])
    raise RuntimeError("vasprun.xml has no energy for the ionic step.")


def moments_from_outcar(out) -> dict | None:
    """{total_mu_b, absolute_mu_b, site_moments_mu_b} from OUTCAR's site
    magnetization (LORBIT)."""
    if out is None:
        return None
    sites = []
    for row in out.magnetization or ():
        tot = row.get("tot")
        if tot is None:
            continue
        value = np.asarray(getattr(tot, "moment", tot), dtype=float)
        sites.append(
            float(np.linalg.norm(value))
            if value.ndim and value.size > 1
            else float(value)
        )
    total = out.total_mag
    if not sites and total is None:
        return None
    return {
        "total_mu_b": float(total if total is not None else sum(sites)),
        "absolute_mu_b": (
            float(sum(abs(m) for m in sites)) if sites else abs(float(total or 0.0))
        ),
        "site_moments_mu_b": sites,
    }


def read_result(work: Path, structure) -> dict:
    """Energy, forces, stress, band edges, moments of a finished run (last ionic
    step)."""
    vr = vasprun(work)
    if not vr.ionic_steps:
        raise RuntimeError("vasprun.xml has no ionic step (SCF not converged?).")
    step = vr.ionic_steps[-1]
    out = outcar(work)
    result = {
        "energy": step_energy(step),
        "forces": (
            np.asarray(step.get("forces"), dtype=float).tolist()
            if step.get("forces") is not None
            else [[0.0] * 3] * len(vr.final_structure)
        ),
        "stress": physical_stress(step.get("stress")),
        "n_atoms": len(vr.final_structure),
        "efermi": vr.efermi,
        "bandgap": None,
        "vbm": None,
        "cbm": None,
        "magnetization": (
            None
            if (vr.parameters.get("ISPIN", 1) == 1 and not vr.parameters.get("LSORBIT"))
            else moments_from_outcar(out)
        ),
        "n_electrons": vr.parameters.get("NELECT"),
        "nbands": vr.parameters.get("NBANDS"),
        "structure": vr.final_structure.as_dict(),
        "dir_name": str(work),
    }
    try:
        gap, cbm, vbm, _ = vr.eigenvalue_band_properties
        result.update(
            {"bandgap": max(0.0, float(gap)), "cbm": float(cbm), "vbm": float(vbm)}
        )
    # no eigenvalues (e.g. a failed parse): edges stay unknown
    except Exception:  # noqa: BLE001
        pass
    return result


def read_relaxation(work: Path, structure) -> tuple[dict, dict, list[dict]]:
    """(final structure, final result, history [{energy, forces}]) of a relaxation."""
    vr = vasprun(work)
    result = read_result(work, structure)
    history = [
        {"energy": step_energy(step), "forces": step.get("forces")}
        for step in vr.ionic_steps
    ]
    return vr.final_structure.as_dict(), result, history


# --- the two operations every engine needs --------------------------------------------


def ground_state(structure, settings: dict, name: str, **options) -> dict:
    """Energy, forces, stress, edges and moments of one structure (``make_input``
    options)."""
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
    """Relax positions (and the cell when ``cell``) with VASP's conjugate gradients.

    Atoms in ``fixed`` (0-based) stay in place (selective dynamics). Returns (relaxed
    structure dict, final result, history); raises RuntimeError when the remaining force
    is above twice the threshold.
    """
    s = as_structure(structure)
    tol = float(max_force or settings["max_force"])
    movable = [i for i in range(len(s)) if i not in set(fixed or [])]
    if not movable and not cell:
        return s.as_dict(), ground_state(s, settings, name, **options), []
    inp = make_input(
        s,
        settings,
        relax="cell" if cell else "positions",
        fixed=fixed,
        max_force=tol,
        **options,
    )
    relaxed, result, history = RUNNER.relax(inp, name)
    max_f = max(
        (
            float(np.linalg.norm(f))
            for i, f in enumerate(result["forces"])
            if i in set(movable)
        ),
        default=0.0,
    )
    if movable and max_f > 2.0 * tol and not cell and max_f > 0.05:
        raise RuntimeError(
            f"Geometry optimization did not converge for {name} (max force {max_f:.2e}"
            f" eV/Å > {tol:g})."
        )
    return relaxed, result, history


def base_document(structure, **extra) -> dict:
    return {
        "structure": as_structure(structure).as_dict(),
        "program": "vasp",
        "dir_name": str(Path.cwd()),
        **extra,
    }


def is_insulator(result: dict, threshold: float = 0.05) -> bool:
    gap = result.get("bandgap")
    return gap is not None and gap > threshold and not math.isnan(gap)


def occupied_bands(nelect: float | None) -> int:
    if not nelect:
        raise RuntimeError(
            "The number of electrons (NELECT) is missing from vasprun.xml."
        )
    return int(math.ceil(float(nelect) / 2.0))


_NUM = r"([-+]?\d+\.?\d*(?:[Ee][-+]?\d+)?)"


def read_berry(text: str) -> tuple[np.ndarray, np.ndarray]:
    """(electronic, ionic) dipole moments in e·Å from OUTCAR of an LCALCPOL run."""
    triple = r"\(\s*" + r"\s+".join([_NUM] * 3) + r"\s*\)"
    elc = re.findall(r"p\[elc\]=" + triple, text)
    ion = re.findall(r"p\[ion\]=" + triple, text)
    if not elc or not ion:
        raise RuntimeError(
            "OUTCAR has no Berry-phase dipole moments (LCALCPOL: p[elc], p[ion])."
        )
    return np.asarray(elc[-1], dtype=float), np.asarray(ion[-1], dtype=float)
