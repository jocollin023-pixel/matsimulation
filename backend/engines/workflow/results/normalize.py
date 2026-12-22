"""Normalize atomate2 job outputs into program-independent, plot-ready results
(webapp.md 4.4, 4.5, 6.3).

Inputs are job outputs as stored by jobflow (JSON-like dicts, with pymatgen objects
in their ``as_dict`` form). The same functions serve every program, because
atomate2's task documents share their layout:

* ``output`` holds energy, structure, band gap, forces and stress;
* band structures and DOS are in ``<program>_objects`` (``vasp_objects``,
  ``cp2k_objects``, ``aims_objects``, ``abinit_objects``) as pymatgen objects;
* phonons, elastic tensors and EOS fits come from atomate2's common analysis jobs
  (``PhononBSDOSDoc``, ``ElasticDocument``, the EOS post-processing dict).

Every function returns plain JSON (lists, floats, strings) and keeps the payload
bounded (energy windows, point caps), because results are cached in MongoDB.
"""

from __future__ import annotations

import contextlib
import math
from typing import Any

import numpy as np

ENERGY_WINDOW_EV = (-10.0, 10.0)  # bands and DOS around the Fermi level
MAX_DOS_POINTS = 2000
MAX_SPECTRUM_POINTS = 2000
MAX_CONVERGENCE_STEPS = 2000


class NormalizationError(ValueError):
    """The output does not contain the data a result kind needs."""


# --- generic helpers ---------------------------------------------------------------


def as_dict(obj: Any) -> Any:
    """Plain JSON form of pydantic models / MSONable objects, recursively."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if hasattr(obj, "model_dump"):
        return as_dict(obj.model_dump())
    if hasattr(obj, "as_dict") and not isinstance(obj, dict):
        return obj.as_dict()
    if isinstance(obj, dict):
        return {k: as_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [as_dict(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if hasattr(obj, "value") and isinstance(obj.value, (str, int)):
        return obj.value
    return obj


def _num(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _round_list(values, digits: int = 5) -> list:
    return [round(float(v), digits) for v in values]


def _decode(d: Any):
    """pymatgen / monty object from its dict form (or the object itself)."""
    if d is None or not isinstance(d, dict):
        return d
    from monty.json import MontyDecoder

    return MontyDecoder().process_decoded(d)


def _subsample(n: int, cap: int) -> np.ndarray:
    return (
        np.arange(n)
        if n <= cap
        else np.unique(np.linspace(0, n - 1, cap).round().astype(int))
    )


def find_object(doc: dict, *names: str) -> Any:
    """An entry of ``<program>_objects`` (vasp_objects, cp2k_objects, ...) under any
    of ``names``."""
    for key, value in doc.items():
        if (key.endswith("_objects") or key == "objects") and isinstance(value, dict):
            for name in names:
                if value.get(name) is not None:
                    return value[name]
    return None


def _last_calc_output(doc: dict) -> dict:
    calcs = doc.get("calcs_reversed") or []
    return (calcs[0] or {}).get("output") or {} if calcs else {}


# --- structures and summaries ---------------------------------------------------------


def lattice_summary(structure: dict | None) -> dict | None:
    if not structure:
        return None
    from pymatgen.core import Structure

    s = structure if hasattr(structure, "lattice") else Structure.from_dict(structure)
    lat = s.lattice
    out = {
        "a": lat.a,
        "b": lat.b,
        "c": lat.c,
        "alpha": lat.alpha,
        "beta": lat.beta,
        "gamma": lat.gamma,
        "volume": lat.volume,
        "density": float(s.density),
        "formula": s.composition.reduced_formula,
        "n_sites": len(s),
    }
    try:
        from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

        sga = SpacegroupAnalyzer(s, symprec=0.1)
        out["spacegroup"] = {
            "symbol": sga.get_space_group_symbol(),
            "number": sga.get_space_group_number(),
        }
    except Exception:  # noqa: BLE001  (symmetry is informative only)
        out["spacegroup"] = None
    return {k: round(v, 5) if isinstance(v, float) else v for k, v in out.items()}


def task_summary(doc: dict) -> dict:
    """Energy, structure, band gap, Fermi level, forces/stress of a single-point or
    relaxation task."""
    output = doc.get("output") or {}
    calc = _last_calc_output(doc)
    structure = (
        output.get("structure") or output.get("mol_or_struct") or doc.get("structure")
    )
    structure = as_dict(structure)
    energy = _num(output.get("energy"))
    n_sites = (
        len(structure["sites"])
        if isinstance(structure, dict) and structure.get("sites")
        else None
    )
    energy_per_atom = _num(output.get("energy_per_atom"))
    if energy_per_atom is None and energy is not None and n_sites:
        energy_per_atom = energy / n_sites
    forces = output.get("forces") or calc.get("forces")
    max_force = None
    if forces:
        try:
            max_force = float(
                np.max(np.linalg.norm(np.asarray(forces, dtype=float), axis=1))
            )
        except (ValueError, TypeError):
            max_force = None
    stress = output.get("stress")
    efermi = _num(
        calc.get("efermi") if calc.get("efermi") is not None else output.get("efermi")
    )
    bandgap = _num(
        output.get("bandgap")
        if output.get("bandgap") is not None
        else calc.get("bandgap")
    )
    is_metal = calc.get("is_metal")
    if is_metal is None and bandgap is not None:
        is_metal = bandgap <= 0.0
    return {
        "energy_ev": energy,
        "energy_per_atom_ev": energy_per_atom,
        "bandgap_ev": bandgap,
        "is_gap_direct": calc.get("is_gap_direct"),
        "efermi_ev": efermi,
        "is_metal": is_metal,
        "max_force_ev_per_angstrom": _round_or_none(max_force),
        "stress_kbar": as_dict(stress),
        "structure": structure,
        "lattice": lattice_summary(structure) if structure else None,
        "program": doc.get("forcefield_name") or _program_of(doc) or doc.get("program"),
        "dir_name": doc.get("dir_name"),
    }


def _round_or_none(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


def _program_of(doc: dict) -> str | None:
    for key in doc:
        if key.endswith("_objects") and key != "included_objects":
            return key[: -len("_objects")]
    return None


def convergence(doc: dict) -> dict | None:
    """Energy and maximum force per ionic step of a relaxation (all program layouts)."""
    steps: list[dict] = []
    output = doc.get("output") or {}
    if output.get("ionic_steps"):  # ASE / force fields
        steps = list(output["ionic_steps"])
    else:
        for calc in reversed(doc.get("calcs_reversed") or []):  # oldest run first
            out = (calc or {}).get("output") or {}
            steps.extend(out.get("ionic_steps") or [])
    energies, forces = [], []
    for step in steps:
        step = as_dict(step) or {}
        energy = next(
            (
                _num(step.get(k))
                for k in ("e_0_energy", "e_fr_energy", "energy", "total_energy")
                if _num(step.get(k)) is not None
            ),
            None,
        )
        if energy is None:
            continue
        energies.append(energy)
        f = step.get("forces")
        try:
            forces.append(
                float(np.max(np.linalg.norm(np.asarray(f, dtype=float), axis=1)))
                if f
                else None
            )
        except (ValueError, TypeError):
            forces.append(None)
    if not energies:
        return None
    idx = _subsample(len(energies), MAX_CONVERGENCE_STEPS)
    return {
        "step": [int(i) + 1 for i in idx],
        "energy_ev": [round(energies[i], 6) for i in idx],
        "max_force_ev_per_angstrom": [
            None if forces[i] is None else round(forces[i], 5) for i in idx
        ],
    }


# --- electronic structure -------------------------------------------------------------


def band_structure(doc: dict) -> dict:
    """Band structure along the high-symmetry path, energies relative to the Fermi
    level."""
    raw = find_object(doc, "bandstructure", "band_structure")
    if raw is None:
        raise NormalizationError("The task has no band structure object.")
    from pymatgen.electronic_structure.bandstructure import BandStructureSymmLine
    from pymatgen.electronic_structure.plotter import BSPlotter

    bs = _decode(raw)
    if isinstance(bs, dict):
        bs = BandStructureSymmLine.from_dict(bs)
    data = BSPlotter(bs).bs_plot_data(zero_to_efermi=True)
    # pymatgen's zero: the Fermi level for metals, the valence-band maximum otherwise.
    zero = float(data.get("zero_energy", bs.efermi))
    lo, hi = ENERGY_WINDOW_EV
    by_spin = data["energy"]  # {"1": [branch (bands x k)], "-1": [...]}
    segments = []
    for b, dist in enumerate(data["distances"]):
        seg = {"distances": _round_list(dist, 5), "energies": {}}
        for spin, branches in by_spin.items():
            bands = np.asarray(branches[b], dtype=float)
            keep = (bands.max(axis=1) >= lo) & (bands.min(axis=1) <= hi)
            seg["energies"]["down" if str(spin) == "-1" else "up"] = [
                _round_list(x, 4) for x in bands[keep]
            ]
        segments.append(seg)
    gap = bs.get_band_gap()
    return {
        "efermi_ev": _num(bs.efermi),
        "zero_energy_ev": zero,
        "energy_reference": "Fermi level" if bs.is_metal() else "valence-band maximum",
        "is_metal": bool(bs.is_metal()),
        "band_gap": {
            "energy_ev": _num(gap.get("energy")),
            "direct": bool(gap.get("direct")),
            "transition": gap.get("transition"),
        },
        "spin_polarized": bool(bs.is_spin_polarized),
        "segments": segments,
        "ticks": {
            "distances": _round_list(data["ticks"]["distance"], 5),
            "labels": [_pretty_label(lbl) for lbl in data["ticks"]["label"]],
        },
    }


def _pretty_label(label: str) -> str:
    return (
        (label or "")
        .replace("$\\Gamma$", "Γ")
        .replace("\\Gamma", "Γ")
        .replace("GAMMA", "Γ")
        .replace("$", "")
    )


def dos(doc: dict) -> dict:
    """Total, element-projected and orbital-projected DOS around the Fermi level."""
    raw = find_object(doc, "dos")
    if raw is None:
        raise NormalizationError("The task has no density-of-states object.")
    from pymatgen.electronic_structure.core import Spin
    from pymatgen.electronic_structure.dos import CompleteDos, Dos

    obj = _decode(raw)
    if isinstance(obj, dict):
        obj = CompleteDos.from_dict(obj) if "pdos" in obj else Dos.from_dict(obj)
    efermi = float(obj.efermi)
    energies = np.asarray(obj.energies, dtype=float) - efermi
    lo, hi = ENERGY_WINDOW_EV
    window = np.where((energies >= lo) & (energies <= hi))[0]
    if window.size == 0:
        raise NormalizationError("The DOS has no points near the Fermi level.")
    idx = window[_subsample(window.size, MAX_DOS_POINTS)]

    def spins(d) -> dict:
        out = {"up": _round_list(np.asarray(d.densities[Spin.up])[idx], 5)}
        if Spin.down in d.densities:
            out["down"] = _round_list(-np.asarray(d.densities[Spin.down])[idx], 5)
        return out

    result = {
        "efermi_ev": efermi,
        "zero_energy_ev": efermi,
        "energy_reference": "Fermi level",
        "energies_ev": _round_list(energies[idx], 4),
        "total": spins(obj),
        "elements": {},
        "orbitals": {},
    }
    # electronic states at the Fermi level (states/eV/cell, both spins)
    at_fermi = {
        "up" if sp == Spin.up else "down": float(
            np.interp(0.0, energies, np.asarray(d, dtype=float))
        )
        for sp, d in obj.densities.items()
    }
    result["at_fermi"] = {
        **{k: round(v, 5) for k, v in at_fermi.items()},
        "total": round(sum(at_fermi.values()), 5),
    }
    if isinstance(obj, CompleteDos):
        with contextlib.suppress(Exception):  # projections are optional
            result["elements"] = {
                str(el): spins(d) for el, d in obj.get_element_dos().items()
            }
        with contextlib.suppress(Exception):
            result["orbitals"] = {
                str(orb): spins(d) for orb, d in obj.get_spd_dos().items()
            }
    elif isinstance(doc.get("dos_projections"), dict):
        # element / angular-momentum projections on their own energy mesh (ABINIT
        # FATBANDS through abipy)
        proj = doc["dos_projections"]
        mesh = np.asarray(proj.get("energies_ev") or [], dtype=float)
        targets = energies[idx] + efermi

        def on_grid(per_spin: dict) -> dict:
            out = {
                sp: _round_list(
                    np.interp(
                        targets, mesh, np.asarray(v, dtype=float), left=0.0, right=0.0
                    ),
                    5,
                )
                for sp, v in per_spin.items()
                if sp in ("up", "down")
            }
            if "down" in out:
                out["down"] = [-x for x in out["down"]]
            return out

        if mesh.size:
            result["elements"] = {
                k: on_grid(v) for k, v in (proj.get("elements") or {}).items()
            }
            result["orbitals"] = {
                k: on_grid(v) for k, v in (proj.get("orbitals") or {}).items()
            }
            result["projection_method"] = proj.get("method")
    return result


# --- vibrational, mechanical and dielectric properties --------------------------------


def phonons(doc: dict) -> dict:
    """Phonon dispersion, phonon DOS and harmonic thermodynamics from atomate2's
    PhononBSDOSDoc."""
    from pymatgen.phonon.bandstructure import PhononBandStructureSymmLine
    from pymatgen.phonon.dos import PhononDos
    from pymatgen.phonon.plotter import PhononBSPlotter

    result: dict[str, Any] = {
        "has_imaginary_modes": doc.get("has_imaginary_modes"),
        "unit": "THz",
    }
    bs = _decode(doc.get("phonon_bandstructure"))
    if isinstance(bs, dict):
        bs = PhononBandStructureSymmLine.from_dict(bs)
    if bs is not None:
        data = PhononBSPlotter(bs).bs_plot_data()
        result["bands"] = {
            "segments": [
                {
                    "distances": _round_list(d, 5),
                    "frequencies": [_round_list(b, 4) for b in f],
                }
                for d, f in zip(data["distances"], data["frequency"])
            ],
            "ticks": {
                "distances": _round_list(data["ticks"]["distance"], 5),
                "labels": [_pretty_label(lbl) for lbl in data["ticks"]["label"]],
            },
        }
    pdos = _decode(doc.get("phonon_dos"))
    if isinstance(pdos, dict):
        pdos = PhononDos.from_dict(pdos)
    if pdos is not None:
        idx = _subsample(len(pdos.frequencies), MAX_SPECTRUM_POINTS)
        result["dos"] = {
            "frequencies": _round_list(np.asarray(pdos.frequencies)[idx], 4),
            "densities": _round_list(np.asarray(pdos.densities)[idx], 5),
        }
    temps = doc.get("temperatures")
    if temps:
        result["thermo"] = {
            "temperature_k": _round_list(temps, 2),
            "free_energy": _round_list(doc.get("free_energies") or [], 4),
            "entropy": _round_list(doc.get("entropies") or [], 4),
            "heat_capacity": _round_list(doc.get("heat_capacities") or [], 4),
            "internal_energy": _round_list(doc.get("internal_energies") or [], 4),
            "units": {
                "free_energy": "J/mol",
                "entropy": "J/(K·mol)",
                "heat_capacity": "J/(K·mol)",
                "internal_energy": "J/mol",
            },
        }
    if "bands" not in result and "dos" not in result:
        raise NormalizationError(
            "The phonon document has neither a band structure nor a DOS."
        )
    # ABINIT DFPT engine
    for key in (
        "gamma_modes",
        "stability",
        "supercell_matrix",
        "n_displacements",  # QE phonon engine
        "zero_point_energy_ev",
        "q_mesh",
        "method",
    ):
        if doc.get(key) is not None:
            result[key] = doc[key]
    return result


def elastic(doc: dict) -> dict:
    """Elastic tensor (Voigt, GPa) and derived moduli from atomate2's
    ElasticDocument."""
    tensor = doc.get("elastic_tensor") or {}
    voigt = tensor.get("ieee_format") or tensor.get("raw")
    if voigt is None and isinstance(doc.get("dielectric"), dict):
        return (
            None  # DFPT document without the strain response (ABINIT dielectric engine)
        )
    if voigt is None:
        raise NormalizationError("The elastic document has no elastic tensor.")
    arr = np.asarray(voigt, dtype=float)
    if arr.shape == (3, 3, 3, 3):
        from pymatgen.analysis.elasticity import ElasticTensor

        arr = ElasticTensor(arr).voigt
    derived = {
        k: _num(v)
        for k, v in (doc.get("derived_properties") or {}).items()
        if _num(v) is not None
    }
    out = {
        "voigt_gpa": [_round_list(row, 3) for row in arr.tolist()],
        "derived": derived,
        "fitting_method": doc.get("fitting_method"),
        "order": doc.get("order"),
        "warnings": doc.get("warnings") or [],
    }
    stability = doc.get("mechanical_stability")
    if stability is None:
        eig = np.linalg.eigvalsh(0.5 * (arr + arr.T))
        stability = {
            "stable": bool(np.all(eig > 0)),
            "eigenvalues_gpa": eig.tolist(),
            "criterion": (
                "Born: every eigenvalue of the 6x6 stiffness matrix is positive."
            ),
        }
    out["mechanical_stability"] = {
        **stability,
        "eigenvalues_gpa": _round_list(stability["eigenvalues_gpa"], 3),
    }
    return out


def eos(doc: dict) -> dict:
    """Energy-volume points and EOS fits (with sampled curves) from atomate2's EOS
    post-processing."""
    from pymatgen.analysis.eos import EOS

    result: dict[str, Any] = {"datasets": {}}
    for job_type in ("relax", "static"):
        data = doc.get(job_type)
        if not isinstance(data, dict) or not data.get("volume"):
            continue
        volumes = np.asarray(data["volume"], dtype=float)
        energies = np.asarray(data["energy"], dtype=float)
        order = np.argsort(volumes)
        fits = {}
        grid = np.linspace(volumes.min() * 0.98, volumes.max() * 1.02, 100)
        for name, fit in (data.get("EOS") or {}).items():
            if not isinstance(fit, dict) or "exception" in fit:
                continue
            entry = {
                "b0_gpa": _num(fit.get("b0 GPa")),
                "v0": _num(fit.get("v0")),
                "e0": _num(fit.get("e0")),
                "b1": _num(fit.get("b1")),
            }
            try:
                curve = EOS(eos_name=name).fit(volumes, energies)
                entry["curve"] = {
                    "volume": _round_list(grid, 4),
                    "energy_ev": _round_list(curve.func(grid), 6),
                }
            except Exception:  # noqa: BLE001  (curve sampling is optional)
                pass
            fits[name] = entry
        result["datasets"][job_type] = {
            "volume": _round_list(volumes[order], 4),
            "energy_ev": _round_list(energies[order], 6),
            "fits": fits,
        }
    if not result["datasets"]:
        raise NormalizationError("The EOS output has no energy-volume data.")
    pressures = doc.get("pressure_gpa")
    relax = doc.get("relax") or {}
    if pressures and len(pressures) == len(relax.get("volume") or []):
        order = np.argsort(np.asarray(relax["volume"], dtype=float))
        result["pressure"] = {
            "volume": _round_list(np.asarray(relax["volume"], dtype=float)[order], 4),
            "pressure_gpa": [
                None if pressures[i] is None else round(float(pressures[i]), 3)
                for i in order
            ],
        }
    eq = doc.get("equilibrium")
    if isinstance(eq, dict) and eq.get("structure"):
        result["equilibrium"] = {
            "volume": _num(eq.get("volume")),
            "energy_ev": _num(eq.get("energy")),
            "pressure_gpa": _num(eq.get("pressure_gpa")),
            "lattice": lattice_summary(as_dict(eq["structure"])),
        }
    if doc.get("n_atoms"):
        result["n_atoms"] = int(doc["n_atoms"])
    enthalpy = doc.get("enthalpy")
    if isinstance(enthalpy, dict) and enthalpy.get("pressure_gpa"):
        result["enthalpy"] = {
            k: enthalpy.get(k) for k in ("pressure_gpa", "enthalpy_ev", "volume")
        }
    result["warnings"] = list(doc.get("warnings") or [])
    return result


def dielectric(doc: dict) -> dict:
    """Static dielectric tensors, Born effective charges and piezoelectric tensor
    (VASP or QE DFPT)."""
    if isinstance(doc.get("dielectric"), dict):  # QE ph.x engine
        return doc["dielectric"]
    if doc.get("program") == "qe":
        return None
    calc = _last_calc_output(doc)
    outcar = calc.get("outcar") or {}
    electronic = calc.get("epsilon_static") or outcar.get("dielectric_tensor")
    ionic = calc.get("epsilon_ionic") or outcar.get("dielectric_ionic_tensor")
    if electronic is None and ionic is None:
        raise NormalizationError("The task has no dielectric tensor.")
    result: dict[str, Any] = {}
    if electronic is not None:
        result["epsilon_electronic"] = [_round_list(r, 4) for r in electronic]
    if ionic is not None:
        result["epsilon_ionic"] = [_round_list(r, 4) for r in ionic]
    if electronic is not None and ionic is not None:
        total = np.asarray(electronic, dtype=float) + np.asarray(ionic, dtype=float)
        result["epsilon_total"] = [_round_list(r, 4) for r in total]
        result["epsilon_poly"] = round(float(np.trace(total) / 3), 4)
    born = outcar.get("born")
    if born:
        result["born_charges"] = [[_round_list(r, 4) for r in site] for site in born]
    piezo = outcar.get("piezo_tensor") or outcar.get("piezo_ionic_tensor")
    if piezo:
        result["piezo_c_per_m2"] = [_round_list(r, 4) for r in piezo]
    return result


def optics(doc: dict) -> dict:
    """Frequency-dependent dielectric function (VASP LOPTICS or QE epsilon.x),
    averaged over x, y, z, with absorption and (QE) the derived optical constants."""
    if isinstance(doc.get("optics"), dict):
        return _qe_optics(doc["optics"])
    calc = _last_calc_output(doc)
    fdd = calc.get("frequency_dependent_dielectric") or {}
    energies = fdd.get("energy") or fdd.get("energies")
    if not energies:
        raise NormalizationError(
            "The task has no frequency-dependent dielectric function."
        )
    energies = np.asarray(energies, dtype=float)
    idx = _subsample(len(energies), MAX_SPECTRUM_POINTS)

    def average(key: str):
        arr = np.asarray(fdd.get(key) or [], dtype=float)
        if arr.ndim == 2 and arr.shape[1] >= 3:
            return _round_list(arr[idx, :3].mean(axis=1), 5)
        return None

    result = {
        "energy_ev": _round_list(energies[idx], 4),
        "real": average("real"),
        "imaginary": average("imaginary"),
    }
    absorption = calc.get("optical_absorption_coeff")
    if absorption and len(absorption) == len(energies):
        result["absorption_cm-1"] = _round_list(
            np.asarray(absorption, dtype=float)[idx], 3
        )
    return result


SPECTRUM_KEYS = (
    "energy_ev",
    "real",
    "imaginary",
    "absorption_cm-1",
    "refractive_index",
    "extinction_coefficient",
    "reflectivity",
    "conductivity_s_per_cm",
)


def _qe_optics(data: dict) -> dict:
    energies = data.get("energy_ev") or []
    if not energies:
        raise NormalizationError(
            "The task has no frequency-dependent dielectric function."
        )
    idx = _subsample(len(energies), MAX_SPECTRUM_POINTS)
    out = {
        k: v for k, v in data.items() if k not in SPECTRUM_KEYS and k != "components"
    }
    for key in SPECTRUM_KEYS:
        if data.get(key) and len(data[key]) == len(energies):
            out[key] = [data[key][i] for i in idx]
    return out


def _section(doc: dict, key: str, required: str, what: str) -> dict:
    """A property engine's own result section (QE engines), checked for its essential
    field."""
    data = doc.get(key)
    if not isinstance(data, dict) or data.get(required) in (None, [], {}):
        raise NormalizationError(f"The task has no {what}.")
    return data


def thermal(doc: dict) -> dict:
    """Quasi-harmonic G(T), V(T), thermal expansion, B(T) and Cp(T) (QE phonon
    engine)."""
    data = doc.get("thermal")
    if not isinstance(data, dict) or not data.get("temperature_k"):
        raise NormalizationError("The task has no quasi-harmonic thermodynamics.")
    return data


def thermal_conductivity(doc: dict) -> dict:
    """Lattice thermal conductivity κ(T) (phono3py)."""
    data = doc.get("thermal_conductivity")
    if not isinstance(data, dict) or not data.get("temperature_k"):
        raise NormalizationError("The task has no lattice thermal conductivity.")
    return data


def vibrational_spectra(doc: dict) -> dict:
    """Γ-point modes with infrared intensities and Raman activities (QE ph.x +
    dynmat.x)."""
    data = doc.get("vibrational_spectra")
    if not isinstance(data, dict) or not data.get("modes"):
        raise NormalizationError("The task has no infrared or Raman data.")
    return data


# --- structure analysis and energetics ------------------------------------------------


def structure_analysis(doc: dict) -> dict:
    """Lattice, positions, bond lengths, bond angles and coordination of the task's
    final structure."""
    from backend.engines.workflow.results.geometry import analyze

    output = doc.get("output") or {}
    structure = as_dict(
        output.get("structure") or output.get("mol_or_struct") or doc.get("structure")
    )
    if not isinstance(structure, dict) or not structure.get("sites"):
        raise NormalizationError("The task has no periodic structure to analyse.")
    return analyze(structure)


def energetics(doc: dict) -> dict:
    """Total, cohesive and formation energies with their references (QE energetics
    engine)."""
    data = doc.get("energetics")
    if not isinstance(data, dict) or data.get("total_energy_ev") is None:
        raise NormalizationError("The task has no energetics document.")

    def clean(value):
        if isinstance(value, float):
            return round(value, 6)
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value

    return clean(data)


def _band_structure_object(doc: dict):
    raw = find_object(doc, "bandstructure", "band_structure")
    if raw is None:
        raise NormalizationError("The task has no band structure object.")
    from pymatgen.electronic_structure.bandstructure import BandStructureSymmLine

    bs = _decode(raw)
    return BandStructureSymmLine.from_dict(bs) if isinstance(bs, dict) else bs


def band_analysis(doc: dict) -> dict:
    """VBM, CBM, direct/indirect gaps, effective masses and band widths
    (results/electronic.py)."""
    from backend.engines.workflow.results.electronic import band_analysis as analyse

    return analyse(_band_structure_object(doc))


def charges(doc: dict) -> dict | None:
    """Löwdin populations and charge transfer per atom (QE projwfc.x)."""
    data = doc.get("charges")
    if not isinstance(data, dict) or not data.get("sites"):
        return None
    return data


def charge_density(doc: dict) -> dict:
    """Planar averages and ranges of the real-space fields (density, difference,
    potential, ELF, spin)."""
    data = doc.get("charge_density")
    if not isinstance(data, dict) or not data.get("fields"):
        raise NormalizationError("The task has no charge-density fields.")
    return data


def magnetism(doc: dict) -> dict | None:
    """Magnetic orderings / anisotropy (QE magnetism engine), or the moments of a
    spin-polarized run."""
    data = doc.get("magnetism")
    if isinstance(data, dict):
        return data
    mag = (doc.get("output") or {}).get("magnetization")
    if not isinstance(mag, dict) or mag.get("total_mu_b") is None:
        return None  # not spin-polarized: nothing to show
    structure = as_dict((doc.get("output") or {}).get("structure"))
    species = [
        site["species"][0]["element"] for site in (structure or {}).get("sites", [])
    ]
    moments = mag.get("site_moments_mu_b") or []
    return {
        "moments": {
            "total_mu_b": mag["total_mu_b"],
            "absolute_mu_b": mag.get("absolute_mu_b"),
            "sites": [
                {
                    "site": i + 1,
                    "species": species[i] if i < len(species) else None,
                    "moment_mu_b": m,
                }
                for i, m in enumerate(moments)
            ],
        }
    }


NORMALIZERS = {
    "summary": task_summary,
    "convergence": convergence,
    "band_structure": band_structure,
    "dos": dos,
    "phonons": phonons,
    "elastic": elastic,
    "eos": eos,
    "dielectric": dielectric,
    "optics": optics,
    "structure_analysis": structure_analysis,
    "energetics": energetics,
    "band_analysis": band_analysis,
    "charges": charges,
    "charge_density": charge_density,
    "magnetism": magnetism,
    "thermal": thermal,
    "thermal_conductivity": thermal_conductivity,
    "vibrational_spectra": vibrational_spectra,
    "defects": lambda doc: _section(doc, "defects", "defects", "point-defect energies"),
    "migration": lambda doc: _section(doc, "migration", "paths", "migration barriers"),
    "surface": lambda doc: _section(
        doc, "surface", "surface_energy_j_per_m2", "surface energy"
    ),
    "transport": lambda doc: _section(
        doc, "transport", "temperature_k", "transport coefficients"
    ),
    "spin_orbit": lambda doc: _section(
        doc, "spin_orbit", "bandgap_soc_ev", "spin-orbit band structure"
    ),
    "gw": lambda doc: _section(doc, "gw", "qp_gap_ev", "quasiparticle energies"),
    "excitons": lambda doc: _section(
        doc, "excitons", "energy_ev", "excitonic dielectric function"
    ),
    "hubbard": lambda doc: _section(doc, "hubbard", "gga_plus_u", "DFT+U ground state"),
    "md": lambda doc: _section(doc, "md", "time_ps", "molecular dynamics trajectory"),
}


def normalize(kind: str, output: Any) -> Any:
    doc = as_dict(output)
    if not isinstance(doc, dict):
        raise NormalizationError(f"Unexpected output type for {kind}.")
    return NORMALIZERS[kind](doc)
