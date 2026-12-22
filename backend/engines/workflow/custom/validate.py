"""Validation of a custom workflow definition (next.md D). No Django imports.

step::

    {"key": "scf", "label": "SCF", "program_id": "qe", "method_id": "pbe" | None,
     "files": {"pw.in": "...", "<any name>": "..."},   # the program's files plus
                                                       further input files
     "uses": [{"step": "relax", "output": "structure" | "charge_density" |
     "wavefunction" | "files"}],
     "resources": {"nodes": 1, "walltime_hours": 2.0}}

A step has the program's own files (``runner.files``, required) and up to ``MAX_FILES``
in all; the other files are named by the user. "files" in ``uses`` copies every result
file of that step into this step's job directory before it runs (any program to any
program, see runners.copy_result_files).
"""

from __future__ import annotations

import re

from backend.engines.workflow.custom.runners import (
    FILE_NAME,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_STEP_BYTES,
    OUTPUT_KINDS,
    RUNNERS,
    get_runner,
    reserved_names,
)
from backend.engines.workflow.dag import CycleError, topological_order

MAX_STEPS = 20
KEY = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


def validate_steps(
    steps,
    *,
    max_nodes: int,
    max_walltime_hours: float,
    allowed_programs: set[str] | None = None,
) -> list[str]:
    """Human-readable problems; empty when the workflow can run. ``allowed_programs``
    limits the programs the caller may use (None: every runner)."""
    if not isinstance(steps, list) or not steps:
        return ["Add at least one step."]
    if len(steps) > MAX_STEPS:
        return [f"A workflow has at most {MAX_STEPS} steps."]
    errors: list[str] = []
    keys = [s.get("key") if isinstance(s, dict) else None for s in steps]
    if len(set(keys)) != len(keys):
        errors.append("Step keys must be unique.")
    by_key = {
        s["key"]: s
        for s in steps
        if isinstance(s, dict) and isinstance(s.get("key"), str)
    }
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            errors.append(f"Step {i}: must be an object.")
            continue
        name = step.get("key") or f"#{i}"
        if not isinstance(step.get("key"), str) or not KEY.match(step["key"]):
            errors.append(
                f"Step {i}: key must be 1-31 lowercase letters, digits or _ and start"
                " with a letter."
            )
        runner = get_runner(step.get("program_id"))
        allowed = sorted(
            RUNNERS if allowed_programs is None else set(RUNNERS) & allowed_programs
        )
        if runner is None:
            errors.append(
                f"Step {name}: program '{step.get('program_id')}' cannot run"
                f" hand-edited inputs (available: {', '.join(allowed)})."
            )
            continue
        if runner.program_id not in allowed:
            errors.append(
                f"Step {name}: {runner.program_id} steps can only be saved and run by"
                " experts and administrators."
            )
            continue
        files = step.get("files")
        if not isinstance(files, dict) or not all(
            isinstance(v, str) for v in files.values()
        ):
            errors.append(f"Step {name}: files must map file names to text.")
            continue
        missing = [f for f in runner.files if not files.get(f, "").strip()]
        if missing:
            errors.append(f"Step {name}: missing {', '.join(missing)}.")
        if len(files) > MAX_FILES:
            errors.append(
                f"Step {name}: at most {MAX_FILES} files per step"
                f" ({', '.join(runner.files)} included)."
            )
        reserved = reserved_names(runner)
        bad = sorted(
            f
            for f in files
            if f not in runner.files and (not FILE_NAME.match(f) or f in reserved)
        )
        if bad:
            errors.append(
                f"Step {name}: invalid file name(s) {', '.join(bad)}: use letters,"
                f" digits, '.', '_' or '-' (not {', '.join(sorted(reserved))})."
            )
        too_big = [
            f for f, text in files.items() if len(text.encode()) > MAX_FILE_BYTES
        ]
        if too_big:
            errors.append(
                f"Step {name}: {', '.join(too_big)} larger than"
                f" {MAX_FILE_BYTES // 1000} kB."
            )
        elif sum(len(text.encode()) for text in files.values()) > MAX_STEP_BYTES:
            errors.append(
                f"Step {name}: its files together are larger than"
                f" {MAX_STEP_BYTES // 1000} kB."
            )
        errors.extend(f"Step {name}: {e}" for e in runner.check(files))
        uses = step.get("uses") or []
        if not isinstance(uses, list):
            errors.append(f"Step {name}: uses must be a list.")
            uses = []
        structure_sources = 0
        for use in uses:
            src, kind = (use or {}).get("step"), (use or {}).get("output")
            if src not in by_key or src == step.get("key"):
                errors.append(f"Step {name}: uses unknown step '{src}'.")
                continue
            if kind not in OUTPUT_KINDS:
                errors.append(
                    f"Step {name}: unknown output '{kind}' (use"
                    f" {', '.join(OUTPUT_KINDS)})."
                )
                continue
            producer = get_runner(by_key[src].get("program_id"))
            if kind == "files":  # result files: from any step that can run
                if producer is None:
                    errors.append(
                        f"Step {name}: cannot use the result files of '{src}'."
                    )
                continue
            if (
                producer is None
                or kind not in producer.outputs
                or kind not in runner.consumes
            ):
                errors.append(
                    f"Step {name}: cannot use the {kind.replace('_', ' ')} of '{src}'."
                )
            elif kind != "structure" and producer.program_id != runner.program_id:
                errors.append(
                    f"Step {name}: a {kind.replace('_', ' ')} can only be passed"
                    " between steps of the same program."
                )
            structure_sources += kind == "structure"
        if structure_sources > 1:
            errors.append(f"Step {name}: take the structure from at most one step.")
        written = getattr(runner, "written_species", None)
        if structure_sources and written and written(files) is not None:
            kept = (
                "POSCAR must keep {{POSCAR}}"
                if runner.program_id == "vasp"
                else "pw.in must keep the {{ATOMIC_POSITIONS}} placeholder"
            )
            errors.append(
                f"Step {name}: it takes its structure from an earlier step, so {kept}"
                " instead of an imported structure."
            )
        res = step.get("resources") or {}
        try:
            nodes, hours = int(res.get("nodes", 1)), float(res.get("walltime_hours", 1))
        except (TypeError, ValueError):
            errors.append(f"Step {name}: resources must be numbers.")
            continue
        if not 1 <= nodes <= max_nodes:
            errors.append(f"Step {name}: nodes must be between 1 and {max_nodes}.")
        if not 0 < hours <= max_walltime_hours:
            errors.append(
                f"Step {name}: walltime must be between 0 and {max_walltime_hours:g}"
                " hours."
            )
    if not errors:
        try:
            topological_order(dependencies(steps))
        except CycleError:
            errors.append("The steps depend on each other in a cycle.")
    return errors


def dependencies(steps: list[dict]) -> dict[str, list[str]]:
    return {s["key"]: sorted({u["step"] for u in s.get("uses") or []}) for s in steps}
