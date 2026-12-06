"""Γ-point density-functional perturbation theory with ph.x and dynmat.x (compute nodes).

``qe_dfpt``
    SCF with fixed occupations, then ph.x at Γ (``epsil``, ``trans``; ``lraman`` when norm-conserving
    pseudopotentials are configured) and dynmat.x with the crystal acoustic sum rule. Reports the Γ phonon
    frequencies with their infrared intensities and, with ``nc_pseudo_family`` set, Raman activities and
    depolarization ratios; the electronic dielectric tensor ε∞ and the Born effective charges (with the
    charge-neutrality sum rule applied).

    Restrictions of ph.x: insulators and semiconductors only (``epsil`` needs a gap), Raman tensors only with
    norm-conserving pseudopotentials and LDA/GGA functionals without spin polarization.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.qe import inputs, tools
from backend.engines.workflow.adapters.qe.engine import atoms_of, single_point

DYN_FILE = "dyn.G"
ACTIVE_FRACTION = 1e-3                  # a mode is IR/Raman active above 0.1 % of the strongest one
_FLOAT = r"[-+]?\d+\.\d*(?:[eEdD][-+]?\d+)?"


def ph_input(raman: bool) -> str:
    return "Gamma-point phonons\n" + tools.namelist("inputph", {
        "prefix": inputs.PREFIX, "outdir": f"./{inputs.OUTDIR}/", "fildyn": DYN_FILE, "tr2_ph": 1.0e-16,
        "epsil": True, "trans": True, "lraman": raman}) + "0.0 0.0 0.0\n"


def _floats(line: str) -> list[float]:
    return [float(x.replace("D", "E").replace("d", "e")) for x in re.findall(_FLOAT, line)]


def parse_dyn(path: Path) -> dict:
    """Electronic dielectric tensor and Born effective charges (E-U block) from a ph.x dynamical-matrix file."""
    lines = path.read_text(errors="replace").splitlines()
    out: dict = {}
    for i, line in enumerate(lines):
        if "Dielectric Tensor" in line:
            rows = [_floats(x) for x in lines[i + 1:i + 8] if len(_floats(x)) == 3][:3]
            if len(rows) == 3:
                out["epsilon_electronic"] = rows
        if "Effective Charges E-U" in line:
            charges, j = [], i + 1
            while j < len(lines):
                if re.match(r"\s*atom\s*#\s*\d+", lines[j]):
                    rows = [_floats(x) for x in lines[j + 1:j + 4]]
                    if len(rows) == 3 and all(len(r) == 3 for r in rows):
                        charges.append(rows)
                    j += 4
                    continue
                if lines[j].strip() and not re.match(r"\s*atom", lines[j]) and charges:
                    break
                j += 1
            if charges:
                z = np.asarray(charges, dtype=float)
                out["born_charges_raw"] = z.round(4).tolist()
                out["born_charges"] = (z - z.mean(axis=0)).round(4).tolist()      # charge neutrality
    return out


def parse_dynmat(path: Path) -> list[dict]:
    """Rows of dynmat.x's mode table: frequency, IR intensity and (if computed) Raman activity."""
    lines = path.read_text(errors="replace").splitlines()
    header = next((i for i, x in enumerate(lines) if x.strip().startswith("# mode")), None)
    if header is None:
        raise RuntimeError("dynmat.x printed no table of modes.")
    has_raman = "Raman" in lines[header]
    modes = []
    for line in lines[header + 1:]:
        values = line.split()
        if not values or not values[0].isdigit():
            break
        nums = [float(v) for v in values[1:]]
        mode = {"mode": int(values[0]), "frequency_cm-1": nums[0], "frequency_thz": nums[1],
                "ir_intensity": nums[2] if len(nums) > 2 else None}
        if has_raman and len(nums) > 3:
            mode["raman_activity"] = nums[3]
            mode["depolarization"] = nums[4] if len(nums) > 4 else None
        modes.append(mode)
    return modes


def activity(modes: list[dict]) -> list[dict]:
    """Mark IR/Raman-active modes; the three acoustic modes (|ω| smallest) are never active."""
    acoustic = set(sorted(range(len(modes)), key=lambda i: abs(modes[i]["frequency_cm-1"]))[:3])
    for i, m in enumerate(modes):
        m["acoustic"] = i in acoustic
    for key, flag in (("ir_intensity", "ir_active"), ("raman_activity", "raman_active")):
        values = [m.get(key) or 0.0 for m in modes]
        top = max(values, default=0.0)
        for i, m in enumerate(modes):
            if m.get(key) is not None:
                m[flag] = i not in acoustic and top > 0 and values[i] > ACTIVE_FRACTION * top
    return modes


@job
def qe_dfpt(structure: dict, settings: dict) -> dict:
    family = settings.get("nc_pseudo_family")
    raman = bool(family)
    s = {**settings, "smearing": False, "spin_polarized": False}
    try:
        single_point(atoms_of(structure), s, "dfpt_scf", family=family)
    except Exception as exc:
        raise RuntimeError("The SCF with fixed occupations failed; infrared and Raman spectra (ph.x with epsil) "
                           f"need an insulator or semiconductor. {str(exc).splitlines()[0][:300]}") from exc
    tools.run("ph.x", ph_input(raman), "ph")
    tools.run("dynmat.x", tools.namelist("input", {"fildyn": DYN_FILE, "asr": "crystal"}), "dynmat")
    modes = activity(parse_dynmat(Path.cwd() / "dynmat.out"))
    dielectric = parse_dyn(Path.cwd() / DYN_FILE)
    notes = ["Γ-point frequencies from DFPT with the crystal acoustic sum rule (dynmat.x)."]
    if not raman:
        notes.append("Raman activities need norm-conserving pseudopotentials ('nc_pseudo_family' in the method's "
                     "program settings); only infrared intensities were computed.")
    if dielectric:
        dielectric["epsilon_poly"] = round(float(np.trace(dielectric["epsilon_electronic"]) / 3), 4) \
            if "epsilon_electronic" in dielectric else None
    return {"vibrational_spectra": {
        "modes": modes, "raman": raman, "ir_units": "(D/Å)²/amu", "raman_units": "Å⁴/amu",
        "pseudo_family": family or settings["pseudo_family"], "notes": notes},
        "dielectric": dielectric or None,
        "structure": structure, "program": "qe", "dir_name": str(Path.cwd())}
