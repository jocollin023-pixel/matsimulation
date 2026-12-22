"""Excited states with ABINIT many-body perturbation theory, read with abipy (compute
nodes).

``abinit_gw``
    One-shot G₀W₀ with the Godby-Needs plasmon-pole model (abipy
    ``g0w0_with_ppmodel_inputs``): SCF, non-SCF
    with ``gw_nband_factor`` x the occupied bands, the RPA screening (cutoff
    ``gw_ecuteps``) and the self-energy
    (exchange cutoff ``gw_ecutsigx``, default the wavefunction cutoff) for the bands
    around the gap at every
    k-point of the irreducible zone. SIGRES.nc is read with abipy (``SigresFile``):
    quasiparticle energies,
    corrections and renormalization factors Z, the Kohn-Sham and quasiparticle
    fundamental and direct gaps, the
    scissor shifts of the band edges and the quasiparticle band structure on the
    high-symmetry path (abipy
    star-function interpolation of the corrections).

``abinit_bse``
    Bethe-Salpeter equation (abipy ``bse_with_mdf_inputs``): SCF, non-SCF on a shifted
    mesh and the BSE in the
    Tamm-Dancoff approximation with the model dielectric function (ε∞ = ``bse_epsinf``),
    the quasiparticle gap
    opened with a scissor (``bse_scissor``, e.g. the G₀W₀ correction), electron-hole
    basis from
    ``bse_nband_below`` occupied to ``bse_nband_above`` empty bands; Haydock solver.
    MDF.nc is read with abipy
    (``MdfFile``): the macroscopic dielectric function with excitonic effects, without
    them (quasiparticle RPA,
    no local fields) and the Kohn-Sham RPA, absorption, the first excitonic peak and an
    exciton binding estimate
    (red shift of the first absorption peak by the electron-hole interaction).
"""

from __future__ import annotations

import warnings

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    HA_EV,
    PREFIXES,
    RUNNER,
    abiopen,
    as_structure,
    base_document,
    find_output,
    make_input,
    pseudos_for,
)
from backend.engines.workflow.adapters.analysis.optics import (
    absorption_peaks,
    first_peak,
)

GW_QPRANGE = 2  # quasiparticle bands: HOMO−1 … LUMO+1 at every k-point
BANDS_SHOWN = 4  # bands below / above the gap in the interpolated band structure
# BSE: a randomly shifted mesh breaks the symmetry, better convergence
NSCF_SHIFT = [
    0.11,
    0.21,
    0.31,
]


def occupied_bands(structure, settings: dict) -> int:
    return int(np.ceil(make_input(structure, settings).num_valence_electrons / 2))


# --- GW -------------------------------------------------------------------------------


def gw_input(structure, settings: dict):
    """(MultiDataset SCF → NSCF → SCR → SIGMA, number of bands)."""
    from abipy.abio.factories import g0w0_with_ppmodel_inputs

    s = as_structure(structure).copy()
    occupied = occupied_bands(s, settings)
    nband = max(occupied + 8, int(round(float(settings["gw_nband_factor"]) * occupied)))
    ecutsigx = float(settings.get("gw_ecutsigx") or 0) or float(settings["ecut"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        multi = g0w0_with_ppmodel_inputs(
            s,
            pseudos_for(settings),
            settings["kppa"],
            nband,
            float(settings["gw_ecuteps"]),
            ecutsigx,
            ecut=settings["ecut"],
            spin_mode=settings["spin_mode"],
            smearing=settings["smearing"],
            gw_qprange=GW_QPRANGE,
        )
    multi.set_vars(iomode=3, **PREFIXES)
    multi[1].set_vars(getden=1)
    multi[2].set_vars(getwfk=2)
    multi[3].set_vars(getwfk=2, getscr=3)
    return multi, nband


def _edge_bands(ebands, spin: int) -> tuple[int, int]:
    homo = int(ebands.homos[spin].band)
    return homo, homo + 1


def qp_table(sigres) -> tuple[list[dict], dict]:
    """Rows {spin, kpoint, band, e_ks, e_qp, correction, z} and the band-edge summary
    (eV)."""
    ebands = sigres.ebands
    rows, edges = [], {
        "ks_vbm": [],
        "ks_cbm": [],
        "qp_vbm": [],
        "qp_cbm": [],
        "direct": [],
    }
    for spin, qplist in enumerate(sigres.qplist_spin):
        homo, lumo = _edge_bands(ebands, spin)
        by_k: dict[tuple, dict] = {}
        for qp in qplist:
            k = tuple(round(float(x), 4) for x in qp.kpoint.frac_coords)
            e0, eqp = float(qp.e0), float(np.real(qp.qpe))
            rows.append(
                {
                    "spin": spin,
                    "kpoint": list(k),
                    "band": int(qp.band) + 1,
                    "e_ks_ev": round(e0, 4),
                    "e_qp_ev": round(eqp, 4),
                    "correction_ev": round(eqp - e0, 4),
                    "z": round(float(np.real(qp.ze0)), 4),
                }
            )
            if qp.band in (homo, lumo):
                by_k.setdefault(k, {})[int(qp.band)] = (e0, eqp)
        for k, bands in by_k.items():
            if homo in bands:
                edges["ks_vbm"].append(bands[homo][0])
                edges["qp_vbm"].append(bands[homo][1])
            if lumo in bands:
                edges["ks_cbm"].append(bands[lumo][0])
                edges["qp_cbm"].append(bands[lumo][1])
            if homo in bands and lumo in bands:
                edges["direct"].append(
                    {
                        "kpoint": list(k),
                        "ks_ev": round(bands[lumo][0] - bands[homo][0], 4),
                        "qp_ev": round(bands[lumo][1] - bands[homo][1], 4),
                    }
                )
    if not (edges["qp_vbm"] and edges["qp_cbm"]):
        raise RuntimeError(
            "SIGRES.nc has no quasiparticle energies for both band edges (gw_qprange)."
        )
    summary = {
        "ks_gap_ev": round(min(edges["ks_cbm"]) - max(edges["ks_vbm"]), 4),
        "qp_gap_ev": round(min(edges["qp_cbm"]) - max(edges["qp_vbm"]), 4),
        "direct_gaps": edges["direct"],
        "vbm_shift_ev": round(max(edges["qp_vbm"]) - max(edges["ks_vbm"]), 4),
        "cbm_shift_ev": round(min(edges["qp_cbm"]) - min(edges["ks_cbm"]), 4),
    }
    summary["gap_correction_ev"] = round(summary["qp_gap_ev"] - summary["ks_gap_ev"], 4)
    if summary["direct_gaps"]:
        best = min(summary["direct_gaps"], key=lambda d: d["qp_ev"])
        summary["qp_direct_gap_ev"], summary["ks_direct_gap_ev"] = (
            best["qp_ev"],
            best["ks_ev"],
        )
    return rows, summary


def qp_bands(sigres, problems: list[str]) -> dict | None:
    """Kohn-Sham and quasiparticle bands near the gap on the high-symmetry path
    (abipy interpolation)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            r = sigres.interpolate(lpratio=5, ks_ebands_kpath=None, verbose=0)
        qp = r.qp_ebands_kpath
        homo = int(sigres.ebands.homos[0].band)
        lo, hi = max(0, homo - BANDS_SHOWN + 1), min(qp.nband, homo + BANDS_SHOWN + 1)
        eig = np.asarray(qp.eigens, dtype=float)[0][:, lo:hi]  # spin up, (nk, bands)
        top = float(eig[:, : homo + 1 - lo].max())
        distance = np.concatenate(
            [[0.0], np.cumsum(np.asarray(qp.kpoints.ds, dtype=float))]
        )[: len(qp.kpoints)]
        labels = [
            {
                "distance": round(float(distance[i]), 4),
                "label": k.name.replace("$\\Gamma$", "Γ"),
            }
            for i, k in enumerate(qp.kpoints)
            if k.name
        ]
        return {
            "distance": [round(float(x), 4) for x in distance],
            "labels": labels,
            "bands_ev": [
                [round(float(e - top), 4) for e in eig[:, b]]
                for b in range(eig.shape[1])
            ],
            "first_band": lo + 1,
            "reference": "quasiparticle VBM",
        }
    # the gaps and corrections stand without the interpolation
    except Exception as exc:  # noqa: BLE001
        problems.append(
            f"quasiparticle band structure: {str(exc).splitlines()[0][:200]}"
        )
        return None


@job
def abinit_gw(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    multi, nband = gw_input(s, settings)
    work = RUNNER.abinit(multi, "gw")
    problems: list[str] = []
    with abiopen(find_output(work, "_SIGRES.nc")) as sigres:
        rows, summary = qp_table(sigres)
        bands = qp_bands(sigres, problems)
        params = sigres.params
    if summary["ks_gap_ev"] <= 0:
        problems.append(
            "The Kohn-Sham band structure is metallic: one-shot G₀W₀ on a metal needs"
            " the Fermi level of the quasiparticles; the gaps below are not meaningful."
        )
    return base_document(
        s,
        gw={
            **summary,
            "quasiparticles": rows,
            "qp_bands": bands,
            "warnings": problems,
            "nband": nband,
            "ecuteps_ha": float(params.get("ecuteps") or settings["gw_ecuteps"]),
            "ecutsigx_ha": float(params.get("ecutsigx") or 0) or None,
            "method": (
                "One-shot G₀W₀, Godby-Needs plasmon-pole model, RPA screening from"
                " PBE/PBEsol Kohn-Sham states (abipy SigresFile); converge nband and"
                " ecuteps for production values."
            ),
        },
    )


# --- BSE ------------------------------------------------------------------------------


def bse_input(structure, settings: dict):
    """(MultiDataset SCF → NSCF → BSE, first and last band of the electron-hole
    basis)."""
    from abipy.abio.factories import bse_with_mdf_inputs
    from pymatgen.io.abinit.abiobjects import KSampling

    s = as_structure(structure).copy()
    occupied = occupied_bands(s, settings)
    lo = max(1, occupied - int(settings["bse_nband_below"]) + 1)
    hi = occupied + int(settings["bse_nband_above"])
    ngkpt = KSampling.automatic_density(s, int(settings["kppa"])).kpts[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        multi = bse_with_mdf_inputs(
            s,
            pseudos_for(settings),
            settings["kppa"],
            hi + 4,
            list(ngkpt),
            NSCF_SHIFT,
            float(settings["gw_ecuteps"]),
            lo,
            hi,
            float(settings["bse_scissor"]) / HA_EV,
            float(settings["bse_epsinf"]),
            ecut=settings["ecut"],
            spin_mode=settings["spin_mode"],
            smearing=settings["smearing"],
        )
    multi.set_vars(iomode=3, **PREFIXES)
    multi[1].set_vars(getden=1)
    # the model dielectric function uses the local density
    multi[2].set_vars(getwfk=2, getden=1)
    return multi, lo, hi


def bse_document(mdf, settings: dict, lo: int, hi: int) -> dict:
    from backend.engines.workflow.adapters.analysis.optics import optical_constants

    spectra = {}
    for key, df in (
        ("excitonic", mdf.exc_mdf),
        ("qp_rpa", mdf.gwnlf_mdf),
        ("ks_rpa", mdf.rpanlf_mdf),
    ):
        if df is not None:
            spectra[key] = (
                np.asarray(df.wmesh, dtype=float),
                np.asarray(df.emacro_avg.values),
            )
    if "excitonic" not in spectra:
        raise RuntimeError("MDF.nc holds no excitonic dielectric function.")
    energy, eps = spectra["excitonic"]
    keep = energy > 1e-8
    energy, eps = energy[keep], eps[keep]
    derived = optical_constants(energy, np.real(eps), np.imag(eps))

    def r(values, digits=5):
        return [round(float(v), digits) for v in values]

    first = {k: first_peak(*spectra[k]) for k in spectra}
    doc = {
        "energy_ev": r(energy, 4),
        "real": r(np.real(eps)),
        "imaginary": r(np.imag(eps)),
        "absorption_cm": r(derived["absorption_cm-1"], 2),
        "refractive_index": r(derived["refractive_index"], 4),
        "eps_static": round(float(np.real(eps[0])), 4),
        "first_peak_ev": (
            None if first["excitonic"] is None else round(first["excitonic"], 4)
        ),
        "peaks_ev": [round(p, 4) for p in absorption_peaks(energy, np.imag(eps))[:6]],
        "band_range": [lo, hi],
        "scissor_ev": float(settings["bse_scissor"]),
        "epsinf_model": float(settings["bse_epsinf"]),
    }
    for key in ("qp_rpa", "ks_rpa"):
        if key in spectra:
            e, v = spectra[key]
            k = e > 1e-8
            doc[key] = {"energy_ev": r(e[k], 4), "imaginary": r(np.imag(v[k]))}
            doc[f"{key}_first_peak_ev"] = (
                None if first[key] is None else round(first[key], 4)
            )
    if first.get("qp_rpa") is not None and first["excitonic"] is not None:
        doc["exciton_binding_ev"] = round(
            max(0.0, first["qp_rpa"] - first["excitonic"]), 4
        )
    doc["method"] = (
        "Bethe-Salpeter equation, Tamm-Dancoff, model dielectric function, Haydock"
        " solver (abipy MdfFile). The exciton binding is estimated from the red shift"
        " of the first absorption peak relative to the quasiparticle RPA spectrum (no"
        " electron-hole interaction); it is limited by the k-mesh and the broadening."
    )
    return doc


@job
def abinit_bse(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    multi, lo, hi = bse_input(s, settings)
    work = RUNNER.abinit(multi, "bse")
    with abiopen(find_output(work, "_MDF.nc")) as mdf:
        doc = bse_document(mdf, settings, lo, hi)
    doc["warnings"] = (
        []
        if float(settings["bse_scissor"])
        else [
            "No scissor: the quasiparticle gap is the Kohn-Sham gap (too small); give"
            " the G₀W₀ gap correction as the scissor shift."
        ]
    )
    return base_document(s, excitons=doc)
