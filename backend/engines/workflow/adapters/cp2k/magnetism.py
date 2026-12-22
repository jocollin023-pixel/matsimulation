"""Magnetic orderings and DFT+U with CP2K (compute nodes).

``cp2k_magnetic``
    Collinear configurations at fixed geometry (orderings shared with the Quantum
    ESPRESSO and ABINIT engines):
    non-magnetic (restricted Kohn-Sham), ferromagnetic and antiferromagnetic
    (alternating planes along a, b, c;
    checkerboard), unrestricted Kohn-Sham with starting moments as separate atomic kinds
    (``MAGNETIZATION``) and
    Fermi-Dirac smearing so that the moments can relax. Moments from the Mulliken spin
    populations. Energies per
    magnetic atom relative to FM, the ground state, its spin density (cube file) and the
    nearest-neighbour
    exchange J₁ by energy mapping (:mod:`analysis.magnetism`).

``cp2k_hubbard``
    Two spin-polarized ground states with the same settings: plain DFT (U = 0) and DFT+U
    (Dudarev, U_eff = U − J
    on the d shell of transition metals and the f shell of lanthanides and actinides,
    Mulliken projection,
    ``PLUS_U_METHOD MULLIKEN``), in a Γ-point supercell at least ``gamma_min_length``
    wide: energies, band gaps
    and the magnetic moments, with the change of the gap and moments with U.
"""

from __future__ import annotations

from pathlib import Path

from jobflow import job

from backend.engines.workflow.adapters.analysis.fields import field_entry
from backend.engines.workflow.adapters.analysis.magnetism import (
    correlated_shells,
    exchange_estimates,
    magnetic_indices,
    magnetic_state,
    orderings,
)
from backend.engines.workflow.adapters.analysis.structures import supercell_with_count
from backend.engines.workflow.adapters.cp2k.electronic import CUBES
from backend.engines.workflow.adapters.cp2k.engine import (
    RUNNER,
    as_structure,
    base_document,
    make_input,
)

START_MOMENT = 3.0  # μB on magnetic sites
SPIN_CUBE = {"print_e_density": True}


def spin_options(
    moments=None, *, polarized: bool = True, density: bool = False
) -> dict:
    extra = {
        "smearing": True,
        "spin_polarized": polarized,
        **(SPIN_CUBE if density else {}),
    }
    return {"moments": moments if polarized else None, "extra": extra}


def _spin_density(result: dict, structure, problems: list[str]) -> dict | None:
    from ase.io.cube import read_cube_data

    pattern, factor, unit = CUBES["spin_density"]
    path = (
        next(Path(result.get("dir_name") or ".").glob(pattern), None)
        if result.get("dir_name")
        else None
    )
    if path is None:
        return None
    try:
        data, _ = read_cube_data(str(path))
        entry = field_entry("spin_density", data * factor, structure, unit)
        return {k: entry[k] for k in ("unit", "min", "max", "cube", "planar")}
    except Exception as exc:  # noqa: BLE001 - informative only
        problems.append(f"spin density: {str(exc).splitlines()[0][:300]}")
        return None


def _ground(settings: dict, structure, name: str, **options) -> dict:
    """One ground state; its directory (``dir_name``) keeps the spin-density cube."""
    return RUNNER.ground_state(make_input(structure, settings, **options), name)


@job
def cp2k_magnetic(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError(
            "The structure has no magnetic elements (transition metals, lanthanides or"
            " actinides); there are no magnetic orderings to compare."
        )
    configs, cells, results = [], {}, {}
    nm = _ground(settings, s, "mag_nm", **spin_options(polarized=False))
    configs.append(magnetic_state("Non-magnetic", nm, len(idx)))
    fm = _ground(
        settings,
        s,
        "mag_fm",
        **spin_options(
            [START_MOMENT if i in idx else 0.0 for i in range(len(s))], density=True
        ),
    )
    configs.append(magnetic_state("Ferromagnetic", fm, len(idx)))
    results["Ferromagnetic"] = (fm, s)
    for n, cand in enumerate(orderings(s), start=1):
        result = _ground(
            settings,
            cand["structure"],
            f"mag_afm{n}",
            **spin_options([START_MOMENT * x for x in cand["signs"]], density=True),
        )
        configs.append(
            magnetic_state(cand["name"], result, sum(1 for x in cand["signs"] if x))
        )
        cells[cand["name"]] = (cand["structure"], cand["signs"])
        results[cand["name"]] = (result, cand["structure"])
    ref = configs[1]["energy_per_magnetic_atom_ev"]
    for c in configs:
        c["relative_mev_per_magnetic_atom"] = (
            c["energy_per_magnetic_atom_ev"] - ref
        ) * 1000.0
        total, absolute = c.get("total_magnetization_mu_b"), c.get(
            "absolute_magnetization_mu_b"
        )
        if (
            c["name"].startswith("AFM")
            and total is not None
            and absolute
            and abs(total) > 0.5 * absolute
        ):
            c["note"] = "converged to a ferrimagnetic or ferromagnetic state"
        if (
            c["name"] == "Ferromagnetic"
            and absolute is not None
            and absolute < 0.05 * len(idx)
        ):
            c["note"] = (
                "moments vanished: the ferromagnetic start converged to the"
                " non-magnetic state"
            )
    ground = min(configs, key=lambda c: c["energy_per_magnetic_atom_ev"])
    afm = [c for c in configs if c["name"].startswith("AFM") and not c.get("note")]
    best_afm = min(afm, key=lambda c: c["energy_per_magnetic_atom_ev"]) if afm else None
    problems: list[str] = []
    spin_density = None
    if ground["name"] in results:
        spin_density = _spin_density(*results[ground["name"]], problems)
    return base_document(
        s,
        magnetism={
            "configurations": configs,
            "ground_state": ground["name"],
            "afm_minus_fm_mev_per_magnetic_atom": (
                best_afm["relative_mev_per_magnetic_atom"] if best_afm else None
            ),
            "magnetic_species": sorted({s[i].specie.symbol for i in idx}),
            "exchange": (
                exchange_estimates(
                    [c for c in configs if not c.get("note")], configs[1], cells
                )
                or None
            ),
            "spin_density": spin_density,
            "warnings": problems,
            "notes": [
                (
                    "Collinear configurations at fixed geometry (CP2K, unrestricted"
                    " Kohn-Sham, Fermi-Dirac smearing, Mulliken moments); longer-period"
                    " or non-collinear orderings are not searched."
                ),
                (
                    "J₁ by energy mapping onto H = −Σ_<ij> J Sᵢ·Sⱼ (pairs counted once,"
                    " S = m/2): J > 0 favours ferromagnetism."
                ),
            ],
        },
    )


# --- DFT+U ----------------------------------------------------------------------------


def add_hubbard(input_set, shells: dict[str, int], u_eff: float):
    """DFT_PLUS_U (L, U_MINUS_J in eV) in the KIND of every correlated element;
    Mulliken projection."""
    from pymatgen.io.cp2k.inputs import Keyword, Section

    inp = input_set.cp2k_input
    for kind in inp["FORCE_EVAL"]["SUBSYS"].subsections.values():
        if kind.name.upper() != "KIND" or kind.get("ELEMENT") is None:
            continue
        element = str(kind.get("ELEMENT").values[0])
        if element in shells:
            kind.insert(
                Section(
                    "DFT_PLUS_U",
                    subsections={},
                    keywords={
                        "L": Keyword("L", shells[element]),
                        "U_MINUS_J": Keyword("U_MINUS_J", u_eff, units="eV"),
                    },
                )
            )
    inp["FORCE_EVAL"]["DFT"]["PLUS_U_METHOD"] = Keyword("PLUS_U_METHOD", "MULLIKEN")
    return input_set


def _summary(result: dict, n_cells: int) -> dict:
    mag = result.get("magnetization") or {}

    def per_cell(v):
        return None if v is None else v / n_cells

    return {
        "energy_ev": round(result["energy"] / n_cells, 6),
        "bandgap_ev": result.get("bandgap"),
        "total_magnetization_mu_b": per_cell(mag.get("total_mu_b")),
        "absolute_magnetization_mu_b": per_cell(mag.get("absolute_mu_b")),
        "site_moments": mag.get("site_moments_mu_b"),
    }


@job
def cp2k_hubbard(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    shells = correlated_shells(s)
    if not shells:
        raise ValueError(
            "DFT+U applies to d or f elements; the structure has none ("
            + ", ".join(sorted({site.specie.symbol for site in s}))
            + ")."
        )
    u, j = float(settings["hubbard_u"]), float(settings["hubbard_j"])
    sc, n_cells = supercell_with_count(s, float(settings["gamma_min_length"]))
    idx = set(magnetic_indices(sc))
    options = {
        "kpoints": "gamma",
        **spin_options([START_MOMENT if i in idx else 0.0 for i in range(len(sc))]),
    }
    plain = RUNNER.ground_state(make_input(sc, settings, **options), "dft_u0")
    plus_u = RUNNER.ground_state(
        add_hubbard(make_input(sc, settings, **options), shells, u - j), "dft_plus_u"
    )
    a, b = _summary(plain, n_cells), _summary(plus_u, n_cells)

    def change(key):
        return (
            None
            if a.get(key) is None or b.get(key) is None
            else round(b[key] - a[key], 4)
        )

    return base_document(
        s,
        hubbard={
            "u_ev": u,
            "j_ev": j,
            "u_eff_ev": round(u - j, 4),
            "shells": [{"element": el, "l": "df"[l - 2]} for el, l in shells.items()],
            "gga": a,
            "gga_plus_u": b,
            "supercell_cells": n_cells,
            "gap_change_ev": change("bandgap_ev"),
            "moment_change_mu_b": change("absolute_magnetization_mu_b"),
            "method": (
                "CP2K, unrestricted Kohn-Sham with Fermi-Dirac smearing in a Γ-point"
                " supercell; DFT+U in Dudarev's form (U_eff = U − J) on the d/f shells"
                " with Mulliken projectors, compared with U = 0 at the same settings."
                " Energies per cell of the structure; energies with different U are not"
                " comparable."
            ),
        },
    )
