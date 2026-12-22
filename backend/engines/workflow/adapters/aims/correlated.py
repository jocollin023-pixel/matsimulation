"""Magnetic orderings, DFT+U and G₀W₀ quasiparticles with FHI-aims (compute nodes).

``aims_magnetic``
    Collinear configurations at fixed geometry (orderings shared with the Quantum
    ESPRESSO, ABINIT and CP2K
    engines): non-magnetic, ferromagnetic and antiferromagnetic (alternating planes
    along a, b, c; checkerboard),
    started from ``initial_moment`` on the magnetic sites. Moments from the Mulliken
    spin analysis; energies per
    magnetic atom relative to FM, the ground state and the nearest-neighbour exchange J₁
    by energy mapping (the
    analysis of :mod:`analysis.magnetism`).

``aims_hubbard``
    Two spin-polarized ground states with the same settings: plain DFT (U = 0) and DFT+U
    (``plus_u n l U_eff`` in
    the species of every d or f element, U_eff = U − J, FHI-aims' on-site projectors and
    fully localized
    double counting): energies, band gaps and moments, with the change of the gap and
    moments with U.

``aims_gw``
    Periodic one-shot G₀W₀ on top of the request's functional (``qpe_calc gw_expt``,
    analytic continuation
    with two poles, ``gw_frequency_points`` imaginary frequencies), with band output
    along the high-symmetry path:
    FHI-aims writes the Kohn-Sham (``band1xxx.out``) and quasiparticle
    (``GW_band1xxx.out``) energies on the path.
    Reported: Kohn-Sham and quasiparticle gaps, the shifts of the band edges and the
    quasiparticle bands near the
    gap.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.aims.electronic import (
    band_files,
    band_lines,
    band_path,
    read_band_file,
)
from backend.engines.workflow.adapters.aims.engine import (
    RUNNER,
    as_structure,
    base_document,
    ground_state,
    make_input,
    read_result,
)
from backend.engines.workflow.adapters.analysis.magnetism import (
    correlated_shells,
    exchange_estimates,
    magnetic_indices,
    magnetic_state,
    orderings,
)

START_MOMENT = 3.0
BANDS_SHOWN = 4


def _ground(
    structure,
    settings: dict,
    name: str,
    moments=None,
    polarized: bool = True,
    **options,
) -> dict:
    return ground_state(
        structure,
        settings,
        name,
        forces=False,
        spin=polarized,
        moments=moments,
        outputs=["mulliken"],
        **options,
    )


@job
def aims_magnetic(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError(
            "The structure has no magnetic elements (transition metals, lanthanides or"
            " actinides); there are no magnetic orderings to compare."
        )
    configs, cells = [], {}
    configs.append(
        magnetic_state(
            "Non-magnetic", _ground(s, settings, "mag_nm", polarized=False), len(idx)
        )
    )
    fm = _ground(
        s,
        settings,
        "mag_fm",
        [START_MOMENT if i in idx else 0.0 for i in range(len(s))],
    )
    configs.append(magnetic_state("Ferromagnetic", fm, len(idx)))
    for n, cand in enumerate(orderings(s), start=1):
        result = _ground(
            cand["structure"],
            settings,
            f"mag_afm{n}",
            [START_MOMENT * x for x in cand["signs"]],
        )
        configs.append(
            magnetic_state(cand["name"], result, sum(1 for x in cand["signs"] if x))
        )
        cells[cand["name"]] = (cand["structure"], cand["signs"])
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
            "spin_density": None,
            "warnings": [],
            "notes": [
                (
                    "Collinear configurations at fixed geometry (FHI-aims,"
                    " all-electron, Gaussian occupation smearing, Mulliken moments);"
                    " longer-period or non-collinear orderings are not searched."
                ),
                (
                    "J₁ by energy mapping onto H = −Σ_<ij> J Sᵢ·Sⱼ (pairs counted once,"
                    " S = m/2): J > 0 favours ferromagnetism."
                ),
            ],
        },
    )


# --- DFT+U ----------------------------------------------------------------------------


def principal_number(element: str, l: int) -> int:
    """n of the outermost shell with angular momentum ``l`` (3d of Fe, 4f of Gd, 5f
    of U)."""
    from pymatgen.core import Element

    letter = "spdf"[l]
    shells = [
        n for n, orb, _ in Element(element).full_electronic_structure if orb == letter
    ]
    if shells:
        return max(shells)
    return {2: 3, 3: 4}[l]


def hubbard_lines(shells: dict[str, int], u_eff: float) -> dict[str, list[str]]:
    return {
        el: [f"plus_u {principal_number(el, l)} {'spdf'[l]} {u_eff:g}"]
        for el, l in shells.items()
    }


def _summary(result: dict) -> dict:
    mag = result.get("magnetization") or {}
    return {
        "energy_ev": round(result["energy"], 6),
        "bandgap_ev": result.get("bandgap"),
        "total_magnetization_mu_b": mag.get("total_mu_b"),
        "absolute_magnetization_mu_b": mag.get("absolute_mu_b"),
        "site_moments": mag.get("site_moments_mu_b"),
    }


@job
def aims_hubbard(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    shells = correlated_shells(s)
    if not shells:
        raise ValueError(
            "DFT+U applies to d or f elements; the structure has none ("
            + ", ".join(sorted({site.specie.symbol for site in s}))
            + ")."
        )
    u, j = float(settings["hubbard_u"]), float(settings["hubbard_j"])
    idx = set(magnetic_indices(s))
    moments = [START_MOMENT if i in idx else 0.0 for i in range(len(s))]
    plain = _ground(s, settings, "dft_u0", moments)
    plus_u = _ground(
        s, settings, "dft_plus_u", moments, species_lines=hubbard_lines(shells, u - j)
    )
    a, b = _summary(plain), _summary(plus_u)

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
            "shells": [
                {"element": el, "l": "spdf"[l], "n": principal_number(el, l)}
                for el, l in shells.items()
            ],
            "gga": a,
            "gga_plus_u": b,
            "gap_change_ev": change("bandgap_ev"),
            "moment_change_mu_b": change("absolute_magnetization_mu_b"),
            "method": (
                "FHI-aims, collinear spin with Gaussian smearing; DFT+U with U_eff = U"
                " − J (plus_u in the species of the d/f elements, on-site projectors,"
                " fully localized limit), compared with U = 0 at the same settings."
                " Energies with different U are not comparable."
            ),
        },
    )


# --- G0W0 -----------------------------------------------------------------------------


def _edges(eig: np.ndarray, occ: np.ndarray) -> tuple[float | None, float | None]:
    full = max(float(occ.max()), 1e-12)
    filled, empty = eig[occ > 0.5 * full], eig[occ <= 0.5 * full]
    return (
        float(filled.max()) if filled.size else None,
        float(empty.min()) if empty.size else None,
    )


def qp_document(
    ks_files: list[Path], qp_files: list[Path], segments, structure
) -> tuple[dict, list[str]]:
    problems: list[str] = []
    recip = as_structure(structure).lattice.reciprocal_lattice
    kpts, ks_e, ks_occ, qp_e = [], [], [], []
    for ks_path, qp_path in zip(ks_files, qp_files):
        k, occ, e = read_band_file(ks_path)
        _, _, eq = read_band_file(qp_path)
        n = min(e.shape[1], eq.shape[1])
        kpts.append(k)
        ks_e.append(e[:, :n])
        ks_occ.append(occ[:, :n])
        qp_e.append(eq[:, :n])
    n = min(x.shape[1] for x in ks_e)
    k_all = np.vstack(kpts)
    eig, occ, qp = (np.vstack([x[:, :n] for x in arr]) for arr in (ks_e, ks_occ, qp_e))
    ks_vbm, ks_cbm = _edges(eig, occ)
    qp_vbm, qp_cbm = _edges(qp, occ)
    if None in (ks_vbm, ks_cbm, qp_vbm, qp_cbm):
        raise RuntimeError("The GW band files have no occupied or no empty states.")
    summary = {
        "ks_gap_ev": round(ks_cbm - ks_vbm, 4),
        "qp_gap_ev": round(qp_cbm - qp_vbm, 4),
        "vbm_shift_ev": round(qp_vbm - ks_vbm, 4),
        "cbm_shift_ev": round(qp_cbm - ks_cbm, 4),
    }
    summary["gap_correction_ev"] = round(summary["qp_gap_ev"] - summary["ks_gap_ev"], 4)
    homo = int((occ[0] > 0.5 * max(float(occ.max()), 1e-12)).sum()) - 1
    direct = (
        [float(qp[i, homo + 1] - qp[i, homo]) for i in range(len(qp))]
        if homo + 1 < n
        else []
    )
    if direct:
        i = int(np.argmin(direct))
        summary["qp_direct_gap_ev"] = round(direct[i], 4)
        summary["ks_direct_gap_ev"] = round(float(eig[i, homo + 1] - eig[i, homo]), 4)
    steps = np.linalg.norm(np.diff(recip.get_cartesian_coords(k_all), axis=0), axis=1)
    starts = np.cumsum([0] + [len(k) for k in kpts])[:-1]
    for s0 in starts[1:]:
        steps[s0 - 1] = 0.0  # segment boundaries: no distance
    distance = np.concatenate([[0.0], np.cumsum(steps)])
    lo, hi = max(0, homo - BANDS_SHOWN + 1), min(n, homo + BANDS_SHOWN + 1)
    labels = []
    for (_, _, _, a, b), s0, k in zip(segments, starts, kpts):
        labels.append(
            {
                "distance": round(float(distance[s0]), 4),
                "label": a.replace("\\Gamma", "Γ"),
            }
        )
        labels.append(
            {
                "distance": round(float(distance[s0 + len(k) - 1]), 4),
                "label": b.replace("\\Gamma", "Γ"),
            }
        )
    summary["qp_bands"] = {
        "distance": [round(float(x), 4) for x in distance],
        "labels": labels,
        "bands_ev": [
            [round(float(e - qp_vbm), 4) for e in qp[:, b]] for b in range(lo, hi)
        ],
        "first_band": lo + 1,
        "reference": "quasiparticle VBM",
    }
    return summary, problems


@job
def aims_gw(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    density = float(settings["band_density"])
    segments = band_path(s, density)
    inp = make_input(
        s,
        settings,
        forces=False,
        spin=False,
        extra={
            "qpe_calc": "gw_expt",
            "anacon_type": "0",
            "frequency_points": str(int(settings["gw_frequency_points"])),
        },
        outputs=band_lines(s, density),
    )
    work = Path(RUNNER.aims(inp, "gw"))
    gs = read_result(work, s)
    ks_files, qp_files = band_files(work), band_files(work, prefix="GW_band")
    if not qp_files or len(qp_files) != len(ks_files):
        raise RuntimeError(
            "FHI-aims wrote no quasiparticle band files (GW_band1xxx.out) for the path."
        )
    summary, problems = qp_document(ks_files, qp_files, segments, s)
    if summary["ks_gap_ev"] <= 0:
        problems.append(
            "The Kohn-Sham band structure is metallic: one-shot G₀W₀ gaps of a metal"
            " are not meaningful."
        )
    return base_document(
        s,
        gw={
            **summary,
            "quasiparticles": [],
            "warnings": problems,
            "kohn_sham_gap_scf_ev": gs.get("bandgap"),
            "frequency_points": int(settings["gw_frequency_points"]),
            "method": (
                "Periodic one-shot G₀W₀ (FHI-aims qpe_calc gw_expt, resolution of"
                " identity, two-pole analytic continuation) from the Kohn-Sham states"
                " of the request's functional; quasiparticle energies along the"
                " high-symmetry path. Converge the basis (tight + auxiliary) and"
                " k-points for production values."
            ),
        },
    )
