"""Custom workflow pages (next.md D): list, step-card editor, check/save/duplicate, run and share.

The step cards are rendered from the ``wf-steps`` store only when steps are loaded, added or
removed. Typing changes only the inputs, and every action rebuilds the steps from the inputs'
current values (:func:`collect_steps`), so focus and edits are never lost to a re-render.
"""

from __future__ import annotations

import uuid

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.components.calculation_table import calculation_table
from frontend.components.common import alert, fmt_time, login_required_notice
from frontend.components.submission import material_option
from frontend.components.workflow_graph import workflow_figure

OUTPUT_LABELS = {"structure": "structure", "charge_density": "charge density", "wavefunction": "wavefunction"}
PROGRAM_LABELS = {"qe": "QE", "vasp": "VASP", "generic": "Generic"}
SCRIPT = "run.sh"   # the command file of a generic step; its other file is the input, named by the user


def _input_name(files: dict) -> str | None:
    return next((name for name in files if name != SCRIPT), None)


def _expired():
    auth_session.logout_session()
    return login_required_notice()


def _call(fn):
    try:
        return fn(session_client()), None
    except AuthExpired:
        return None, _expired()
    except ApiError as exc:
        return None, alert(error_message(exc))


# --- list ------------------------------------------------------------------------------------------

@callback(Output("wf-list-body", "children"), Input("wf-list-refresh", "n_intervals"))
def load_list(_n):
    data, err = _call(lambda c: c.custom_workflows())
    if err:
        return err
    if not data:
        return html.Div("No workflows yet.", className="text-muted")
    rows = [html.Tr([html.Td(dcc.Link(w["name"], href=f"/workflows/{w['workflow_id']}")),
                     html.Td(", ".join(PROGRAM_LABELS.get(p, p.upper()) for p in w["programs"])), html.Td(w["n_steps"]),
                     html.Td(f"v{w['version']}"), html.Td("yours" if w["is_owner"] else "shared with you"),
                     html.Td(fmt_time(w.get("updated_at")), className="small")]) for w in data]
    return dbc.Table([html.Thead(html.Tr([html.Th(h) for h in ("Name", "Programs", "Steps", "Version", "",
                                                                "Updated")])), html.Tbody(rows)],
                     size="sm", hover=True, responsive=True)


# --- editor: loading and the step cards ------------------------------------------------------------

def uses_options(steps: list[dict], index: int, templates: dict) -> list[dict]:
    me = steps[index]
    consumes = set((templates.get(me["program_id"]) or {}).get("consumes", []))
    options = []
    for j, other in enumerate(steps):
        if j == index or not other.get("key"):
            continue
        for out in (templates.get(other["program_id"]) or {}).get("outputs", []):
            if out in consumes and (out == "structure" or other["program_id"] == me["program_id"]):
                options.append({"label": f"{OUTPUT_LABELS[out]} of {other['key']}", "value": f"{other['key']}:{out}"})
    return options


def step_card(index: int, step: dict, steps: list[dict], templates: dict) -> dbc.Card:
    res = step.get("resources") or {}
    files = step.get("files") or {}
    placeholders = (templates.get(step["program_id"]) or {}).get("placeholders", [])
    generic = step["program_id"] == "generic"
    program = PROGRAM_LABELS.get(step["program_id"], step["program_id"].upper())
    return dbc.Card([
        dbc.CardHeader(html.Div([
            html.Span(f"Step {index + 1} · {program}", className="fw-semibold"),
            dbc.Button("Remove", id={"type": "wf-remove", "index": index}, size="sm", color="link", n_clicks=0,
                       className="p-0 text-danger"),
        ], className="d-flex justify-content-between")),
        dbc.CardBody([
            dbc.Row([
                dbc.Col(dbc.Input(id={"type": "wf-field", "index": index, "field": "key"}, value=step.get("key"),
                                  placeholder="key (e.g. scf)", size="sm"), md=3),
                dbc.Col(dbc.Input(id={"type": "wf-field", "index": index, "field": "label"},
                                  value=step.get("label"), placeholder="Label", size="sm"), md=5),
                dbc.Col(dbc.Input(id={"type": "wf-field", "index": index, "field": "nodes"}, type="number", min=1,
                                  value=res.get("nodes", 1), size="sm"), md=2),
                dbc.Col(dbc.Input(id={"type": "wf-field", "index": index, "field": "walltime"}, type="number",
                                  min=0.1, step=0.1, value=res.get("walltime_hours", 1), size="sm"), md=2),
            ], className="g-2 mb-1"),
            html.Div("key · label · nodes · walltime (h)", className="small text-muted mb-2"),
            dbc.Label("Uses from earlier steps", className="small mb-0"),
            dbc.Checklist(id={"type": "wf-uses", "index": index}, options=uses_options(steps, index, templates),
                          value=[f"{u['step']}:{u['output']}" for u in step.get("uses") or []], inline=True,
                          className="small mb-2"),
            html.Div([
                dbc.Label("Input file name", className="small mb-0"),
                dbc.Input(id={"type": "wf-field", "index": index, "field": "input_name"},
                          value=_input_name(files) or "input.in", placeholder="e.g. input.inp", size="sm",
                          maxLength=64, className="mb-1", style={"maxWidth": "18rem"}),
                html.Div("run.sh runs with bash in the job directory. Write output.cif to pass a structure on.",
                         className="small text-muted mb-2"),
            ]) if generic else None,
            *[html.Div([dbc.Label(name, className="small mb-0 fw-semibold"),
                        dbc.Textarea(id={"type": "wf-file", "index": index, "file": name}, value=text,
                                     className="font-monospace small", style={"minHeight": "180px"},
                                     spellCheck=False)], className="mb-2")
              for name, text in files.items()],
            html.Div(["Filled in on the compute node: ", *[html.Code("{{" + p + "}}", className="me-1")
                                                           for p in placeholders]],
                     className="small text-muted") if placeholders else None,
        ]),
    ], className="shadow-sm mb-3")


def collect_steps(steps, field_ids, field_values, file_ids, file_values, uses_ids, uses_values) -> list[dict]:
    """The steps as currently typed in the cards (program and file names come from the store)."""
    out = [{"key": None, "label": None, "program_id": s["program_id"], "method_id": s.get("method_id"),
            "files": dict(s.get("files") or {}), "uses": [], "resources": dict(s.get("resources") or {})}
           for s in steps or []]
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
            out[uid["index"]]["uses"] = [{"step": v.split(":", 1)[0], "output": v.split(":", 1)[1]}
                                         for v in values or []]
    for fid, value in zip(field_ids or [], field_values or []):     # rename a generic step's input file
        if fid["field"] != "input_name" or fid["index"] >= len(out):
            continue
        files = out[fid["index"]]["files"]
        old, new = _input_name(files), (value or "").strip()
        if old and new and new != old and new != SCRIPT and new not in files:
            out[fid["index"]]["files"] = {(new if name == old else name): text for name, text in files.items()}
    return out


STEP_STATES = [State({"type": "wf-field", "index": ALL, "field": ALL}, "id"),
               State({"type": "wf-field", "index": ALL, "field": ALL}, "value"),
               State({"type": "wf-file", "index": ALL, "file": ALL}, "id"),
               State({"type": "wf-file", "index": ALL, "file": ALL}, "value"),
               State({"type": "wf-uses", "index": ALL}, "id"),
               State({"type": "wf-uses", "index": ALL}, "value")]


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
        return (no_update,) * 7 + (_expired(),)
    except ApiError as exc:
        return (no_update,) * 7 + (alert(error_message(exc)),)
    options = [material_option(m) for m in materials]
    key = uuid.uuid4().hex
    if workflow is None:
        return templates, [], "", "", "New workflow (not saved yet).", options, key, None
    meta = (f"Version {workflow['version']} · owner {workflow.get('owner')}"
            + (f" · shared with {', '.join(workflow['shared_with'])}" if workflow.get("shared_with") else "")
            + ("" if workflow["is_owner"] else " · read-only for you: duplicate it to edit"))
    return (templates, workflow["steps"], workflow["name"], workflow.get("description", ""), meta, options, key,
            calculation_table(runs) if runs else html.Div("No runs yet.", className="small text-muted"))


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
    *STEP_STATES,
    prevent_initial_call=True,
)
def add_or_remove(add_clicks, remove_clicks, steps, templates, *states):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not (any(add_clicks or []) or any(remove_clicks or [])):
        return no_update
    current = collect_steps(steps, *states)
    if trigger["type"] == "wf-add":
        program = trigger["program"]
        n = len(current) + 1
        current.append({"key": f"step{n}", "label": f"Step {n}", "program_id": program, "method_id": None,
                        "files": dict(((templates or {}).get(program) or {}).get("files", {})), "uses": [],
                        "resources": {"nodes": 1, "walltime_hours": 1}})
    else:
        removed = current.pop(trigger["index"])
        for s in current:
            s["uses"] = [u for u in s["uses"] if u["step"] != removed.get("key")]
    return current


# --- editor: actions ---------------------------------------------------------------------------------

@callback(
    Output("wf-graph", "children"),
    Output("wf-alert", "children"),
    Input("wf-validate", "n_clicks"),
    Input("wf-steps", "data"),
    *STEP_STATES,
    prevent_initial_call=True,
)
def check(_n, steps, *states):
    current = collect_steps(steps, *states) if ctx.triggered_id == "wf-validate" else (steps or [])
    if not current:
        return None, None
    body, err = _call(lambda c: c.validate_custom_workflow(current))
    if err:
        return no_update, err
    if not body["valid"]:
        return no_update, alert(html.Ul([html.Li(e) for e in body["errors"]], className="mb-0"), "warning") \
            if ctx.triggered_id == "wf-validate" else None
    graph = dcc.Graph(figure=workflow_figure(body["plan"], height=260), config={"displayModeBar": False})
    hours = body["plan"]["estimate"]["total_core_hours"]
    note = alert(f"The workflow is valid · about {hours:g} core-hours.", "success") \
        if ctx.triggered_id == "wf-validate" else None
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
def save_or_duplicate(save_clicks, dup_clicks, workflow_id, name, description, steps, *states):
    trigger = ctx.triggered_id
    if trigger == "wf-duplicate":
        if not dup_clicks or not workflow_id:
            return alert("Save the workflow first.", "warning"), no_update, no_update
        wf, err = _call(lambda c: c.duplicate_custom_workflow(workflow_id))
        return (err, no_update, no_update) if err else (None, f"/workflows/{wf['workflow_id']}", no_update)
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
    return alert(f"Saved as version {wf['version']}.", "success"), no_update, wf["steps"]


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
    calc, err = _call(lambda c: c.run_custom_workflow(workflow_id, material_id, f"{key}-{material_id}"[:100]))
    if err:
        return err
    return alert(["Submitted: ", dcc.Link(html.Code(calc["calculation_id"]), href=f"/calculations/"
                                                                                  f"{calc['calculation_id']}"),
                  f" ({calc['status'].replace('_', ' ')})."], "success")


@callback(
    Output("wf-share-alert", "children"),
    Input("wf-share", "n_clicks"),
    State("wf-id", "data"),
    State("wf-share-user", "value"),
    prevent_initial_call=True,
)
def share(n, workflow_id, username):
    if not n or not workflow_id or not (username or "").strip():
        return alert("Save the workflow and enter an expert's username.", "warning") if n else no_update
    wf, err = _call(lambda c: c.share_custom_workflow(workflow_id, [username.strip()]))
    return err or alert(f"Shared with {', '.join(wf['shared_with'])}.", "success")
