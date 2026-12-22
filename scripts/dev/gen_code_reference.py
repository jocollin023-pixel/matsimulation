"""Generate docs/developer/code-reference.md: one entry per source file, from the code
itself.

    python3 scripts/dev/gen_code_reference.py            # rewrite the reference
    python3 scripts/dev/gen_code_reference.py --check    # exit 1 if it is out of date
                                                         (CI)

Each Python module is described by its module docstring and the first line of the
docstring of every public class and function (methods of public classes included). Shell
scripts and templates are described by their leading comment block. A module without a
docstring is listed with a generic description for the usual Django files (urls.py,
apps.py, __init__.py) and flagged otherwise, so missing documentation is visible.
Nothing is imported: the files are parsed with ``ast``, so the script needs only the
standard library and runs anywhere.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "developer" / "code-reference.md"

# (title, directory, intro). Order is the reading order of the reference.
SECTIONS = [
    (
        "Backend configuration",
        "backend/config",
        "Django settings, URL root, WSGI/ASGI entry points.",
    ),
    (
        "Shared backend helpers",
        "backend/common",
        "Database access, errors, pagination, throttling, time helpers.",
    ),
    (
        "Backend apps",
        "backend/apps",
        (
            "One Django app per feature: views (HTTP), services (logic), repositories "
            "(MongoDB)."
        ),
    ),
    (
        "Workflow engine",
        "backend/engines",
        (
            "Program adapters, planning, estimation, status mapping, results. "
            "No Django: the workers import this package too."
        ),
    ),
    (
        "Integrations",
        "backend/integrations",
        (
            "MongoDB client and indexes, jobflow-remote gateway, Slurm "
            "monitoring, external services."
        ),
    ),
    (
        "Frontend",
        "frontend",
        "The Dash web application: pages, callbacks, components, API client.",
    ),
    (
        "Shared enums and contracts",
        "shared",
        "Types used by both the backend and the frontend.",
    ),
    (
        "Setup scripts",
        "scripts/setup",
        "Site configuration, data preparation, single-node and cluster setup.",
    ),
    (
        "Deployment checks",
        "scripts/deploy",
        "Checks run on the cluster after installation.",
    ),
    ("Developer scripts", "scripts/dev", "Local development servers and helper tools."),
    (
        "Deployment templates",
        "deploy",
        "Templates rendered by scripts/setup/configure.py and server settings.",
    ),
]
SKIP_PARTS = {"__pycache__", "migrations", "node_modules", ".venv", "assets"}
GENERIC = {
    "urls.py": "URL routes of this app (path → view class).",
    "apps.py": "Django AppConfig of this app.",
    "__init__.py": "Package marker.",
}
MAX_DOC_LINES = 40


def _first_line(doc: str | None) -> str:
    return (doc or "").strip().splitlines()[0].strip() if doc and doc.strip() else ""


def _python_entry(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return [f"*Could not be parsed: {exc}*"]
    doc = ast.get_docstring(tree)
    lines: list[str] = []
    if doc:
        body = doc.strip().splitlines()
        if len(body) > MAX_DOC_LINES:
            body = [*body[:MAX_DOC_LINES], "…"]
        lines += ["", *[f"> {ln}" if ln.strip() else ">" for ln in body]]
    else:
        generic = GENERIC.get(path.name)
        if generic:
            lines += ["", generic]
        elif path.name != "__init__.py":
            lines += ["", "*No module docstring.*"]
    items: list[str] = []
    for node in tree.body:
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and not node.name.startswith("_"):
            items.append(
                f"- `{node.name}()`"
                + (
                    f": {_first_line(ast.get_docstring(node))}"
                    if ast.get_docstring(node)
                    else ""
                )
            )
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            items.append(
                f"- class `{node.name}`"
                + (
                    f": {_first_line(ast.get_docstring(node))}"
                    if ast.get_docstring(node)
                    else ""
                )
            )
            for sub in node.body:
                if (
                    isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and not sub.name.startswith("_")
                    and ast.get_docstring(sub)
                ):
                    items.append(
                        f"  - `{sub.name}()`: {_first_line(ast.get_docstring(sub))}"
                    )
    if items:
        lines += ["", *items]
    return lines


def _comment_entry(path: Path) -> list[str]:
    """The leading comment block of a shell script, YAML or unit file."""
    try:
        text = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        return []
    block = []
    for ln in text:
        if ln.startswith("#!"):
            continue
        if ln.startswith("#"):
            block.append(ln.lstrip("#").strip())
        elif block or ln.strip():
            break
    block = [b for b in block if b][:MAX_DOC_LINES]
    return ["", *[f"> {b}" for b in block]] if block else ["", "*No header comment.*"]


def _files(directory: Path) -> list[Path]:
    exts = {".py", ".sh", ".yaml", ".yml", ".service", ".example"}
    return sorted(
        p
        for p in directory.rglob("*")
        if p.is_file()
        and p.suffix in exts
        and not (SKIP_PARTS & set(p.relative_to(ROOT).parts))
    )


def render() -> str:
    out = [
        "# Code reference",
        "",
        "One entry per source file, generated from the module docstrings by",
        (
            "`scripts/dev/gen_code_reference.py`. Do not edit by hand: improve the"
            " docstring and regenerate."
        ),
        (
            "For how the parts fit together, read [the"
            " architecture](../project%20overview/architecture.md) first."
        ),
        "",
    ]
    out += ["## Contents", ""]
    for title, rel, _ in SECTIONS:
        anchor = title.lower().replace(" ", "-")
        out.append(f"- [{title}](#{anchor}) (`{rel}/`)")
    for title, rel, intro in SECTIONS:
        directory = ROOT / rel
        if not directory.is_dir():
            continue
        out += ["", f"## {title}", "", intro]
        current_group = None
        for path in _files(directory):
            relpath = path.relative_to(ROOT)
            group = str(relpath.parent)
            if group != current_group:
                out += ["", f"### `{group}/`"]
                current_group = group
            out += ["", f"#### `{relpath}`"]
            out += _python_entry(path) if path.suffix == ".py" else _comment_entry(path)
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="fail if the reference is out of date"
    )
    args = parser.parse_args()
    text = render()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print(
                f"{OUT.relative_to(ROOT)} is out of date: run"
                " scripts/dev/gen_code_reference.py",
                file=sys.stderr,
            )
            return 1
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({text.count(chr(10))} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
