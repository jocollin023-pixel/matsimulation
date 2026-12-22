"""Formation energy, surfaces, quasi-harmonic thermodynamics and lattice thermal
conductivity with VASP.

The analyses are the shared ones of :mod:`property_kit` (the same as the Quantum
ESPRESSO, FHI-aims and LAMMPS engines); this module only says how VASP runs a
calculation (:func:`vasp_ops`):

* free atoms and molecules sit in a periodic box ``reference_box`` Å wide (Γ point, no
  symmetry); atoms are spin-polarized with their Hund's-rule moment fixed (``NUPDOWN``),
  O₂ is a triplet;
* slabs with an asymmetric termination or an adsorbate use VASP's dipole correction
  along c (``LDIPOL``, ``IDIPOL = 3``, centred on the slab); the work function is the
  vacuum level of the planar-averaged electrostatic potential (``LVHAR``: ionic +
  Hartree, LOCPOT) minus the Fermi level, on both sides of the slab.

``vasp_energetics``            total, cohesive and formation energies against elemental
                               reference phases.
``vasp_surface``               surface energy (relaxed and unrelaxed), work function and
                               adsorption energies.
``vasp_qha``                   phonons (phonopy) at ``qha_points`` volumes and phonopy's
                               quasi-harmonic G(T), V(T),
                               α, B(T), Cp.
``vasp_thermal_conductivity``  κ(T) from the phonon Boltzmann equation (phono3py) with
                               VASP forces.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters import property_kit as kit
from backend.engines.workflow.adapters.vasp.engine import (
    ToolMissing,
    as_structure,
    base_document,
    ground_state,
    relax,
)

# fractions of the vacuum gap, measured from each surface, averaged
VACUUM_WINDOW = (
    0.2,
    0.4,
)


def read_planar_potential(work: Path, axis: int = 2) -> np.ndarray:
    """Planar average (eV) of LOCPOT along lattice vector ``axis``."""
    from pymatgen.io.vasp.outputs import Locpot

    path = Path(work) / "LOCPOT"
    if not path.exists():
        raise FileNotFoundError("No such file: VASP wrote no LOCPOT (LVHAR).")
    return np.asarray(
        Locpot.from_file(str(path)).get_average_along_axis(axis), dtype=float
    )


def slab_extent(frac_z) -> tuple[float, float, float]:
    """(bottom, top, vacuum gap) of a slab along c in fractional units; top may
    exceed 1 (periodic image)."""
    z = np.sort(np.mod(np.asarray(frac_z, dtype=float), 1.0))
    gaps = np.diff(np.concatenate([z, [z[0] + 1.0]]))
    i = int(np.argmax(gaps))
    bottom = z[(i + 1) % len(z)]
    gap = float(gaps[i])
    return float(bottom), float(bottom + 1.0 - gap), gap


def vacuum_levels(potential: np.ndarray, frac_z) -> tuple[float, float]:
    """(upper, lower) vacuum levels: mean potential in the middle part of the vacuum
    above and below the slab, away from the dipole-correction step (which VASP places
    half a cell away from DIPOL, mid-vacuum).
    """
    bottom, top, gap = slab_extent(frac_z)
    n = len(potential)
    grid = np.arange(n) / n

    def window(start: float, end: float) -> float:
        lo, hi = np.mod(start, 1.0), np.mod(end, 1.0)
        mask = (grid >= lo) & (grid <= hi) if lo <= hi else (grid >= lo) | (grid <= hi)
        return float(potential[mask].mean()) if mask.any() else float(potential.max())

    a, b = VACUUM_WINDOW
    return window(top + a * gap, top + b * gap), window(
        bottom - b * gap, bottom - a * gap
    )


def dipole_tags(slab) -> dict:
    bottom, top, _ = slab_extent(as_structure(slab).frac_coords[:, 2])
    return {
        "LDIPOL": True,
        "IDIPOL": 3,
        "DIPOL": [0.5, 0.5, round(float(np.mod((bottom + top) / 2, 1.0)), 6)],
    }


def hund_moment(element: str) -> float:
    from ase.data import atomic_numbers, ground_state_magnetic_moments

    return float(ground_state_magnetic_moments[atomic_numbers[element]])


def vasp_ops(settings: dict) -> kit.Ops:
    from ase.build import molecule as ase_molecule
    from pymatgen.core import Molecule

    def isolated_atom(element: str) -> float:
        atom = Molecule([element], [[0.0, 0.0, 0.0]])
        moment = hund_moment(element)
        options = (
            {"moments": [moment], "extra": {"NUPDOWN": moment}}
            if moment
            else {"spin": False}
        )
        return ground_state(atom, settings, f"atom_{element}", **options)["energy"]

    def molecule(name: str, moment: float) -> tuple[float, int]:
        m = ase_molecule(name)
        mol = Molecule(m.get_chemical_symbols(), m.positions)
        options = (
            {"moments": [moment] * len(mol), "extra": {"NUPDOWN": moment * len(mol)}}
            if moment
            else {"spin": False}
        )
        _, result, _ = relax(mol, settings, f"ref_{name}", **options)
        return result["energy"], len(mol)

    def slab_options(slab, dipole: bool) -> dict:
        return {"extra": dipole_tags(slab)} if dipole else {}

    def work_function(slab, dipole: bool, problems: list[str]) -> dict | None:
        extra = {"LVHAR": True, **(dipole_tags(slab) if dipole else {})}
        try:
            result = ground_state(slab, settings, "surf_workfunction", extra=extra)
            potential = read_planar_potential(result["dir_name"])
        except Exception as exc:  # noqa: BLE001 - keep the surface energy
            problems.append(f"work function: {str(exc).splitlines()[0][:300]}")
            return None
        if result.get("efermi") is None:
            problems.append("work function: VASP printed no Fermi level.")
            return None
        upper, lower = vacuum_levels(potential, as_structure(slab).frac_coords[:, 2])
        efermi = float(result["efermi"])
        return {
            "work_function_ev": round(upper - efermi, 4),
            "work_function_lower_ev": round(lower - efermi, 4),
            "fermi_ev": round(efermi, 4),
            "vacuum_level_ev": round(upper, 4),
            "planar_potential_ev": [round(float(v), 4) for v in potential],
            "potential_used": (
                "VASP LOCPOT (LVHAR: ionic + Hartree), planar average along c"
            ),
            "dipole_correction": bool(dipole),
        }

    return kit.Ops(
        program="vasp",
        label="VASP",
        ground_state=lambda s, name, **o: ground_state(s, settings, name, **o),
        relax=lambda s, name, **o: relax(s, settings, name, **o),
        document=base_document,
        isolated_atom=isolated_atom,
        molecule=molecule,
        slab_options=slab_options,
        work_function=work_function,
    )


@job
def vasp_energetics(structure: dict, settings: dict) -> dict:
    return kit.energetics_document(
        vasp_ops(settings),
        structure,
        settings,
        method=(
            "VASP PAW (atomate2's PBE_54 POTCARs); same cutoff, functional and k-point"
            " spacing for the material and every reference; free atoms spin-polarized"
            " with their Hund's-rule moment in a box; no empirical (MP2020-style)"
            " corrections."
        ),
    )


@job
def vasp_surface(structure: dict, settings: dict) -> dict:
    return kit.surface_document(vasp_ops(settings), structure, settings)


@job
def vasp_qha(structure: dict, settings: dict) -> dict:
    return kit.qha_document(vasp_ops(settings), structure, settings)


@job
def vasp_thermal_conductivity(structure: dict, settings: dict) -> dict:
    doc = kit.bte_document(
        vasp_ops(settings),
        as_structure(structure),
        settings,
        ToolMissing(
            "Lattice thermal conductivity needs phono3py, which is not installed in the"
            " worker environment (an administrator installs it; see docs/modeling"
            " program/vasp-properties.md)."
        ),
    )
    return {**doc, "program": "vasp", "dir_name": str(Path.cwd())}
