"""Formation energy, surfaces and quasi-harmonic thermodynamics with FHI-aims (compute
nodes).

The analyses are the shared ones of :mod:`property_kit` (the same as the Quantum
ESPRESSO, ABINIT and CP2K engines); this module only says how FHI-aims runs a
calculation (:func:`aims_ops`):

* free atoms and molecules are non-periodic FHI-aims runs (no lattice vectors, no
  k-points): atoms spin-polarized with Hund's-rule starting moments
  (``default_initial_moment hund``), O₂ as a triplet;
* slabs with an asymmetric termination or an adsorbate use FHI-aims' dipole correction
  (``use_dipole_correction``), and the work function is the one FHI-aims prints for the
  upper and lower surfaces of a slab run with the correction (vacuum level − Fermi
  level).

``aims_energetics``  total, cohesive and formation energies against elemental reference
phases. ``aims_surface``     surface energy (relaxed and unrelaxed), work function and
adsorption energies. ``aims_qha``         phonons (phonopy) at ``qha_points`` volumes
and phonopy's quasi-harmonic G(T), V(T), α, B(T), Cp.
"""

from __future__ import annotations

import re
from pathlib import Path

from jobflow import job

from backend.engines.workflow.adapters import property_kit as kit
from backend.engines.workflow.adapters.aims.engine import (
    OUTPUT_NAME,
    base_document,
    ground_state,
    relax,
)

DIPOLE = {"use_dipole_correction": ".true."}
_NUM = r"([-+]?\d+\.?\d*(?:[Ee][-+]?\d+)?)"


def read_work_function(text: str) -> dict:
    """{upper, lower} work functions (eV) printed by FHI-aims with the dipole
    correction."""
    out = {}
    for side in ("upper", "lower"):
        hits = re.findall(
            r'Work function \("' + side + r'" slab surface\)\s*:\s*' + _NUM, text
        )
        if hits:
            out[side] = float(hits[-1])
    return out


def aims_ops(settings: dict) -> kit.Ops:
    from ase.build import molecule as ase_molecule
    from pymatgen.core import Molecule

    def isolated_atom(element: str) -> float:
        atom = Molecule([element], [[0.0, 0.0, 0.0]])
        return ground_state(atom, settings, f"atom_{element}", forces=False, hund=True)[
            "energy"
        ]

    def molecule(name: str, moment: float) -> tuple[float, int]:
        m = ase_molecule(name)
        mol = Molecule(m.get_chemical_symbols(), m.positions)
        options = {"moments": [moment] * len(mol)} if moment else {"spin": False}
        _, result, _ = relax(mol, settings, f"ref_{name}", **options)
        return result["energy"], len(mol)

    def slab_options(slab, dipole: bool) -> dict:
        return {"extra": DIPOLE} if dipole else {}

    def work_function(slab, dipole: bool, problems: list[str]) -> dict | None:
        try:
            result = ground_state(
                slab, settings, "surf_workfunction", forces=False, extra=DIPOLE
            )
            text = (Path(result["dir_name"]) / OUTPUT_NAME).read_text(errors="replace")
        except Exception as exc:  # noqa: BLE001 - keep the surface energy
            problems.append(f"work function: {str(exc).splitlines()[0][:300]}")
            return None
        values = read_work_function(text)
        if not values:
            problems.append(
                "work function: FHI-aims printed no work function"
                " (use_dipole_correction)."
            )
            return None
        upper = values.get("upper", values.get("lower"))
        return {
            "work_function_ev": round(upper, 4),
            "work_function_lower_ev": values.get("lower"),
            "fermi_ev": result.get("efermi"),
            "potential_used": "FHI-aims vacuum levels (dipole correction)",
            "dipole_correction": True,
        }

    return kit.Ops(
        program="aims",
        label="FHI-aims",
        ground_state=lambda s, name, **o: ground_state(s, settings, name, **o),
        relax=lambda s, name, **o: relax(s, settings, name, **o),
        document=base_document,
        isolated_atom=isolated_atom,
        molecule=molecule,
        slab_options=slab_options,
        work_function=work_function,
    )


@job
def aims_energetics(structure: dict, settings: dict) -> dict:
    return kit.energetics_document(
        aims_ops(settings),
        structure,
        settings,
        method=(
            "FHI-aims all-electron (atomic ZORA); same species defaults, functional and"
            " accuracy for the material and every reference; free atoms spin-polarized"
            " with Hund's-rule moments; no empirical corrections."
        ),
    )


@job
def aims_surface(structure: dict, settings: dict) -> dict:
    return kit.surface_document(aims_ops(settings), structure, settings)


@job
def aims_qha(structure: dict, settings: dict) -> dict:
    return kit.qha_document(aims_ops(settings), structure, settings)
