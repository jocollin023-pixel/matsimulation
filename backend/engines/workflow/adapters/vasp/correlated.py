"""Magnetism, DFT+U, G₀W₀ and the Bethe-Salpeter equation with VASP (compute nodes).

``vasp_magnetic``
    Collinear configurations at fixed geometry (orderings shared with the other
    engines): non-magnetic, ferromagnetic and antiferromagnetic (alternating planes
    along a, b, c; checkerboard), started from ``MAGMOM``; site moments from OUTCAR
    (LORBIT = 11 spheres); energies per magnetic atom relative to FM, the ground state
    and J₁ by energy mapping (:mod:`analysis.magnetism`).
``vasp_magnetic_anisotropy``
    Magnetic force theorem: a collinear ferromagnetic SCF, then non-self-consistent
    spin-orbit runs from its density (``ICHARG = 11``, ``LSORBIT``, ``vasp_ncl``) with
    the moments along [001], [100], [110] and [111] (``SAXIS``); the MAE is the spread
    of their energies.
``vasp_hubbard``
    Two spin-polarized ground states: plain DFT and Dudarev's DFT+U (``LDAUTYPE = 2``,
    U_eff = U − J on the d or f shell, ``LMAXMIX``); band gaps and moments.
``vasp_gw``
    One-shot G₀W₀ in three steps sharing WAVECAR: SCF, exact diagonalization with many
    empty bands and the long-wavelength derivatives (``ALGO = Exact``, ``LOPTICS``),
    then ``ALGO = EVGW0`` with one iteration (``NELMGW = 1``). Quasiparticle energies on
    the SCF mesh from OUTCAR's QP table.
``vasp_bse``
    The same three steps (keeping W), then the Bethe-Salpeter equation (``ALGO = BSE``,
    Tamm-Dancoff) with ``bse_nbands_occupied`` valence and ``bse_nbands_empty``
    conduction bands: excitonic ε(ω), first peak and the exciton binding against the
    independent-particle spectrum shifted by the GW gap correction.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.magnetism import (
    MAE_DIRECTIONS,
    correlated_shells,
    exchange_estimates,
    magnetic_indices,
    magnetic_state,
    orderings,
)
from backend.engines.workflow.adapters.analysis.structures import (
    primitive,
    structure_dict,
)
from backend.engines.workflow.adapters.vasp.engine import (
    MAGNETIC_START,
    RUNNER,
    as_structure,
    base_document,
    ground_state,
    make_input,
    occupied_bands,
    read_result,
    species_groups,
    vasprun,
)

L_SHELL = {2: "d", 3: "f"}
GW_COPY = ["WAVECAR", "WAVEDER"]
BSE_COPY = ["WAVECAR", "WAVEDER", "W*.tmp", "WFULL*.tmp"]


def lmaxmix(structure) -> int:
    shells = correlated_shells(structure)
    return 6 if 3 in shells.values() else 4


# --- magnetic orderings ---------------------------------------------------------------


def _ground(
    structure, settings: dict, name: str, moments=None, polarized: bool = True
) -> dict:
    return ground_state(
        structure, settings, name, spin=polarized, moments=moments, extra={"LORBIT": 11}
    )


@job
def vasp_magnetic(structure: dict, settings: dict) -> dict:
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
        [MAGNETIC_START if i in idx else 0.0 for i in range(len(s))],
    )
    configs.append(magnetic_state("Ferromagnetic", fm, len(idx)))
    for n, cand in enumerate(orderings(s), start=1):
        result = _ground(
            cand["structure"],
            settings,
            f"mag_afm{n}",
            [MAGNETIC_START * x for x in cand["signs"]],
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
                    "Collinear configurations at fixed geometry (VASP PAW, site moments"
                    " integrated in the LORBIT spheres); longer-period or non-collinear"
                    " orderings are not searched."
                ),
                (
                    "J₁ by energy mapping onto H = −Σ_<ij> J Sᵢ·Sⱼ (pairs counted once,"
                    " S = m/2): J > 0 favours ferromagnetism."
                ),
            ],
        },
    )


# --- magnetic anisotropy (force theorem) ----------------------------------------------


def cartesian_direction(structure, direction) -> list[float]:
    cart = np.asarray(direction, dtype=float) @ np.asarray(structure.lattice.matrix)
    return (cart / np.linalg.norm(cart)).round(8).tolist()


@job
def vasp_magnetic_anisotropy(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    idx = magnetic_indices(s)
    if not idx:
        raise ValueError(
            "The structure has no magnetic elements; there is no magnetic anisotropy to"
            " compute."
        )
    mix = lmaxmix(s)
    start = [MAGNETIC_START if i in idx else 0.0 for i in range(len(s))]
    scf_work = RUNNER.vasp(
        make_input(
            s,
            settings,
            moments=start,
            extra={"LCHARG": True, "LMAXMIX": mix, "GGA_COMPAT": False},
        ),
        "mae_collinear",
    )
    scf = read_result(scf_work, s)
    sites = (scf.get("magnetization") or {}).get("site_moments_mu_b") or start
    nbands = int(scf.get("nbands") or 0)
    rows = []
    for label, direction in MAE_DIRECTIONS.items():
        extra = {
            "ICHARG": 11,
            "LMAXMIX": mix,
            "SAXIS": cartesian_direction(s, direction),
            "LCHARG": False,
            **({"NBANDS": 2 * nbands} if nbands else {}),
        }
        moments = [[0.0, 0.0, float(m)] for m in sites]  # along SAXIS
        work = RUNNER.vasp(
            make_input(s, settings, ncl=True, moments=moments, extra=extra),
            f"mae_{label.strip('[]')}",
            copy_from=scf_work,
            files=["CHGCAR"],
        )
        result = read_result(work, s)
        rows.append(
            {
                "direction": label,
                "energy_ev": result["energy"],
                "total_magnetization_mu_b": (
                    (result.get("magnetization") or {}).get("total_mu_b")
                ),
            }
        )
    low = min(r["energy_ev"] for r in rows)
    for r in rows:
        r["relative_mev_per_magnetic_atom"] = (r["energy_ev"] - low) * 1000.0 / len(idx)
    easy = min(rows, key=lambda r: r["energy_ev"])
    hard = max(rows, key=lambda r: r["energy_ev"])
    return base_document(
        s,
        magnetism={
            "anisotropy": {
                "directions": rows,
                "easy_axis": easy["direction"],
                "hard_axis": hard["direction"],
                "mae_mev_per_magnetic_atom": hard["relative_mev_per_magnetic_atom"],
                "collinear_moments_mu_b": [round(float(m), 4) for m in sites],
                "method": (
                    "Magnetic force theorem: collinear ferromagnetic SCF, then"
                    " non-self-consistent spin-orbit runs (ICHARG = 11, LSORBIT) with"
                    " the moments along each direction (SAXIS). The MAE is a small"
                    " difference of large energies: use a dense k-point spacing and"
                    " tight EDIFF."
                ),
            }
        },
    )


# --- DFT+U ----------------------------------------------------------------------------


def hubbard_tags(structure, shells: dict[str, int], u: float, j: float) -> dict:
    groups = species_groups(structure)
    return {
        "LDAU": True,
        "LDAUTYPE": 2,
        "LDAUPRINT": 0,
        "LMAXMIX": 6 if 3 in shells.values() else 4,
        "LDAUL": [shells.get(el, -1) for el in groups],
        "LDAUU": [float(u) if el in shells else 0.0 for el in groups],
        "LDAUJ": [float(j) if el in shells else 0.0 for el in groups],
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
def vasp_hubbard(structure: dict, settings: dict) -> dict:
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
    moments = [MAGNETIC_START if i in idx else 0.0 for i in range(len(s))]
    plain = ground_state(
        s, settings, "dft_u0", moments=moments, extra={"LMAXMIX": lmaxmix(s)}
    )
    plus_u = ground_state(
        s, settings, "dft_plus_u", moments=moments, extra=hubbard_tags(s, shells, u, j)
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
            "shells": [{"element": el, "l": L_SHELL[l]} for el, l in shells.items()],
            "gga": a,
            "gga_plus_u": b,
            "gap_change_ev": change("bandgap_ev"),
            "moment_change_mu_b": change("absolute_magnetization_mu_b"),
            "method": (
                "VASP, collinear spin; Dudarev's rotationally invariant DFT+U (LDAUTYPE"
                " = 2, U_eff = U − J on the d or f shell), compared with U = 0 at the"
                " same settings. Energies with different U are not comparable."
            ),
        },
    )


# --- G0W0 -----------------------------------------------------------------------------


def _qp_columns(header: str) -> dict[str, int]:
    """Column positions (0 = band number) of a QP table header; 'KS'/'QP' are the
    energy columns, whatever the VASP version calls them exactly."""
    names = header.split()[2:]
    columns = {name: i + 1 for i, name in enumerate(names)}

    def pick(prefix: str) -> int | None:
        """The column named ``prefix``, else the first one that starts with it."""
        exact = next((columns[n] for n in names if n == prefix), None)
        if exact:
            return exact
        return next((columns[n] for n in names if n.startswith(prefix)), None)

    out = {"KS": pick("KS-energies"), "QP": pick("QP-energies")}
    for key in ("Z", "occupation"):
        if key in columns:
            out[key] = columns[key]
    return out


def read_qp_table(text: str) -> list[dict]:
    """Rows {kpoint, band, e_ks, e_qp, z, occupation} of the last quasiparticle table
    in OUTCAR."""
    starts = [m.start() for m in re.finditer(r"QP shifts <psi_nk\|", text)]
    if not starts:
        raise RuntimeError(
            "OUTCAR has no quasiparticle table ('QP shifts <psi_nk| G(iteration)W"
            " ...')."
        )
    rows: list[dict] = []
    kpoint, columns = None, None
    for line in text[starts[-1] :].splitlines()[1:]:
        stripped = line.strip()
        hit = re.match(r"k-point\s+\d+\s*:\s*(\S+)\s+(\S+)\s+(\S+)", stripped)
        if hit:
            kpoint = [round(float(x), 4) for x in hit.groups()]
            columns = None
            continue
        if stripped.startswith("band No."):
            columns = _qp_columns(stripped)
            if columns["KS"] is None or columns["QP"] is None:
                raise RuntimeError(
                    f"Unexpected quasiparticle table header in OUTCAR: {stripped}"
                )
            continue
        parts = stripped.split()
        if not (
            columns
            and parts
            and parts[0].isdigit()
            and len(parts) > max(columns.values())
        ):
            continue
        try:
            values = [float(x) for x in parts]
        except ValueError:
            continue
        row = {
            "kpoint": kpoint,
            "band": int(values[0]),
            "e_ks_ev": values[columns["KS"]],
            "e_qp_ev": values[columns["QP"]],
        }
        for key, name in (("Z", "z"), ("occupation", "occupation")):
            if key in columns:
                row[name] = values[columns[key]]
        row["correction_ev"] = round(row["e_qp_ev"] - row["e_ks_ev"], 4)
        rows.append(row)
    if not rows:
        raise RuntimeError("The quasiparticle table in OUTCAR has no rows.")
    return rows


def qp_summary(rows: list[dict], n_occupied: int) -> dict:
    """Kohn-Sham and quasiparticle gaps, band-edge shifts and the smallest direct
    gaps (eV)."""
    homo, lumo = n_occupied, n_occupied + 1
    by_k: dict[tuple, dict] = {}
    for r in rows:
        by_k.setdefault(tuple(r["kpoint"] or ()), {})[r["band"]] = r
    vbm = [k[homo] for k in by_k.values() if homo in k]
    cbm = [k[lumo] for k in by_k.values() if lumo in k]
    if not vbm or not cbm:
        raise RuntimeError(
            f"The quasiparticle table has no energies for both band edges (bands {homo}"
            f" and {lumo})."
        )
    summary = {
        "ks_gap_ev": round(
            min(r["e_ks_ev"] for r in cbm) - max(r["e_ks_ev"] for r in vbm), 4
        ),
        "qp_gap_ev": round(
            min(r["e_qp_ev"] for r in cbm) - max(r["e_qp_ev"] for r in vbm), 4
        ),
        "vbm_shift_ev": round(
            max(r["e_qp_ev"] for r in vbm) - max(r["e_ks_ev"] for r in vbm), 4
        ),
        "cbm_shift_ev": round(
            min(r["e_qp_ev"] for r in cbm) - min(r["e_ks_ev"] for r in cbm), 4
        ),
    }
    summary["gap_correction_ev"] = round(summary["qp_gap_ev"] - summary["ks_gap_ev"], 4)
    direct = [
        {
            "kpoint": list(k),
            "ks_ev": round(b[lumo]["e_ks_ev"] - b[homo]["e_ks_ev"], 4),
            "qp_ev": round(b[lumo]["e_qp_ev"] - b[homo]["e_qp_ev"], 4),
        }
        for k, b in by_k.items()
        if homo in b and lumo in b
    ]
    summary["direct_gaps"] = direct
    if direct:
        best = min(direct, key=lambda d: d["qp_ev"])
        summary["qp_direct_gap_ev"], summary["ks_direct_gap_ev"] = (
            best["qp_ev"],
            best["ks_ev"],
        )
    return summary


def gw_steps(structure, settings: dict, keep_w: bool) -> tuple[Path, Path, dict, int]:
    """Run SCF → exact diagonalization → G₀W₀; returns (optics dir, GW dir, SCF
    result, NBANDS)."""
    gw_smearing = (0, 0.05)
    scf_work = RUNNER.vasp(
        make_input(
            structure,
            settings,
            spin=False,
            smearing=gw_smearing,
            extra={"LWAVE": True, "EDIFF": min(float(settings["ediff"]), 1e-8)},
        ),
        "gw_scf",
    )
    scf = read_result(scf_work, structure)
    nbands = int(settings["gw_nbands_factor"]) * occupied_bands(scf.get("n_electrons"))
    exact = make_input(
        structure,
        settings,
        spin=False,
        smearing=gw_smearing,
        extra={
            "ALGO": "Exact",
            "NELM": 1,
            "NBANDS": nbands,
            "LOPTICS": True,
            "LWAVE": True,
            "CSHIFT": 0.1,
            "NEDOS": 2000,
        },
    )
    optics_work = RUNNER.vasp(exact, "gw_exact", copy_from=scf_work, files=["WAVECAR"])
    gw = make_input(
        structure,
        settings,
        spin=False,
        smearing=gw_smearing,
        extra={
            "ALGO": "EVGW0",
            "NELMGW": 1,
            "NBANDS": nbands,
            "NOMEGA": int(settings["gw_frequency_points"]),
            "LWAVE": bool(keep_w),
            "LORBIT": None,
        },
    )
    gw_work = RUNNER.vasp(gw, "gw_evgw0", copy_from=optics_work, files=GW_COPY)
    return optics_work, gw_work, scf, nbands


@job
def vasp_gw(structure: dict, settings: dict) -> dict:
    s = primitive(structure_dict(structure))
    _, gw_work, scf, nbands = gw_steps(s, settings, keep_w=False)
    rows = read_qp_table((Path(gw_work) / "OUTCAR").read_text(errors="replace"))
    summary = qp_summary(rows, occupied_bands(scf.get("n_electrons")))
    problems: list[str] = []
    if summary["ks_gap_ev"] <= 0:
        problems.append(
            "The Kohn-Sham band structure is metallic: one-shot G₀W₀ gaps of a metal"
            " are not meaningful."
        )
    return base_document(
        s,
        gw={
            **summary,
            "quasiparticles": rows,
            "qp_bands": None,
            "warnings": problems,
            "nband": nbands,
            "frequency_points": int(settings["gw_frequency_points"]),
            "kohn_sham_gap_scf_ev": scf.get("bandgap"),
            "method": (
                "One-shot G₀W₀ (VASP ALGO = EVGW0, NELMGW = 1, full-frequency screening"
                " on NOMEGA points) from the Kohn-Sham states of the request's"
                " functional; quasiparticle energies on the SCF k-point mesh (no"
                " band-path interpolation). Converge NBANDS, ENCUTGW and the k-points"
                " for production values."
            ),
        },
    )


# --- BSE ------------------------------------------------------------------------------


def read_dielectric(work: Path) -> tuple[np.ndarray, np.ndarray]:
    """(ω eV, complex ε averaged over xx, yy, zz) of the frequency-dependent
    dielectric function in vasprun."""
    vr = vasprun(work, parse_eigen=False)
    energy, real, imag = vr.dielectric
    real, imag = np.asarray(real, dtype=float), np.asarray(imag, dtype=float)
    return np.asarray(energy, dtype=float), real[:, :3].mean(axis=1) + 1j * imag[
        :, :3
    ].mean(axis=1)


def bse_document(
    energy, eps, ks_energy, ks_eps, scissor: float, settings: dict
) -> dict:
    from backend.engines.workflow.adapters.analysis.optics import (
        absorption_peaks,
        first_peak,
        optical_constants,
    )

    keep = energy > 1e-8
    energy, eps = energy[keep], eps[keep]
    derived = optical_constants(energy, np.real(eps), np.imag(eps))

    def r(values, digits=5):
        return [round(float(v), digits) for v in values]

    first = first_peak(energy, eps)
    doc = {
        "energy_ev": r(energy, 4),
        "real": r(np.real(eps)),
        "imaginary": r(np.imag(eps)),
        "absorption_cm": r(derived["absorption_cm-1"], 2),
        "refractive_index": r(derived["refractive_index"], 4),
        "eps_static": round(float(np.real(eps[0])), 4),
        "first_peak_ev": None if first is None else round(first, 4),
        "peaks_ev": [round(p, 4) for p in absorption_peaks(energy, np.imag(eps))[:6]],
        "band_range": [
            int(settings["bse_nbands_occupied"]),
            int(settings["bse_nbands_empty"]),
        ],
        "scissor_ev": round(float(scissor), 4),
    }
    k = ks_energy > 1e-8
    for key, shift in (("ks_rpa", 0.0), ("qp_rpa", float(scissor))):
        e = ks_energy[k] + shift
        doc[key] = {"energy_ev": r(e, 4), "imaginary": r(np.imag(ks_eps[k]))}
        peak = first_peak(e, ks_eps[k])
        doc[f"{key}_first_peak_ev"] = None if peak is None else round(peak, 4)
    if doc["qp_rpa_first_peak_ev"] is not None and first is not None:
        doc["exciton_binding_ev"] = round(
            max(0.0, doc["qp_rpa_first_peak_ev"] - first), 4
        )
    doc["method"] = (
        "Bethe-Salpeter equation on top of G₀W₀ (VASP ALGO = BSE, Tamm-Dancoff,"
        f" ANTIRES = 0) with {int(settings['bse_nbands_occupied'])} valence and"
        f" {int(settings['bse_nbands_empty'])} conduction bands. The quasiparticle RPA"
        " reference is the independent-particle spectrum (LOPTICS) shifted by the G₀W₀"
        " gap correction; the exciton binding is the red shift of the first peak,"
        " limited by the k-mesh and the broadening."
    )
    return doc


@job
def vasp_bse(structure: dict, settings: dict) -> dict:
    s = primitive(structure_dict(structure))
    optics_work, gw_work, scf, nbands = gw_steps(s, settings, keep_w=True)
    n_occ = occupied_bands(scf.get("n_electrons"))
    problems: list[str] = []
    scissor = 0.0
    try:
        rows = read_qp_table((Path(gw_work) / "OUTCAR").read_text(errors="replace"))
        scissor = qp_summary(rows, n_occ)["gap_correction_ev"]
    # the BSE spectrum stands; the reference shift is then zero
    except Exception as exc:  # noqa: BLE001
        problems.append(f"G₀W₀ gap correction: {str(exc).splitlines()[0][:200]}")
    bse = make_input(
        s,
        settings,
        spin=False,
        smearing=(0, 0.05),
        extra={
            "ALGO": "BSE",
            "ANTIRES": 0,
            "NBANDS": nbands,
            "NBANDSO": min(int(settings["bse_nbands_occupied"]), n_occ),
            "NBANDSV": int(settings["bse_nbands_empty"]),
            "OMEGAMAX": float(settings["bse_max_energy"]),
            "CSHIFT": float(settings["bse_broadening"]),
            "LWAVE": False,
            "LORBIT": None,
        },
    )
    bse_work = RUNNER.vasp(bse, "bse", copy_from=gw_work, files=BSE_COPY)
    energy, eps = read_dielectric(bse_work)
    ks_energy, ks_eps = read_dielectric(optics_work)
    doc = bse_document(energy, eps, ks_energy, ks_eps, scissor, settings)
    doc["warnings"] = problems
    return base_document(s, excitons=doc)
