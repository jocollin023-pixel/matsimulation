"""FHI-aims building blocks for the property engines (runs on the compute nodes).

Every FHI-aims property engine (formation energy, projected DOS, phonons at several volumes, defects, molecular
dynamics, ...) is a sequence of FHI-aims runs. This module is the one place that turns a pymatgen ``Structure``
(or ``Molecule``, for atoms and molecules: no lattice vectors, no k-points) plus the request's settings into
``control.in`` and ``geometry.in``, runs FHI-aims and reads ``aims.out``:

* :func:`make_input`    an :class:`AimsInput`: the request's functional, dispersion correction, basis level,
                        k-point density, SCF accuracy and spin, plus run options (forces, stress, relaxation,
                        charge, moments, outputs). Only keywords set here reach ``control.in``; users cannot add
                        any. The species blocks are the administrator's species defaults
                        (``AIMS_SPECIES_DIR``/<light|intermediate|tight>/<ZZ>_<El>_default), exactly the files the
                        atomate2 stages use; DFT+U adds ``plus_u`` lines inside them.
* :data:`RUNNER`        runs atomate2's ``AIMS_CMD`` (default ``aims.x > aims.out``, may include the MPI launcher)
                        (:class:`AimsRunner`); tests swap in a stand-in, exactly as the QE, ABINIT and CP2K engines.
* :func:`ground_state`  energy, forces, stress, band edges, Fermi level, Mulliken and Hirshfeld charges, spin
                        moments, dipole, Berry-phase polarization and the DFPT dielectric tensor.
* :func:`relax`         FHI-aims' own BFGS (``relax_geometry``; ``relax_unit_cell full`` for the cell).

Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the physical sign (positive =
tensile), like the other engines, so that the shared analysis helpers work for every program.
"""

from __future__ import annotations

import math
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

EV_PER_A3_TO_GPA = 160.21766208
INPUT_CONTROL, INPUT_GEOMETRY, OUTPUT_NAME = "control.in", "geometry.in", "aims.out"
LOG_TAIL = 40
DONE_MARK = "Have a nice day"
ALLOWED_METHOD_KEYS = ("xc", "vdw")
XC_KEYWORDS = {"pbe": "pbe", "pbesol": "pbesol", "pbe0": "pbe0", "hse06": "hse06 0.11", "scan": "scan",
               "pw-lda": "pw-lda"}
HYBRIDS = ("pbe0", "hse06")
VDW_KEYWORDS = {"ts": "vdw_correction_hirshfeld", "mbd": "many_body_dispersion"}
DEFAULT_SMEARING = 0.01                    # eV, FHI-aims' default Gaussian broadening
MAGNETIC_START = 2.0                       # μB on d/f sites when spin is collinear and no moments are given


class ToolMissing(RuntimeError):
    pass


# --- settings ----------------------------------------------------------------------------------------

def _opt(parameters: dict, key: str, default, kind=float):
    value = parameters.get(key)
    return kind(default) if value in (None, "") else kind(value)


def aims_settings(parameters: dict, method_settings: dict) -> dict:
    """The stage-independent settings every FHI-aims engine job receives (JSON-serializable)."""
    p = parameters
    none_if = lambda v: None if v in (None, "", "none") else v  # noqa: E731
    method = {k: v for k, v in (method_settings or {}).items() if k in ALLOWED_METHOD_KEYS}
    return {
        "xc": str(method.get("xc") or "pbe").lower(), "vdw": none_if(method.get("vdw")),
        "basis": p.get("basis") or "light", "k_density": _opt(p, "k_density", 5.0),
        "sc_accuracy_rho": _opt(p, "sc_accuracy_rho", 1e-5), "spin": p.get("spin") or "none",
        "max_force": _opt(p, "relax_max_force", 1e-3),
        "dos_k_density": _opt(p, "dos_k_density", 10.0),
        # structural / energetics / surfaces
        "reference_box": _opt(p, "reference_box", 12.0),
        "surface_miller": p.get("surface_miller") or "1 1 1",
        "slab_thickness": _opt(p, "slab_thickness", 10.0), "slab_vacuum": _opt(p, "slab_vacuum", 15.0),
        "adsorbate": none_if(p.get("adsorbate")),
        # phonons, thermodynamics, molecular dynamics
        "phonon_min_length": _opt(p, "phonon_min_length", 10.0),
        "phonon_displacement": _opt(p, "phonon_displacement", 0.01),
        "thermal_t_max": _opt(p, "thermal_t_max", 1000.0),
        "qha_points": _opt(p, "qha_points", 5, int), "qha_strain": _opt(p, "qha_strain", 0.03),
        "md_ensemble": p.get("md_ensemble") or "NVT", "md_temperature": _opt(p, "md_temperature", 300.0),
        "md_steps": _opt(p, "md_steps", 2000, int), "md_timestep": _opt(p, "md_timestep", 1.0),
        "md_pressure": 0.0, "md_min_length": _opt(p, "md_min_length", 8.0),
        "md_equilibration": _opt(p, "md_equilibration", 0.2),
        # defects
        "defect_min_length": _opt(p, "defect_min_length", 10.0),
        "defect_dopant": none_if(p.get("defect_dopant")),
        "defect_max_interstitials": _opt(p, "defect_max_interstitials", 1, int),
        "defect_charges": _opt(p, "defect_charges", 2, int),
        "defect_dielectric": _opt(p, "defect_dielectric", 10.0),
        "neb_images": _opt(p, "neb_images", 5, int), "neb_fmax": _opt(p, "neb_fmax", 0.05),
        # response, correlation, excited states, transport
        "hubbard_u": _opt(p, "hubbard_u", 4.0), "hubbard_j": _opt(p, "hubbard_j", 0.0),
        "optics_broadening": _opt(p, "optics_broadening", 0.1), "optics_max_energy": _opt(p, "optics_max_energy", 15.0),
        "transport_tau": _opt(p, "transport_tau_fs", 10.0) * 1e-15,
        "transport_t_max": _opt(p, "transport_t_max", 800.0),
        "band_density": _opt(p, "band_density", 20, int),
        "gw_frequency_points": _opt(p, "gw_frequency_points", 40, int),
    }


def as_structure(structure):
    from pymatgen.core import Molecule, Structure
    if hasattr(structure, "sites"):
        return structure
    return Molecule.from_dict(structure) if "lattice" not in structure else Structure.from_dict(structure)


def periodic(structure) -> bool:
    return hasattr(structure, "lattice")


def k_grid(structure, density: float, even: bool = True) -> list[int]:
    """Monkhorst-Pack grid for ``density`` k-points per Å⁻¹ (pymatgen's rule, as the atomate2 stages)."""
    from pymatgen.io.aims.sets.base import AimsInputGenerator

    recip = structure.lattice.inv_matrix.transpose()
    return [int(k) for k in AimsInputGenerator.d2k_recip_cell(recip, [True] * 3, float(density), even)]


# --- input ------------------------------------------------------------------------------------------

@dataclass
class AimsInput:
    """``control.in`` keywords (ordered, rendered values) and ``geometry.in`` of one FHI-aims run."""

    structure: object
    basis: str
    keywords: dict[str, str]
    outputs: list[str] = field(default_factory=list)
    moments: list[float] | None = None
    fixed: list[int] = field(default_factory=list)
    species_lines: dict[str, list[str]] = field(default_factory=dict)
    raw: list[str] = field(default_factory=list)       # repeated keywords (MD_schedule blocks, ...)

    def keyword(self, key: str) -> str | None:
        return self.keywords.get(key)

    def geometry(self) -> str:
        s = self.structure
        lines = ["# geometry.in written by the platform's FHI-aims engine"]
        if periodic(s):
            lines += ["lattice_vector " + " ".join(f"{x:.10f}" for x in v) for v in s.lattice.matrix]
        for i, site in enumerate(s):
            x, y, z = site.coords
            lines.append(f"atom {x:.10f} {y:.10f} {z:.10f} {site.specie.symbol}")
            if self.moments is not None and abs(self.moments[i]) > 1e-8:
                lines.append(f"    initial_moment {self.moments[i]:.6f}")
            if i in self.fixed:
                lines.append("    constrain_relaxation .true.")
        return "\n".join(lines) + "\n"

    def control(self, species_dir: str | Path | None) -> str:
        lines = ["# control.in written by the platform's FHI-aims engine"]
        lines += [f"{k} {v}".rstrip() for k, v in self.keywords.items()]
        lines += self.raw
        lines += [f"output {o}" for o in self.outputs]
        for element in sorted({site.specie.symbol for site in self.structure}):
            lines.append(species_block(element, self.basis, species_dir, self.species_lines.get(element, [])))
        return "\n".join(lines) + "\n"

    def write(self, work: Path, species_dir: str | Path | None) -> None:
        work.mkdir(parents=True, exist_ok=True)
        (work / INPUT_CONTROL).write_text(self.control(species_dir))
        (work / INPUT_GEOMETRY).write_text(self.geometry())


def species_file(element: str, basis: str, species_dir: str | Path) -> Path | None:
    from pymatgen.core import Element

    name = f"{Element(element).Z:02d}_{element}_default"
    for path in (Path(species_dir) / basis / name, Path(species_dir) / "defaults_2020" / basis / name):
        if path.is_file():
            return path
    return None


def species_block(element: str, basis: str, species_dir: str | Path | None, extra: list[str]) -> str:
    """The species defaults of ``element``; ``extra`` lines (e.g. ``plus_u``) go right after ``species``.
    Without a species directory (tests) a placeholder block is written."""
    path = species_file(element, basis, species_dir) if species_dir else None
    if path is None:
        if species_dir:
            raise ToolMissing(f"No such file: FHI-aims species defaults for {element} ({basis}) are missing in "
                              f"{species_dir} (set AIMS_SPECIES_DIR to the species_defaults root).")
        return "\n".join([f"species {element}", *[f"    {x}" for x in extra]])
    out = []
    for line in path.read_text().splitlines():
        out.append(line)
        if re.match(r"\s*species\s+\S+", line):
            out += [f"    {x}" for x in extra]
    return "\n".join(out)


def _magmoms(structure, settings: dict, moments) -> list[float] | None:
    if moments is not None:
        return [float(m) for m in moments]
    if "magmom" in getattr(structure, "site_properties", {}):
        return [float(m) for m in structure.site_properties["magmom"]]
    from backend.engines.workflow.adapters.qe.magnetism import magnetic_indices
    idx = set(magnetic_indices(structure)) if periodic(structure) else set()
    return [MAGNETIC_START if i in idx else 0.0 for i in range(len(structure))]


def make_input(structure, settings: dict, *, forces: bool = True, stress: bool = False, relax: str | None = None,
               kpoints=None, charge: float = 0, moments=None, spin: bool | None = None, smearing: float | None = None,
               outputs=(), extra: dict | None = None, species_lines: dict | None = None,
               fixed: list[int] | None = None, max_force: float | None = None, raw: list[str] | None = None,
               hund: bool = False) -> AimsInput:
    """FHI-aims input for ``structure``.

    ``relax``: None, "positions" or "cell". ``kpoints``: None = the request's density, a float = another density,
    a list = an explicit grid. ``spin``: None = the request's setting (collinear when moments are given).
    ``hund``: free atoms with ``default_initial_moment hund``. ``extra`` keywords are rendered as given (strings)."""
    s = as_structure(structure)
    xc = settings.get("xc") or "pbe"
    kw: dict[str, str] = {"xc": XC_KEYWORDS.get(xc, xc)}
    if xc == "hse06":
        kw["hse_unit"] = "bohr-1"
    kw["relativistic"] = "atomic_zora scalar"
    if settings.get("vdw") in VDW_KEYWORDS:
        kw[VDW_KEYWORDS[settings["vdw"]]] = ""
    kw["sc_accuracy_rho"] = f"{float(settings['sc_accuracy_rho']):g}"
    kw["occupation_type"] = f"gaussian {float(DEFAULT_SMEARING if smearing is None else smearing):g}"
    polarized = (settings.get("spin") == "collinear" or moments is not None or hund) if spin is None else spin
    mags = None
    if polarized:
        kw["spin"] = "collinear"
        if hund:
            kw["default_initial_moment"] = "hund"
        else:
            mags = _magmoms(s, settings, moments)
            if not any(abs(m) > 1e-8 for m in mags):
                kw["default_initial_moment"] = "0.5"
    if charge:
        kw["charge"] = f"{float(charge):g}"
    if periodic(s):
        if isinstance(kpoints, (list, tuple)):
            grid = [int(k) for k in kpoints]
        else:
            grid = k_grid(s, float(kpoints or settings["k_density"]))
        kw["k_grid"] = " ".join(str(k) for k in grid)
    if forces or relax:
        kw["compute_forces"] = ".true."
    if (stress or relax == "cell") and periodic(s):
        kw["compute_analytical_stress"] = ".true."
    if relax:
        kw["relax_geometry"] = f"bfgs {float(max_force or settings['max_force']):g}"
        if relax == "cell" and periodic(s):
            kw["relax_unit_cell"] = "full"
    for key, value in (extra or {}).items():
        kw[key] = str(value)
    return AimsInput(structure=s, basis=settings.get("basis") or "light", keywords=kw, outputs=list(outputs),
                     moments=mags, fixed=sorted(set(fixed or [])), species_lines=dict(species_lines or {}),
                     raw=list(raw or []))


# --- running ---------------------------------------------------------------------------------------

def command() -> str:
    """Shell command that runs FHI-aims and writes aims.out (atomate2's AIMS_CMD)."""
    try:
        from atomate2 import SETTINGS
        cmd = getattr(SETTINGS, "AIMS_CMD", None) or "aims.x > aims.out"
    except Exception:  # noqa: BLE001 - atomate2 absent on a worker
        cmd = "aims.x > aims.out"
    head = cmd.split(">")[0]
    argv = shlex.split(head)
    if not argv:
        raise ToolMissing("AIMS_CMD is empty (set it in the atomate2 configuration, e.g. 'srun aims.x > aims.out').")
    exe = next((a for a in reversed(argv) if "aims" in Path(a).name.lower()), argv[-1])
    if not (Path(exe).is_file() or shutil.which(exe)):
        raise ToolMissing(f"No such file: FHI-aims ({exe}) was not found on the compute node (set AIMS_CMD in the "
                          "atomate2 configuration, e.g. 'srun aims.x > aims.out', or add FHI-aims to PATH).")
    if ">" not in cmd:
        cmd = f"{cmd} > {OUTPUT_NAME}"
    return cmd


def species_root() -> str:
    try:
        from atomate2 import SETTINGS
        root = getattr(SETTINGS, "AIMS_SPECIES_DIR", None)
    except Exception:  # noqa: BLE001
        root = None
    if not root:
        try:
            from pymatgen.core import SETTINGS as PMG
            root = PMG.get("AIMS_SPECIES_DIR")
        except Exception:  # noqa: BLE001
            root = None
    root = root or os.environ.get("AIMS_SPECIES_DIR")
    if not root or not Path(root).is_dir():
        raise ToolMissing("No such file: the FHI-aims species defaults directory is not configured (set "
                          "AIMS_SPECIES_DIR to the species_defaults root on the compute nodes).")
    return str(root)


def _tail(path: Path) -> str:
    if not path.exists():
        return "(no output)"
    return "\n".join(path.read_text(errors="replace").splitlines()[-LOG_TAIL:])


class AimsRunner:
    """Runs FHI-aims in a sub-directory of the job directory (one per calculation)."""

    def aims(self, inp: AimsInput, name: str) -> Path:
        work = Path.cwd() / name
        inp.write(work, species_root())
        with open(work / "aims.stderr", "w") as err:
            proc = subprocess.run(command(), cwd=work, shell=True, stderr=err, check=False)  # noqa: S602
        output = work / OUTPUT_NAME
        done = output.exists() and DONE_MARK in output.read_text(errors="replace")[-3000:]
        if proc.returncode != 0 or not done:
            raise RuntimeError(f"FHI-aims failed in {name} (exit code {proc.returncode}). End of {OUTPUT_NAME}:\n"
                               f"{_tail(output)}")
        return work

    # results of plain ground states and relaxations (tests replace these two)
    def ground_state(self, inp: AimsInput, name: str) -> dict:
        work = self.aims(inp, name)
        return read_result(work, inp.structure)

    def relax(self, inp: AimsInput, name: str) -> tuple[dict, dict, list[dict]]:
        work = self.aims(inp, name)
        return read_relaxation(work, inp.structure)


RUNNER = AimsRunner()


# --- reading aims.out ------------------------------------------------------------------------------

_NUM = r"([-+]?\d+\.?\d*(?:[EeDd][-+]?\d+)?)"


def _last(pattern: str, text: str) -> float | None:
    hits = re.findall(pattern, text)
    return float(hits[-1]) if hits else None


def read_edges(text: str) -> dict:
    """VBM, CBM, gap and Fermi level (eV) of the last SCF printed in ``aims.out``."""
    vbm = _last(r"Highest occupied state \(VBM\) at\s+" + _NUM, text)
    cbm = _last(r"Lowest unoccupied state \(CBM\) at\s+" + _NUM, text)
    gap = _last(r"(?:ESTIMATED overall|Overall) HOMO-LUMO gap:\s+" + _NUM, text)
    fermi = _last(r"Chemical potential \(Fermi level\):\s+" + _NUM, text)
    if fermi is None:
        fermi = _last(r"Chemical potential is\s+" + _NUM, text)
    metallic = "material is metallic" in text[-20000:] if text else False
    if metallic:
        gap = 0.0
    return {"vbm": vbm, "cbm": cbm, "bandgap": None if gap is None else max(0.0, gap), "efermi": fermi}


def _summary_table(text: str, title: str, n_atoms: int, column: int) -> list[float] | None:
    starts = [m.end() for m in re.finditer(re.escape(title), text)]
    if not starts:
        return None
    rows = []
    for line in text[starts[-1]:].splitlines()[1:]:
        parts = line.split()
        if len(parts) > column and parts[0] == "|" and parts[1].isdigit():
            rows.append(float(parts[column]))
            if len(rows) == n_atoms:
                break
        elif rows:
            break
    return rows if len(rows) == n_atoms else None


def read_charges(text: str, n_atoms: int) -> dict:
    """Mulliken charges and spins (summary tables of ``output mulliken``) and Hirshfeld charges (e, μB)."""
    out: dict = {}
    mull = _summary_table(text, "Summary of the per-atom charge analysis:", n_atoms, 3)
    if mull is not None:
        out["mulliken"] = mull
        out["mulliken_electrons"] = _summary_table(text, "Summary of the per-atom charge analysis:", n_atoms, 2)
    spins = _summary_table(text, "Summary of the per-atom spin analysis:", n_atoms, 2)
    if spins is not None:
        out["mulliken_spin"] = spins
    hirsh = re.findall(r"\|\s+Hirshfeld charge\s+:\s+" + _NUM, text)
    if len(hirsh) >= n_atoms:
        out["hirshfeld"] = [float(x) for x in hirsh[-n_atoms:]]
    hspin = re.findall(r"\|\s+Hirshfeld spin moment\s+:\s+" + _NUM, text)
    if len(hspin) >= n_atoms:
        out["hirshfeld_spin"] = [float(x) for x in hspin[-n_atoms:]]
    return out


def magnetization(charges: dict, total: float | None = None) -> dict | None:
    spins = charges.get("mulliken_spin") or charges.get("hirshfeld_spin")
    if not spins and total is None:
        return None
    spins = spins or []
    return {"total_mu_b": float(total if total is not None else sum(spins)),
            "absolute_mu_b": float(sum(abs(s) for s in spins)) if spins else abs(float(total or 0.0)),
            "site_moments_mu_b": [float(s) for s in spins]}


def read_images(path: Path) -> list:
    """ASE Atoms (with a single-point calculator) of every image of ``aims.out`` (relaxation steps, MD frames)."""
    import warnings

    from ase.io.aims import read_aims_output

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with open(path) as fd:
            images = read_aims_output(fd, index=slice(None), non_convergence_ok=True)
    return images if isinstance(images, list) else [images]


def _calc(atoms, key: str):
    try:
        return atoms.calc.results.get(key) if atoms.calc is not None else None
    except Exception:  # noqa: BLE001
        return None


def read_result(work: Path, structure) -> dict:
    """Energy, forces, stress, band edges, charges, moments, dipole and polarization of a finished run."""
    from ase.stress import voigt_6_to_full_3x3_stress

    s = as_structure(structure)
    path = Path(work) / OUTPUT_NAME
    text = path.read_text(errors="replace")
    images = read_images(path)
    atoms = images[-1]
    energy = _calc(atoms, "energy")
    if energy is None:
        raise RuntimeError("aims.out has no total energy (SCF not converged?).")
    forces = _calc(atoms, "forces")
    stress = _calc(atoms, "stress")
    charges = read_charges(text, len(s))
    total_moment = _calc(atoms, "magmom")
    polarization = _calc(atoms, "polarization")
    dielectric = _calc(atoms, "dielectric_tensor")
    dipole = _calc(atoms, "dipole")
    return {"energy": float(energy),
            "forces": np.asarray(forces).tolist() if forces is not None else [[0.0] * 3] * len(s),
            "stress": voigt_6_to_full_3x3_stress(np.asarray(stress)).tolist() if stress is not None else None,
            "n_atoms": len(s), **read_edges(text), "charges": charges,
            "magnetization": magnetization(charges, None if total_moment is None else float(total_moment)),
            "dipole": None if dipole is None else np.asarray(dipole, dtype=float).tolist(),
            "polarization_c_per_m2": None if polarization is None else np.asarray(polarization, float).tolist(),
            "dielectric_tensor": None if dielectric is None else np.real(np.asarray(dielectric)).tolist(),
            "n_electrons": _last(r"\|\s+Number of electrons\s*:\s*" + _NUM, text) or
            _last(r"The structure contains\s+\d+\s+atoms,\s+and a total of\s+" + _NUM + r"\s+electrons", text),
            "structure": s.as_dict(), "dir_name": str(work)}


def read_relaxation(work: Path, structure) -> tuple[dict, dict, list[dict]]:
    """(final structure, final result, history [{energy}]) of a relaxation."""
    from pymatgen.io.ase import AseAtomsAdaptor

    s = as_structure(structure)
    images = read_images(Path(work) / OUTPUT_NAME)
    result = read_result(work, s)
    history = [{"energy": float(e), "forces": None} for e in (_calc(a, "energy") for a in images) if e is not None]
    final_atoms = images[-1]
    if periodic(s):
        final = AseAtomsAdaptor.get_structure(final_atoms)
    else:
        final = AseAtomsAdaptor.get_molecule(final_atoms)
    result["structure"] = final.as_dict()
    return final.as_dict(), result, history


# --- the two operations every engine needs ---------------------------------------------------------

def ground_state(structure, settings: dict, name: str, **options) -> dict:
    """Energy, forces, stress, edges, charges and moments of one structure (``make_input`` options)."""
    return RUNNER.ground_state(make_input(structure, settings, **options), name)


def relax(structure, settings: dict, name: str, *, cell: bool = False, fixed: list[int] | None = None,
          max_force: float | None = None, **options) -> tuple[dict, dict, list[dict]]:
    """Relax positions (and the cell when ``cell``) with FHI-aims' BFGS.

    Atoms in ``fixed`` (0-based) stay in place. Returns (relaxed structure dict, final result, history); raises
    RuntimeError when the remaining force is above twice the threshold."""
    s = as_structure(structure)
    tol = float(max_force or settings["max_force"])
    movable = [i for i in range(len(s)) if i not in set(fixed or [])]
    if not movable and not cell:
        return s.as_dict(), ground_state(s, settings, name, **options), []
    inp = make_input(s, settings, relax="cell" if cell else "positions", fixed=fixed, max_force=tol, **options)
    relaxed, result, history = RUNNER.relax(inp, name)
    max_f = max((float(np.linalg.norm(f)) for i, f in enumerate(result["forces"]) if i in set(movable)),
                default=0.0)
    if movable and max_f > 2.0 * tol and not cell and max_f > 0.05:
        raise RuntimeError(f"Geometry optimization did not converge for {name} (max force {max_f:.2e} eV/Å > "
                           f"{tol:g}).")
    return relaxed, result, history


def pressure_gpa(stress) -> float | None:
    """Hydrostatic pressure (GPa, positive = compressed) from a stress tensor in eV/Å³."""
    if stress is None:
        return None
    return -float(sum(stress[i][i] for i in range(3)) / 3.0) * EV_PER_A3_TO_GPA


def supercell(structure, min_length: float):
    """(supercell, number of cells): diagonal supercell whose widths reach ``min_length``."""
    from backend.engines.workflow.adapters.qe.phonons import supercell_matrix

    s = as_structure(structure)
    matrix = supercell_matrix(s, min_length)
    sc = s.copy()
    sc.make_supercell(matrix)
    return sc, int(round(abs(np.linalg.det(np.array(matrix)))))


def from_ase(atoms):
    from pymatgen.io.ase import AseAtomsAdaptor
    return AseAtomsAdaptor.get_structure(atoms)


def base_document(structure, **extra) -> dict:
    return {"structure": as_structure(structure).as_dict(), "program": "aims", "dir_name": str(Path.cwd()),
            **extra}


def hybrid(settings: dict) -> bool:
    return settings.get("xc") in HYBRIDS


def is_insulator(result: dict, threshold: float = 0.05) -> bool:
    gap = result.get("bandgap")
    return gap is not None and gap > threshold and not math.isnan(gap)
