"""jobflow jobs for Quantum ESPRESSO (pw.x as a subprocess, see pw_runner). They run on
the compute nodes.

| job            | does                                                                    |
|----------------|-------------------------------------------------------------------------|
| qe_relax       | positions + cell relaxation: ASE BFGS on a FrechetCellFilter, pw.x SCF |
|                | (pw_runner.PwCalculator) for every force/stress evaluation             |
| qe_scf         | self-consistent run; keeps ``out/mp.save`` for the non-SCF stages      |
| qe_nscf_bands  | non-SCF along the high-symmetry path -> BandStructureSymmLine           |
| qe_nscf_dos    | non-SCF on a dense uniform mesh -> total DOS                            |

Each job returns a task document (outputs.task_document) that the platform's result
normalizers read like any atomate2 task. The worker environment must be able to import
this package (``backend.engines.workflow`` has no Django dependency): install the
platform checkout on the workers' PYTHONPATH (HPC-environment.md).
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from jobflow import job

from backend.engines.workflow.adapters.qe import inputs, outputs, pw_runner
from backend.engines.workflow.adapters.qe.engine import atoms_of

SCF_LOG = "pw_scf.out"
NSCF_LOG = "pw_nscf.out"


def _structure(atoms) -> dict:
    from pymatgen.io.ase import AseAtomsAdaptor

    return AseAtomsAdaptor.get_structure(atoms).as_dict()


def _prepare(
    atoms, settings: dict, calculation: str, input_name: str, **kpoints
) -> Path:
    from backend.engines.workflow.adapters.qe.engine import seed_magnetization

    # spin-polarized runs need non-zero starting moments
    seed_magnetization(atoms, settings)
    directory = inputs.pseudo_dir(settings["pseudo_family"])
    pseudos = inputs.pseudopotentials(
        sorted(set(atoms.get_chemical_symbols())), directory
    )
    data = inputs.input_data(
        settings,
        calculation,
        pseudo_directory=directory,
        nbnd=kpoints.pop("nbnd", None),
    )
    return inputs.write_pw_input(
        Path.cwd() / input_name, atoms, data, pseudos, **kpoints
    )


def _efermi(log: Path) -> float | None:
    try:
        calc = pw_runner.read_log(log).calc
        value = calc.get_fermi_level()
        return None if value is None else float(value)
    # insulators without smearing report no Fermi level
    except Exception:  # noqa: BLE001
        return _homo_from_text(log)


def _homo_from_text(log: Path) -> float | None:
    text = log.read_text(errors="replace") if log.exists() else ""
    m = re.findall(
        r"highest occupied(?:, lowest unoccupied)? level \(ev\):\s+(-?\d+\.\d+)", text
    )
    return float(m[-1]) if m else None


def electrons(log: Path) -> float | None:
    text = log.read_text(errors="replace") if log.exists() else ""
    m = re.search(r"number of electrons\s*=\s*(\d+(?:\.\d+)?)", text)
    return float(m.group(1)) if m else None


def _magnetization(settings: dict) -> dict | None:
    if not settings.get("spin_polarized"):
        return None
    from backend.engines.workflow.adapters.qe.engine import magnetization

    return magnetization(Path.cwd() / SCF_LOG)


def _scf_results(atoms):
    return (
        float(atoms.get_potential_energy()),
        atoms.get_forces().tolist(),
        # ASE stress: eV/Å³ Voigt; reported like VASP in kbar (1 eV/Å³ = 1602.1766 kbar)
        (atoms.get_stress(voigt=False) * 1602.1766208).tolist(),
    )


@job
def qe_relax(structure: dict, settings: dict) -> dict:
    from ase.filters import FrechetCellFilter
    from ase.optimize import BFGS

    atoms = atoms_of(structure)
    input_path = _prepare(
        atoms, settings, "scf", "pw_relax.in", kspacing=settings["kspacing"]
    )
    atoms.calc = pw_runner.calculator(input_path, Path.cwd() / SCF_LOG)
    steps: list[dict] = []

    def record():
        steps.append(
            {
                "energy": float(atoms.get_potential_energy()),
                "forces": atoms.get_forces().tolist(),
            }
        )

    optimizer = BFGS(FrechetCellFilter(atoms), logfile=str(Path.cwd() / "relax.log"))
    optimizer.attach(record)
    converged = optimizer.run(
        fmax=settings["relax_fmax"], steps=settings["relax_steps"]
    )
    if not converged:
        raise RuntimeError(
            f"Geometry optimization did not converge: NSW {settings['relax_steps']}"
            f" ionic steps reached (fmax {settings['relax_fmax']} eV/Å)."
        )
    energy, forces, stress = _scf_results(atoms)
    return outputs.task_document(
        structure=_structure(atoms),
        energy=energy,
        forces=forces,
        stress=stress,
        efermi=_efermi(Path.cwd() / SCF_LOG),
        ionic_steps=steps,
        dir_name=str(Path.cwd()),
        magnetization=_magnetization(settings),
    )


@job
def qe_scf(structure: dict, settings: dict) -> dict:
    atoms = atoms_of(structure)
    input_path = _prepare(
        atoms, settings, "scf", "pw_scf.in", kspacing=settings["kspacing"]
    )
    atoms.calc = pw_runner.calculator(input_path, Path.cwd() / SCF_LOG)
    energy, forces, stress = _scf_results(atoms)
    return outputs.task_document(
        structure=_structure(atoms),
        energy=energy,
        forces=forces,
        stress=stress,
        efermi=_efermi(Path.cwd() / SCF_LOG),
        dir_name=str(Path.cwd()),
        magnetization=_magnetization(settings),
    )


def _copy_save(scf_dir: str) -> None:
    source = Path(scf_dir) / inputs.OUTDIR / f"{inputs.PREFIX}.save"
    if not source.is_dir():
        raise FileNotFoundError(
            f"No such file: the SCF charge density {source} is missing."
        )
    target = Path.cwd() / inputs.OUTDIR / f"{inputs.PREFIX}.save"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)


def _nscf(structure: dict, settings: dict, scf_dir: str, calculation: str, **kpoints):
    atoms = atoms_of(structure)
    _copy_save(scf_dir)
    nelec = electrons(Path(scf_dir) / SCF_LOG)
    nbnd = (
        max(8, int(round(settings["nbnd_factor"] * nelec / 2)) + 4) if nelec else None
    )
    input_path = _prepare(
        atoms, settings, calculation, f"pw_{calculation}.in", nbnd=nbnd, **kpoints
    )
    pw_runner.run_nscf(input_path, Path.cwd() / NSCF_LOG)
    return pw_runner.read_log(Path.cwd() / NSCF_LOG)


@job
def qe_nscf_bands(
    structure: dict, settings: dict, scf_dir: str, efermi: float | None
) -> dict:
    kpts, labels = outputs.kpath(structure, settings["band_line_density"])
    result = _nscf(structure, settings, scf_dir, "bands", explicit_kpoints=kpts)
    n_spins = 2 if settings["spin_polarized"] else 1
    eigen = outputs.eigenvalue_array(result.calc, len(kpts), n_spins)
    fermi = efermi if efermi is not None else float(eigen.max())
    bs = outputs.band_structure(structure, kpts, labels, eigen, fermi)
    return outputs.task_document(
        structure=structure,
        energy=None,
        forces=None,
        stress=None,
        efermi=fermi,
        bandgap=outputs.band_gap(eigen, fermi),
        dir_name=str(Path.cwd()),
        objects={"bandstructure": bs},
    )


@job
def qe_nscf_dos(
    structure: dict, settings: dict, scf_dir: str, efermi: float | None
) -> dict:
    result = _nscf(
        structure, settings, scf_dir, "nscf", kspacing=settings["dos_kspacing"]
    )
    calc = result.calc
    weights = calc.get_k_point_weights()
    n_spins = 2 if settings["spin_polarized"] else 1
    eigen = outputs.eigenvalue_array(calc, len(weights), n_spins)
    fermi = efermi if efermi is not None else float(calc.get_fermi_level())
    dos = outputs.density_of_states(eigen, weights, fermi)
    return outputs.task_document(
        structure=structure,
        energy=None,
        forces=None,
        stress=None,
        efermi=fermi,
        bandgap=outputs.band_gap(eigen, fermi),
        dir_name=str(Path.cwd()),
        objects={"dos": dos},
    )
