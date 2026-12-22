"""Python Lab Package Manager (pages/lab.py: the "Packages" card and the "Package
manager" window).

Each project can have its own Python environment; its notebooks then run on it. Packages
come only from the private package index (backend/apps/pylab/packages.py). Operations
run in the background on the backend; while one runs, ``lab-pkg-poll`` polls its state
and the progress bar follows it.
"""

from __future__ import annotations

import re

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.components.common import alert

PAGE_SIZE = 20
OP_TITLES = {
    "create": "Creating the environment",
    "install": "Installing",
    "remove": "Removing",
    "sync": "Syncing from requirements.lock",
    "check": "Checking the environment",
    "delete": "Deleting the environment",
}


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name or "").lower()


def _installed_map(data: dict | None) -> dict:
    return {_norm(p["name"]): p["version"] for p in (data or {}).get("installed") or []}


def _env(data: dict | None) -> dict:
    return (data or {}).get("environment") or {}


def blocked_reason(data: dict | None, busy: bool) -> str:
    """Why packages cannot be installed right now ('' when they can)."""
    if not data or data.get("error"):
        return "The package manager is not available."
    if not data.get("index_configured"):
        return "No private package index is configured (MPP_INDEX_URL)."
    if not _env(data).get("exists"):
        return "Create the project environment first; packages are installed into it."
    if busy:
        return "An operation is running; wait for it to finish."
    return ""


def progress_view(op: dict | None, *, with_log: bool) -> html.Div | None:
    if not op:
        return None
    running = op.get("state") == "running"
    percent = (
        min(int((op.get("progress") or {}).get("percent") or 1), 99) if running else 100
    )
    title = OP_TITLES.get(op.get("op"), op.get("op", ""))
    if op.get("packages"):
        title += " " + ", ".join(op["packages"])
    if running:
        phase = (op.get("progress") or {}).get("phase") or "Starting…"
    elif op.get("state") == "done":
        phase = "Finished with warnings" if op.get("message") else "Finished"
        if op.get("op") in ("create", "delete"):
            phase += (
                " · notebooks of this project now run on its environment"
                if op["op"] == "create"
                else " · notebooks of this project run on the default environment again"
            )
    else:
        phase = "Failed"
    color = (
        "primary" if running else ("success" if op.get("state") == "done" else "danger")
    )
    parts = [
        html.Div(
            [
                html.Span(title, className="fw-semibold small text-truncate"),
                html.Span(f"{percent}%", className="font-monospace small"),
            ],
            className="d-flex justify-content-between gap-2",
        ),
        dbc.Progress(
            value=percent,
            striped=running,
            animated=running,
            color=color,
            className="msp-pkg-progress my-1",
            style={"height": "8px"},
        ),
        html.Div(phase, className="small text-muted text-truncate", title=phase),
    ]
    if op.get("message"):
        parts.append(
            html.Div(
                op["message"],
                className=(
                    f"small mt-1 text-{'danger' if color == 'danger' else 'muted'}"
                ),
            )
        )
    if with_log and op.get("log"):
        parts.append(
            html.Details(
                [
                    html.Summary("Show the pip log", className="small text-muted"),
                    html.Pre(op["log"][-12000:], className="msp-pkg-log"),
                ],
                open=op.get("state") == "failed",
                className="mt-1",
            )
        )
    return html.Div(parts, className="msp-pkg-op mt-2")


# --- status ---------------------------------------------------------------------------


@callback(
    Output("lab-pkg-data", "data"),
    Output("lab-pkg-op", "data", allow_duplicate=True),
    Input("lab-meta", "data"),
    Input("lab-pkg-op", "data"),
    prevent_initial_call=True,
)
def refresh(meta, op):
    """Load the environment status with the notebook, and again whenever an operation
    finishes."""
    if ctx.triggered_id == "lab-pkg-op" and (not op or op.get("state") == "running"):
        return no_update, no_update
    if not meta:
        return None, None
    try:
        data = session_client().lab_packages(meta["notebook_id"])
    except AuthExpired:
        return None, no_update
    except ApiError as exc:
        return {"error": error_message(exc)}, no_update
    busy = _env(data).get("busy")
    # resume after a reload
    if busy and busy.get("op_id") and (not op or op.get("id") != busy["op_id"]):
        return data, {
            "id": busy["op_id"],
            "op": busy.get("op"),
            "state": "running",
            "notebook_id": meta["notebook_id"],
            "progress": {"percent": 1, "phase": "Running…"},
        }
    if (
        ctx.triggered_id == "lab-meta"
        and op
        and op.get("notebook_id") != meta["notebook_id"]
    ):
        return data, None  # another notebook opened
    return data, no_update


@callback(
    Output("lab-pkg-busy", "data"),
    Output("lab-pkg-poll", "disabled"),
    Input("lab-pkg-op", "data"),
    State("lab-pkg-busy", "data"),
)
def busy_flag(op, was_busy):
    busy = bool(op and op.get("state") == "running")
    return (no_update if busy == was_busy else busy), not busy


@callback(
    Output("lab-pkg-summary", "children"),
    Output("lab-pkg-state", "children"),
    Output("lab-pkg-create", "style"),
    Output("lab-pkg-progress", "children"),
    Output("lab-pkg-modal-progress", "children"),
    Output("lab-pkg-env-line", "children"),
    Output("lab-pkg-title", "children"),
    Output("lab-pkg-installed-title", "children"),
    Output("lab-pkg-installed", "children"),
    Input("lab-pkg-data", "data"),
    Input("lab-pkg-op", "data"),
)
def render_status(data, op):
    hidden, shown = {"display": "none"}, {}
    busy = bool(op and op.get("state") == "running")
    if not data:
        return None, None, hidden, None, None, None, "Package manager", None, None
    if data.get("error"):
        return (
            alert(data["error"]),
            None,
            hidden,
            None,
            None,
            None,
            "Package manager",
            None,
            None,
        )
    env = _env(data)
    project = data.get("project") or ""
    if not data.get("index_configured"):
        summary = html.Div(
            "No private package index is configured (MPP_INDEX_URL in .env), so"
            " packages cannot be installed.",
            className="small text-muted",
        )
    elif env.get("exists"):
        count = len(data.get("installed") or [])
        summary = html.Div(
            [
                html.Div(
                    f"Python {env.get('python', '')} · {count} packages",
                    className="font-monospace small",
                ),
                html.Div(
                    f"Project environment of “{project}” · {env.get('size_mb', 0):.0f} MB"
                    f" of {env.get('max_env_mb', 0)} MB",
                    className="small text-muted",
                ),
            ]
        )
    else:
        summary = html.Div(
            "This project runs on the default Python Lab environment. Create a project"
            " environment to install packages from the private package index.",
            className="small text-muted",
        )
    state = html.Span(
        "own environment" if env.get("exists") else "default",
        className="msp-status s-completed" if env.get("exists") else "msp-status",
    )
    can_create = data.get("index_configured") and not env.get("exists") and not busy
    env_buttons = []
    if env.get("exists"):
        env_buttons = [
            dbc.Button(
                label,
                id={"type": "lab-pkg-envop", "op": op_name},
                size="sm",
                n_clicks=0,
                color="outline-danger" if op_name == "delete" else "outline-secondary",
                disabled=busy,
                title=tip,
            )
            for op_name, label, tip in (
                ("sync", "Sync from lock", "Reinstall exactly requirements.lock"),
                ("check", "Check", "pip check: are all dependencies satisfied?"),
                (
                    "delete",
                    "Delete environment",
                    "Notebooks go back to the default environment",
                ),
            )
        ]
    elif data.get("index_configured"):
        env_buttons = [
            dbc.Button(
                "Create environment",
                id={"type": "lab-pkg-envop", "op": "create"},
                size="sm",
                color="primary",
                n_clicks=0,
                disabled=busy,
            )
        ]
    env_line = [html.Div(summary), html.Div(env_buttons, className="d-flex gap-2")]
    installed = data.get("installed") or []
    rows = [
        html.Tr(
            [
                html.Td(p["name"]),
                html.Td(p["version"], className="font-monospace"),
                html.Td(
                    dbc.Button(
                        "remove",
                        id={"type": "lab-pkg-remove", "name": p["name"]},
                        color="link",
                        size="sm",
                        n_clicks=0,
                        disabled=busy,
                        className="text-danger p-0",
                    )
                ),
            ]
        )
        for p in installed
    ]
    table = (
        dbc.Table(html.Tbody(rows), size="sm", className="msp-pkg-table mb-0")
        if rows
        else html.Div(
            (
                "Nothing installed yet."
                if env.get("exists")
                else "No project environment yet."
            ),
            className="small text-muted",
        )
    )
    return (
        summary,
        state,
        shown if can_create else hidden,
        progress_view(op, with_log=False),
        progress_view(op, with_log=True),
        env_line,
        f"Package manager · {project}",
        f"Installed ({len(installed)})" if env.get("exists") else "Installed",
        table,
    )


# --- the window -----------------------------------------------------------------------


@callback(
    Output("lab-pkg-modal", "is_open"),
    Input("lab-pkg-open", "n_clicks"),
    State("lab-pkg-modal", "is_open"),
    prevent_initial_call=True,
)
def open_window(n, is_open):
    return not is_open if n else no_update


@callback(
    Output("lab-pkg-page", "data"),
    Input("lab-pkg-prev", "n_clicks"),
    Input("lab-pkg-next", "n_clicks"),
    Input("lab-pkg-search", "value"),
    State("lab-pkg-page", "data"),
    State("lab-pkg-total", "data"),
    prevent_initial_call=True,
)
def page(_prev, _next, _query, offset, total):
    if ctx.triggered_id == "lab-pkg-search":
        return 0
    offset = offset or 0
    if ctx.triggered_id == "lab-pkg-next" and offset + PAGE_SIZE < (total or 0):
        return offset + PAGE_SIZE
    if ctx.triggered_id == "lab-pkg-prev" and offset > 0:
        return max(0, offset - PAGE_SIZE)
    return no_update


@callback(
    Output("lab-pkg-results", "children"),
    Output("lab-pkg-count", "children"),
    Output("lab-pkg-pageinfo", "children"),
    Output("lab-pkg-prev", "disabled"),
    Output("lab-pkg-next", "disabled"),
    Output("lab-pkg-total", "data"),
    Output("lab-pkg-hint", "children"),
    Input("lab-pkg-modal", "is_open"),
    Input("lab-pkg-search", "value"),
    Input("lab-pkg-page", "data"),
    Input("lab-pkg-data", "data"),
    Input("lab-pkg-busy", "data"),
)
def catalog(is_open, query, offset, data, busy):
    if not is_open:
        return (
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
            no_update,
        )
    query, offset = (query or "").strip(), offset or 0
    try:
        page_ = session_client().lab_package_index(query, offset, PAGE_SIZE)
    except AuthExpired:
        return (
            None,
            None,
            None,
            True,
            True,
            0,
            alert("Your session has expired; sign in again."),
        )
    except ApiError as exc:
        return None, None, None, True, True, 0, alert(error_message(exc))
    reason = blocked_reason(data, bool(busy))
    have = _installed_map(data)
    rows = []
    for p in page_["results"]:
        current = have.get(p["normalized"])
        outdated = bool(current and p.get("latest") and current != p["latest"])
        badge = None
        if current:
            badge = html.Span(
                f"installed {current}" if outdated else "installed",
                className="msp-pkg-badge " + ("warn" if outdated else "ok"),
            )
        action = None
        if not current or outdated:
            action = dbc.Button(
                "Update" if outdated else "Install",
                id={"type": "lab-pkg-install", "name": p["name"]},
                color="primary",
                size="sm",
                n_clicks=0,
                disabled=bool(reason),
                title=reason
                or f"Install the newest version of {p['name']} that suits this environment",
            )
        rows.append(
            html.Div(
                [
                    html.Div(
                        [
                            html.Div(
                                [
                                    html.Strong(p["name"]),
                                    html.Span(
                                        p.get("latest") or "",
                                        className=(
                                            "font-monospace small text-muted ms-2"
                                        ),
                                    ),
                                    badge,
                                ],
                                className="text-truncate",
                            ),
                            html.Div(
                                [
                                    dbc.Button(
                                        f"Versions ({p.get('versions', 0)})",
                                        id={
                                            "type": "lab-pkg-versions",
                                            "name": p["name"],
                                        },
                                        color="link",
                                        size="sm",
                                        n_clicks=0,
                                        className="p-0",
                                    ),
                                    action,
                                ],
                                className=(
                                    "d-flex align-items-center gap-2 flex-shrink-0"
                                ),
                            ),
                        ],
                        className=(
                            "d-flex justify-content-between align-items-center gap-2"
                        ),
                    ),
                    html.Div(
                        p.get("summary") or "",
                        className="small text-muted text-truncate",
                        title=p.get("summary") or "",
                    ),
                ],
                className="msp-pkg-row",
            )
        )
    total = page_["total"]
    last = min(offset + PAGE_SIZE, total)
    count = (f"{offset + 1}–{last} of {total}" if total else "No packages") + (
        f" matching “{query}”" if query else " on the private index"
    )
    pages = f"Page {offset // PAGE_SIZE + 1} of {max(1, -(-total // PAGE_SIZE))}"
    hint = html.Div(reason, className="msp-pkg-hint") if reason else None
    return (
        rows or html.Div("No package matches.", className="small text-muted"),
        count,
        pages,
        offset == 0,
        last >= total,
        total,
        hint,
    )


@callback(
    Output("lab-pkg-selected", "data"),
    Input({"type": "lab-pkg-versions", "name": ALL}, "n_clicks"),
    State("lab-pkg-selected", "data"),
    prevent_initial_call=True,
)
def select_package(clicks, selected):
    if (
        not ctx.triggered_id
        or not any(clicks or [])
        or not ctx.triggered[0].get("value")
    ):
        return no_update
    name = ctx.triggered_id["name"]
    return None if name == selected else name


@callback(
    Output("lab-pkg-detail", "children"),
    Input("lab-pkg-selected", "data"),
    Input("lab-pkg-data", "data"),
    Input("lab-pkg-busy", "data"),
)
def versions(name, data, busy):
    if not name:
        return None
    try:
        info = session_client().lab_package_versions(name)
    except (AuthExpired, ApiError) as exc:
        return alert(
            error_message(exc)
            if isinstance(exc, ApiError)
            else "Your session has expired."
        )
    current = _installed_map(data).get(_norm(name))
    options = [
        {
            "label": (
                v["version"]
                + (
                    ""
                    if v["installable"]
                    else f" (needs Python {v.get('requires_python')})"
                )
                + (" · installed" if v["version"] == current else "")
            ),
            "value": v["version"],
            "disabled": not v["installable"],
        }
        for v in info["versions"]
    ]
    first = next((v["version"] for v in info["versions"] if v["installable"]), None)
    reason = blocked_reason(data, bool(busy))
    return html.Div(
        [
            html.Div(
                [
                    html.Strong(info["name"]),
                    html.Span(
                        info.get("summary") or "", className="small text-muted ms-2"
                    ),
                ]
            ),
            html.Div(
                [
                    dbc.Select(
                        id={"type": "lab-pkg-version", "n": 0},
                        options=options,
                        value=first,
                        size="sm",
                        style={"maxWidth": "16rem"},
                    ),
                    dbc.Button(
                        "Install this version",
                        id={"type": "lab-pkg-install-version", "n": 0},
                        color="primary",
                        size="sm",
                        n_clicks=0,
                        disabled=bool(reason) or not first,
                        title=reason,
                    ),
                ],
                className="d-flex gap-2 mt-2",
            ),
        ],
        className="msp-pkg-detail",
    )


# --- operations -----------------------------------------------------------------------


@callback(
    Output("lab-pkg-delete-confirm", "displayed"),
    Input({"type": "lab-pkg-envop", "op": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def ask_delete(_clicks):
    trig = ctx.triggered_id
    return bool(trig and trig.get("op") == "delete" and ctx.triggered[0].get("value"))


@callback(
    Output("lab-pkg-op", "data"),
    Output("lab-pkg-alert", "children"),
    Output("lab-pkg-modal-alert", "children"),
    Input("lab-pkg-create", "n_clicks"),
    Input({"type": "lab-pkg-envop", "op": ALL}, "n_clicks"),
    Input("lab-pkg-delete-confirm", "submit_n_clicks"),
    Input({"type": "lab-pkg-install", "name": ALL}, "n_clicks"),
    Input({"type": "lab-pkg-install-version", "n": ALL}, "n_clicks"),
    Input({"type": "lab-pkg-remove", "name": ALL}, "n_clicks"),
    State({"type": "lab-pkg-version", "n": ALL}, "value"),
    State("lab-pkg-selected", "data"),
    State("lab-meta", "data"),
    prevent_initial_call=True,
)
def start(
    _create,
    _envops,
    _confirm,
    _install,
    _install_version,
    _remove,
    chosen,
    selected,
    meta,
):
    trig = ctx.triggered_id
    if not trig or not meta or not ctx.triggered[0].get("value"):
        # components re-rendered, nothing clicked
        return (
            no_update,
            no_update,
            no_update,
        )
    if isinstance(trig, dict) and trig.get("op") == "delete":
        return no_update, no_update, no_update  # asks first (ask_delete)
    nb = meta["notebook_id"]
    try:
        client = session_client()
        if trig == "lab-pkg-create":
            op, packages = "create", []
        elif trig == "lab-pkg-delete-confirm":
            op, packages = "delete", []
        elif trig.get("type") == "lab-pkg-envop":
            op, packages = trig["op"], []
        elif trig.get("type") == "lab-pkg-install":
            best = next(
                (
                    v["version"]
                    for v in client.lab_package_versions(trig["name"])["versions"]
                    if v["installable"]
                ),
                None,
            )
            if not best:
                msg = alert(
                    f"No version of {trig['name']} on the index suits this"
                    " environment's Python."
                )
                return no_update, msg, msg
            op, packages = "install", [{"name": trig["name"], "version": best}]
        elif trig.get("type") == "lab-pkg-install-version":
            version = next((v for v in chosen or [] if v), None)
            if not selected or not version:
                return no_update, no_update, no_update
            op, packages = "install", [{"name": selected, "version": version}]
        elif trig.get("type") == "lab-pkg-remove":
            op, packages = "remove", [{"name": trig["name"]}]
        else:
            return no_update, no_update, no_update
        op_id = client.lab_package_start(nb, op, packages)
    except AuthExpired:
        msg = alert("Your session has expired; sign in again.")
        return no_update, msg, msg
    except ApiError as exc:
        msg = alert(error_message(exc))
        return no_update, msg, msg
    labels = [
        f"{p['name']}=={p['version']}" if p.get("version") else p["name"]
        for p in packages
    ]
    return (
        {
            "id": op_id,
            "op": op,
            "packages": labels,
            "state": "running",
            "notebook_id": nb,
            "progress": {"percent": 1, "phase": "Starting…"},
        },
        None,
        None,
    )


@callback(
    Output("lab-pkg-op", "data", allow_duplicate=True),
    Input("lab-pkg-poll", "n_intervals"),
    State("lab-pkg-op", "data"),
    prevent_initial_call=True,
)
def poll(_n, op):
    if not op or op.get("state") != "running":
        return no_update
    try:
        state = session_client().lab_package_op(op["notebook_id"], op["id"])
    except AuthExpired:
        return {**op, "state": "failed", "message": "Your session has expired."}
    except ApiError as exc:
        return {**op, "state": "failed", "message": error_message(exc)}
    progress = state.get("progress") or {}
    if state.get("state") == "running":  # the estimate never moves backwards
        before = (op.get("progress") or {}).get("percent") or 0
        progress = {**progress, "percent": max(before, progress.get("percent") or 0)}
    return {
        **op,
        "state": state.get("state"),
        "message": state.get("message"),
        "log": state.get("log"),
        "packages": op.get("packages") or state.get("packages"),
        "progress": progress,
    }
