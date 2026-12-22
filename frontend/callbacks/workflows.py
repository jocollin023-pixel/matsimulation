"""Custom workflow pages (next.md D): list, step-card editor, check/save/duplicate, run
and share.

The step cards are rendered from the ``wf-steps`` store only when steps or files are
loaded, added or removed. Typing changes only the inputs, and every action rebuilds the
steps from the inputs' current values (:func:`collect_steps`), so focus and edits are
never lost to a re-render.

A step has its program's required files and any further input files the user adds
(blank, or uploaded several at a time), renames or removes. Under "Uses from earlier
steps" every step can also take the **result files** of any other step: they are copied
into its job directory before it runs, and its own input files win on a name clash.
"""

from __future__ import annotations

import base64
import binascii
import re
import uuid

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.callbacks.submission import decode_upload
from frontend.components.calculation_table import calculation_table
from frontend.components.common import alert, fmt_time
from frontend.components.submission import material_option
from frontend.components.workflow_graph import workflow_figure
from frontend.pages.workflows import MAX_UPLOAD_BYTES

OUTPUT_LABELS = {
    "structure": "structure",
    "charge_density": "charge density",
    "wavefunction": "wavefunction",
    "files": "result files",
}
PROGRAM_LABELS = {"qe": "QE", "vasp": "VASP", "generic": "Generic"}
# Fallbacks when the templates do not say (the backend's runners are authoritative).
REQUIRED = {
    "qe": ["pw.in"],
    "vasp": ["INCAR", "KPOINTS", "POSCAR"],
    "generic": ["run.sh"],
}
MAX_FILES, MAX_FILE_BYTES = 10, 100_000
RESULT_FILES_HELP = (
    "Result files: every file that step left in its job directory is copied into this"
    " step's directory before it runs; this step's own input files win on a name clash."
)


def required_files(program_id: str, templates: dict) -> list[str]:
    return list(
        (templates.get(program_id) or {}).get("required")
        or REQUIRED.get(program_id, [])
    )


def _limits(program_id: str, templates: dict) -> tuple[int, int, set[str]]:
    t = templates.get(program_id) or {}
    return (
        t.get("max_files", MAX_FILES),
        t.get("max_file_bytes", MAX_FILE_BYTES),
        set(t.get("reserved") or []),
    )


def _call(fn):
    try:
        return fn(session_client()), None
    except AuthExpired:
        return None, session_expired()
    except ApiError as exc:
        return None, alert(error_message(exc))


# --- list -----------------------------------------------------------------------------


@callback(Output("wf-list-body", "children"), Input("wf-list-refresh", "n_intervals"))
def load_list(_n):
    data, err = _call(lambda c: c.custom_workflows())
    if err:
        return err
    if not data:
        return html.Div("No workflows yet.", className="text-muted")
    rows = [
        html.Tr(
            [
                html.Td(dcc.Link(w["name"], href=f"/workflows/{w['workflow_id']}")),
                html.Td(
                    ", ".join(PROGRAM_LABELS.get(p, p.upper()) for p in w["programs"])
                ),
                html.Td(w["n_steps"]),
                html.Td(f"v{w['version']}"),
                html.Td("yours" if w["is_owner"] else "shared with you"),
                html.Td(fmt_time(w.get("updated_at")), className="small"),
            ]
        )
        for w in data
    ]
    return dbc.Table(
        [
            html.Thead(
                html.Tr(
                    [
                        html.Th(h)
                        for h in ("Name", "Programs", "Steps", "Version", "", "Updated")
                    ]
                )
            ),
            html.Tbody(rows),
        ],
        size="sm",
        hover=True,
        responsive=True,
    )


# --- editor: loading and the step cards -----------------------------------------------


def uses_options(steps: list[dict], index: int, templates: dict) -> list[dict]:
    me = steps[index]
    consumes = set((templates.get(me["program_id"]) or {}).get("consumes", []))
    options = []
    for j, other in enumerate(steps):
        if j == index or not other.get("key"):
            continue
        for out in (templates.get(other["program_id"]) or {}).get("outputs", []):
            if out in consumes and (
                out == "structure" or other["program_id"] == me["program_id"]
            ):
                options.append(
                    {
                        "label": f"{OUTPUT_LABELS[out]} of {other['key']}",
                        "value": f"{other['key']}:{out}",
                    }
                )
        # result files: from any step, whatever its program
        options.append(
            {
                "label": f"result files of {other['key']}",
                "value": f"{other['key']}:files",
            }
        )
    return options


def _field(index: int, field: str, label: str, *, md: int, **props) -> dbc.Col:
    """One labelled input of a step card (the label sits right above its own box)."""
    field_id = {"type": "wf-field", "index": index, "field": field}
    return dbc.Col(
        [
            dbc.Label(label, className="msp-wf-field-label"),
            dbc.Input(id=field_id, size="sm", **props),
        ],
        md=md,
    )


def structure_source(step: dict) -> str | None:
    return next(
        (u["step"] for u in step.get("uses") or [] if u.get("output") == "structure"),
        None,
    )


IMPORTS = {
    "qe": ("pw.in", "ATOMIC_POSITIONS", "species, cell and atomic positions"),
    "vasp": ("POSCAR", "POSCAR", "species, lattice and positions"),
}


def structure_note(step: dict) -> html.Div:
    """Where a QE or VASP step's structure comes from: an earlier step, the imported
    material, or not chosen yet."""
    file_name, placeholder, what = IMPORTS[step["program_id"]]
    source = structure_source(step)
    text = (step.get("files") or {}).get(file_name, "")
    if source:
        note = f"Structure: from step {source}, filled in on the compute node."
    elif not text.strip() or re.search(r"\{\{\s*" + placeholder + r"\s*\}\}", text):
        note = f"Structure: choose or upload a material to import its {what}."
    else:
        note = (
            f"Structure: imported from the material ({what} are in {file_name} below)."
        )
    return html.Div(note, className="small text-muted mb-2")


def file_block(index: int, name: str, text: str, *, required: bool) -> html.Div:
    """One input file of a step: a required file by its fixed name, or a file of the
    user's with a name box and a remove button."""
    if required:
        head = dbc.Label(name, className="small mb-0 fw-semibold")
    else:
        head = html.Div(
            [
                dbc.Input(
                    id={"type": "wf-fname", "index": index, "file": name},
                    value=name,
                    size="sm",
                    maxLength=64,
                    placeholder="file name",
                    style={"maxWidth": "18rem"},
                ),
                dbc.Button(
                    "Remove",
                    id={"type": "wf-rmfile", "index": index, "file": name},
                    size="sm",
                    color="link",
                    n_clicks=0,
                    className="p-0 text-danger small",
                ),
            ],
            className="d-flex align-items-center gap-2 mb-1",
        )
    height = (
        "320px" if name in ("pw.in", "POSCAR") else "180px" if required else "140px"
    )
    return html.Div(
        [
            head,
            dbc.Textarea(
                id={"type": "wf-file", "index": index, "file": name},
                value=text,
                className="font-monospace small",
                style={"minHeight": height},
                spellCheck=False,
            ),
        ],
        className="mb-2",
    )


def step_card(index: int, step: dict, steps: list[dict], templates: dict) -> dbc.Card:
    res = step.get("resources") or {}
    files = step.get("files") or {}
    files_text = "\n".join(files.values())
    present = list(dict.fromkeys(re.findall(r"\{\{\s*([A-Z_]+)\s*\}\}", files_text)))
    placeholders = (
        present
        if files_text.strip()
        else (templates.get(step["program_id"]) or {}).get("placeholders", [])
    )
    generic = step["program_id"] == "generic"
    program = PROGRAM_LABELS.get(step["program_id"], step["program_id"].upper())
    required = required_files(step["program_id"], templates)
    max_files, max_bytes, _ = _limits(step["program_id"], templates)
    uses = [f"{u['step']}:{u['output']}" for u in step.get("uses") or []]
    return dbc.Card(
        [
            dbc.CardHeader(
                html.Div(
                    [
                        html.Span(
                            f"Step {index + 1} · {program}", className="fw-semibold"
                        ),
                        dbc.Button(
                            "Remove",
                            id={"type": "wf-remove", "index": index},
                            size="sm",
                            color="link",
                            n_clicks=0,
                            className="p-0 text-danger",
                        ),
                    ],
                    className="d-flex justify-content-between",
                )
            ),
            dbc.CardBody(
                [
                    dbc.Row(
                        [
                            _field(
                                index,
                                "key",
                                "Key",
                                md=3,
                                value=step.get("key"),
                                placeholder="e.g. scf",
                            ),
                            _field(
                                index,
                                "label",
                                "Label",
                                md=5,
                                value=step.get("label"),
                                placeholder="e.g. SCF",
                            ),
                            _field(
                                index,
                                "nodes",
                                "Nodes",
                                md=2,
                                value=res.get("nodes", 1),
                                type="number",
                                min=1,
                            ),
                            _field(
                                index,
                                "walltime",
                                "Walltime (h)",
                                md=2,
                                value=res.get("walltime_hours", 1),
                                type="number",
                                min=0.1,
                                step=0.1,
                            ),
                        ],
                        className="g-2 mb-2",
                    ),
                    structure_note(step) if step["program_id"] in IMPORTS else None,
                    dbc.Label("Uses from earlier steps", className="small mb-0"),
                    dbc.Checklist(
                        id={"type": "wf-uses", "index": index},
                        options=uses_options(steps, index, templates),
                        value=uses,
                        inline=True,
                        className="small mb-1",
                    ),
                    (
                        html.Div(RESULT_FILES_HELP, className="small text-muted mb-2")
                        if len(steps) > 1
                        else None
                    ),
                    (
                        html.Div(
                            "run.sh runs with bash in the job directory. Write output.cif"
                            " to pass a structure on.",
                            className="small text-muted mb-2",
                        )
                        if generic
                        else None
                    ),
                    html.Div(
                        [
                            html.Span("Input files", className="small fw-semibold"),
                            html.Span(
                                f" · {len(files)} of at most {max_files}",
                                className="small text-muted",
                            ),
                        ],
                        className="mb-1",
                    ),
                    *[
                        file_block(index, name, text, required=name in required)
                        for name, text in files.items()
                    ],
                    html.Div(
                        [
                            dbc.Button(
                                "+ Add file",
                                id={"type": "wf-addfile", "index": index},
                                size="sm",
                                color="outline-secondary",
                                n_clicks=0,
                                disabled=len(files) >= max_files,
                            ),
                            dcc.Upload(
                                dbc.Button(
                                    "Upload files",
                                    size="sm",
                                    color="outline-secondary",
                                    disabled=len(files) >= max_files,
                                ),
                                id={"type": "wf-upload", "index": index},
                                multiple=True,
                                max_size=MAX_UPLOAD_BYTES,
                                disabled=len(files) >= max_files,
                            ),
                            html.Span(
                                f"Text files up to {max_bytes // 1000} kB each; one with"
                                " the same name is replaced.",
                                className="small text-muted",
                            ),
                        ],
                        className="d-flex align-items-center gap-2 mb-2",
                    ),
                    (
                        html.Div(
                            [
                                "Filled in on the compute node: ",
                                *[
                                    html.Code("{{" + p + "}}", className="me-1")
                                    for p in placeholders
                                ],
                            ],
                            className="small text-muted",
                        )
                        if placeholders
                        else None
                    ),
                ]
            ),
        ],
        className="shadow-sm mb-3",
    )


def collect_steps(
    steps,
    field_ids,
    field_values,
    file_ids,
    file_values,
    uses_ids,
    uses_values,
    fname_ids=None,
    fname_values=None,
) -> list[dict]:
    """The steps as currently typed in the cards (program and file names come from
    the store; the user's own files are renamed from their name boxes)."""
    out = [
        {
            "key": None,
            "label": None,
            "program_id": s["program_id"],
            "method_id": s.get("method_id"),
            "files": dict(s.get("files") or {}),
            "uses": [],
            "resources": dict(s.get("resources") or {}),
        }
        for s in steps or []
    ]
    for fid, value in zip(field_ids or [], field_values or []):
        if fid["index"] >= len(out):
            continue
        step = out[fid["index"]]
        if fid["field"] in ("key", "label"):
            step[fid["field"]] = (value or "").strip() or None
        elif fid["field"] == "nodes":
            step["resources"]["nodes"] = value
        elif fid["field"] == "walltime":
            step["resources"]["walltime_hours"] = value
    for fid, value in zip(file_ids or [], file_values or []):
        if fid["index"] < len(out):
            out[fid["index"]]["files"][fid["file"]] = value or ""
    for uid, values in zip(uses_ids or [], uses_values or []):
        if uid["index"] < len(out):
            out[uid["index"]]["uses"] = [
                {"step": v.split(":", 1)[0], "output": v.split(":", 1)[1]}
                for v in values or []
            ]
    renames: dict[int, dict[str, str]] = {}
    for fid, value in zip(fname_ids or [], fname_values or []):
        new = (value or "").strip()
        if fid["index"] < len(out) and new and new != fid["file"]:
            renames.setdefault(fid["index"], {})[fid["file"]] = new
    # a clash with another file keeps the old name
    for (
        index,
        mapping,
    ) in renames.items():
        files = out[index]["files"]
        taken = set(files)
        renamed = {}
        for name, text in files.items():
            new = mapping.get(name)
            if new and new not in taken and new not in renamed:
                taken.discard(name)
                taken.add(new)
                name = new
            renamed[name] = text
        out[index]["files"] = renamed
    return out


STEP_STATES = [
    State({"type": "wf-field", "index": ALL, "field": ALL}, "id"),
    State({"type": "wf-field", "index": ALL, "field": ALL}, "value"),
    State({"type": "wf-file", "index": ALL, "file": ALL}, "id"),
    State({"type": "wf-file", "index": ALL, "file": ALL}, "value"),
    State({"type": "wf-uses", "index": ALL}, "id"),
    State({"type": "wf-uses", "index": ALL}, "value"),
    State({"type": "wf-fname", "index": ALL, "file": ALL}, "id"),
    State({"type": "wf-fname", "index": ALL, "file": ALL}, "value"),
]


@callback(
    Output("wf-templates", "data"),
    Output("wf-steps", "data"),
    Output("wf-name", "value"),
    Output("wf-description", "value"),
    Output("wf-meta", "children"),
    Output("wf-run-material", "options"),
    Output("wf-run-key", "data"),
    Output("wf-runs", "children"),
    Input("wf-id", "data"),
)
def load_editor(workflow_id):
    try:
        client = session_client()
        templates = client.custom_workflow_templates()
        materials = client.list_materials().get("results", [])
        workflow = client.custom_workflow(workflow_id) if workflow_id else None
        runs = client.custom_workflow_runs(workflow_id) if workflow_id else []
    except AuthExpired:
        return (no_update,) * 7 + (session_expired(),)
    except ApiError as exc:
        return (no_update,) * 7 + (alert(error_message(exc)),)
    options = [material_option(m) for m in materials]
    key = uuid.uuid4().hex
    if workflow is None:
        return (
            templates,
            [],
            "",
            "",
            "New workflow (not saved yet).",
            options,
            key,
            None,
        )
    meta = (
        f"Version {workflow['version']} · owner {workflow.get('owner')}"
        + (
            f" · shared with {', '.join(workflow['shared_with'])}"
            if workflow.get("shared_with")
            else ""
        )
        + ("" if workflow["is_owner"] else " · read-only for you: duplicate it to edit")
    )
    return (
        templates,
        workflow["steps"],
        workflow["name"],
        workflow.get("description", ""),
        meta,
        options,
        key,
        (
            calculation_table(runs)
            if runs
            else html.Div("No runs yet.", className="small text-muted")
        ),
    )


@callback(
    Output("wf-step-cards", "children"),
    Input("wf-steps", "data"),
    State("wf-templates", "data"),
)
def render_cards(steps, templates):
    if not steps:
        return html.Div("Add a step to start.", className="text-muted")
    return [step_card(i, s, steps, templates or {}) for i, s in enumerate(steps)]


@callback(
    Output("wf-steps", "data", allow_duplicate=True),
    Input({"type": "wf-add", "program": ALL}, "n_clicks"),
    Input({"type": "wf-remove", "index": ALL}, "n_clicks"),
    State("wf-steps", "data"),
    State("wf-templates", "data"),
    State("wf-run-material", "value"),
    *STEP_STATES,
    prevent_initial_call=True,
)
def add_or_remove(add_clicks, remove_clicks, steps, templates, material_id, *states):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not (
        any(add_clicks or []) or any(remove_clicks or [])
    ):
        return no_update
    current = collect_steps(steps, *states)
    if trigger["type"] == "wf-add":
        program = trigger["program"]
        n = len(current) + 1
        current.append(
            {
                "key": f"step{n}",
                "label": f"Step {n}",
                "program_id": program,
                "method_id": None,
                "files": dict(((templates or {}).get(program) or {}).get("files", {})),
                "uses": [],
                "resources": {"nodes": 1, "walltime_hours": 1},
            }
        )
        if program in IMPORTS and material_id:
            current[-1]["files"] = (
                import_into(current[-1], material_id)[0] or current[-1]["files"]
            )
    else:
        removed = current.pop(trigger["index"])
        for s in current:
            s["uses"] = [u for u in s["uses"] if u["step"] != removed.get("key")]
    return current


# --- editor: a step's input files (add, upload, remove) -------------------------------


def _new_name(files: dict) -> str:
    n, name = 1, "input.in"
    while name in files:
        n += 1
        name = f"input{n}.in"
    return name


def safe_file_name(name: str) -> str:
    """An uploaded file's name as a step file name: letters, digits, '.', '_' and
    '-', starting with a letter or digit (directories dropped)."""
    base = re.split(r"[\\/]", name or "")[-1]
    return re.sub(r"^[^A-Za-z0-9]+", "", re.sub(r"[^A-Za-z0-9._-]", "_", base))[:64]


def decode_text_file(contents: str, max_bytes: int) -> str:
    try:
        raw = base64.b64decode(contents.split(",", 1)[1], validate=True)
    except (IndexError, ValueError, binascii.Error) as exc:
        raise ValueError("could not be read") from exc
    if len(raw) > max_bytes:
        raise ValueError(f"is larger than {max_bytes // 1000} kB")
    if b"\x00" in raw:
        raise ValueError("is not a text file")
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(
        "is not a text file"
    )  # pragma: no cover - latin-1 decodes any bytes


def add_uploads(
    step: dict, uploads: list[tuple[str, str]], templates: dict
) -> list[str]:
    """Add uploaded (filename, contents) pairs to ``step``'s files; returns the
    problems, one per skipped file."""
    max_files, max_bytes, reserved = _limits(step["program_id"], templates)
    files, problems = step["files"], []
    for filename, contents in uploads:
        name = safe_file_name(filename)
        try:
            text = decode_text_file(contents, max_bytes)
        except ValueError as exc:
            problems.append(f"{filename} {exc}.")
            continue
        if not name or name in reserved:
            problems.append(f"{filename}: this file name cannot be used.")
        elif name not in files and len(files) >= max_files:
            problems.append(f"{filename}: a step has at most {max_files} files.")
        else:
            files[name] = (
                text  # a file of the same name (a required one too) is replaced
            )
    return problems


@callback(
    Output("wf-steps", "data", allow_duplicate=True),
    Output("wf-alert", "children", allow_duplicate=True),
    Input({"type": "wf-addfile", "index": ALL}, "n_clicks"),
    Input({"type": "wf-rmfile", "index": ALL, "file": ALL}, "n_clicks"),
    Input({"type": "wf-upload", "index": ALL}, "contents"),
    State({"type": "wf-upload", "index": ALL}, "filename"),
    State({"type": "wf-upload", "index": ALL}, "id"),
    State("wf-steps", "data"),
    State("wf-templates", "data"),
    *STEP_STATES,
    prevent_initial_call=True,
)
def edit_files(
    _add, _remove, contents, filenames, upload_ids, steps, templates, *states
):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not (
        ctx.triggered and ctx.triggered[0].get("value")
    ):
        # cards just rendered: nothing was clicked or dropped
        return (
            no_update,
            no_update,
        )
    current = collect_steps(steps, *states)
    index = trigger["index"]
    if index >= len(current):
        return no_update, no_update
    step, templates = current[index], templates or {}
    if trigger["type"] == "wf-addfile":
        if len(step["files"]) < _limits(step["program_id"], templates)[0]:
            step["files"][_new_name(step["files"])] = ""
        return current, None
    if trigger["type"] == "wf-rmfile":
        # by position: the file may have been renamed in its box since the card was
        # drawn
        stored = list(steps[index].get("files") or {})
        names = list(step["files"])
        if (
            trigger["file"] in stored
            and trigger["file"] not in required_files(step["program_id"], templates)
            and len(names) == len(stored)
        ):
            step["files"].pop(names[stored.index(trigger["file"])], None)
        return current, None
    position = next(
        (i for i, uid in enumerate(upload_ids or []) if uid["index"] == index), None
    )
    if position is None or not contents[position]:
        return no_update, no_update
    names = filenames[position] or []
    problems = add_uploads(step, list(zip(names, contents[position])), templates)
    added = len(names) - len(problems)
    note = alert(
        html.Div(
            [
                html.Div(
                    f"Step {step['key'] or index + 1}: added {added}"
                    f" file{'s' if added != 1 else ''}."
                ),
                (
                    html.Ul([html.Li(p) for p in problems], className="mb-0")
                    if problems
                    else None
                ),
            ]
        ),
        "warning" if problems else "success",
    )
    return current, note


# --- editor: material (upload, structure import into QE steps) ------------------------


def import_into(step: dict, material_id: str) -> tuple[dict | None, str | None]:
    """The step's files with the material's structure written in, or (None, error
    message)."""
    try:
        body = session_client().import_structure(
            step["program_id"], material_id, step.get("files") or {}
        )
    except AuthExpired:
        raise
    except ApiError as exc:
        return None, error_message(exc)
    return body["files"], None


@callback(
    Output("wf-material-upload-alert", "children"),
    Output("wf-run-material", "options", allow_duplicate=True),
    Output("wf-run-material", "value"),
    Input("wf-material-upload", "contents"),
    State("wf-material-upload", "filename"),
    prevent_initial_call=True,
)
def upload_material(contents, filename):
    if not contents or not filename:
        return no_update, no_update, no_update
    try:
        text = decode_upload(contents)
    except ValueError as exc:
        return alert(str(exc)), no_update, no_update
    try:
        client = session_client()
        result = client.upload_material(filename, text)
        materials = client.list_materials().get("results", [])
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(error_message(exc)), no_update, no_update
    material = result["material"]
    note = (
        f"Already in your materials as “{material['name']}”; selected."
        if result.get("duplicate")
        else f"Uploaded {material['formula']} from {filename}."
    )
    return (
        alert(note, "info" if result.get("duplicate") else "success"),
        [material_option(m) for m in materials],
        material["material_id"],
    )


@callback(
    Output("wf-steps", "data", allow_duplicate=True),
    Output("wf-material-info", "children"),
    Input("wf-run-material", "value"),
    State("wf-steps", "data"),
    *STEP_STATES,
    prevent_initial_call=True,
)
def choose_material(material_id, steps, *states):
    """Choosing a material writes its structure into every QE step that does not take
    one from an earlier step."""
    if not material_id:
        return no_update, None
    current = collect_steps(steps, *states)
    try:
        material = session_client().material(material_id)
        targets = [
            i
            for i, s in enumerate(current)
            if s["program_id"] in IMPORTS and not structure_source(s)
        ]
        problems = []
        for i in targets:
            files, err = import_into(current[i], material_id)
            if files is None:
                problems.append(f"Step {current[i]['key'] or i + 1}: {err}")
            else:
                current[i]["files"] = files
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    sg = (material.get("spacegroup") or {}).get("symbol")
    info = html.Div(
        [
            html.Div(
                [
                    html.Span(
                        material.get("formula") or material.get("name"),
                        className="fw-semibold",
                    ),
                    html.Span(
                        f" · {material.get('n_sites')} atoms"
                        + (f" · {sg}" if sg else ""),
                        className="text-muted",
                    ),
                ]
            ),
            html.Div(
                (
                    f"Structure imported into {len(targets) - len(problems)} "
                    f"step{'s' if len(targets) - len(problems) != 1 else ''}."
                    if targets
                    else "QE and VASP steps you add get this structure written in."
                ),
                className="text-muted mt-1",
            ),
            (
                alert(
                    html.Ul([html.Li(p) for p in problems], className="mb-0"), "warning"
                )
                if problems
                else None
            ),
        ]
    )
    return (current if targets else no_update), info


# --- editor: actions ------------------------------------------------------------------


@callback(
    Output("wf-graph", "children"),
    Output("wf-alert", "children"),
    Input("wf-validate", "n_clicks"),
    Input("wf-steps", "data"),
    *STEP_STATES,
    prevent_initial_call=True,
)
def check(_n, steps, *states):
    current = (
        collect_steps(steps, *states)
        if ctx.triggered_id == "wf-validate"
        else (steps or [])
    )
    if not current:
        return None, None
    body, err = _call(lambda c: c.validate_custom_workflow(current))
    if err:
        return no_update, err
    if not body["valid"]:
        return no_update, (
            alert(
                html.Ul([html.Li(e) for e in body["errors"]], className="mb-0"),
                "warning",
            )
            if ctx.triggered_id == "wf-validate"
            else None
        )
    graph = dcc.Graph(
        figure=workflow_figure(body["plan"], height=260),
        config={"displayModeBar": False},
    )
    hours = body["plan"]["estimate"]["total_core_hours"]
    note = (
        alert(f"The workflow is valid · about {hours:g} core-hours.", "success")
        if ctx.triggered_id == "wf-validate"
        else None
    )
    return graph, note


@callback(
    Output("wf-alert", "children", allow_duplicate=True),
    Output("wf-redirect", "href"),
    Output("wf-steps", "data", allow_duplicate=True),
    Input("wf-save", "n_clicks"),
    Input("wf-duplicate", "n_clicks"),
    State("wf-id", "data"),
    State("wf-name", "value"),
    State("wf-description", "value"),
    State("wf-steps", "data"),
    *STEP_STATES,
    prevent_initial_call=True,
)
def save_or_duplicate(
    save_clicks, dup_clicks, workflow_id, name, description, steps, *states
):
    trigger = ctx.triggered_id
    if trigger == "wf-duplicate":
        if not dup_clicks or not workflow_id:
            return alert("Save the workflow first.", "warning"), no_update, no_update
        wf, err = _call(lambda c: c.duplicate_custom_workflow(workflow_id))
        return (
            (err, no_update, no_update)
            if err
            else (None, f"/workflows/{wf['workflow_id']}", no_update)
        )
    if not save_clicks:
        return no_update, no_update, no_update
    current = collect_steps(steps, *states)
    payload = {"name": name or "", "description": description or "", "steps": current}
    if workflow_id:
        wf, err = _call(lambda c: c.save_custom_workflow(workflow_id, payload))
    else:
        wf, err = _call(lambda c: c.create_custom_workflow(payload))
    if err:
        return err, no_update, no_update
    if not workflow_id:
        return None, f"/workflows/{wf['workflow_id']}", no_update
    return (
        alert(f"Saved as version {wf['version']}.", "success"),
        no_update,
        wf["steps"],
    )


@callback(
    Output("wf-run-alert", "children"),
    Input("wf-run", "n_clicks"),
    State("wf-id", "data"),
    State("wf-run-material", "value"),
    State("wf-run-key", "data"),
    prevent_initial_call=True,
)
def run(n, workflow_id, material_id, key):
    if not n:
        return no_update
    if not workflow_id:
        return alert("Save the workflow before running it.", "warning")
    if not material_id:
        return alert("Choose a material.", "warning")
    calc, err = _call(
        lambda c: c.run_custom_workflow(
            workflow_id, material_id, f"{key}-{material_id}"[:100]
        )
    )
    if err:
        return err
    return alert(
        [
            "Submitted: ",
            dcc.Link(
                html.Code(calc["calculation_id"]),
                href=f"/calculations/{calc['calculation_id']}",
            ),
            f" ({calc['status'].replace('_', ' ')}).",
        ],
        "success",
    )


@callback(
    Output("wf-share-alert", "children"),
    Input("wf-share", "n_clicks"),
    State("wf-id", "data"),
    State("wf-share-user", "value"),
    prevent_initial_call=True,
)
def share(n, workflow_id, username):
    if not n or not workflow_id or not (username or "").strip():
        return (
            alert("Save the workflow and enter an expert's username.", "warning")
            if n
            else no_update
        )
    wf, err = _call(lambda c: c.share_custom_workflow(workflow_id, [username.strip()]))
    return err or alert(f"Shared with {', '.join(wf['shared_with'])}.", "success")
