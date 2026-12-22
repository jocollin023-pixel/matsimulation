"""Raw-input runners: run one hand-edited step of a custom workflow (next.md D). No
Django imports.

A runner knows, for one program:

* the **files** a step edits and a starting template for them,
* the **placeholders** it fills in on the compute node (the structure handed down from
  the previous step, pseudopotentials, ...),
* which **outputs** it produces and can consume (structure, charge density,
  wavefunction),
* the file names it **reserves** (files it generates or parses),
* how to **run** the step and turn its result into a task document the platform's result
  normalizers read.

Every step may add further input files of its own (``MAX_FILES`` per step), written to
the job directory next to the program's files, and may take the **result files** of
earlier steps (:func:`copy_result_files`). Hand-edited inputs are executed as given:
beyond the checks here, validation is limited. The generic runner runs a user's own
``run.sh``; see :class:`GenericScriptRunner` for who may use it.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import warnings
from pathlib import Path

from backend.engines.workflow.adapters.analysis.structures import as_structure

MAX_FILE_BYTES = 100_000
MAX_STEP_BYTES = (
    400_000  # all of a step's files together (a workflow is one MongoDB document)
)
MAX_FILES = 10  # per step, the program's own files included
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# "files": every result file an earlier step left in its job directory (any program to
# any program).
OUTPUT_KINDS = ("structure", "charge_density", "wavefunction", "files")
# jobflow-remote's own files in every job directory: never input names, never copied
# between steps.
BOOKKEEPING = (
    "jfremote_in.json",
    "jfremote_out.json",
    "submit.sh",
    "queue.out",
    "queue.err",
)


class StepInputError(ValueError):
    pass


def _fill(text: str, values: dict[str, str]) -> str:
    def repl(match):
        key = match.group(1)
        if key not in values:
            raise StepInputError(f"Unknown placeholder {{{{{key}}}}}.")
        return values[key]

    return re.sub(r"\{\{\s*([A-Z_]+)\s*\}\}", repl, text)


def reserved_names(runner) -> set[str]:
    """File names a step of ``runner`` cannot use for its input files."""
    return set(BOOKKEEPING) | set(runner.reserved)


def copy_result_files(upstream: dict[str, str], workdir: Path, runner) -> list[str]:
    """Copy the job directories of the steps used for their "files"
    (``upstream["files:<step>"]``) into ``workdir``, in the order the step lists them,
    before the step writes its own input files (which therefore win on a name clash).
    jobflow-remote's files and the files this step's program generates or parses are
    left out, so a stale result is never read as this step's. Returns the steps copied.
    """
    skip = set(BOOKKEEPING) | set(runner.not_copied)
    copied = []
    for key, source in upstream.items():
        if not key.startswith("files:"):
            continue
        src = Path(source)
        if not src.is_dir():
            raise FileNotFoundError(
                f"No such directory: the result files of step {key[6:]} ({src}) are"
                " missing."
            )
        shutil.copytree(
            src,
            workdir,
            symlinks=True,
            dirs_exist_ok=True,
            ignore=lambda d, names, top=src: (
                [n for n in names if n in skip] if Path(d) == top else []
            ),
        )
        copied.append(key[6:])
    return copied


def _structure(structure: dict):

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return as_structure(structure)


QE_STRUCTURE_CARDS = ("ATOMIC_SPECIES", "CELL_PARAMETERS", "ATOMIC_POSITIONS")
QE_CARDS = (
    *QE_STRUCTURE_CARDS,
    "K_POINTS",
    "ADDITIONAL_K_POINTS",
    "CONSTRAINTS",
    "OCCUPATIONS",
    "ATOMIC_VELOCITIES",
    "ATOMIC_FORCES",
    "SOLVENTS",
    "HUBBARD",
)


def _card(name: str) -> re.Pattern:
    """A written-out pw.in card: its header line and every line up to the next card,
    namelist or the end."""
    return re.compile(
        r"(?ims)^[ \t]*"
        + name
        + r"\b[^\n]*\n?.*?(?=^[ \t]*(?:"
        + "|".join(QE_CARDS)
        + r")\b|^[ \t]*&|\Z)"
    )


def _literal(text: str):
    """re.sub replacement inserting ``text`` verbatim (no backslash or group
    processing)."""
    return lambda _match: text


def _after_group(text: str):
    """re.sub replacement keeping group 1 and appending ``text`` verbatim."""
    return lambda match: match.group(1) + text


class QeRawRunner:
    """pw.x input written by hand, run with pw.x as a subprocess (see
    adapters/qe/pw_runner)."""

    program_id = "qe"
    files = ("pw.in",)
    outputs = ("structure", "charge_density")
    consumes = ("structure", "charge_density")
    calculations = ("scf", "nscf", "bands")
    placeholders = (
        "NAT",
        "NTYP",
        "CELL_PARAMETERS",
        "ATOMIC_POSITIONS",
        "ATOMIC_SPECIES",
        "PSEUDO_DIR",
    )
    reserved = ("pw.out", "out")  # input file names it cannot take
    # result files of earlier steps it does not take (parsed here)
    not_copied = ("pw.out",)

    def template(self) -> dict[str, str]:
        return {"pw.in": """&CONTROL
  calculation = 'scf'
  prefix = 'mp'
  outdir = 'out'
  pseudo_dir = '{{PSEUDO_DIR}}'
  tprnfor = .true.
  tstress = .true.
/
&SYSTEM
  ibrav = 0
  nat = {{NAT}}
  ntyp = {{NTYP}}
  ecutwfc = 45
  ecutrho = 360
  occupations = 'smearing'
  smearing = 'mv'
  degauss = 0.01
/
&ELECTRONS
  conv_thr = 1.0d-8
/
{{ATOMIC_SPECIES}}
{{CELL_PARAMETERS}}
{{ATOMIC_POSITIONS}}
K_POINTS automatic
6 6 6 0 0 0
"""}

    def check(self, files: dict[str, str]) -> list[str]:
        text = files.get("pw.in", "")
        m = re.search(r"calculation\s*=\s*['\"](\w[\w-]*)['\"]", text, re.I)
        calc = m.group(1).lower() if m else "scf"
        if calc not in self.calculations:
            return [
                f"pw.in: calculation = '{calc}' is not supported in custom steps (use"
                " scf, nscf or bands; relaxations are available as the automatic"
                " Relaxation property)."
            ]
        if not re.search(r"prefix\s*=\s*['\"]mp['\"]", text) or not re.search(
            r"outdir\s*=\s*['\"]out['\"]", text
        ):
            return [
                "pw.in: keep prefix = 'mp' and outdir = 'out' so charge densities can"
                " be passed between steps."
            ]
        return []

    @staticmethod
    def structure_values(
        structure: dict, pseudos: dict[str, str] | None = None
    ) -> dict[str, str]:
        """NAT, NTYP and the three structure cards of pw.in. Without ``pseudos`` each
        species' pseudopotential file is written as ``{{PSEUDO_<EL>}}`` and filled on
        the compute node."""
        s = _structure(structure)
        species = sorted({site.specie.symbol for site in s})
        cell = "\n".join(
            f"  {v[0]:.10f} {v[1]:.10f} {v[2]:.10f}" for v in s.lattice.matrix
        )
        positions = "\n".join(
            f"  {site.specie.symbol} {site.frac_coords[0]:.10f}"
            f" {site.frac_coords[1]:.10f} {site.frac_coords[2]:.10f}"
            for site in s
        )
        atomic_species = "\n".join(
            f"  {el} {_mass(el):.4f}"
            f" {pseudos[el] if pseudos else '{{PSEUDO_' + el.upper() + '}}'}"
            for el in species
        )
        return {
            "NAT": str(len(s)),
            "NTYP": str(len(species)),
            "CELL_PARAMETERS": "CELL_PARAMETERS angstrom\n" + cell,
            "ATOMIC_POSITIONS": "ATOMIC_POSITIONS crystal\n" + positions,
            "ATOMIC_SPECIES": "ATOMIC_SPECIES\n" + atomic_species,
        }

    def fill(
        self,
        files: dict[str, str],
        structure: dict,
        pseudo_dir: str,
        pseudos: dict[str, str],
    ) -> dict:
        values = {
            **self.structure_values(structure, pseudos),
            "PSEUDO_DIR": pseudo_dir,
            **{f"PSEUDO_{el.upper()}": name for el, name in pseudos.items()},
        }
        return {name: _fill(text, values) for name, text in files.items()}

    def import_structure(
        self, files: dict[str, str], structure: dict
    ) -> dict[str, str]:
        """Write ``structure`` into pw.in: species, cell, atomic positions, nat, ntyp
        and ibrav = 0. Replaces the placeholders or a previously imported structure;
        pseudopotential file names stay placeholders.
        """
        values = self.structure_values(structure)
        text = files.get("pw.in", "")
        for key in ("nat", "ntyp"):
            text = re.sub(
                r"(?im)^(\s*"
                + key
                + r"\s*=\s*)(\{\{\s*"
                + key.upper()
                + r"\s*\}\}|\d+)",
                _after_group(values[key.upper()]),
                text,
            )
        text = re.sub(r"(?im)^(\s*ibrav\s*=\s*)-?\d+", _after_group("0"), text)
        for card in QE_STRUCTURE_CARDS:
            block = values[card]
            placeholder = re.compile(r"\{\{\s*" + card + r"\s*\}\}")
            if placeholder.search(text):
                text = placeholder.sub(_literal(block), text, count=1)
            elif _card(card).search(text):
                text = _card(card).sub(_literal(block + "\n"), text, count=1)
            else:
                k = re.search(r"(?im)^[ \t]*K_POINTS\b", text)
                text = (
                    (text[: k.start()] + block + "\n" + text[k.start() :])
                    if k
                    else (text.rstrip("\n") + "\n" + block + "\n")
                )
        return {**files, "pw.in": text}

    @staticmethod
    def written_species(files: dict[str, str]) -> list[str] | None:
        """Element of each atom of a written-out ATOMIC_POSITIONS card; None while it
        is a placeholder."""
        m = _card("ATOMIC_POSITIONS").search(files.get("pw.in", ""))
        if not m:
            return None
        lines = m.group(0).splitlines()[1:]
        return [
            ln.split()[0]
            for ln in lines
            if ln.strip() and not ln.strip().startswith(("!", "#"))
        ]

    def run(
        self,
        files: dict[str, str],
        structure: dict,
        upstream: dict[str, str],
        workdir: Path,
        method_settings: dict,
    ) -> dict:
        from backend.engines.workflow.adapters.qe import inputs, outputs, pw_runner

        s = _structure(structure)
        directory = inputs.pseudo_dir(
            method_settings.get("pseudo_family", "SSSP_efficiency")
        )
        pseudos = inputs.pseudopotentials(
            sorted({site.specie.symbol for site in s}), directory
        )
        filled = self.fill(files, structure, str(directory), pseudos)
        if "charge_density" in upstream:
            source = Path(upstream["charge_density"]) / "out" / "mp.save"
            if not source.is_dir():
                raise FileNotFoundError(
                    f"No such file: the upstream charge density {source} is missing."
                )
            shutil.copytree(source, workdir / "out" / "mp.save", dirs_exist_ok=True)
        for name, text in filled.items():  # pw.in and the step's further input files
            (workdir / name).write_text(text)
        path = workdir / "pw.in"
        log = workdir / "pw.out"
        if re.search(
            r"calculation\s*=\s*['\"](nscf|bands)['\"]", filled["pw.in"], re.I
        ):
            pw_runner.run_nscf(path, log)
            atoms = pw_runner.read_log(log)
            energy = None
        else:
            atoms = _ase(s)
            atoms.calc = pw_runner.calculator(path, log)
            energy = float(atoms.get_potential_energy())
        efermi = None
        with contextlib.suppress(Exception):  # the Fermi level is optional
            efermi = float(pw_runner.read_log(log).calc.get_fermi_level())
        return outputs.task_document(
            structure=structure,
            energy=energy,
            forces=None,
            stress=None,
            efermi=efermi,
            dir_name=str(workdir),
        )


class VaspRawRunner:
    """INCAR/KPOINTS (and optionally POSCAR) written by hand; POTCAR generated; run
    through atomate2."""

    program_id = "vasp"
    files = ("INCAR", "KPOINTS", "POSCAR")
    outputs = ("structure", "charge_density", "wavefunction")
    consumes = ("structure", "charge_density", "wavefunction")
    placeholders = ("POSCAR",)
    reserved = ("vasprun.xml", "OUTCAR", "OSZICAR")  # POTCAR: see check()
    # regenerated or parsed by this step
    not_copied = (
        "POTCAR",
        "vasprun.xml",
        "OUTCAR",
        "OSZICAR",
    )

    def template(self) -> dict[str, str]:
        return {
            "INCAR": (
                "PREC = Accurate\nENCUT = 520\nEDIFF = 1E-6\nISMEAR = 0\nSIGMA ="
                " 0.05\nLWAVE = .TRUE.\nLCHARG = .TRUE.\n"
            ),
            "KPOINTS": "Automatic mesh\n0\nGamma\n6 6 6\n0 0 0\n",
            "POSCAR": "{{POSCAR}}\n",
        }

    def check(self, files: dict[str, str]) -> list[str]:
        if "POTCAR" in files:
            return ["POTCAR is generated from the structure's elements; do not add it."]
        return []

    def fill(self, files: dict[str, str], structure: dict) -> dict[str, str]:
        from pymatgen.io.vasp import Poscar

        poscar = Poscar(_structure(structure)).get_str()
        return {
            name: _fill(text, {"POSCAR": poscar.rstrip()})
            for name, text in files.items()
        }

    def import_structure(
        self, files: dict[str, str], structure: dict
    ) -> dict[str, str]:
        """Write ``structure`` as the step's POSCAR (species, lattice, positions),
        replacing the placeholder or a previously imported structure. POTCAR is still
        generated from POSCAR's species on the compute node.
        """
        from pymatgen.io.vasp import Poscar

        return {**files, "POSCAR": Poscar(_structure(structure)).get_str()}

    @staticmethod
    def written_species(files: dict[str, str]) -> list[str] | None:
        """Element of each atom of a written-out POSCAR (VASP 5 format, species line
        present); None while it is the placeholder or the species cannot be read."""
        text = files.get("POSCAR", "")
        if not text.strip() or re.search(r"\{\{\s*POSCAR\s*\}\}", text):
            return None
        lines = text.splitlines()
        if len(lines) < 7:
            return None
        symbols, counts = lines[5].split(), lines[6].split()
        if (
            not symbols
            or not all(s[:1].isalpha() for s in symbols)
            or not all(c.isdigit() for c in counts)
            or len(symbols) != len(counts)
        ):
            return None
        return [
            s.split("/")[0].split("_")[0]
            for s, n in zip(symbols, counts)
            for _ in range(int(n))
        ]

    def run(
        self,
        files: dict[str, str],
        structure: dict,
        upstream: dict[str, str],
        workdir: Path,
        method_settings: dict,
    ) -> dict:
        from pymatgen.io.vasp import Poscar, Potcar, Vasprun

        filled = self.fill(files, structure)
        for name, text in filled.items():
            (workdir / name).write_text(text)
        poscar = Poscar.from_str(filled["POSCAR"])
        Potcar(
            poscar.site_symbols,
            functional=method_settings.get("potcar_functional", "PBE_54"),
        ).write_file(str(workdir / "POTCAR"))
        for kind, filename in (
            ("charge_density", "CHGCAR"),
            ("wavefunction", "WAVECAR"),
        ):
            if kind in upstream:
                source = Path(upstream[kind]) / filename
                if not source.exists():
                    raise FileNotFoundError(
                        f"No such file: upstream {filename} {source} is missing."
                    )
                shutil.copy(source, workdir / filename)
        from atomate2.vasp.run import run_vasp

        run_vasp(job_type="direct")
        run = Vasprun(str(workdir / "vasprun.xml"), parse_potcar_file=False)
        final = run.final_structure.as_dict()
        from backend.engines.workflow.adapters.qe.outputs import task_document

        return task_document(
            structure=final,
            energy=float(run.final_energy),
            forces=None,
            stress=None,
            efermi=float(run.efermi) if run.efermi is not None else None,
            dir_name=str(workdir),
        )


class GenericScriptRunner:
    """Any program installed on the cluster: ``run.sh`` (run with bash in the job
    directory) plus input files the user names and writes from scratch.

    Placeholders in every file are filled from the step's structure. To hand a structure
    to later steps, the script writes it to ``output.cif``; otherwise the step's own
    structure is passed on. Generic steps execute arbitrary commands under the cluster
    account, so only experts and administrators may save or run workflows that contain
    one (``EXPERT_ONLY``, enforced in apps/workflows_custom).
    """

    program_id = "generic"
    files = ("run.sh",)  # required; further input files are named freely
    outputs = ("structure",)
    consumes = ("structure",)
    placeholders = ("POSCAR", "CIF", "XYZ", "NAT", "FORMULA")
    output_structure = "output.cif"
    reserved = ("run.out", "run.err", "POTCAR")
    # an earlier step's output.cif must not pass as this step's
    not_copied = (
        "run.out",
        "run.err",
        "output.cif",
    )

    def template(self) -> dict[str, str]:
        return {
            "run.sh": (
                "#!/bin/bash\n# Runs with bash in the job directory on the compute"
                " node.\n# Load modules and run your program, e.g.:\n#   module load"
                " my_code\n#   srun my_code < input.in > output.log\n# Write output.cif"
                " to pass a structure on to later steps.\nset -euo pipefail\n\n"
            ),
            "input.in": "",
        }

    def check(self, files: dict[str, str]) -> list[str]:
        return []  # file names and counts: validate.validate_steps, as for every step

    def fill(self, files: dict[str, str], structure: dict) -> dict[str, str]:
        from pymatgen.io.cif import CifWriter
        from pymatgen.io.vasp import Poscar
        from pymatgen.io.xyz import XYZ

        s = _structure(structure)
        values = {
            "POSCAR": Poscar(s).get_str().rstrip(),
            "CIF": str(CifWriter(s)).rstrip(),
            "XYZ": str(XYZ(s)).rstrip(),
            "NAT": str(len(s)),
            "FORMULA": s.composition.reduced_formula,
        }
        return {name: _fill(text, values) for name, text in files.items()}

    def run(
        self,
        files: dict[str, str],
        structure: dict,
        upstream: dict[str, str],
        workdir: Path,
        method_settings: dict,
    ) -> dict:
        import subprocess

        from backend.engines.workflow.adapters.qe.outputs import task_document

        for name, text in self.fill(files, structure).items():
            (workdir / name).write_text(text)
        with (
            open(workdir / "run.out", "w") as out,
            open(workdir / "run.err", "w") as err,
        ):
            code = subprocess.run(
                ["bash", "run.sh"], cwd=workdir, stdout=out, stderr=err, check=False
            ).returncode
        if code:
            tail = (
                (workdir / "run.err")
                .read_text(errors="replace")
                .strip()
                .splitlines()[-15:]
            )
            raise RuntimeError(
                f"run.sh exited with status {code}."
                + ("\n" + "\n".join(tail) if tail else "")
            )
        result = structure
        produced = workdir / self.output_structure
        if produced.exists():
            from pymatgen.core import Structure

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                result = Structure.from_file(str(produced)).as_dict()
        return task_document(
            structure=result,
            energy=None,
            forces=None,
            stress=None,
            efermi=None,
            dir_name=str(workdir),
        )


# Programs whose steps only experts and administrators may save or run.
EXPERT_ONLY = frozenset({GenericScriptRunner.program_id})


def _mass(element: str) -> float:
    from pymatgen.core import Element

    return float(Element(element).atomic_mass)


def _ase(structure):
    from pymatgen.io.ase import AseAtomsAdaptor

    return AseAtomsAdaptor.get_atoms(structure)


RUNNERS = {
    r.program_id: r for r in (QeRawRunner(), VaspRawRunner(), GenericScriptRunner())
}


def get_runner(program_id: str):
    return RUNNERS.get(program_id)
