"""Generate the user documentation of every program's input parameters from the catalog
code.

    .venv-backend/bin/python scripts/dev/gen_user_parameter_docs.py      # writes docs/user/parameters/*.md

The catalog modules (backend/engines/workflow/adapters/<program>/catalog.py) are the
single source of the parameters, profiles, methods and properties a user sees on the
Submit page, so the pages are generated rather than written by hand. Re-run after
changing a catalog. Administrators can still edit the live catalog (Catalog admin page);
these pages describe the code defaults.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "user" / "parameters"
PROFILE_ORDER = ("quick", "standard", "accurate", "high_accuracy")


def _catalogs():
    sys.path.insert(0, str(ROOT))
    from backend.engines.workflow.adapters.abinit import catalog as abinit
    from backend.engines.workflow.adapters.aims import catalog as aims
    from backend.engines.workflow.adapters.cp2k import catalog as cp2k
    from backend.engines.workflow.adapters.forcefields import catalog as forcefields
    from backend.engines.workflow.adapters.lammps import catalog as lammps
    from backend.engines.workflow.adapters.qe import catalog as qe
    from backend.engines.workflow.adapters.vasp import catalog as vasp

    return [qe, abinit, cp2k, vasp, aims, forcefields, lammps]


def _cell(value) -> str:
    if value is None or value == "" or value == []:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(_cell(v) for v in value)
    return str(value).replace("|", "\\|").replace("\n", " ")


def _range(p: dict) -> str:
    if p.get("choices"):
        return ", ".join(
            (
                f"`{c['value']}` ({c.get('label', c['value'])})"
                if isinstance(c, dict)
                else f"`{c}`"
            )
            for c in p["choices"]
        )
    lo, hi = p.get("min"), p.get("max")
    if lo is None and hi is None:
        return ""
    return f"{'' if lo is None else lo} … {'' if hi is None else hi}"


def _applies(p: dict, names: dict[str, str]) -> str:
    applies = p.get("applies_to") or ["*"]
    if "*" in applies:
        return "all properties"
    return ", ".join(names.get(a, a) for a in applies)


def program_page(cat) -> str:
    prog = cat.PROGRAM
    names = {p["property_id"]: p.get("name", p["property_id"]) for p in cat.PROPERTIES}
    params = prog.get("parameter_schema") or []
    lines = [
        f"# {prog['name']}: properties, methods and input parameters",
        "",
        (
            "> Generated from"
            f" `backend/engines/workflow/adapters/{cat.PROGRAM_ID}/catalog.py` by"
            " `scripts/dev/gen_user_parameter_docs.py`. Do not edit by hand."
        ),
        "",
        prog.get("description", ""),
        "",
        f"Installed program: {prog.get('version_info', '')}",
        "",
    ]
    limit = (prog.get("resource_constraints") or {}).get("max_sites")
    if limit:
        lines += [f"Structures are limited to {limit} atoms for this program.", ""]

    lines += [
        "## Properties",
        "",
        (
            "Each property is one or more workflow stages. Stages shared by several"
            " selected properties (for example the relaxation) run only once. A"
            " property in status `testing` can only be run by administrators, as a test"
            " calculation, until it is validated on this cluster."
        ),
        "",
        "| Property | What it computes | Stages | Relaxation first | Status |",
        "|---|---|---|---|---|",
    ]
    for p in cat.PROPERTIES:
        lines.append(
            f"| **{_cell(p.get('name'))}** (`{p['property_id']}`) |"
            f" {_cell(p.get('description'))} | {_cell(p.get('stages'))} |"
            f" {_cell(p.get('relaxation'))} | {_cell(p.get('validation_status'))} |"
        )

    lines += [
        "",
        "## Methods (exchange-correlation and pseudopotentials)",
        "",
        "| Method | Category | Description | Relative cost |",
        "|---|---|---|---|",
    ]
    for m in cat.METHODS:
        lines.append(
            f"| **{_cell(m.get('name'))}** (`{m['method_id']}`) |"
            f" {_cell(m.get('category'))} | {_cell(m.get('description'))} |"
            f" ×{_cell(m.get('cost_factor', 1.0))} |"
        )

    profiles = {p["profile_id"]: p for p in cat.PROFILES}
    shown = [pid for pid in PROFILE_ORDER if pid in profiles]
    keys = sorted(
        {k for pid in shown for k in profiles[pid].get("defaults", {})},
        key=lambda k: next((i for i, p in enumerate(params) if p["key"] == k), 999),
    )
    labels = {p["key"]: p.get("label", p["key"]) for p in params}
    lines += [
        "",
        "## Profiles",
        "",
        (
            "A profile sets every parameter at once. Only the **Custom** profile lets"
            " you change single parameters (it starts from Standard)."
        ),
        "",
        "| Parameter | " + " | ".join(profiles[pid]["name"] for pid in shown) + " |",
        "|---|" + "---|" * len(shown),
    ]
    for k in keys:
        lines.append(
            f"| {_cell(labels.get(k, k))} (`{k}`) | "
            + " | ".join(
                _cell(profiles[pid].get("defaults", {}).get(k)) for pid in shown
            )
            + " |"
        )

    lines += [
        "",
        "## Parameters",
        "",
        (
            "*Keyword* is the name in the program's own input file (empty when the"
            " platform uses the value itself, for example to build the k-point mesh)."
            " *Advanced* parameters are folded away on the Submit page."
        ),
        "",
    ]
    for adv in (False, True):
        group = [p for p in params if bool(p.get("advanced")) == adv]
        if not group:
            continue
        lines += [
            f"### {'Advanced' if adv else 'Main'} parameters",
            "",
            (
                "| Parameter | Keyword | Type / unit | Allowed | Default | Recommended"
                " | Used for | Meaning |"
            ),
            "|---|---|---|---|---|---|---|---|",
        ]
        for p in group:
            kind = _cell(p.get("type")) + (f" ({p['unit']})" if p.get("unit") else "")
            lines.append(
                f"| **{_cell(p.get('label'))}** (`{p['key']}`) |"
                f" {_cell(p.get('program_key'))} | {kind} | {_cell(_range(p))} |"
                f" {_cell(p.get('default'))} | {_cell(p.get('recommended'))} |"
                f" {_cell(_applies(p, names))} | {_cell(p.get('description'))} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    index = [
        "# Input parameters per program",
        "",
        (
            "> Generated by `scripts/dev/gen_user_parameter_docs.py` from the catalog"
            " code."
        ),
        "",
        "| Program | Properties | Methods | Parameters |",
        "|---|---|---|---|",
    ]
    for cat in _catalogs():
        page = OUT / f"{cat.PROGRAM_ID}.md"
        page.write_text(program_page(cat))
        index.append(
            f"| [{cat.PROGRAM['name']}]({page.name}) | {len(cat.PROPERTIES)} |"
            f" {len(cat.METHODS)} | {len(cat.PROGRAM.get('parameter_schema') or [])} |"
        )
        print(page)
    (OUT / "README.md").write_text("\n".join(index) + "\n")


if __name__ == "__main__":
    main()
