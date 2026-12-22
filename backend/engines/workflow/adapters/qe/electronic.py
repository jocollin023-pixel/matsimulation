"""Projected DOS, Löwdin charges and real-space charge properties (compute nodes;
projwfc.x and pp.x).

``qe_pdos``      projwfc.x on the dense-mesh non-SCF run: DOS projected on atoms and
                 orbitals (s, p, d, f and
                 their m components) as a pymatgen ``CompleteDos``, Löwdin charges and
                 the spilling parameter.
``qe_charge``    pp.x on the SCF run: valence electron density, electrostatic potential
                 (bare + Hartree), electron
                 localization function and, for spin-polarized runs, the spin density;
                 the charge-density
                 difference ρ(crystal) − Σ ρ(free atoms) (atomic densities from the
                 pseudopotential files); Löwdin
                 charges and charge transfer (projwfc.x on the SCF wavefunctions). Every
                 field is also written as a
                 Gaussian cube file in the job directory (Files tab) for 3D viewers such
                 as VESTA.

Charge transfer here is Löwdin's (projection on atomic orbitals): qualitative, basis
dependent, and it does not sum exactly to the electron count (spilling). Bader analysis
needs the separate ``bader`` program and is not part of this engine.
"""

from __future__ import annotations

import glob
import re
import shutil
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.fields import planar_average
from backend.engines.workflow.adapters.analysis.structures import as_structure
from backend.engines.workflow.adapters.analysis.units import BOHR_A
from backend.engines.workflow.adapters.qe import inputs, outputs, tools
from backend.engines.workflow.adapters.qe.engine import atoms_of, pseudopotential_map

RY_TO_EV = 13.605693122994
ATOM_DENSITY_RADIUS = 8.0  # bohr: beyond this the free-atom density is negligible

# QE's order of the real spherical harmonics in projwfc.x output -> pymatgen Orbital
# names
QE_ORBITALS = {
    0: ["s"],
    1: ["pz", "px", "py"],
    2: ["dz2", "dxz", "dyz", "dx2", "dxy"],
    3: ["f0", "f1", "f_1", "f2", "f_2", "f3", "f_3"],
}
L_OF = {"s": 0, "p": 1, "d": 2, "f": 3}


def copy_save(source_dir: str) -> None:
    source = Path(source_dir) / inputs.OUTDIR / f"{inputs.PREFIX}.save"
    if not source.is_dir():
        raise FileNotFoundError(
            f"No such file: the saved wavefunctions {source} are missing."
        )
    target = Path.cwd() / inputs.OUTDIR / f"{inputs.PREFIX}.save"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)


# --- projwfc.x ------------------------------------------------------------------------


def run_projwfc(stem: str = "projwfc", degauss_ry: float = 0.01) -> Path:
    text = tools.namelist(
        "PROJWFC",
        {
            "prefix": inputs.PREFIX,
            "outdir": inputs.OUTDIR,
            "filpdos": inputs.PREFIX,
            "DeltaE": 0.01,
            "degauss": degauss_ry,
            "ngauss": 0,
        },
    )
    return tools.run("projwfc.x", text, stem)


_PDOS_FILE = re.compile(r"\.pdos_atm#(\d+)\((\w+)\)_wfc#(\d+)\((\w)\)$")


def parse_pdos(structure: dict, efermi: float, directory: Path | None = None):
    """CompleteDos from projwfc.x's ``<prefix>.pdos_*`` files (energies in eV)."""
    from pymatgen.electronic_structure.core import Orbital, Spin
    from pymatgen.electronic_structure.dos import CompleteDos, Dos

    directory = directory or Path.cwd()
    s = as_structure(structure)
    total = np.loadtxt(directory / f"{inputs.PREFIX}.pdos_tot", comments="#", ndmin=2)
    energies = total[:, 0]
    spin_polarized = total.shape[1] >= 5  # E dosup dosdw pdosup pdosdw
    total_dos = {Spin.up: total[:, 1]}
    if spin_polarized:
        total_dos[Spin.down] = total[:, 2]
    pdos: dict = {}
    for path in sorted(glob.glob(str(directory / f"{inputs.PREFIX}.pdos_atm#*"))):
        m = _PDOS_FILE.search(path)
        if not m:
            continue
        atom, l_name = int(m.group(1)) - 1, m.group(4)
        names = QE_ORBITALS.get(L_OF.get(l_name, -1))
        if names is None or atom >= len(s):
            continue
        data = np.loadtxt(path, comments="#", ndmin=2)
        site_pdos = pdos.setdefault(s[atom], {})
        n_m = len(names)
        for i, name in enumerate(names):
            orbital = Orbital[name]
            per_spin = site_pdos.setdefault(orbital, {})
            if spin_polarized:  # E ldosup ldosdw p1up p1dw p2up ...
                up, down = data[:, 3 + 2 * i], data[:, 4 + 2 * i]
                per_spin[Spin.up] = per_spin.get(Spin.up, 0) + up
                per_spin[Spin.down] = per_spin.get(Spin.down, 0) + down
            else:  # E ldos p1 p2 ...
                col = 2 + i if data.shape[1] >= 2 + n_m else 1
                per_spin[Spin.up] = per_spin.get(Spin.up, 0) + data[:, col]
    return CompleteDos(s, Dos(efermi, energies, total_dos), pdos)


_LOWDIN = re.compile(
    r"Atom #\s*(\d+):\s*total charge\s*=\s*([-\d.]+)((?:,\s*\w+\s*=\s*[-\d.]+)*)"
)
_SPILLING = re.compile(r"Spilling Parameter:\s*([-\d.]+)")


def parse_lowdin(log: Path, structure: dict, valences: dict[str, float | None]) -> dict:

    text = log.read_text(errors="replace")
    s = as_structure(structure)
    seen: dict[int, dict] = {}
    for idx, total, parts in _LOWDIN.findall(text):
        i = int(idx) - 1
        if i in seen or i >= len(s):
            continue  # first block = total charges (spin blocks follow)
        orbitals = {k: float(v) for k, v in re.findall(r"(\w+)\s*=\s*([-\d.]+)", parts)}
        el = s[i].specie.symbol
        z = valences.get(el)
        seen[i] = {
            "site": i + 1,
            "species": el,
            "charge": float(total),
            "orbitals": orbitals,
            "valence": z,
            "transfer": None if z is None else round(z - float(total), 4),
        }
    spill = _SPILLING.findall(text)
    return {
        "sites": [seen[i] for i in sorted(seen)],
        "spilling": float(spill[-1]) if spill else None,
        "method": (
            "Löwdin populations (projwfc.x); transfer = valence − population (positive:"
            " electrons lost)."
        ),
    }


def valences(structure: dict, settings: dict) -> dict[str, float | None]:
    atoms = atoms_of(structure)
    directory, files = pseudopotential_map(atoms, settings)
    return {
        el: tools.upf_valence(directory / files[el])
        for el in set(atoms.get_chemical_symbols())
    }


@job
def qe_pdos(
    structure: dict, settings: dict, nscf_dir: str, efermi: float | None
) -> dict:
    copy_save(nscf_dir)
    log = run_projwfc()
    efermi = efermi if efermi is not None else 0.0
    complete = parse_pdos(structure, efermi)
    return {
        **outputs.task_document(
            structure=structure,
            energy=None,
            forces=None,
            stress=None,
            efermi=efermi,
            dir_name=str(Path.cwd()),
            objects={"dos": complete.as_dict()},
        ),
        "charges": parse_lowdin(log, structure, valences(structure, settings)),
    }


# --- pp.x and real-space fields -------------------------------------------------------

PP_FIELDS = {
    "density": (0, "e/bohr³"),
    "potential": (11, "eV"),
    "elf": (8, ""),
    "spin_density": (6, "e/bohr³"),
}


def run_pp(field: str, plot_num: int) -> Path:
    """pp.x for one field -> ``<field>.cube``."""
    cube = Path.cwd() / f"{field}.cube"
    text = tools.namelist(
        "INPUTPP",
        {
            "prefix": inputs.PREFIX,
            "outdir": inputs.OUTDIR,
            "filplot": f"{field}.dat",
            "plot_num": plot_num,
        },
    ) + tools.namelist(
        "PLOT",
        {
            "nfile": 1,
            "filepp(1)": f"{field}.dat",
            "iflag": 3,
            "output_format": 6,
            "fileout": cube.name,
        },
    )
    tools.run("pp.x", text, f"pp_{field}")
    return cube


def atomic_superposition(
    atoms, shape: tuple[int, int, int], radial: dict
) -> np.ndarray:
    """Σ ρ_atom on the cube grid (e/bohr³) from each element's (r [bohr], 4πr²ρ)
    table."""
    cell = np.asarray(atoms.cell)
    grids = np.meshgrid(*[np.arange(n) / n for n in shape], indexing="ij")
    frac = np.stack([g.ravel() for g in grids], axis=1)
    points = frac @ cell  # Å
    out = np.zeros(frac.shape[0])
    rmax_a = ATOM_DENSITY_RADIUS * BOHR_A
    recip = np.linalg.norm(np.linalg.inv(cell).T, axis=1)  # 1/plane spacing
    reps = [int(np.ceil(rmax_a * r)) for r in recip]
    shifts = (
        np.array(
            [
                [i, j, k]
                for i in range(-reps[0], reps[0] + 1)
                for j in range(-reps[1], reps[1] + 1)
                for k in range(-reps[2], reps[2] + 1)
            ]
        )
        @ cell
    )
    for atom in atoms:
        table = radial.get(atom.symbol)
        if table is None:
            continue
        r_tab, rho4 = table
        safe = np.maximum(r_tab, 1e-6)
        dens = rho4 / (4 * np.pi * safe**2)
        for shift in shifts:
            d = np.linalg.norm(points - (atom.position + shift), axis=1) / BOHR_A
            mask = d < ATOM_DENSITY_RADIUS
            if mask.any():
                out[mask] += np.interp(d[mask], r_tab, dens, right=0.0)
    return out.reshape(shape)


@job
def qe_charge(
    structure: dict, settings: dict, scf_dir: str, efermi: float | None
) -> dict:
    from ase.io.cube import read_cube_data, write_cube

    copy_save(scf_dir)
    fields, problems, cell = {}, [], None
    wanted = dict(PP_FIELDS)
    if not settings.get("spin_polarized"):
        wanted.pop("spin_density")
    density = atoms = None
    for field, (plot_num, unit) in wanted.items():
        try:
            data, cube_atoms = read_cube_data(str(run_pp(field, plot_num)))
        # e.g. ELF is not available for ultrasoft/PAW potentials
        except Exception as exc:  # noqa: BLE001
            problems.append(
                f"{field.replace('_', ' ')}: {str(exc).splitlines()[0][:300]}"
            )
            continue
        if field == "potential":
            data = data * RY_TO_EV
        if field == "density":
            density, atoms = data, cube_atoms
        cell = np.asarray(cube_atoms.cell)
        fields[field] = {
            "unit": unit,
            "min": float(data.min()),
            "max": float(data.max()),
            "planar": {"abc"[ax]: planar_average(data, cell, ax) for ax in range(3)},
            "cube": f"{field}.cube",
        }
    if density is not None:
        directory, files = pseudopotential_map(atoms, settings)
        radial = {
            el: tools.upf_atomic_density(directory / files[el])
            for el in set(atoms.get_chemical_symbols())
        }
        missing = sorted(el for el, t in radial.items() if t is None)
        if missing:
            problems.append(
                "charge-density difference: no atomic density in the pseudopotential"
                f" of {', '.join(missing)}."
            )
        else:
            diff = density - atomic_superposition(atoms, density.shape, radial)
            with open("density_difference.cube", "w") as fd:
                write_cube(fd, atoms, data=diff)
            fields["density_difference"] = {
                "unit": "e/bohr³",
                "min": float(diff.min()),
                "max": float(diff.max()),
                "planar": {
                    "abc"[ax]: planar_average(diff, cell, ax) for ax in range(3)
                },
                "cube": "density_difference.cube",
            }
    charges = None
    try:
        charges = parse_lowdin(
            run_projwfc("projwfc_scf"), structure, valences(structure, settings)
        )
    except Exception as exc:  # noqa: BLE001 - charges are optional next to the fields
        problems.append(f"Löwdin charges: {str(exc).splitlines()[0][:300]}")
    if not fields and charges is None:
        raise RuntimeError(
            "No charge property could be computed: " + "; ".join(problems)
        )
    return {
        "charge_density": {"fields": fields, "efermi_ev": efermi, "warnings": problems},
        "charges": charges,
        "structure": structure,
        "program": "qe",
        "dir_name": str(Path.cwd()),
    }
