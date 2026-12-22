"""Python Lab callbacks (pages/lab.py): everything around the notebook.

The notebook itself (Monaco editors, cells, outputs, running, saving) lives in the
browser (assets/lab-notebook.js) and talks to its IPython kernel over a WebSocket. These
callbacks load the page (``lab-meta``: name, project, the project's notebooks, connected
result; ``lab-env-data``), and handle the tabs, new/switch/delete notebook, the
connected result, the project's files and export.
"""

from __future__ import annotations

import re

import dash_bootstrap_components as dbc
from dash import (
    ALL,
    Input,
    Output,
    State,
    callback,
    clientside_callback,
    ctx,
    dcc,
    html,
    no_update,
)

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.common import alert


def _call(fn):
    try:
        return fn(session_client()), None
    except AuthExpired:
        return None, session_expired()
    except ApiError as exc:
        return None, alert(error_message(exc))


def safe_file_name(name: str | None) -> str:
    """A browser file name the backend accepts: letters, digits, '.', '_', '-' and
    spaces."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    clean = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip().lstrip("._- ")[:100]
    return clean or "upload.dat"


def _fmt_bytes(n) -> str:
    if not n:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# --- loading --------------------------------------------------------------------------


def _calc_option(c: dict) -> dict:
    label = " · ".join(
        str(x)
        for x in (
            c.get("material"),
            c.get("method") or c.get("program"),
            c.get("calculation_id"),
        )
        if x
    )
    return {"label": label, "value": c["calculation_id"]}


@callback(
    Output("lab-meta", "data"),
    Output("lab-env-data", "data"),
    Output("lab-connect", "options"),
    Output("lab-redirect", "href"),
    Output("lab-empty", "children"),
    Output("lab-main", "style"),
    Output("lab-switch", "options"),
    Output("lab-switch", "value"),
    Input("lab-nb-id", "data"),
)
def load(notebook_id):
    try:
        client = session_client()
        notebooks = client.lab_notebooks()
        if not notebook_id:
            if notebooks:
                return (no_update,) * 3 + (
                    f"/lab/{notebooks[0]['notebook_id']}",
                    None,
                    {"display": "none"},
                    no_update,
                    no_update,
                )
            empty = dbc.Card(
                dbc.CardBody(
                    [
                        html.H4("Start your first notebook"),
                        html.P(
                            "Notebooks run Python next to your results: load a"
                            " calculation's density of states or band structure, or upload"
                            " your own data, and analyse it with pandas and matplotlib.",
                            className="text-muted",
                        ),
                        dbc.Button(
                            "+ New notebook",
                            id={"type": "lab-new-open-x", "n": 0},
                            color="primary",
                            n_clicks=0,
                        ),
                    ]
                )
            )
            return None, None, [], no_update, empty, {"display": "none"}, [], None
        notebook = client.lab_notebook(notebook_id)
        env = client.lab_environment()
        calcs = client.list_calculations(status="completed", page_size=100).get(
            "results", []
        )
    except AuthExpired:
        return (
            None,
            None,
            [],
            no_update,
            session_expired(),
            {"display": "none"},
            [],
            None,
        )
    except ApiError as exc:
        return (
            None,
            None,
            [],
            no_update,
            alert(error_message(exc)),
            {"display": "none"},
            [],
            None,
        )
    meta = {k: notebook.get(k) for k in ("notebook_id", "name", "project", "connected")}
    meta["notebooks"] = [
        {"notebook_id": n["notebook_id"], "name": n["name"]}
        for n in notebooks
        if n["project"] == notebook["project"]
    ]
    meta["projects"] = sorted({n["project"] for n in notebooks})
    switch = [
        {"label": f"{n['project']} / {n['name']}", "value": n["notebook_id"]}
        for n in sorted(
            notebooks, key=lambda n: (n["project"].lower(), n["name"].lower())
        )
    ]
    return (
        meta,
        env,
        [_calc_option(c) for c in calcs],
        no_update,
        None,
        None,
        switch,
        notebook["notebook_id"],
    )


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
    tabs = []
    for n in meta.get("notebooks") or []:
        active = n["notebook_id"] == meta["notebook_id"]
        link = dcc.Link(
            [html.Span(">_", className="msp-lab-tab-ico"), n["name"]],
            href=f"/lab/{n['notebook_id']}",
            className="msp-lab-tab-link",
        )
        close = (
            html.Button(
                "×",
                id={"type": "lab-delete", "nb": n["notebook_id"]},
                n_clicks=0,
                title="Delete this notebook",
                className="msp-lab-tab-close",
            )
            if active
            else None
        )
        tabs.append(
            html.Div(
                [link, close], className="msp-lab-tab" + (" active" if active else "")
            )
        )
    connected = meta.get("connected")
    card = html.Div(
        "Connect a completed calculation: its density of states, band structure and"
        " summary are copied to this project's data/ folder.",
        className="small text-muted",
    )
    if connected:
        gap = connected.get("band_gap_ev")
        card = html.Div(
            [
                html.H5(
                    connected.get("title") or connected["calculation_id"],
                    className="mb-1",
                ),
                html.Div(
                    " · ".join(
                        str(x)
                        for x in (
                            connected.get("material"),
                            connected.get("program"),
                            connected["calculation_id"],
                        )
                        if x
                    ),
                    className="small text-muted",
                ),
                html.Span(
                    f"✓ {str(connected.get('status', '')).replace('_', ' ').capitalize()}",
                    className="msp-status s-completed mt-2",
                ),
                (
                    html.Div(
                        [
                            html.Div("Band gap", className="small text-muted mt-3"),
                            html.Div(f"{gap:.2f} eV", className="msp-lab-big"),
                        ]
                    )
                    if gap is not None
                    else None
                ),
                html.Div(
                    [
                        html.Code(f, className="d-block small")
                        for f in connected.get("files") or []
                    ],
                    className="mt-2",
                ),
                dcc.Link(
                    "View result ↗",
                    href=f"/calculations/{connected['calculation_id']}",
                    className="d-inline-block mt-2",
                ),
            ]
        )
    return (
        tabs,
        f"Project: {meta['project']}",
        card,
        (connected or {}).get("calculation_id"),
        [html.Option(value=p) for p in meta.get("projects") or []],
    )


@callback(
    Output("lab-env", "children"),
    Output("lab-python", "children"),
    Input("lab-env-data", "data"),
)
def environment(env):
    if not env:
        return None, None
    packages = [
        html.Div(
            [
                html.Span(name, className="font-monospace"),
                html.Span(version, className="font-monospace"),
            ],
            className="msp-lab-kv",
        )
        for name, version in (env.get("packages") or {}).items()
    ]
    memory = f"Memory limit {env.get('memory_mb', 0) / 1024:.0f} GB" + (
        "" if env.get("memory_limit_enforced") else " (not enforced on Windows)"
    )
    return [
        html.Div(f"Python {env.get('python')}", className="font-monospace"),
        html.Div(
            f"{env.get('kernel')} kernel · Jupyter Server",
            className="small text-muted mb-2",
        ),
        html.Div(packages, className="msp-lab-packages"),
        html.Div(
            [html.Span(memory), html.Span(f"{env.get('cpus')} vCPU")],
            className="msp-lab-kv small mt-2",
        ),
        html.Div(
            f"Idle kernels stop after {env.get('idle_minutes')} min; variables are then"
            " cleared.",
            className="small text-muted mt-1",
        ),
    ], f"Python {env.get('python')}"


# --- new notebook ---------------------------------------------------------------------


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
    nb, err = _call(
        lambda c: c.create_lab_notebook(name.strip(), (project or "").strip())
    )
    if err:
        return True, err, no_update, no_update
    return False, None, f"/lab/{nb['notebook_id']}", no_update


# --- connected result and files -------------------------------------------------------


@callback(
    Output("lab-meta", "data", allow_duplicate=True),
    Output("lab-files-alert", "children", allow_duplicate=True),
    Input("lab-connect", "value"),
    State("lab-meta", "data"),
    prevent_initial_call=True,
)
def connect(calculation_id, meta):
    if not meta or calculation_id == (meta.get("connected") or {}).get(
        "calculation_id"
    ):
        return no_update, no_update
    nb, err = _call(lambda c: c.lab_connect(meta["notebook_id"], calculation_id))
    if err:
        return no_update, err
    note = (
        alert(
            "Copied to data/:"
            f" {', '.join(f.split('/')[-1] for f in (nb['connected'] or {}).get('files', []))}.",
            "success",
        )
        if nb.get("connected")
        else None
    )
    return {**meta, "connected": nb.get("connected")}, note


def _notebook_link(notebook: dict, active_id: str) -> dcc.Link:
    active = " active" if notebook["notebook_id"] == active_id else ""
    return dcc.Link(
        [html.Span(">_", className="msp-lab-tab-ico"), notebook["name"]],
        href=f"/lab/{notebook['notebook_id']}",
        className="msp-lab-file nb" + active,
    )


def _data_file(name: str, file: dict, nested: bool) -> html.Div:
    if file.get("rows") is not None:
        detail = f"{file['rows']} rows · {file['columns']} columns"
    else:
        detail = _fmt_bytes(file["size"])
    description = html.Div(
        [
            html.Div(name, className="font-monospace small"),
            html.Div(detail, className="small text-muted"),
        ]
    )
    delete_button = html.Button(
        "×",
        id={"type": "lab-file-del", "path": file["path"]},
        n_clicks=0,
        title=f"Delete {name}",
        className="msp-lab-file-del",
    )
    return html.Div(
        [description, delete_button],
        className="msp-lab-file" + (" nested" if nested else ""),
    )


def files_view(listing: dict, notebook_id: str) -> html.Div:
    notebooks = [
        _notebook_link(notebook, notebook_id)
        for notebook in listing.get("notebooks") or []
    ]

    # data files grouped by folder; the project's top folder first
    files_by_folder: dict[str, list] = {}
    for file in listing.get("files") or []:
        folder, _, name = file["path"].rpartition("/")
        files_by_folder.setdefault(folder, []).append((name, file))
    tree = []
    for folder in sorted(files_by_folder):
        if folder:
            tree.append(html.Div(f"⌄ {folder}", className="msp-lab-folder"))
        for name, file in files_by_folder[folder]:
            tree.append(_data_file(name, file, nested=bool(folder)))

    project_folder = html.Div(
        f"⌄ {listing.get('project')}",
        className="msp-lab-folder top",
    )
    return html.Div([project_folder, *notebooks, *tree])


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
    note = no_update  # a refresh after connecting keeps the "copied to data/" message
    if trigger == "lab-upload" and contents:
        data = contents.split(",", 1)[1] if "," in contents else contents
        name = safe_file_name(filename)
        listing, err = _call(lambda c: c.lab_upload(notebook_id, name, data))
        note = err or alert(f"Uploaded {name} to data/.", "success")
    elif isinstance(trigger, dict) and trigger.get("type") == "lab-file-del":
        if not ctx.triggered[0]["value"]:
            return no_update, no_update, no_update
        listing, err = _call(lambda c: c.lab_delete_file(notebook_id, trigger["path"]))
        note = err
    else:
        listing, err = _call(lambda c: c.lab_files(notebook_id))
        note = err or no_update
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


# --- switching and deleting notebooks -------------------------------------------------


@callback(
    Output("lab-redirect", "href", allow_duplicate=True),
    Input("lab-switch", "value"),
    State("lab-nb-id", "data"),
    prevent_initial_call=True,
)
def switch_notebook(value, notebook_id):
    if not value or value == notebook_id:
        return no_update
    return f"/lab/{value}"


@callback(
    Output("lab-delete-confirm", "displayed"),
    Output("lab-delete-confirm", "message"),
    Input({"type": "lab-delete", "nb": ALL}, "n_clicks"),
    State("lab-meta", "data"),
    prevent_initial_call=True,
)
def ask_delete(_clicks, meta):
    if not ctx.triggered or not ctx.triggered[0]["value"] or not meta:
        return no_update, no_update
    return (
        True,
        (
            f"Delete {meta['name']}? Its cells and outputs are removed for good. "
            "The project's data files stay."
        ),
    )


@callback(
    Output("lab-redirect", "href", allow_duplicate=True),
    Output("lab-alert", "children", allow_duplicate=True),
    Input("lab-delete-confirm", "submit_n_clicks"),
    State("lab-nb-id", "data"),
    prevent_initial_call=True,
)
def delete_notebook(confirmed, notebook_id):
    if not confirmed or not notebook_id:
        return no_update, no_update
    _, err = _call(lambda c: c.delete_lab_notebook(notebook_id))
    return (no_update, err) if err else ("/lab", None)


# --- JupyterLab on the cluster (hand-off to the hub) ----------------------------------

HUB_WINDOW = "mpp-jupyterlab"


@callback(
    Output("lab-hub-card", "style"),
    Output("lab-hub-text", "children"),
    Output("lab-hub-state", "children"),
    Output("lab-hub-open", "disabled"),
    Input("lab-hub-init", "data"),
)
def hub_status(_init):
    data, err = _call(lambda c: c.lab_status())
    if err or not data or not data.get("configured"):
        return {"display": "none"}, no_update, no_update, True
    account = data.get("account") or {}
    policy = data.get("policy") or {}
    text = (
        "Full JupyterLab on a compute node, as your Unix account"
        f" {account['unix_username']}: up to {policy.get('max_cores')} cores,"
        f" {policy.get('max_memory_gb'):g} GB, {policy.get('max_hours'):g} h per"
        " session."
        if account.get("unix_username") and policy
        else "Full JupyterLab on a compute node."
    )
    state = (
        None
        if data.get("can_launch")
        else dbc.Badge(
            data.get("reason") or "Not available",
            color="light",
            text_color="secondary",
            className="text-wrap",
        )
    )
    return {}, text, state, not data.get("can_launch")


@callback(
    Output("lab-hub-launch", "data"),
    Output("lab-hub-alert", "children"),
    Input("lab-hub-open", "n_clicks"),
    prevent_initial_call=True,
)
def hub_launch(clicks):
    if not clicks:
        return no_update, no_update
    data, err = _call(lambda c: c.lab_launch())
    if err:
        return {"error": True}, err
    return {"action": data["action"], "ticket": data["ticket"]}, None


# The tab is opened during the click (popup blockers allow that); the ticket is posted
# into it once it arrives, in a form, so it never appears in a URL, a log or the browser
# history.
clientside_callback(
    f"""function(n) {{
        if (n) {{ window.open("about:blank", "{HUB_WINDOW}"); }}
        return window.dash_clientside.no_update;
    }}""",
    Output("lab-hub-open", "title"),
    Input("lab-hub-open", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    f"""function(launch) {{
        if (!launch || !launch.ticket || !launch.action) {{
            if (launch && launch.error) {{ const w = window.open("", "{HUB_WINDOW}"); if (w) {{ w.close(); }} }}
            return window.dash_clientside.no_update;
        }}
        const url = String(launch.action);
        const local = url.startsWith("http://localhost:") || url.startsWith("http://127.0.0.1:");
        if (!url.startsWith("https://") && !local) {{
            return window.dash_clientside.no_update;
        }}
        const form = document.createElement("form");
        form.method = "POST";
        form.action = launch.action;
        form.target = "{HUB_WINDOW}";
        form.style.display = "none";
        const input = document.createElement("input");
        input.type = "hidden"; input.name = "ticket"; input.value = launch.ticket;
        form.appendChild(input);
        document.body.appendChild(form);
        form.submit();
        form.remove();
        return null;
    }}""",
    Output("lab-hub-launch", "data", allow_duplicate=True),
    Input("lab-hub-launch", "data"),
    prevent_initial_call=True,
)
