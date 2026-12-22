"""Translate validated platform parameters into VASP INCAR settings for atomate2 input
sets.

Only keys declared here ever reach INCAR. Users cannot inject arbitrary tags
(webapp.md 4.3 step 6). Method settings come from the catalog (for example
GGA=PS, METAGGA=R2SCAN, LHFCALC), which only administrators can edit.
"""

from __future__ import annotations

from typing import Any

ALLOWED_METHOD_KEYS = {
    "GGA",
    "METAGGA",
    "LHFCALC",
    "HFSCREEN",
    "AEXX",
    "LASPH",
    "ALGO",
    "PRECFOCK",
}
DEFAULT_EDIFFG = -0.05


def base_incar(params: dict[str, Any], method: dict) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "ENCUT": params["encut"],
        "KSPACING": params["kspacing"],
        "EDIFF": params["ediff"],
        "ISMEAR": params["ismear"],
        "SIGMA": params["sigma"],
        "ISPIN": params["ispin"],
    }
    method_settings = {
        k: v
        for k, v in (method.get("program_settings") or {}).items()
        if k in ALLOWED_METHOD_KEYS
    }
    settings.update(method_settings)
    if "METAGGA" in method_settings:
        settings.setdefault("LASPH", True)
        settings["GGA"] = None  # pymatgen removes keys set to None
    if method_settings.get("LHFCALC"):
        settings.setdefault("ALGO", "All")
        settings.setdefault("LASPH", True)
    return settings


def relax_incar(params: dict[str, Any], method: dict) -> dict[str, Any]:
    return {
        **base_incar(params, method),
        "EDIFFG": params.get("ediffg", DEFAULT_EDIFFG),
    }


def nscf_incar(params: dict[str, Any], method: dict) -> dict[str, Any]:
    """Non-SCF runs use explicit KPOINTS (line path or uniform mesh), so KSPACING
    must not be set."""
    settings = base_incar(params, method)
    settings.pop("KSPACING", None)
    return settings


def reciprocal_density(kspacing: float) -> int:
    """Uniform-mesh density (k-points per Å⁻³) equivalent to a KSPACING value: 1 /
    kspacing³."""
    return max(1, round(1.0 / kspacing**3))
