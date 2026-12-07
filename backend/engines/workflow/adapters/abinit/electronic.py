"""Projected DOS and real-space charge properties with ABINIT, post-processed with abipy (compute nodes).

``abinit_pdos``
    SCF on the dense DOS mesh (``dos_kppa``) with ``prtdos 3``: ABINIT writes the projections of every state on
    the atomic spheres (FATBANDS.nc). abipy's ``FatBandsFile.get_dos_integrator`` gives the total DOS (pymatgen
    ``Dos``) and the DOS projected on each element and angular momentum (s, p, d, f), stored as
    ``dos_projections`` next to the DOS object. Also: Fermi level, gap, and the electrons inside each atomic
    sphere (``Density.integrate_in_spheres``).

``abinit_charge``
    SCF writing the real-space fields as netCDF: valence density (DEN), Hartree potential (VHA), local
    pseudopotential (VPSP), Kohn-Sham potential (POT) and the electron localization function (ELF).
    abipy reads density and potentials (e/Å³ and eV); the electrostatic potential is V_H + V_loc. For each field:
    range, planar averages along a, b and c, and a Gaussian cube file in the job directory (VESTA, Files tab).
    Spin-polarized runs add the spin density ρ↑ − ρ↓ and the moments. Charges per atom are the electrons
    inside the abipy default spheres (not a partition of space: they do not add up to the electron count).
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    HA_EV,
    RUNNER,
    abiopen,
    as_structure,
    base_document,
    find_output,
    make_input,
    read_ground_state,
    valences,
)
from backend.engines.workflow.adapters.analysis.fields import planar_average

DOS_STEP_EV, DOS_WIDTH_EV = 0.02, 0.1
L_NAMES = "spdfg"
FIELD_FLAGS = {"prtden": 1, "prtvha": 1, "prtpot": 1, "prtvpsp": 1, "prtelf": 1}


# --- projected DOS ---------------------------------------------------------------------------------

def read_fatbands(path: Path) -> tuple[dict, dict]:
    """(pymatgen Dos as dict, projections {energies, elements, orbitals}) from FATBANDS.nc (abipy)."""
    with abiopen(path) as fb:
        integrator = fb.get_dos_integrator("gaussian", DOS_STEP_EV, DOS_WIDTH_EV)
        dos = integrator.edos.to_pymatgen()
        mesh = np.asarray(integrator.mesh, dtype=float)
        nsppol = fb.nsppol
        spins = ("up", "down")[:nsppol]
        elements, orbitals = {}, {}
        for symbol, lso in integrator.symbols_lso.items():
            lso = np.asarray(lso, dtype=float)                  # (l, spin, mesh), states/eV
            elements[symbol] = {spins[s]: lso[:, s].sum(axis=0).round(5).tolist() for s in range(nsppol)}
            for l in range(lso.shape[0]):
                if not np.any(lso[l]):
                    continue
                entry = orbitals.setdefault(L_NAMES[l], {sp: np.zeros(mesh.size) for sp in spins})
                for s in range(nsppol):
                    entry[spins[s]] = entry[spins[s]] + lso[l, s]
    orbitals = {k: {sp: np.round(v, 5).tolist() for sp, v in d.items()} for k, d in orbitals.items()}
    return dos.as_dict(), {"energies_ev": mesh.round(5).tolist(), "elements": elements, "orbitals": orbitals,
                           "method": "abipy FATBANDS integration (Gaussian broadening "
                                     f"{DOS_WIDTH_EV} eV) of the projections on atomic spheres (prtdos 3)"}


def sphere_charges(den_path: Path | None, structure, settings: dict) -> dict | None:
    """Electrons inside atomic spheres (abipy) per site; the valence of the pseudopotential for reference."""
    if den_path is None:
        return None
    s = as_structure(structure)
    try:
        z = valences(s, settings)
    except Exception:  # noqa: BLE001 - informative only
        z = {}
    with abiopen(den_path) as nc:
        frame = nc.density.integrate_in_spheres(out=False)
    rows = []
    for i, (_, row) in enumerate(frame.iterrows()):
        rows.append({"site": i + 1, "species": str(row["symbol"]), "charge": round(float(row["ntot"]), 4),
                     "orbitals": {}, "valence": z.get(str(row["symbol"])), "transfer": None,
                     "radius_angstrom": round(float(row["rsph_ang"]), 3)})
    return {"sites": rows, "spilling": None,
            "method": "Electrons inside atomic spheres of the abipy default radii (Density.integrate_in_spheres). "
                      "Spheres do not fill space, so the populations do not add up to the electron count and no "
                      "charge transfer is derived from them."}


@job
def abinit_pdos(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    inp = make_input(s, settings, kppa=settings["dos_kppa"], extra={"prtdos": 3, "prtdosm": 0})
    work = RUNNER.abinit(inp, "pdos")
    gs = read_ground_state(work)
    dos, projections = read_fatbands(find_output(work, "_FATBANDS.nc"))
    return base_document(s, output={"energy": gs["energy"], "efermi": gs["efermi"], "bandgap": gs["bandgap"],
                                    "structure": gs["structure"], "magnetization": gs["magnetization"]},
                         objects={"dos": dos}, dos_projections=projections,
                         charges=sphere_charges(find_output(work, "_DEN.nc", required=False), s, settings))


# --- real-space fields -----------------------------------------------------------------------------

def raw_field(path: Path, *, potential: bool) -> np.ndarray:
    """First real-space array of an ABINIT netCDF field file as (nspden, n1, n2, n3); potentials in eV.

    For files abipy has no dedicated class for (ELF, VPSP) the array is read with abipy's ``FieldReader``."""
    from abipy.core.fields import FieldReader

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        reader = FieldReader(str(path))
        try:
            dims = reader.read_den_dims()
            name = next(k for k, v in reader.rootgrp.variables.items()
                        if "number_of_grid_points_vector1" in v.dimensions)
            data = np.asarray(reader.read_value(name), dtype=float)
        finally:
            reader.close()
    data = data[..., 0].reshape(dims.nspden, dims.nfft3, dims.nfft2, dims.nfft1).transpose(0, 3, 2, 1)
    return data * HA_EV if potential else data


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


def read_fields(work: Path, structure, problems: list[str]) -> dict[str, np.ndarray]:
    """Arrays of every field ABINIT wrote in ``work`` (missing ones are reported in ``problems``)."""
    arrays: dict[str, np.ndarray] = {}
    den = find_output(work, "_DEN.nc", required=False)
    if den is not None:
        with abiopen(den) as nc:
            d = np.asarray(nc.density.datar, dtype=float)               # (up, down) or total, e/Å³
        arrays["density"] = d.sum(axis=0)
        if d.shape[0] == 2:
            arrays["spin_density"] = d[0] - d[1]
    else:
        problems.append("density: ABINIT wrote no DEN.nc file.")
    vha = find_output(work, "_VHA.nc", required=False)
    if vha is not None:
        with abiopen(vha) as nc:
            arrays["hartree_potential"] = np.asarray(nc.vh.datar, dtype=float)[0]
    pot = find_output(work, "_POT.nc", required=False)
    if pot is not None:
        with abiopen(pot) as nc:
            arrays["ks_potential"] = np.asarray(nc.vks.datar, dtype=float)[0]
    for key, suffix, is_pot in (("local_pseudopotential", "_VPSP.nc", True), ("elf", "_ELF.nc", False)):
        path = find_output(work, suffix, required=False)
        if path is None:
            problems.append(f"{key.replace('_', ' ')}: ABINIT wrote no *{suffix} file.")
            continue
        try:
            arrays[key] = raw_field(path, potential=is_pot)[0]
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{key.replace('_', ' ')}: {str(exc).splitlines()[0][:300]}")
    if "hartree_potential" in arrays and "local_pseudopotential" in arrays:
        arrays["potential"] = arrays["hartree_potential"] + arrays["local_pseudopotential"]
    return arrays


UNITS = {"density": "e/Å³", "spin_density": "e/Å³", "elf": ""}
LABELS = {"potential": "electrostatic potential V_H + V_loc", "ks_potential": "Kohn-Sham potential"}


@job
def abinit_charge(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    work = RUNNER.abinit(make_input(s, settings, extra=FIELD_FLAGS), "charge")
    gs = read_ground_state(work)
    problems: list[str] = []
    arrays = read_fields(work, s, problems)
    if not arrays:
        raise RuntimeError("No charge property could be computed: " + "; ".join(problems))
    fields = {}
    for key in ("density", "spin_density", "potential", "hartree_potential", "ks_potential", "elf"):
        if key in arrays:
            fields[key] = field_entry(key, arrays[key], s, UNITS.get(key, "eV"))
            if key in LABELS:
                fields[key]["label"] = LABELS[key]
    charges = None
    try:
        charges = sphere_charges(find_output(work, "_DEN.nc", required=False), s, settings)
    except Exception as exc:  # noqa: BLE001 - charges are optional next to the fields
        problems.append(f"sphere charges: {str(exc).splitlines()[0][:300]}")
    return base_document(s, charge_density={"fields": fields, "efermi_ev": gs["efermi"], "warnings": problems},
                         charges=charges, magnetism=None if not gs["magnetization"] else
                         {"moments": moment_rows(gs["magnetization"], s)})


def moment_rows(mag: dict, structure) -> dict:
    s = as_structure(structure)
    moments = mag.get("site_moments_mu_b") or []
    return {"total_mu_b": mag["total_mu_b"], "absolute_mu_b": mag.get("absolute_mu_b"),
            "sites": [{"site": i + 1, "species": s[i].specie.symbol, "moment_mu_b": round(m, 4)}
                      for i, m in enumerate(moments) if i < len(s)]}
