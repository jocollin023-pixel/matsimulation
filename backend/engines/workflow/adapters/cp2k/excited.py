"""Excited states and optical absorption from linear-response TDDFT with CP2K (compute
nodes).

``cp2k_tddfpt``
    CP2K's TDDFPT (``PROPERTIES/TDDFPT``, Tamm-Dancoff linear-response TDDFT with the
    method's kernel; hybrids
    with ADMM) for the lowest ``tddfpt_states`` singlet excitations of a Γ-point
    supercell at least
    ``gamma_min_length`` wide, closed shell. Transition dipoles in the Berry-phase form
    (periodic cells).

    Reported: excitation energies and oscillator strengths, the optical gap (first
    bright excitation), and a
    dielectric function built from the excitations as Lorentz oscillators of width
    ``optics_broadening``::

ε(ω) = 1 + (4π/Ω) Σₙ fₙ / (ωₙ² − ω² − iγω)        (atomic units, f-sum rule
consistent)

    with n, k, R, α and σ₁ derived from it. Only the computed states contribute: the
    spectrum is meaningful up to
    the highest excitation, and ε₁ lacks the contribution of higher excitations.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.analysis.optics import (
    optical_constants,
    transitions,
)
from backend.engines.workflow.adapters.analysis.structures import supercell_with_count
from backend.engines.workflow.adapters.cp2k.engine import (
    BOHR_A,
    HA_EV,
    OUTPUT_NAME,
    RUNNER,
    as_structure,
    base_document,
    make_input,
    read_result,
)

ENERGY_STEP_EV = 0.02
BRIGHT_FRACTION = 0.01  # "bright": oscillator strength above 1 % of the strongest
_FLOAT = r"(-?\d+\.\d*(?:[EeDd][-+]?\d+)?)"
_STATE = re.compile(
    r"^\s*(?:TDDFPT\|)?\s*(\d+)\s+" + r"\s+".join([_FLOAT] * 5) + r"\s*$"
)


def tddfpt_input(structure, settings: dict):
    overrides = {
        "FORCE_EVAL": {
            "PROPERTIES": {
                "TDDFPT": {
                    "NSTATES": int(settings["tddfpt_states"]),
                    "MAX_ITER": 100,
                    "CONVERGENCE": 1e-5,
                }
            }
        }
    }
    return make_input(
        structure,
        settings,
        run_type="ENERGY",
        kpoints="gamma",
        extra={"smearing": False, "spin_polarized": False},
        overrides=overrides,
    )


def read_excitations(text: str) -> list[dict]:
    """Excitations of the last TDDFPT table: energy (eV), transition dipole (a.u.),
    oscillator strength."""
    lines = text.splitlines()
    starts = [
        i
        for i, line in enumerate(lines)
        if "Excitation" in line and "Oscillator" in line
    ]
    if not starts:
        return []
    out = []
    for line in lines[starts[-1] + 1 :]:
        hit = _STATE.match(line)
        if hit:
            n, e, x, y, z, f = hit.groups()
            out.append(
                {
                    "state": int(n),
                    "energy_ev": float(e),
                    "dipole_au": [float(v.replace("D", "E")) for v in (x, y, z)],
                    "oscillator_strength": float(f.replace("D", "E")),
                }
            )
        elif out and line.strip() and not line.strip().startswith("-"):
            break
    return out


def lorentz_dielectric(
    states: list[dict], volume_a3: float, width_ev: float, e_max: float
):
    """(energies eV, ε₁, ε₂) of the excitations as Lorentz oscillators (isotropic
    oscillator strengths)."""
    energy = np.arange(0.0, e_max + ENERGY_STEP_EV / 2, ENERGY_STEP_EV)
    w = energy / HA_EV
    gamma = width_ev / HA_EV
    volume = volume_a3 / BOHR_A**3
    eps = np.ones_like(w, dtype=complex)
    for s in states:
        wn = s["energy_ev"] / HA_EV
        eps += (
            4
            * np.pi
            / volume
            * s["oscillator_strength"]
            / (wn**2 - w**2 - 1j * gamma * w)
        )
    return energy, eps.real, eps.imag


@job
def cp2k_tddfpt(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    sc, n_cells = supercell_with_count(s, float(settings["gamma_min_length"]))
    work = Path(RUNNER.cp2k(tddfpt_input(sc, settings), "tddfpt"))
    text = (work / OUTPUT_NAME).read_text(errors="replace")
    states = read_excitations(text)
    if not states:
        raise RuntimeError(
            "CP2K printed no TDDFPT excitation table (see cp2k.out of the tddfpt run)."
        )
    gs = read_result(work, sc)
    width = float(settings["optics_broadening"])
    e_max = max(st["energy_ev"] for st in states) + 2.0
    energy, eps1, eps2 = lorentz_dielectric(states, sc.volume, width, e_max)
    derived = optical_constants(energy, eps1, eps2)
    strongest = max(st["oscillator_strength"] for st in states)
    bright = [
        st
        for st in states
        if strongest > 0 and st["oscillator_strength"] > BRIGHT_FRACTION * strongest
    ]

    def rounded(values, digits=5):
        return [round(float(v), digits) for v in values]

    return base_document(
        s,
        optics={
            "energy_ev": rounded(energy, 4),
            "real": rounded(eps1),
            "imaginary": rounded(eps2),
            **{
                key: rounded(values, 6 if key == "reflectivity" else 5)
                for key, values in derived.items()
            },
            "transitions": transitions(energy, eps2),
            "excitations": [
                {
                    **st,
                    "energy_ev": round(st["energy_ev"], 4),
                    "oscillator_strength": float(f"{st['oscillator_strength']:.5g}"),
                }
                for st in states
            ],
            "optical_gap_ev": round(bright[0]["energy_ev"], 4) if bright else None,
            "lowest_excitation_ev": round(min(st["energy_ev"] for st in states), 4),
            "kohn_sham_gap_ev": gs.get("bandgap"),
            "broadening_ev": width,
            "supercell_cells": n_cells,
            "max_energy_ev": round(max(st["energy_ev"] for st in states), 4),
            "method": (
                f"Linear-response TDDFT (CP2K TDDFPT, Tamm-Dancoff, {len(states)}"
                " singlet states) in a Γ-point supercell; Berry-phase transition"
                " dipoles; spectrum from the excitations as Lorentz oscillators (width"
                f" {width:g} eV), valid up to the highest computed excitation."
            ),
        },
    )
