"""Electronic properties with FHI-aims (compute nodes).

``aims_dos``
    One SCF on the denser ``dos_k_density`` mesh with ``output dos`` and ``output
    species_proj_dos``: total DOS,
    element- and l-projected DOS (s, p, d, f) from FHI-aims' Mulliken-type projections,
    Mulliken and Hirshfeld
    charges. Both the dos and the pdos properties use this stage.
``aims_charge``
    Real-space fields as cube files on a 0.1 Å grid along the lattice vectors (``output
    cube``): electron density,
    spin density (spin-polarized runs), Hartree potential and the electron localization
    function, with planar
    averages; Hirshfeld and Mulliken charges and the moments.
``aims_transport``
    One closed-shell SCF on the dense mesh printing every k-point's eigenvalues
    (``output k_eigenvalue``);
    BoltzTraP2 interpolation and the constant relaxation-time Boltzmann equation
    (:func:`analysis.transport.boltzmann`): σ, S, κₑ, power factor, carriers and
    mobility versus T and μ.
``aims_soc_bands``
    Band structure along the high-symmetry path (``output band``) with spin-orbit
    coupling in second variation
    (``include_spin_orbit non_self_consistent``); FHI-aims writes the spin-orbit bands
    (``band1xxx.out``) and the
    scalar-relativistic bands of the same run (``band1xxx.out.no_soc``), so one run
    gives both gaps.
"""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.aims.engine import (
    OUTPUT_NAME,
    RUNNER,
    ToolMissing,
    as_structure,
    base_document,
    make_input,
    read_result,
)
from backend.engines.workflow.adapters.analysis.units import BOHR_A

DOS_WINDOW_EV = (-30.0, 20.0)
DOS_POINTS = 5001
DOS_BROADENING_EV = 0.05
CUBE_STEP_A = 0.1
L_NAMES = "spdfg"
CHARGE_OUTPUTS = ["mulliken", "hirshfeld"]
# platform name: (file glob, factor to platform units, unit)
CUBES = {
    "density": ("*total_density*.cube", 1 / BOHR_A**3, "e/Å³"),
    "spin_density": ("*spin_density*.cube", 1 / BOHR_A**3, "e/Å³"),
    "hartree_potential": ("*hartree_potential*.cube", 1.0, "eV"),
    "elf": ("*elf*.cube", 1.0, ""),
}
CUBE_KEYWORDS = {
    "density": "total_density",
    "spin_density": "spin_density",
    "hartree_potential": "hartree_potential",
    "elf": "elf",
}


# --- charges --------------------------------------------------------------------------


def charge_rows(result: dict, structure) -> dict | None:
    """The platform's charges shape: Hirshfeld (or Mulliken) net charges per atom,
    Mulliken next to them."""
    s = as_structure(structure)
    charges = result.get("charges") or {}
    net = charges.get("hirshfeld") or charges.get("mulliken")
    if not net:
        return None
    electrons = charges.get("mulliken_electrons") or []
    mulliken = charges.get("mulliken") or []
    sites = []
    for i, q in enumerate(net):
        z = s[i].specie.Z
        sites.append(
            {
                "site": i + 1,
                "species": s[i].specie.symbol,
                "charge": round(z - q, 4),
                "valence": z,
                "transfer": round(q, 4),
                "orbitals": {},
                "mulliken": (
                    None
                    if i >= len(mulliken)
                    else {
                        "population": (
                            round(electrons[i], 4) if i < len(electrons) else None
                        ),
                        "net_charge": round(mulliken[i], 4),
                    }
                ),
            }
        )
    source = "Hirshfeld partition" if charges.get("hirshfeld") else "Mulliken analysis"
    return {
        "sites": sites,
        "spilling": None,
        "method": (
            f"{source} of the all-electron FHI-aims density (charge = electrons on the"
            " atom, valence = Z, transfer = net charge); Mulliken populations of the"
            " numeric atom-centred basis for comparison."
        ),
    }


# --- density of states ----------------------------------------------------------------


def dos_outputs() -> list[str]:
    lo, hi = DOS_WINDOW_EV
    window = f"{lo:g} {hi:g} {DOS_POINTS} {DOS_BROADENING_EV:g}"
    return [f"dos {window}", f"species_proj_dos {window}", *CHARGE_OUTPUTS]


def _table(path: Path) -> np.ndarray:
    return np.atleast_2d(np.loadtxt(path, comments="#"))


def read_dos_files(work: Path, efermi: float) -> tuple[np.ndarray, dict, dict]:
    """(energies eV absolute, {spin: total}, {element: {spin: columns (total, l=0, l=1,
    ...)}}).

    FHI-aims writes ``KS_DOS_total_raw.dat`` / ``<El>_l_proj_dos_raw.dat`` with absolute
    energies and the same files without ``_raw`` shifted to the Fermi level;
    spin-polarized runs add ``_spin_up``/``_spin_dn``.
    """
    work = Path(work)
    species: dict[str, dict] = {}
    mesh = None
    for path in sorted(work.glob("*_l_proj_dos*.dat")):
        m = re.match(
            r"([A-Z][a-z]?)_l_proj_dos(_spin_(up|dn))?(_raw)?\.dat$", path.name
        )
        if not m:
            continue
        raw = bool(m.group(4))
        if not raw and (work / path.name.replace(".dat", "_raw.dat")).exists():
            continue
        data = _table(path)
        energies = data[:, 0] + (0.0 if raw else efermi)
        mesh = energies if mesh is None else mesh
        spin = "down" if m.group(3) == "dn" else "up"
        species.setdefault(m.group(1), {})[spin] = data[:, 1:]
    totals: dict[str, np.ndarray] = {}
    for name in ("KS_DOS_total_raw.dat", "KS_DOS_total.dat"):
        path = work / name
        if path.exists():
            data = _table(path)
            raw = name.endswith("_raw.dat")
            mesh = data[:, 0] + (0.0 if raw else efermi) if mesh is None else mesh
            if data.shape[1] >= 3:
                totals = {"up": data[:, 1], "down": data[:, 2]}
            else:
                totals = {"up": data[:, 1]}
            break
    if mesh is None:
        raise FileNotFoundError(
            "No such file: FHI-aims wrote no DOS file (KS_DOS_total*.dat,"
            " *_l_proj_dos*.dat)."
        )
    if not totals:
        for per in species.values():
            for spin, cols in per.items():
                totals[spin] = totals.get(spin, np.zeros(len(mesh))) + cols[:, 0]
    return np.asarray(mesh), totals, species


def dos_document(mesh, totals: dict, species: dict, efermi: float) -> tuple[dict, dict]:
    from pymatgen.electronic_structure.core import Spin
    from pymatgen.electronic_structure.dos import Dos

    densities = {Spin.up: np.asarray(totals["up"])}
    if "down" in totals:
        densities[Spin.down] = np.asarray(totals["down"])
    dos = Dos(efermi, np.asarray(mesh), densities)
    elements, orbitals = {}, {}
    for element, per in species.items():
        elements[element] = {
            sp: np.round(cols[:, 0], 5).tolist() for sp, cols in per.items()
        }
        for sp, cols in per.items():
            for l in range(1, cols.shape[1]):
                key = L_NAMES[l - 1]
                orb = orbitals.setdefault(key, {})
                orb[sp] = (
                    np.asarray(orb.get(sp, np.zeros(len(mesh)))) + cols[:, l]
                ).tolist()
    orbitals = {
        k: {sp: np.round(v, 5).tolist() for sp, v in per.items()}
        for k, per in orbitals.items()
    }
    return dos.as_dict(), {
        "energies_ev": np.round(mesh, 5).tolist(),
        "elements": elements,
        "orbitals": orbitals,
        "method": (
            "FHI-aims species- and l-projected DOS (output species_proj_dos), Gaussian "
            f"broadening {DOS_BROADENING_EV} eV, per unit cell"
        ),
    }


@job
def aims_dos(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    inp = make_input(
        s,
        settings,
        forces=False,
        kpoints=float(settings["dos_k_density"]),
        outputs=dos_outputs(),
    )
    work = RUNNER.aims(inp, "dos")
    gs = read_result(work, s)
    efermi = gs.get("efermi") or 0.0
    mesh, totals, species = read_dos_files(work, efermi)
    dos, projections = dos_document(mesh, totals, species, efermi)
    return base_document(
        s,
        output={
            "energy": gs["energy"],
            "efermi": efermi,
            "bandgap": gs["bandgap"],
            "structure": s.as_dict(),
            "magnetization": gs.get("magnetization"),
        },
        objects={"dos": dos},
        dos_projections=projections,
        charges=charge_rows(gs, s),
    )


# --- real-space fields ----------------------------------------------------------------


def cube_lines(structure, keyword: str) -> list[str]:
    """``output cube <keyword>`` with a grid along the lattice vectors (≈
    ``CUBE_STEP_A``) covering the cell."""
    s = as_structure(structure)
    a = np.asarray(s.lattice.matrix)
    center = a.sum(axis=0) / 2
    lines = [
        f"output cube {keyword}",
        "    cube origin " + " ".join(f"{x:.6f}" for x in center),
    ]
    for v in a:
        n = max(2, int(math.ceil(np.linalg.norm(v) / CUBE_STEP_A)))
        step = v / n
        lines.append(f"    cube edge {n} " + " ".join(f"{x:.6f}" for x in step))
    return lines


def field_lines(structure, keys) -> list[str]:
    return [line for key in keys for line in cube_lines(structure, CUBE_KEYWORDS[key])]


def read_cube(work: Path, key: str):
    from ase.io.cube import read_cube_data

    pattern, factor, _ = CUBES[key]
    hits = sorted(Path(work).glob(pattern))
    if key == "density":
        hits = [h for h in hits if "spin" not in h.name]
    if not hits:
        return None
    data, _ = read_cube_data(str(hits[-1]))
    return np.asarray(data, dtype=float) * factor


@job
def aims_charge(structure: dict, settings: dict) -> dict:
    from backend.engines.workflow.adapters.analysis.fields import (
        field_entry,
        moment_rows,
    )

    s = as_structure(structure)
    keys = ["density", "hartree_potential", "elf"]
    if settings.get("spin") == "collinear":
        keys.insert(1, "spin_density")
    inp = make_input(
        s, settings, forces=False, outputs=CHARGE_OUTPUTS, raw=field_lines(s, keys)
    )
    work = RUNNER.aims(inp, "charge")
    gs = read_result(work, s)
    problems, fields = [], {}
    for key in ("density", "spin_density", "hartree_potential", "elf"):
        data = read_cube(work, key) if key in keys else None
        if data is None:
            if key in keys:
                problems.append(
                    f"{key.replace('_', ' ')}: FHI-aims wrote no {CUBES[key][0]} file."
                )
            continue
        fields[key] = field_entry(key, data, s, CUBES[key][2])
    if not fields:
        raise RuntimeError(
            "No charge property could be computed: " + "; ".join(problems)
        )
    if "hartree_potential" in fields:
        fields["hartree_potential"][
            "label"
        ] = "Hartree potential of the total charge (FHI-aims cube)"
    mag = gs.get("magnetization")
    magnetic = mag and abs(mag.get("absolute_mu_b") or 0) > 0.01
    return base_document(
        s,
        charge_density={
            "fields": fields,
            "efermi_ev": gs["efermi"],
            "warnings": problems,
        },
        charges=charge_rows(gs, s),
        magnetism={"moments": moment_rows(mag, s)} if magnetic else None,
    )


# --- transport ------------------------------------------------------------------------


def read_eigenvalues(work: Path) -> tuple[np.ndarray, np.ndarray, float | None]:
    """(fractional k-points nk x 3, energies eV nbands x nk of spin 1, electrons) of
    the last SCF."""
    import warnings

    from ase.io.aims import AimsOutHeaderChunk, get_aims_out_chunks, get_header_chunk

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with open(Path(work) / OUTPUT_NAME) as fd:
            header = get_header_chunk(fd)
            chunks = list(get_aims_out_chunks(fd, header))
    assert isinstance(header, AimsOutHeaderChunk)
    eig = np.asarray(chunks[-1].eigenvalues, dtype=float)  # (nk, nspin, nbands)
    return np.asarray(header.k_points, dtype=float), eig[:, 0, :].T, header.n_electrons


@job
def aims_transport(structure: dict, settings: dict) -> dict:
    try:  # fail before any FHI-aims run when BoltzTraP2 is missing
        import BoltzTraP2  # noqa: F401
    except ImportError as exc:
        raise ToolMissing(
            "Transport properties need BoltzTraP2, which is not installed in the worker"
            " environment (an administrator installs it; see docs/modeling"
            " program/aims-properties.md)."
        ) from exc
    from pymatgen.io.ase import AseAtomsAdaptor

    from backend.engines.workflow.adapters.aims.engine import k_grid
    from backend.engines.workflow.adapters.analysis.transport import boltzmann

    s = as_structure(structure)
    grid = k_grid(s, float(settings["dos_k_density"]))
    inp = make_input(
        s,
        settings,
        forces=False,
        spin=False,
        kpoints=grid,
        outputs=[f"k_eigenvalue {int(np.prod(grid))}"],
    )
    work = RUNNER.aims(inp, "transport")
    kpts, bands, nelect = read_eigenvalues(work)
    gs = read_result(work, s)
    nelect = nelect or gs.get("n_electrons")
    if not nelect:
        raise RuntimeError(
            "The number of electrons is missing from aims.out of the transport run."
        )
    occupied = int(round(nelect / 2))
    fermi = gs.get("efermi")
    if fermi is None:
        fermi = (
            float((bands[occupied - 1].max() + bands[occupied].min()) / 2)
            if len(bands) > occupied
            else 0.0
        )
    data = boltzmann(
        AseAtomsAdaptor.get_atoms(s),
        kpts,
        bands,
        fermi,
        float(nelect),
        2.0,
        float(settings["transport_tau"]),
        float(settings["transport_t_max"]),
    )
    data["bandgap_ev"] = gs.get("bandgap")
    data["k_mesh"] = grid
    return base_document(s, transport=data)


# --- band paths (spin-orbit bands, GW) ------------------------------------------------


def band_path(
    structure, density: float
) -> list[tuple[list[float], list[float], int, str, str]]:
    """Segments (start, end fractional, points, labels) of the standard high-symmetry
    path."""
    from pymatgen.symmetry.bandstructure import HighSymmKpath

    s = as_structure(structure)
    kpath = HighSymmKpath(s, symprec=1e-3)
    points = kpath.kpath["kpoints"]
    recip = s.lattice.reciprocal_lattice
    segments = []
    for branch in kpath.kpath["path"]:
        for a, b in itertools.pairwise(branch):
            ka, kb = np.asarray(points[a], float), np.asarray(points[b], float)
            length = float(np.linalg.norm(recip.get_cartesian_coords(kb - ka)))
            n = max(2, int(round(density * length)) + 1)
            segments.append((ka.tolist(), kb.tolist(), n, a, b))
    return segments


def _label(name: str) -> str:
    return (
        "G"
        if name in ("\\Gamma", "Γ", "GAMMA")
        else re.sub(r"[^A-Za-z0-9_]", "", name) or "X"
    )


def band_lines(structure, density: float) -> list[str]:
    return [
        f"band {' '.join(f'{x:.6f}' for x in ka)} {' '.join(f'{x:.6f}' for x in kb)}"
        f" {n} {_label(a)} {_label(b)}"
        for ka, kb, n, a, b in band_path(structure, density)
    ]


def read_band_file(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(fractional k nk x 3, occupations nk x nb, energies eV nk x nb) of one
    FHI-aims band file."""
    data = _table(path)
    kpts = data[:, 1:4]
    pairs = data[:, 4:]
    return kpts, pairs[:, 0::2], pairs[:, 1::2]


def band_files(work: Path, prefix: str = "band", suffix: str = ".out") -> list[Path]:
    pattern = re.compile(rf"^{re.escape(prefix)}1(\d{{3}}){re.escape(suffix)}$")
    return sorted(
        (p for p in Path(work).iterdir() if pattern.match(p.name)), key=lambda p: p.name
    )


def bands_object(
    structure, files: list[Path], efermi: float, segments
) -> tuple[dict, float | None]:
    """(pymatgen BandStructureSymmLine dict, gap) of the band files of one spin
    channel."""
    from pymatgen.electronic_structure.bandstructure import BandStructureSymmLine
    from pymatgen.electronic_structure.core import Spin

    s = as_structure(structure)
    kpts, energies, occupations, labels = [], [], [], {}
    for path, (_, _, _, a, b) in zip(files, segments):
        k, occ, e = read_band_file(path)
        kpts += k.tolist()
        energies.append(e)
        occupations.append(occ)
        labels[a.replace("\\Gamma", "Γ")] = k[0].tolist()
        labels[b.replace("\\Gamma", "Γ")] = k[-1].tolist()
    eig = np.vstack(energies)  # nk x nb
    occ = np.vstack(occupations)
    bs = BandStructureSymmLine(
        kpts, {Spin.up: eig.T}, s.lattice.reciprocal_lattice, efermi, labels
    )
    return bs.as_dict(), gap_from_occupations(eig, occ)


def gap_from_occupations(eig: np.ndarray, occ: np.ndarray) -> float | None:
    full = max(float(occ.max()), 1e-12)
    filled, empty = eig[occ > 0.5 * full], eig[occ <= 0.5 * full]
    if filled.size == 0 or empty.size == 0:
        return None
    return max(0.0, float(empty.min() - filled.max()))


@job
def aims_soc_bands(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    segments = band_path(s, float(settings["band_density"]))
    inp = make_input(
        s,
        settings,
        forces=False,
        spin=False,
        extra={"include_spin_orbit": "non_self_consistent"},
        outputs=band_lines(s, float(settings["band_density"])),
    )
    work = Path(RUNNER.aims(inp, "soc_bands"))
    gs = read_result(work, s)
    efermi = gs.get("efermi") or 0.0
    soc_files = band_files(work)
    if len(soc_files) != len(segments):
        raise RuntimeError(
            f"FHI-aims wrote {len(soc_files)} band files for {len(segments)} path"
            " segments."
        )
    bands, gap_soc = bands_object(s, soc_files, efermi, segments)
    problems, gap_sr = [], None
    sr_files = band_files(work, suffix=".out.no_soc")
    if len(sr_files) == len(segments):
        _, gap_sr = bands_object(s, sr_files, efermi, segments)
    else:
        problems.append(
            "scalar-relativistic comparison: FHI-aims wrote no band*.out.no_soc files."
        )
    return base_document(
        s,
        objects={"bandstructure": bands},
        output={
            "energy": gs["energy"],
            "efermi": efermi,
            "bandgap": gap_soc,
            "structure": s.as_dict(),
        },
        spin_orbit={
            "bandgap_soc_ev": gap_soc,
            "bandgap_scalar_relativistic_ev": gap_sr,
            "gap_change_ev": (
                None
                if gap_sr is None or gap_soc is None
                else round(gap_soc - gap_sr, 4)
            ),
            "warnings": problems,
            "method": (
                "FHI-aims all-electron scalar-relativistic SCF (atomic ZORA) with "
                "spin-orbit coupling added in second variation "
                "(include_spin_orbit non_self_consistent); the scalar-relativistic "
                "bands are those of the same run."
            ),
        },
    )
