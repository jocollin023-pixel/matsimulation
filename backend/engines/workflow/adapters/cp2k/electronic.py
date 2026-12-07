"""Projected DOS, atomic charges and real-space fields with CP2K (compute nodes).

``cp2k_pdos``
    CP2K projects the molecular orbitals on the atomic kinds and angular momenta only at the Γ point, so the
    calculation runs in a diagonal supercell at least ``gamma_min_length`` wide (the CP2K way of sampling the
    Brillouin zone), with ``pdos_nlumo`` empty states. The ``.pdos`` files (one per kind and spin) are broadened
    with Gaussians into the total DOS (pymatgen ``Dos``) and the DOS per element and per s, p, d, f, per cell
    of the original structure, stored as ``dos_projections``. Hirshfeld and Mulliken charges and spin moments
    come from the same run.

``cp2k_charge``
    SCF printing cube files: valence electron density (and spin density for unrestricted runs), the Hartree
    potential of the total (electron + core) charge and the electron localization function. Read with ASE;
    densities in e/Å³, potentials in eV. CP2K's Hartree potential has the sign of an electron's potential
    energy (the opposite of the physical electrostatic potential), which is the convention of the work
    function. For each field: range, planar averages along a, b and c, and a cube file (VESTA, Files tab).
    Hirshfeld charges (charge transfer relative to the GTH valence) and Mulliken populations.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.cp2k.engine import (
    BOHR_A,
    HA_EV,
    OUTPUT_NAME,
    PROJECT,
    RUNNER,
    as_structure,
    base_document,
    find_output,
    gamma_supercell,
    make_input,
    read_result,
)
from backend.engines.workflow.adapters.qe.electronic import planar_average

DOS_STEP_EV, DOS_WIDTH_EV, DOS_MARGIN_EV = 0.02, 0.1, 1.0
L_NAMES = "spdfg"
CHARGE_PRINT = {"print_hirshfeld": {"on": True}, "print_mulliken": {"on": True}}


# --- charges ---------------------------------------------------------------------------------------

def charge_rows(text: str, structure) -> dict | None:
    """Hirshfeld populations and transfer per atom (the platform's charges shape), Mulliken next to them."""
    s = as_structure(structure)
    lines = text.splitlines()

    def last_table(header: str, stop: str) -> list[list[str]]:
        starts = [i for i, line in enumerate(lines) if header in line]
        rows = []
        for line in lines[starts[-1] + 1:] if starts else []:
            if stop in line:
                break
            parts = line.split()
            if parts and parts[0].isdigit() and len(parts) >= 5:
                rows.append(parts)
        return rows

    hirsh = last_table("Hirshfeld Charges", "Total Charge")
    mull = last_table("Mulliken Population Analysis", "Total charge")
    if not hirsh and not mull:
        return None
    sites = []
    mulliken = {}
    for r in mull:
        nums = [float(x) for x in r[3:]]
        mulliken[int(r[0])] = {"population": round(sum(nums[:2]) if len(nums) >= 4 else nums[0], 4),
                               "net_charge": round(nums[2] if len(nums) >= 4 else nums[1], 4)}
    for r in hirsh or mull:
        i = int(r[0])
        nums = [float(x) for x in r[3:]]
        if hirsh:
            valence = nums[0]
            population = sum(nums[1:3]) if len(nums) >= 5 else nums[1]
            net = nums[-1]
        else:
            valence = None
            population, net = mulliken[i]["population"], mulliken[i]["net_charge"]
        sites.append({"site": i, "species": s[i - 1].specie.symbol if i <= len(s) else r[1],
                      "charge": round(population, 4), "valence": valence, "transfer": round(net, 4),
                      "orbitals": {}, "mulliken": mulliken.get(i)})
    return {"sites": sites, "spilling": None,
            "method": ("Hirshfeld partition of the CP2K density (population, valence = GTH core charge, transfer = "
                       "net charge); Mulliken populations of the Gaussian basis for comparison.") if hirsh else
                      "Mulliken populations of the Gaussian basis (basis-set dependent)."}


# --- projected DOS ---------------------------------------------------------------------------------

def read_pdos_file(path: Path) -> dict:
    """{kind, spin, efermi (eV), energies (eV), occupations, columns {label: weights}} of one ``.pdos`` file."""
    lines = Path(path).read_text().splitlines()
    kind = re.search(r"atomic kind\s+(\S+)", lines[0])
    efermi = re.search(r"E\(Fermi\)\s*=\s*(-?\d+\.\d+)", lines[0])
    labels = lines[1].replace("#", "").split()
    labels = labels[labels.index("Occupation") + 1:] if "Occupation" in labels else labels[5:]
    data = np.atleast_2d(np.loadtxt(path, comments="#"))
    name = Path(path).name
    return {"kind": kind.group(1) if kind else name, "spin": "down" if "BETA" in name else "up",
            "efermi": float(efermi.group(1)) * HA_EV if efermi else None, "energies": data[:, 1] * HA_EV,
            "occupations": data[:, 2], "columns": {lab: data[:, 3 + j] for j, lab in enumerate(labels)}}


def _gaussian(mesh: np.ndarray, centers: np.ndarray, weights: np.ndarray) -> np.ndarray:
    norm = 1.0 / (DOS_WIDTH_EV * np.sqrt(2 * np.pi))
    return (weights[None, :] * np.exp(-0.5 * ((mesh[:, None] - centers[None, :]) / DOS_WIDTH_EV) ** 2)).sum(1) * norm


def pdos_document(files: list[Path], n_cells: int) -> tuple[dict, dict, float]:
    """(pymatgen Dos dict, dos_projections, Fermi level) from CP2K ``.pdos`` files, per original cell."""
    from pymatgen.electronic_structure.core import Spin
    from pymatgen.electronic_structure.dos import Dos

    parsed = [read_pdos_file(p) for p in files]
    if not parsed:
        raise FileNotFoundError("No such file: CP2K wrote no .pdos file.")
    spins = sorted({p["spin"] for p in parsed}, key=["up", "down"].index)
    degeneracy = 2.0 if spins == ["up"] else 1.0               # restricted runs: two electrons per orbital
    efermi = next((p["efermi"] for p in parsed if p["efermi"] is not None), 0.0)
    lo = min(p["energies"].min() for p in parsed) - DOS_MARGIN_EV
    hi = max(p["energies"].max() for p in parsed) + DOS_MARGIN_EV
    mesh = np.arange(lo, hi + DOS_STEP_EV, DOS_STEP_EV)
    total = {sp: np.zeros(mesh.size) for sp in spins}
    elements: dict[str, dict] = {}
    orbitals: dict[str, dict] = {}
    for p in parsed:
        element = re.sub(r"[_\d]+$", "", p["kind"])
        for label, weights in p["columns"].items():
            curve = _gaussian(mesh, p["energies"], weights) * degeneracy / n_cells
            total[p["spin"]] += curve
            el = elements.setdefault(element, {sp: np.zeros(mesh.size) for sp in spins})
            el[p["spin"]] += curve
            l = label[0].lower()
            if l in L_NAMES:
                orb = orbitals.setdefault(l, {sp: np.zeros(mesh.size) for sp in spins})
                orb[p["spin"]] += curve
    densities = {Spin.up: total["up"]}
    if "down" in total:
        densities[Spin.down] = total["down"]
    dos = Dos(efermi, mesh, densities)

    def rounded(d: dict) -> dict:
        return {k: {sp: np.round(v, 5).tolist() for sp, v in per.items()} for k, per in d.items()}

    projections = {"energies_ev": mesh.round(5).tolist(), "elements": rounded(elements),
                   "orbitals": rounded(orbitals),
                   "method": f"CP2K Mulliken projections of the Γ-point orbitals of a {n_cells}-cell supercell, "
                             f"Gaussian broadening {DOS_WIDTH_EV} eV, per cell of the structure"}
    return dos.as_dict(), projections, efermi


@job
def cp2k_pdos(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    sc, n_cells = gamma_supercell(s, float(settings["gamma_min_length"]))
    inp = make_input(sc, settings, kpoints="gamma",
                     extra={"print_pdos": True, **CHARGE_PRINT},
                     overrides={"FORCE_EVAL": {"DFT": {"PRINT": {"PDOS": {
                         "NLUMO": int(settings["pdos_nlumo"]) * n_cells}}}}})
    work = RUNNER.cp2k(inp, "pdos")
    gs = read_result(work, sc)
    files = sorted(Path(work).glob("*.pdos"))
    dos, projections, efermi = pdos_document(files, n_cells)
    text = (Path(work) / OUTPUT_NAME).read_text(errors="replace")
    return base_document(s, output={"energy": gs["energy"] / n_cells, "efermi": efermi, "bandgap": gs["bandgap"],
                                    "structure": s.as_dict(), "magnetization": None},
                         objects={"dos": dos}, dos_projections=projections, supercell_cells=n_cells,
                         charges=charge_rows(text, sc))


# --- real-space fields -----------------------------------------------------------------------------

CUBES = {"density": (f"{PROJECT}-ELECTRON_DENSITY-1_0.cube", 1 / BOHR_A ** 3, "e/Å³"),
         "spin_density": (f"{PROJECT}-SPIN_DENSITY-1_0.cube", 1 / BOHR_A ** 3, "e/Å³"),
         "hartree_potential": (f"{PROJECT}-v_hartree-1_0.cube", HA_EV, "eV"),
         "elf": (f"{PROJECT}-ELF_S1-1_0.cube", 1.0, "")}
# atomate2's defaults hold these switches as booleans: switch them on here and set the full-grid stride below
FIELD_EXTRA = {"print_e_density": True, "print_v_hartree": True, **CHARGE_PRINT}
FIELD_OVERRIDES = {"FORCE_EVAL": {"DFT": {"PRINT": {"E_DENSITY_CUBE": {"STRIDE": "1 1 1"},
                                                   "V_HARTREE_CUBE": {"STRIDE": "1 1 1"},
                                                   "ELF_CUBE": {"STRIDE": "1 1 1"}}}}}
LABELS = {"hartree_potential": "Hartree potential of the total charge (electron potential energy, CP2K sign)"}


def _write_cube(name: str, structure, data: np.ndarray) -> str:
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    with open(name, "w") as fd:
        write_cube(fd, AseAtomsAdaptor.get_atoms(as_structure(structure)), data=data)
    return name


def field_entry(name: str, data: np.ndarray, structure, unit: str) -> dict:
    cell = as_structure(structure).lattice.matrix
    return {"unit": unit, "min": float(data.min()), "max": float(data.max()),
            "planar": {"abc"[ax]: planar_average(data, cell, ax) for ax in range(3)},
            "cube": _write_cube(f"{name}.cube", structure, data)}


def read_fields(work: Path, problems: list[str]) -> dict[str, np.ndarray]:
    """Arrays (platform units) of the cube files CP2K wrote in ``work``."""
    from ase.io.cube import read_cube_data

    arrays = {}
    for key, (pattern, factor, _) in CUBES.items():
        path = find_output(work, pattern, required=False)
        if path is None:
            if key != "spin_density":
                problems.append(f"{key.replace('_', ' ')}: CP2K wrote no {pattern} file.")
            continue
        data, _ = read_cube_data(str(path))
        arrays[key] = np.asarray(data, dtype=float) * factor
    return arrays


@job
def cp2k_charge(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    work = RUNNER.cp2k(make_input(s, settings, extra=FIELD_EXTRA, overrides=FIELD_OVERRIDES), "charge")
    gs = read_result(work, s)
    problems: list[str] = []
    arrays = read_fields(work, problems)
    if not arrays:
        raise RuntimeError("No charge property could be computed: " + "; ".join(problems))
    fields = {}
    for key in ("density", "spin_density", "hartree_potential", "elf"):
        if key in arrays:
            fields[key] = field_entry(key, arrays[key], s, CUBES[key][2])
            if key in LABELS:
                fields[key]["label"] = LABELS[key]
    text = (Path(work) / OUTPUT_NAME).read_text(errors="replace")
    mag = gs.get("magnetization")
    magnetic = mag and abs(mag.get("absolute_mu_b") or 0) > 0.01
    return base_document(s, charge_density={"fields": fields, "efermi_ev": gs["efermi"], "warnings": problems},
                         charges=charge_rows(text, s), magnetism=None if not magnetic else
                         {"moments": moment_rows(mag, s)})


def moment_rows(mag: dict, structure) -> dict:
    s = as_structure(structure)
    moments = mag.get("site_moments_mu_b") or []
    return {"total_mu_b": mag["total_mu_b"], "absolute_mu_b": mag.get("absolute_mu_b"),
            "sites": [{"site": i + 1, "species": s[i].specie.symbol, "moment_mu_b": round(m, 4)}
                      for i, m in enumerate(moments) if i < len(s)]}
