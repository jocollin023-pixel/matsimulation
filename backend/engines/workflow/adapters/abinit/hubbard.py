"""DFT+U with ABINIT (PAW), read with abipy (compute nodes).

``abinit_hubbard``
    Two spin-polarized PAW ground states of the same structure with the same settings: plain GGA (U = 0) and
    GGA+U (``usepawu 1``, fully localized limit double counting) with U = ``hubbard_u`` and J = ``hubbard_j``
    (eV) on the d shell of transition metals and the f shell of lanthanides and actinides (``lpawu``, other
    species −1). PAW datasets are required (method setting ``paw_pseudos``, configured by the administrator);
    the fine grid ``pawecutdg`` is twice the plane-wave cutoff. Reported for both: total energy, band gap and band
    edges, total/absolute magnetization and the per-site moments (abipy), plus the change of the gap and of the
    moments with U. Energies with different U are not comparable with each other (or with other U values in
    formation energies).
"""

from __future__ import annotations

from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    HA_EV,
    as_structure,
    base_document,
    ground_state,
)

D_SHELL = set("Sc Ti V Cr Mn Fe Co Ni Cu Zn Y Zr Nb Mo Tc Ru Rh Pd Ag Cd Hf Ta W Re Os Ir Pt Au Hg".split())
F_SHELL = set("La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Ac Th Pa U Np Pu Am Cm Bk Cf".split())


def correlated_shells(structure) -> dict[str, int]:
    """{element: l} of the species that receive U (2 = d, 3 = f)."""
    out = {}
    for el in sorted({site.specie.symbol for site in as_structure(structure)}):
        if el in F_SHELL:
            out[el] = 3
        elif el in D_SHELL:
            out[el] = 2
    return out


def species_order(structure, settings: dict) -> list[str]:
    """Element of each ABINIT atom type (typat order) as abipy writes the input."""
    from pymatgen.core.periodic_table import Element

    from backend.engines.workflow.adapters.abinit.engine import make_input

    inp = make_input(structure, settings, pseudo_key="paw_pseudos")
    return [Element.from_Z(int(z)).symbol for z in inp.structure.to_abivars()["znucl"]]


def hubbard_vars(structure, settings: dict, u_ev: float, j_ev: float) -> dict:
    shells = correlated_shells(structure)
    types = species_order(structure, settings)
    return {"usepawu": 1, "lpawu": [shells.get(el, -1) for el in types],
            "upawu": [u_ev / HA_EV if el in shells else 0.0 for el in types],
            "jpawu": [j_ev / HA_EV if el in shells else 0.0 for el in types],
            "pawecutdg": 2 * float(settings["ecut"])}


def _summary(result: dict) -> dict:
    mag = result.get("magnetization") or {}
    return {"energy_ev": round(result["energy"], 6), "bandgap_ev": result.get("bandgap"),
            "vbm_ev": result.get("vbm"), "cbm_ev": result.get("cbm"),
            "total_magnetization_mu_b": mag.get("total_mu_b"),
            "absolute_magnetization_mu_b": mag.get("absolute_mu_b"), "site_moments": mag.get("site_moments_mu_b")}


@job
def abinit_hubbard(structure: dict, settings: dict) -> dict:
    from backend.engines.workflow.adapters.abinit.engine import PseudopotentialError

    if not settings.get("paw_pseudos"):
        raise PseudopotentialError("DFT+U needs PAW datasets: the administrator sets the method setting "
                                   "paw_pseudos (see docs/abinit-properties.md).")
    s = as_structure(structure)
    shells = correlated_shells(s)
    if not shells:
        raise ValueError("DFT+U applies to d or f elements; the structure has none (" +
                         ", ".join(sorted({site.specie.symbol for site in s})) + ").")
    u, j = float(settings["hubbard_u"]), float(settings["hubbard_j"])
    spin = {**settings, "spin_mode": "polarized"}
    plain = ground_state(s, spin, "gga_paw", pseudo_key="paw_pseudos",
                         extra={"pawecutdg": 2 * float(settings["ecut"])})
    plus_u = ground_state(s, spin, "gga_plus_u", pseudo_key="paw_pseudos", extra=hubbard_vars(s, spin, u, j))
    a, b = _summary(plain), _summary(plus_u)

    def change(key):
        return None if a.get(key) is None or b.get(key) is None else round(b[key] - a[key], 4)

    return base_document(s, hubbard={
        "u_ev": u, "j_ev": j, "u_eff_ev": round(u - j, 4),
        "shells": [{"element": el, "l": "df"[l - 2]} for el, l in shells.items()],
        "gga": a, "gga_plus_u": b,
        "gap_change_ev": change("bandgap_ev"),
        "moment_change_mu_b": change("absolute_magnetization_mu_b"),
        "method": "PAW, spin-polarized, DFT+U in the fully localized limit (usepawu 1), U and J on the d/f shells; "
                  "the same cutoff and k-points with U = 0 for comparison. Total energies with different U are "
                  "not comparable."})
