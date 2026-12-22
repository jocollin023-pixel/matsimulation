"""Electronic properties with VASP (compute nodes).

``vasp_pdos``
    One SCF on the denser ``dos_kspacing`` mesh with site- and lm-projections (``LORBIT
    = 11``, ``NEDOS = 3001``):
    pymatgen's CompleteDos (total, element- and orbital-projected DOS) and, when the
    ``bader`` program is
    installed, Bader charges from the all-electron density (``LAECHG``).
``vasp_charge``
    Real-space fields on VASP's FFT grid: electron density and spin density (CHGCAR),
    electrostatic potential
    (``LVHAR``: ionic + Hartree, LOCPOT) and the electron localization function
    (``LELF``, ELFCAR), with planar
    averages and cube files; Bader charges (if installed) and the site moments.
``vasp_transport``
    One non-spin-polarized SCF on the dense mesh; the eigenvalues on the irreducible
    k-points go through
    BoltzTraP2 and the constant relaxation-time Boltzmann equation
    (:func:`analysis.transport.boltzmann`).
``vasp_soc_bands``
    A scalar-relativistic SCF, then two non-self-consistent band paths from its density
    (``ICHARG = 11``): without
    and with spin-orbit coupling (``LSORBIT``, ``vasp_ncl``, twice the bands), so both
    gaps share the density.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.vasp.engine import (
    RUNNER,
    ToolMissing,
    as_structure,
    base_document,
    line_kpoints,
    make_input,
    read_result,
    vasprun,
)

NEDOS = 3001
FIELD_FILES = {
    "density": "CHGCAR",
    "spin_density": "CHGCAR",
    "hartree_potential": "LOCPOT",
    "elf": "ELFCAR",
}
UNITS = {
    "density": "e/Å³",
    "spin_density": "e/Å³",
    "hartree_potential": "eV",
    "elf": "",
}
LABELS = {"hartree_potential": "Electrostatic potential (ionic + Hartree, VASP LVHAR)"}


# --- charges --------------------------------------------------------------------------


def bader_rows(work: Path, structure, problems: list[str]) -> dict | None:
    """Bader charges (pymatgen's BaderAnalysis on CHGCAR with AECCAR0 + AECCAR2 as
    reference); None without the ``bader`` program."""
    if shutil.which("bader") is None:
        problems.append(
            "Bader charges: the 'bader' program is not installed on the compute node"
            " (optional)."
        )
        return None
    try:
        from pymatgen.command_line.bader_caller import BaderAnalysis
        from pymatgen.io.vasp.inputs import Potcar

        work = Path(work)
        ref = None
        if (work / "AECCAR0").exists() and (work / "AECCAR2").exists():
            from pymatgen.io.vasp.outputs import Chgcar

            total = Chgcar.from_file(str(work / "AECCAR0")).linear_add(
                Chgcar.from_file(str(work / "AECCAR2"))
            )
            total.write_file(str(work / "CHGCAR_sum"))
            ref = str(work / "CHGCAR_sum")
        analysis = BaderAnalysis(
            chgcar_filename=str(work / "CHGCAR"), chgref_filename=ref
        )
        zval = {
            p.element: float(p.ZVAL) for p in Potcar.from_file(str(work / "POTCAR"))
        }
    # charges are an extra of the DOS and field runs
    except Exception as exc:  # noqa: BLE001
        problems.append(f"Bader charges: {str(exc).splitlines()[0][:200]}")
        return None
    s = as_structure(structure)
    sites = []
    for i, site in enumerate(s):
        electrons = float(analysis.data[i]["charge"])
        valence = zval.get(site.specie.symbol)
        sites.append(
            {
                "site": i + 1,
                "species": site.specie.symbol,
                "charge": round(electrons, 4),
                "valence": valence,
                "transfer": None if valence is None else round(valence - electrons, 4),
                "orbitals": {},
            }
        )
    return {
        "sites": sites,
        "spilling": None,
        "method": (
            "Bader partition of the all-electron density (CHGCAR, reference AECCAR0 +"
            " AECCAR2); charge = electrons in the basin, valence = POTCAR ZVAL,"
            " transfer = net charge."
        ),
    }


# --- density of states ----------------------------------------------------------------


def read_complete_dos(work: Path) -> dict:
    """pymatgen CompleteDos (as a dict) of a run with LORBIT = 11."""
    vr = vasprun(work, parse_dos=True, parse_projected_eigen=False)
    return vr.complete_dos.as_dict()


@job
def vasp_pdos(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    inp = make_input(
        s,
        settings,
        kpoints=float(settings["dos_kspacing"]),
        extra={"LORBIT": 11, "NEDOS": NEDOS, "LCHARG": True, "LAECHG": True},
    )
    work = RUNNER.vasp(inp, "pdos")
    gs = read_result(work, s)
    problems: list[str] = []
    charges = bader_rows(work, s, problems)
    return base_document(
        s,
        output={
            "energy": gs["energy"],
            "efermi": gs["efermi"],
            "bandgap": gs["bandgap"],
            "structure": s.as_dict(),
            "magnetization": gs.get("magnetization"),
        },
        objects={"dos": read_complete_dos(work)},
        charges=charges,
        warnings=problems,
    )


# --- real-space fields ----------------------------------------------------------------


def read_fields(work: Path, spin: bool, problems: list[str]) -> dict[str, np.ndarray]:
    """Arrays in platform units: density and spin density (e/Å³), potential (eV) and
    ELF."""
    from pymatgen.io.vasp.outputs import Chgcar, Elfcar, Locpot

    work = Path(work)
    arrays: dict[str, np.ndarray] = {}
    readers = {"CHGCAR": Chgcar, "LOCPOT": Locpot, "ELFCAR": Elfcar}
    loaded = {}
    for key in ("density", "spin_density", "hartree_potential", "elf"):
        if key == "spin_density" and not spin:
            continue
        name = FIELD_FILES[key]
        if name not in loaded:
            path = work / name
            loaded[name] = readers[name].from_file(str(path)) if path.exists() else None
        data = loaded[name]
        if data is None:
            problems.append(f"{key.replace('_', ' ')}: VASP wrote no {name} file.")
            continue
        volume = data.structure.volume
        if key == "density":
            arrays[key] = np.asarray(data.data["total"], dtype=float) / volume
        elif key == "spin_density":
            if "diff" not in data.data:
                problems.append("spin density: CHGCAR holds no magnetization density.")
                continue
            arrays[key] = np.asarray(data.data["diff"], dtype=float) / volume
        else:
            arrays[key] = np.asarray(data.data["total"], dtype=float)
    return arrays


@job
def vasp_charge(structure: dict, settings: dict) -> dict:
    from backend.engines.workflow.adapters.analysis.fields import (
        field_entry,
        moment_rows,
    )

    s = as_structure(structure)
    spin = int(settings.get("ispin") or 1) == 2
    inp = make_input(
        s,
        settings,
        extra={"LCHARG": True, "LAECHG": True, "LVHAR": True, "LELF": True, "NPAR": 1},
    )
    work = RUNNER.vasp(inp, "charge")
    gs = read_result(work, s)
    problems: list[str] = []
    arrays = read_fields(work, spin, problems)
    if not arrays:
        raise RuntimeError(
            "No charge property could be computed: " + "; ".join(problems)
        )
    fields = {}
    for key, data in arrays.items():
        fields[key] = field_entry(key, data, s, UNITS[key])
        if key in LABELS:
            fields[key]["label"] = LABELS[key]
    mag = gs.get("magnetization")
    magnetic = mag and abs(mag.get("absolute_mu_b") or 0) > 0.01
    return base_document(
        s,
        charge_density={
            "fields": fields,
            "efermi_ev": gs["efermi"],
            "warnings": problems,
        },
        charges=bader_rows(work, s, problems),
        magnetism={"moments": moment_rows(mag, s)} if magnetic else None,
    )


# --- transport ------------------------------------------------------------------------


def read_eigenvalues(work: Path) -> tuple[np.ndarray, np.ndarray, float, float]:
    """(irreducible fractional k-points nk x 3, energies eV nbands x nk of spin up,
    NELECT, Fermi level)."""
    from pymatgen.electronic_structure.core import Spin

    vr = vasprun(work)
    eig = np.asarray(vr.eigenvalues[Spin.up], dtype=float)[:, :, 0]  # (nk, nbands)
    return (
        np.asarray(vr.actual_kpoints, dtype=float),
        eig.T,
        float(vr.parameters["NELECT"]),
        float(vr.efermi),
    )


@job
def vasp_transport(structure: dict, settings: dict) -> dict:
    try:  # fail before any VASP run when BoltzTraP2 is missing
        import BoltzTraP2  # noqa: F401
    except ImportError as exc:
        raise ToolMissing(
            "Transport properties need BoltzTraP2, which is not installed in the worker"
            " environment (an administrator installs it; see docs/modeling"
            " program/vasp-properties.md)."
        ) from exc
    from pymatgen.io.ase import AseAtomsAdaptor

    from backend.engines.workflow.adapters.analysis.transport import boltzmann

    s = as_structure(structure)
    inp = make_input(
        s,
        settings,
        spin=False,
        kpoints=float(settings["dos_kspacing"]),
        extra={"LORBIT": None},
    )
    work = RUNNER.vasp(inp, "transport")
    kpts, bands, nelect, fermi = read_eigenvalues(work)
    gs = read_result(work, s)
    data = boltzmann(
        AseAtomsAdaptor.get_atoms(s),
        kpts,
        bands,
        fermi,
        nelect,
        2.0,
        float(settings["transport_tau"]),
        float(settings["transport_t_max"]),
    )
    data["bandgap_ev"] = gs.get("bandgap")
    data["n_kpoints_irreducible"] = int(len(kpts))
    return base_document(s, transport=data)


# --- spin-orbit band structure --------------------------------------------------------


def read_bands(work: Path, efermi: float | None) -> tuple[dict, float | None]:
    """(pymatgen BandStructureSymmLine dict, gap) of a line-mode run, energies on the
    SCF Fermi level."""
    vr = vasprun(work)
    bs = vr.get_band_structure(
        kpoints_filename=str(Path(work) / "KPOINTS"), line_mode=True, efermi=efermi
    )
    gap = bs.get_band_gap().get("energy")
    return bs.as_dict(), None if gap is None else max(0.0, float(gap))


@job
def vasp_soc_bands(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    path = line_kpoints(s, float(settings["band_line_density"]))
    scf_work = RUNNER.vasp(
        make_input(s, settings, spin=False, extra={"LCHARG": True}), "soc_scf"
    )
    scf = read_result(scf_work, s)
    nbands = int(scf.get("nbands") or 0)
    common = {"ICHARG": 11, "LORBIT": 11, "LCHARG": False}
    problems: list[str] = []
    gap_sr = None
    try:
        sr_work = RUNNER.vasp(
            make_input(s, settings, spin=False, kpoints=path, extra=common),
            "sr_bands",
            copy_from=scf_work,
            files=["CHGCAR"],
        )
        _, gap_sr = read_bands(sr_work, scf["efermi"])
    # the SOC bands are the result; the comparison is extra
    except Exception as exc:  # noqa: BLE001
        problems.append(
            f"scalar-relativistic comparison: {str(exc).splitlines()[0][:300]}"
        )
    soc_extra = {**common, **({"NBANDS": 2 * nbands} if nbands else {})}
    soc_work = RUNNER.vasp(
        make_input(s, settings, ncl=True, kpoints=path, extra=soc_extra),
        "soc_bands",
        copy_from=scf_work,
        files=["CHGCAR"],
    )
    bands, gap_soc = read_bands(soc_work, scf["efermi"])
    return base_document(
        s,
        objects={"bandstructure": bands},
        output={
            "energy": scf["energy"],
            "efermi": scf["efermi"],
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
                "Scalar-relativistic PAW SCF, then non-self-consistent band paths "
                "from its density (ICHARG = 11) without and with spin-orbit "
                "coupling (LSORBIT, vasp_ncl, twice the bands)."
            ),
        },
    )
