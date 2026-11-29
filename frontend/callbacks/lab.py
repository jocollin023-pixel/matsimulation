"""Python Lab callbacks (pages/lab.py).

State lives in stores: ``lab-cells`` (the notebook's cells, re-rendered only when cells are loaded,
added, removed, moved or run), ``lab-meta`` (name, project, the project's notebooks, connected
result) and ``lab-queue`` (cell ids waiting to run). Typing changes only the text areas; every
action first collects their current text (:func:`collect`), so edits are never lost to a re-render.

Running: "Run all" and each cell's ▷ put cells in the queue. The ``lab-exec`` interval then runs
one cell per tick, one request each (a cell may take up to the backend's cell timeout, well under
the servers' 60 s request limit). While a cell runs, ``running=`` stretches the interval so no tick
can run the same cell twice. A failing cell stops "Run all", like Jupyter.
"""

from __future__ import annotations

import base64

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.components.common import alert, login_required_notice
from frontend.pages.lab import EXEC_TICK_MS

SRC = {"type": "lab-src", "cell": ALL}
STOPPED_STATES = {"stopped": ("Stopped", "idle"), "ready": ("Ready", "ok"), "busy": ("Busy", "busy")}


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


def collect(cells: list[dict] | None, src_ids, src_values) -> list[dict]:
    """The cells with the text currently typed in their text areas."""
    typed = {i["cell"]: v for i, v in zip(src_ids or [], src_values or [])}
    return [{**c, "source": typed.get(c["cell_id"], c.get("source", "")) or ""} for c in cells or []]


def _persistable(cells: list[dict]) -> list[dict]:
    return [{"cell_id": c["cell_id"], "cell_type": c["cell_type"], "source": c.get("source", "")} for c in cells]


def _state_chip(state: str | None) -> html.Span:
    label, tone = STOPPED_STATES.get(state or "stopped", ("Stopped", "idle"))
    return html.Span(label, className=f"msp-lab-dot {tone}")


def _fmt_bytes(n) -> str:
    if not n:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# --- outputs and cells ------------------------------------------------------------------------

def output_view(o: dict):
    kind = o.get("type")
    if kind == "stream":
        return html.Pre(o.get("text", ""), className="msp-lab-stream" + (" err" if o.get("name") == "stderr" else ""))
    if kind == "text":
        return html.Pre(o.get("text", ""), className="msp-lab-text")
    if kind == "table":
        cols = o.get("columns", [])
        head = html.Thead(html.Tr([html.Th("")] + [html.Th(c) for c in cols]))
        body = html.Tbody([html.Tr([html.Td(i, className="text-muted")] + [html.Td(_cell_value(v)) for v in row])
                           for i, row in zip(o.get("index", []), o.get("rows", []))])
        rows, ncols = (o.get("shape") or [len(o.get("rows", [])), len(cols)])
        note = (html.Div(f"{rows} rows × {ncols} columns" + (f" · first {len(o.get('rows', []))} shown"
                                                             if rows > len(o.get("rows", [])) else ""),
                         className="small text-muted mt-1"))
        return html.Div([dbc.Table([head, body], size="sm", className="msp-lab-table mb-0"), note],
                        className="msp-lab-table-wrap")
    if kind == "image":
        return html.Img(src=f"data:image/png;base64,{o.get('data', '')}", className="msp-lab-img", alt="figure")
    if kind == "error":
        text = f"{o.get('ename', 'Error')}: {o.get('evalue', '')}"
        return html.Pre([html.Strong(text), "\n" + o["traceback"] if o.get("traceback") else ""],
                        className="msp-lab-error")
    return None


def _cell_value(v):
    if isinstance(v, float):
        return f"{v:.6g}"
    return "" if v is None else str(v)


def _tools(cid: str, markdown: bool, editing: bool) -> html.Div:
    btn = {"size": "sm", "color": "link", "n_clicks": 0, "className": "msp-lab-tool"}
    items = [dbc.Button("▷", id={"type": "lab-run", "cell": cid}, title="Run (render) this cell", **btn)]
    if markdown and not editing:
        items.append(dbc.Button("✎", id={"type": "lab-edit", "cell": cid}, title="Edit", **btn))
    items += [dbc.Button("↑", id={"type": "lab-up", "cell": cid}, title="Move up", **btn),
              dbc.Button("↓", id={"type": "lab-down", "cell": cid}, title="Move down", **btn),
              dbc.Button("×", id={"type": "lab-del", "cell": cid}, title="Delete cell", **btn)]
    return html.Div(items, className="msp-lab-tools")


def cell_view(cell: dict, queued: list[str]) -> html.Div:
    cid, markdown = cell["cell_id"], cell["cell_type"] == "markdown"
    source = cell.get("source") or ""
    editing = bool(cell.get("editing")) or (markdown and not source.strip())
    if markdown and not editing:
        return html.Div([html.Div(className="msp-lab-prompt"),
                         html.Div([dcc.Markdown(source, className="msp-lab-md"), _tools(cid, True, False)],
                                  className="msp-lab-body")], className="msp-lab-cell markdown")
    if cid in queued:
        prompt = "[*]:"
    elif markdown:
        prompt = ""
    else:
        prompt = f"[{cell.get('execution_count') or ' '}]:"
    lines = max(2, min(30, source.count("\n") + 1))
    area = dbc.Textarea(id={"type": "lab-src", "cell": cid}, value=source, rows=lines, debounce=True,
                        spellCheck=False, className="msp-lab-code" + (" md" if markdown else ""),
                        placeholder="Markdown text" if markdown else "Python code")
    outputs = [v for v in (output_view(o) for o in cell.get("outputs") or []) if v is not None]
    return html.Div([
        html.Div(prompt, className="msp-lab-prompt"),
        html.Div([html.Div([area, _tools(cid, markdown, True)], className="msp-lab-input"),
                  html.Div(outputs, className="msp-lab-outputs") if outputs else None], className="msp-lab-body"),
    ], className="msp-lab-cell" + (" queued" if cid in queued else "") + (" markdown" if markdown else ""))


# --- loading -------------------------------------------------------------------------------------

def _calc_option(c: dict) -> dict:
    label = " · ".join(str(x) for x in (c.get("material"), c.get("method") or c.get("program"),
                                         c.get("calculation_id")) if x)
    return {"label": label, "value": c["calculation_id"]}


@callback(
    Output("lab-cells", "data"),
    Output("lab-meta", "data"),
    Output("lab-env-data", "data"),
    Output("lab-connect", "options"),
    Output("lab-redirect", "href"),
    Output("lab-empty", "children"),
    Output("lab-main", "style"),
    Input("lab-nb-id", "data"),
)
def load(notebook_id):
    try:
        client = session_client()
        notebooks = client.lab_notebooks()
        if not notebook_id:
            if notebooks:
                return (no_update,) * 4 + (f"/lab/{notebooks[0]['notebook_id']}", None, {"display": "none"})
            empty = dbc.Card(dbc.CardBody([
                html.H4("Start your first notebook"),
                html.P("Notebooks run Python next to your results: load a calculation's density of states or "
                       "band structure, or upload your own data, and analyse it with pandas and matplotlib.",
                       className="text-muted"),
                dbc.Button("+ New notebook", id={"type": "lab-new-open-x", "n": 0}, color="primary", n_clicks=0),
            ]))
            return [], None, None, [], no_update, empty, {"display": "none"}
        notebook = client.lab_notebook(notebook_id)
        env = client.lab_environment()
        calcs = client.list_calculations(status="completed", page_size=100).get("results", [])
    except AuthExpired:
        return [], None, None, [], no_update, _expired(), {"display": "none"}
    except ApiError as exc:
        return [], None, None, [], no_update, alert(error_message(exc)), {"display": "none"}
    meta = {k: notebook.get(k) for k in ("notebook_id", "name", "project", "connected")}
    meta["notebooks"] = [{"notebook_id": n["notebook_id"], "name": n["name"]} for n in notebooks
                         if n["project"] == notebook["project"]]
    meta["projects"] = sorted({n["project"] for n in notebooks})
    return notebook["cells"], meta, env, [_calc_option(c) for c in calcs], no_update, None, None


@callback(
    Output("lab-tabs", "children"),
    Output("lab-project-note", "children"),
    Output("lab-connected", "children"),
    Output("lab-connect", "value"),
    Output("lab-projects", "children"),
    Input("lab-meta", "data"),
)
def render_meta(meta):
    if not meta:
        return None, None, None, None, None
    tabs = [dcc.Link([html.Span(">_", className="msp-lab-tab-ico"), n["name"]], href=f"/lab/{n['notebook_id']}",
                     className="msp-lab-tab" + (" active" if n["notebook_id"] == meta["notebook_id"] else ""))
            for n in meta.get("notebooks") or []]
    connected = meta.get("connected")
    card = html.Div("Connect a completed calculation: its density of states, band structure and summary are "
                    "copied to this project's data/ folder.", className="small text-muted")
    if connected:
        gap = connected.get("band_gap_ev")
        card = html.Div([
            html.H5(connected.get("title") or connected["calculation_id"], className="mb-1"),
            html.Div(" · ".join(str(x) for x in (connected.get("material"), connected.get("program"),
                                                 connected["calculation_id"]) if x), className="small text-muted"),
            html.Span(f"✓ {str(connected.get('status', '')).replace('_', ' ').capitalize()}",
                      className="msp-status s-completed mt-2"),
            html.Div([html.Div("Band gap", className="small text-muted mt-3"),
                      html.Div(f"{gap:.2f} eV", className="msp-lab-big")]) if gap is not None else None,
            html.Div([html.Code(f, className="d-block small") for f in connected.get("files") or []],
                     className="mt-2"),
            dcc.Link("View result ↗", href=f"/calculations/{connected['calculation_id']}",
                     className="d-inline-block mt-2"),
        ])
    return (tabs, f"Project: {meta['project']}", card, (connected or {}).get("calculation_id"),
            [html.Option(value=p) for p in meta.get("projects") or []])


@callback(
    Output("lab-cells-view", "children"),
    Output("lab-executed", "children"),
    Input("lab-cells", "data"),
    Input("lab-queue", "data"),
)
def render_cells(cells, queue):
    if not cells:
        return html.Div("This notebook is empty: add a cell to start.", className="text-muted p-4"), None
    executed = sum(1 for c in cells if c["cell_type"] == "code" and c.get("execution_count"))
    note = f"✓ {executed} cell{'s' if executed != 1 else ''} executed" if executed else None
    return [cell_view(c, queue or []) for c in cells], note


# --- editing -----------------------------------------------------------------------------------------

@callback(
    Output("lab-cells", "data", allow_duplicate=True),
    Output("lab-saved", "children", allow_duplicate=True),
    Input("lab-add-code", "n_clicks"),
    Input("lab-add-md", "n_clicks"),
    Input({"type": "lab-del", "cell": ALL}, "n_clicks"),
    Input({"type": "lab-up", "cell": ALL}, "n_clicks"),
    Input({"type": "lab-down", "cell": ALL}, "n_clicks"),
    Input({"type": "lab-edit", "cell": ALL}, "n_clicks"),
    State("lab-cells", "data"),
    State("lab-nb-id", "data"),
    State(SRC, "id"),
    State(SRC, "value"),
    prevent_initial_call=True,
)
def edit_cells(_code, _md, _del, _up, _down, _edit, cells, notebook_id, src_ids, src_values):
    trigger = ctx.triggered_id
    if not ctx.triggered or not ctx.triggered[0]["value"] or not notebook_id:
        return no_update, no_update
    current = collect(cells, src_ids, src_values)
    if trigger in ("lab-add-code", "lab-add-md"):
        current.append({"cell_id": None, "cell_type": "code" if trigger == "lab-add-code" else "markdown",
                        "source": ""})
    else:
        index = next((i for i, c in enumerate(current) if c["cell_id"] == trigger["cell"]), None)
        if index is None:
            return no_update, no_update
        kind = trigger["type"]
        if kind == "lab-edit":
            current[index] = {**current[index], "editing": True}
            return current, no_update                       # client-side only
        if kind == "lab-del":
            current.pop(index)
        elif kind == "lab-up" and index > 0:
            current[index - 1], current[index] = current[index], current[index - 1]
        elif kind == "lab-down" and index < len(current) - 1:
            current[index + 1], current[index] = current[index], current[index + 1]
    saved, err = _call(lambda c: c.save_lab_notebook(notebook_id, cells=_persistable(current)))
    if err:
        return no_update, err
    editing = {c["cell_id"] for c in current if c.get("editing")}
    fresh = [{**c, "editing": True} if c["cell_id"] in editing or (c["cell_type"] == "markdown" and not c["source"])
             else c for c in saved["cells"]]
    return fresh, "All changes saved"


@callback(
    Output("lab-saved", "children", allow_duplicate=True),
    Input(SRC, "value"),
    State(SRC, "id"),
    State("lab-cells", "data"),
    State("lab-nb-id", "data"),
    prevent_initial_call=True,
)
def autosave(src_values, src_ids, cells, notebook_id):
    if not notebook_id or not cells:
        return no_update
    _, err = _call(lambda c: c.save_lab_notebook(notebook_id, cells=_persistable(collect(cells, src_ids, src_values))))
    return "Not saved" if err else "All changes saved"


# --- running ---------------------------------------------------------------------------------------

@callback(
    Output("lab-queue", "data", allow_duplicate=True),
    Output("lab-exec", "disabled", allow_duplicate=True),
    Input("lab-run-all", "n_clicks"),
    Input({"type": "lab-run", "cell": ALL}, "n_clicks"),
    State("lab-cells", "data"),
    State("lab-queue", "data"),
    prevent_initial_call=True,
)
def enqueue(_all, _one, cells, queue):
    if not ctx.triggered or not ctx.triggered[0]["value"] or not cells:
        return no_update, no_update
    queue = list(queue or [])
    if ctx.triggered_id == "lab-run-all":
        queue = [c["cell_id"] for c in cells]
    elif ctx.triggered_id["cell"] not in queue:
        queue.append(ctx.triggered_id["cell"])
    return queue, False


@callback(
    Output("lab-cells", "data", allow_duplicate=True),
    Output("lab-queue", "data", allow_duplicate=True),
    Output("lab-exec", "disabled", allow_duplicate=True),
    Output("lab-alert", "children"),
    Output("lab-saved", "children", allow_duplicate=True),
    Input("lab-exec", "n_intervals"),
    State("lab-queue", "data"),
    State("lab-cells", "data"),
    State("lab-nb-id", "data"),
    State(SRC, "id"),
    State(SRC, "value"),
    running=[(Output("lab-exec", "interval"), 3_600_000, EXEC_TICK_MS)],
    prevent_initial_call=True,
)
def execute_next(_n, queue, cells, notebook_id, src_ids, src_values):
    if not queue or not notebook_id:
        return no_update, [], True, no_update, no_update
    cid, rest = queue[0], list(queue[1:])
    current = collect(cells, src_ids, src_values)
    cell = next((c for c in current if c["cell_id"] == cid), None)
    if cell is None:
        return current, rest, not rest, no_update, no_update
    result, err = _call(lambda c: c.lab_execute(notebook_id, cid, cell.get("source", "")))
    if err:
        return current, [], True, err, no_update
    done = {**result["cell"], "editing": False}
    current = [done if c["cell_id"] == cid else c for c in current]
    if result.get("status") != "ok":                  # stop "Run all" at the first failing cell
        rest = []
    note = alert("The kernel was restarted: run the notebook again from the top.", "warning") \
        if result.get("restarted") else None
    return current, rest, not rest, note, "All changes saved"


@callback(
    Output("lab-queue", "data", allow_duplicate=True),
    Output("lab-alert", "children", allow_duplicate=True),
    Output("lab-kernel-state", "children", allow_duplicate=True),
    Input("lab-restart", "n_clicks"),
    State("lab-nb-id", "data"),
    prevent_initial_call=True,
)
def restart(n, notebook_id):
    if not n or not notebook_id:
        return no_update, no_update, no_update
    _, err = _call(lambda c: c.lab_restart(notebook_id))
    if err:
        return no_update, err, no_update
    return [], alert("Kernel restarted: variables were cleared.", "info"), _state_chip("stopped")


@callback(
    Output("lab-kernel-state", "children"),
    Output("lab-env", "children"),
    Output("lab-env-state", "children"),
    Output("lab-python", "children"),
    Input("lab-poll", "n_intervals"),
    Input("lab-cells", "data"),
    State("lab-nb-id", "data"),
    State("lab-env-data", "data"),
)
def kernel_status(_n, _cells, notebook_id, env):
    if not notebook_id or not env:
        return no_update, no_update, no_update, no_update
    kernel, _ = _call(lambda c: c.lab_kernel(notebook_id))
    state = (kernel or {}).get("state")
    packages = [html.Div([html.Span(name, className="font-monospace"), html.Span(version, className="font-monospace")],
                         className="msp-lab-kv") for name, version in (env.get("packages") or {}).items()]
    used = (kernel or {}).get("memory_bytes")
    memory = f"Memory {_fmt_bytes(used)} / {env.get('memory_mb', 0) / 1024:.0f} GB" if used else \
        f"Memory limit {env.get('memory_mb', 0) / 1024:.0f} GB"
    view = [html.Div(f"Python {env.get('python')}", className="font-monospace"),
            html.Div("Managed research environment", className="small text-muted mb-2"),
            html.Div(packages, className="msp-lab-packages"),
            html.Div([html.Span(memory), html.Span(f"{env.get('cpus')} vCPU")], className="msp-lab-kv small mt-2"),
            html.Div(f"Cells stop after {env.get('cell_timeout_seconds'):g} s; idle kernels stop after "
                     f"{env.get('idle_minutes')} min.", className="small text-muted mt-1")]
    chip = _state_chip(state)
    return chip, view, chip, f"Python {env.get('python')}"


# --- new notebook -----------------------------------------------------------------------------------

@callback(
    Output("lab-new-modal", "is_open"),
    Output("lab-new-alert", "children"),
    Output("lab-redirect", "href", allow_duplicate=True),
    Output("lab-new-project", "value"),
    Input("lab-new-open", "n_clicks"),
    Input({"type": "lab-new-open-x", "n": ALL}, "n_clicks"),
    Input("lab-new-cancel", "n_clicks"),
    Input("lab-new-create", "n_clicks"),
    State("lab-new-name", "value"),
    State("lab-new-project", "value"),
    State("lab-meta", "data"),
    prevent_initial_call=True,
)
def new_notebook(_open, _open_x, _cancel, _create, name, project, meta):
    if not ctx.triggered or not ctx.triggered[0]["value"]:
        return no_update, no_update, no_update, no_update
    if ctx.triggered_id == "lab-new-cancel":
        return False, None, no_update, no_update
    if ctx.triggered_id != "lab-new-create":
        return True, None, no_update, (meta or {}).get("project") or project
    if not (name or "").strip():
        return True, alert("Give the notebook a name.", "warning"), no_update, no_update
    nb, err = _call(lambda c: c.create_lab_notebook(name.strip(), (project or "").strip()))
    if err:
        return True, err, no_update, no_update
    return False, None, f"/lab/{nb['notebook_id']}", no_update


# --- connected result and files ----------------------------------------------------------------------

@callback(
    Output("lab-meta", "data", allow_duplicate=True),
    Output("lab-files-alert", "children", allow_duplicate=True),
    Input("lab-connect", "value"),
    State("lab-meta", "data"),
    prevent_initial_call=True,
)
def connect(calculation_id, meta):
    if not meta or calculation_id == (meta.get("connected") or {}).get("calculation_id"):
        return no_update, no_update
    nb, err = _call(lambda c: c.lab_connect(meta["notebook_id"], calculation_id))
    if err:
        return no_update, err
    note = alert(f"Copied to data/: {', '.join(f.split('/')[-1] for f in (nb['connected'] or {}).get('files', []))}.",
                 "success") if nb.get("connected") else None
    return {**meta, "connected": nb.get("connected")}, note


def files_view(listing: dict, notebook_id: str) -> html.Div:
    notebooks = [dcc.Link([html.Span(">_", className="msp-lab-tab-ico"), n["name"]], href=f"/lab/{n['notebook_id']}",
                          className="msp-lab-file nb" + (" active" if n["notebook_id"] == notebook_id else ""))
                 for n in listing.get("notebooks") or []]
    groups: dict[str, list] = {}
    for f in listing.get("files") or []:
        folder, _, name = f["path"].rpartition("/")
        groups.setdefault(folder, []).append((name, f))
    tree = []
    for folder in sorted(groups):
        if folder:
            tree.append(html.Div(f"⌄ {folder}", className="msp-lab-folder"))
        for name, f in groups[folder]:
            detail = f"{f['rows']} rows · {f['columns']} columns" if f.get("rows") is not None else _fmt_bytes(f["size"])
            tree.append(html.Div([
                html.Div([html.Div(name, className="font-monospace small"),
                          html.Div(detail, className="small text-muted")]),
                html.Button("×", id={"type": "lab-file-del", "path": f["path"]}, n_clicks=0, title=f"Delete {name}",
                            className="msp-lab-file-del"),
            ], className="msp-lab-file" + (" nested" if folder else "")))
    return html.Div([html.Div(f"⌄ {listing.get('project')}", className="msp-lab-folder top"), *notebooks, *tree])


@callback(
    Output("lab-files", "children"),
    Output("lab-files-count", "children"),
    Output("lab-files-alert", "children"),
    Input("lab-meta", "data"),
    Input("lab-upload", "contents"),
    Input({"type": "lab-file-del", "path": ALL}, "n_clicks"),
    State("lab-upload", "filename"),
    State("lab-nb-id", "data"),
    prevent_initial_call=True,
)
def files(meta, contents, _deletes, filename, notebook_id):
    if not notebook_id or not meta:
        return no_update, no_update, no_update
    trigger = ctx.triggered_id
    note = None
    if trigger == "lab-upload" and contents:
        data = contents.split(",", 1)[1] if "," in contents else contents
        listing, err = _call(lambda c: c.lab_upload(notebook_id, filename or "upload.dat", data))
        note = err or alert(f"Uploaded {filename} to data/.", "success")
    elif isinstance(trigger, dict) and trigger.get("type") == "lab-file-del":
        if not ctx.triggered[0]["value"]:
            return no_update, no_update, no_update
        listing, err = _call(lambda c: c.lab_delete_file(notebook_id, trigger["path"]))
        note = err
    else:
        listing, err = _call(lambda c: c.lab_files(notebook_id))
        note = err
    if not listing:
        return no_update, no_update, note
    n = len(listing.get("files") or []) + len(listing.get("notebooks") or [])
    return files_view(listing, notebook_id), f"{n} item{'s' if n != 1 else ''}", note


@callback(
    Output("lab-download", "data"),
    Output("lab-alert", "children", allow_duplicate=True),
    Input("lab-export", "n_clicks"),
    State("lab-nb-id", "data"),
    prevent_initial_call=True,
)
def export(n, notebook_id):
    if not n or not notebook_id:
        return no_update, no_update
    body, err = _call(lambda c: c.lab_export(notebook_id))
    if err:
        return no_update, err
    return dcc.send_string(body["content"], body["filename"]), None
