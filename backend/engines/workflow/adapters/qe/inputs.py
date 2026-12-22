"""pw.x input preparation (next.md C5). Pure Python + ASE, testable anywhere.

* **Pseudopotentials** come from ``$QE_PSEUDO_DIR/<family>/`` (for example the SSSP
  "efficiency" or "precision" libraries). For each element the file whose name starts
  with the symbol followed by ``.``, ``_`` or ``-`` is used (case-insensitive), e.g.
  ``Si.pbe-n-rrkjus_psl.1.0.0.UPF``.
* **Settings** are the request's parameters mapped onto pw.x namelists; the same dict
  drives every stage so that SCF and non-SCF runs are consistent.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

PSEUDO_ENV = "QE_PSEUDO_DIR"
PREFIX = "mp"  # pw.x prefix: <outdir>/mp.save
OUTDIR = "out"


class PseudopotentialError(RuntimeError):
    pass


def pseudo_dir(family: str, root: str | None = None) -> Path:
    base = root or os.environ.get(PSEUDO_ENV)
    if not base:
        raise PseudopotentialError(
            f"{PSEUDO_ENV} is not set on the compute node; it must point to the "
            "pseudopotential libraries."
        )
    path = Path(base) / family
    if not path.is_dir():
        raise PseudopotentialError(
            f"Pseudopotential library '{family}' not found in {base}."
        )
    return path


def pseudopotentials(elements: list[str], directory: Path) -> dict[str, str]:
    """{element: file name} for every element, or PseudopotentialError naming the
    missing ones."""
    files = sorted(p.name for p in directory.iterdir() if p.suffix.lower() == ".upf")
    found, missing = {}, []
    for el in elements:
        pattern = re.compile(rf"^{re.escape(el)}[._\-]", re.IGNORECASE)
        match = next((f for f in files if pattern.match(f)), None)
        if match is None:
            missing.append(el)
        else:
            found[el] = match
    if missing:
        raise PseudopotentialError(
            f"No pseudopotential (UPF) found for {', '.join(missing)} in {directory}."
        )
    return found


def qe_settings(parameters: dict, method_settings: dict) -> dict:
    """The stage-independent settings every QE job receives (JSON-serializable)."""
    return {
        "pseudo_family": method_settings.get("pseudo_family", "SSSP_efficiency"),
        # optional libraries an administrator configures per method (never guessed):
        # fully relativistic (magnetic anisotropy) and norm-conserving (epsilon.x
        # optics, Raman) pseudopotentials
        "fr_pseudo_family": method_settings.get("fr_pseudo_family"),
        "nc_pseudo_family": method_settings.get("nc_pseudo_family"),
        "input_dft": method_settings.get("input_dft"),
        "ecutwfc": float(parameters["ecutwfc"]),
        "ecutrho": float(parameters.get("ecutrho") or 8 * float(parameters["ecutwfc"])),
        "kspacing": float(parameters["kspacing"]),
        "dos_kspacing": float(
            parameters.get("dos_kspacing") or parameters["kspacing"] / 2
        ),
        "band_line_density": int(parameters.get("band_line_density") or 20),
        "smearing": bool(parameters.get("smearing", True)),
        "degauss": float(parameters.get("degauss") or 0.01),
        "conv_thr": float(parameters.get("conv_thr") or 1e-8),
        "spin_polarized": bool(parameters.get("spin_polarized", False)),
        "relax_fmax": float(parameters.get("relax_fmax") or 0.02),
        "relax_steps": int(parameters.get("relax_steps") or 100),
        "nbnd_factor": float(parameters.get("nbnd_factor") or 1.5),
        # property engines (qe/mechanics.py, qe/energetics.py, ...)
        "eos_points": int(parameters.get("eos_points") or 7),
        "eos_strain": float(parameters.get("eos_strain") or 0.06),
        "elastic_strain": float(parameters.get("elastic_strain") or 0.01),
        "reference_box": float(parameters.get("reference_box") or 12.0),
        # vibrational and thermal (qe/phonons.py), optics (qe/optics.py)
        "phonon_min_length": float(parameters.get("phonon_min_length") or 10.0),
        "phonon_displacement": float(parameters.get("phonon_displacement") or 0.01),
        "thermal_t_max": float(parameters.get("thermal_t_max") or 1000.0),
        "qha_points": int(parameters.get("qha_points") or 5),
        "qha_strain": float(parameters.get("qha_strain") or 0.03),
        "kappa_min_length": float(parameters.get("kappa_min_length") or 8.0),
        "kappa_mesh": int(parameters.get("kappa_mesh") or 11),
        "optics_nbnd_factor": float(parameters.get("optics_nbnd_factor") or 3.0),
        "optics_broadening": float(parameters.get("optics_broadening") or 0.1),
        "optics_max_energy": float(parameters.get("optics_max_energy") or 20.0),
        # defects, migration, surfaces, transport (qe/defects.py, surfaces.py,
        # transport.py)
        "defect_min_length": float(parameters.get("defect_min_length") or 8.0),
        "defect_dopant": (
            None
            if parameters.get("defect_dopant") in (None, "none")
            else parameters["defect_dopant"]
        ),
        "defect_max_interstitials": int(
            parameters.get("defect_max_interstitials") or 1
        ),
        "neb_images": int(parameters.get("neb_images") or 5),
        "neb_fmax": float(parameters.get("neb_fmax") or 0.05),
        "surface_miller": parameters.get("surface_miller") or "1 1 1",
        "slab_thickness": float(parameters.get("slab_thickness") or 10.0),
        "slab_vacuum": float(parameters.get("slab_vacuum") or 15.0),
        "adsorbate": (
            None
            if parameters.get("adsorbate") in (None, "none")
            else parameters["adsorbate"]
        ),
        "transport_tau": float(parameters.get("transport_tau_fs") or 10.0) * 1e-15,
        "transport_t_max": float(parameters.get("transport_t_max") or 800.0),
    }


def input_data(
    settings: dict, calculation: str, *, pseudo_directory: Path, nbnd: int | None = None
) -> dict:
    """ASE ``input_data`` for pw.x (namelists control/system/electrons)."""
    system = {"ecutwfc": settings["ecutwfc"], "ecutrho": settings["ecutrho"]}
    if settings.get("input_dft"):
        system["input_dft"] = settings["input_dft"]
    if settings["smearing"] or calculation in ("bands", "nscf"):
        system.update(
            {
                "occupations": "smearing",
                "smearing": "mv",
                "degauss": settings["degauss"],
            }
        )
    if settings["spin_polarized"]:
        system["nspin"] = 2
    if nbnd:
        system["nbnd"] = nbnd
    return {
        "control": {
            "calculation": calculation,
            "prefix": PREFIX,
            "outdir": OUTDIR,
            "pseudo_dir": str(pseudo_directory),
            "tprnfor": True,
            "tstress": True,
            "verbosity": "high" if calculation in ("bands", "nscf") else "low",
        },
        "system": system,
        "electrons": {"conv_thr": settings["conv_thr"], "mixing_beta": 0.4},
    }


def kspacing_grid(atoms, kspacing: float) -> tuple[int, int, int]:
    """Monkhorst-Pack grid for the platform's k-point spacing, VASP KSPACING
    convention (|b_i| includes 2π): N_i = max(1, ceil(|b_i| / kspacing)). ASE's own
    ``kspacing`` leaves the 2π out, which would give grids about six times too
    coarse."""
    import math

    import numpy as np

    lengths = 2 * math.pi * np.linalg.norm(atoms.cell.reciprocal(), axis=1)
    return tuple(
        max(1, math.ceil(b / kspacing)) if periodic else 1
        for b, periodic in zip(lengths, atoms.pbc)
    )


def write_pw_input(
    path: Path,
    atoms,
    data: dict,
    pseudos: dict[str, str],
    *,
    kspacing: float | None = None,
    kpts=None,
    explicit_kpoints=None,
) -> Path:
    """Write a pw.x input with ASE. ``explicit_kpoints`` (fractional, weight 1) is
    used for band paths."""
    from ase.io.espresso import write_espresso_in

    with open(path, "w") as fd:
        if explicit_kpoints is not None:
            write_espresso_in(
                fd,
                atoms,
                input_data=data,
                pseudopotentials=pseudos,
                kpts=None,
                koffset=None,
                crystal_coordinates=False,
            )
        else:
            if kpts is None and kspacing is not None:
                kpts = kspacing_grid(atoms, kspacing)
            write_espresso_in(
                fd, atoms, input_data=data, pseudopotentials=pseudos, kpts=kpts
            )
    if explicit_kpoints is not None:
        _replace_kpoints(path, explicit_kpoints)
    return path


def _replace_kpoints(path: Path, kpoints) -> None:
    """Swap ASE's K_POINTS card for an explicit list in crystal coordinates."""
    text = path.read_text()
    card = ["K_POINTS crystal", str(len(kpoints))] + [
        f"{k[0]:.10f} {k[1]:.10f} {k[2]:.10f} 1.0" for k in kpoints
    ]
    lines, out, skip = text.splitlines(), [], 0
    for line in lines:
        if skip:
            skip -= 1
            continue
        if line.strip().upper().startswith("K_POINTS"):
            kind = line.split()[1].lower() if len(line.split()) > 1 else ""
            skip = 0 if "gamma" in kind else 1  # automatic: one line of mesh follows
            out.extend(card)
            continue
        out.append(line)
    path.write_text("\n".join(out) + "\n")


def n_bands(atoms, pseudos_valence: int | None, factor: float) -> int | None:
    """Bands for non-SCF runs: ``factor`` x occupied bands (needs the valence count)."""
    if not pseudos_valence:
        return None
    return max(8, int(round(factor * pseudos_valence / 2)) + 4)
