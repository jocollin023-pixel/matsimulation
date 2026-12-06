"""/lab and /lab/<notebook_id>: the Python Lab (design: Python Lab.png). Experts and administrators.

A Jupyter notebook in the centre and three cards on the right: the connected calculation result,
the project's files and the kernel's environment. The notebook itself (Monaco editors, cells, outputs
and the WebSocket to the notebook's IPython kernel) is run in the browser by assets/lab-notebook.js
inside ``#lab-notebook``; no Dash callback touches that element. The toolbar buttons are plain
buttons that script handles. Dash keeps the tabs, the side cards, new/switch/delete and export.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header


def can_use_lab(user: dict | None) -> bool:
    return bool(user) and user.get("role") in ("expert", "admin")


def _card(title, body, *, extra=None, class_name="") -> dbc.Card:
    head = html.Div([html.Span(title, className="fw-semibold"), extra], className="msp-lab-card-head")
    return dbc.Card(dbc.CardBody([head, *body]), className=f"mb-3 {class_name}".strip())


def jupyterlab_card() -> dbc.Card:
    """JupyterLab on the cluster (backend/apps/labhub). Hidden until the hub is configured on the platform.

    "Open JupyterLab" opens a named tab during the click, asks the backend for a single-use ticket (a Dash
    callback, so the session's CSRF token and origin check apply) and posts it to the hub in that tab.
    """
    return dbc.Card(dbc.CardBody([
        dcc.Store(id="lab-hub-init", data=0),
        dcc.Store(id="lab-hub-launch"),
        html.Div([
            html.Div([html.Div("JupyterLab on the cluster", className="fw-semibold"),
                      html.Div(id="lab-hub-text", className="small text-muted")]),
            html.Div([html.Span(id="lab-hub-state", className="me-2"),
                      dbc.Button("Open JupyterLab ↗", id="lab-hub-open", color="primary", size="sm", n_clicks=0,
                                 disabled=True, title="Opens in a new tab")], className="d-flex align-items-center"),
        ], className="d-flex justify-content-between align-items-center gap-3 flex-wrap"),
        html.Div(id="lab-hub-alert", className="mt-2"),
    ]), id="lab-hub-card", className="mb-3", style={"display": "none"})


def new_notebook_modal() -> dbc.Modal:
    return dbc.Modal([
        dbc.ModalHeader(dbc.ModalTitle("New notebook")),
        dbc.ModalBody([
            dbc.Label("Name", className="small"),
            dbc.Input(id="lab-new-name", placeholder="silicon_dos_analysis", maxLength=120, className="mb-2"),
            dbc.Label("Project", className="small"),
            dbc.Input(id="lab-new-project", placeholder="Silicon study", maxLength=60, list="lab-projects"),
            html.Datalist(id="lab-projects"),
            html.Div("Notebooks of one project share its data/ folder.", className="small text-muted mt-1"),
            html.Div(id="lab-new-alert", className="mt-2"),
        ]),
        dbc.ModalFooter([dbc.Button("Cancel", id="lab-new-cancel", color="outline-secondary", n_clicks=0),
                         dbc.Button("Create", id="lab-new-create", color="primary", n_clicks=0)]),
    ], id="lab-new-modal", is_open=False)


def layout(notebook_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    if not can_use_lab(auth_session.current_user()):
        return dbc.Alert("The Python Lab is available to experts and administrators.", color="info")
    def tool(label, button_id, title, cls="btn btn-sm btn-outline-secondary"):   # handled by lab-notebook.js
        return html.Button(label, id=button_id, title=title, className=cls, type="button")

    toolbar = html.Div([
        tool("▷ Run all", "lab-run-all", "Run every cell from the top", "btn btn-sm btn-primary"),
        tool("+ Cell", "lab-add-code", "Add a code cell"),
        tool("+ Text", "lab-add-md", "Add a Markdown cell"),
        tool("■ Interrupt", "lab-interrupt", "Stop the running cell", "btn btn-sm btn-link text-muted"),
        tool("↻ Restart", "lab-restart", "Restart the kernel (clears all variables)", "btn btn-sm btn-link text-muted"),
        tool("Save", "lab-save", "Save the notebook (Ctrl+S)", "btn btn-sm btn-outline-secondary msp-lab-save"),
        html.Span(id="lab-python", className="msp-lab-python ms-auto"),
        html.Span("Connecting…", id="lab-kernel-state", className="msp-lab-dot busy"),
    ], className="msp-lab-toolbar")
    notebook = html.Div([
        html.Div([html.Div(id="lab-tabs", className="msp-lab-tabs"),
                  html.Button("+", id="lab-new-open", n_clicks=0, title="New notebook", className="msp-lab-tab-add"),
                  html.Span(id="lab-saved", className="msp-lab-saved ms-auto")], className="msp-lab-tabbar"),
        toolbar,
        html.Div(id="lab-alert"),
        html.Div(id="lab-js-alert", className="alert alert-warning py-2 small m-3", style={"display": "none"}),
        html.Div(html.Div(id="lab-cells", className="msp-lab-cells"), id="lab-notebook",
                 **{"data-notebook-id": notebook_id or ""}),
        html.Div([html.Span(id="lab-executed"),
                  html.Span("Shift+Enter runs a cell · Ctrl+S saves", className="msp-lab-hint"),
                  html.Span(id="lab-project-note")], className="msp-lab-foot"),
    ], className="msp-lab")
    side = [
        _card("Connected result", [
            dcc.Dropdown(id="lab-connect", placeholder="Connect a completed calculation", className="mb-2"),
            html.Div(id="lab-connected"),
        ], class_name="msp-lab-side"),
        _card("Files", [
            html.Div(id="lab-files"),
            html.Div([dcc.Upload(html.Span("Upload data ↑", className="msp-link"), id="lab-upload", multiple=False),
                      html.Span(id="lab-files-count", className="small text-muted")],
                     className="d-flex justify-content-between align-items-center mt-2 pt-2 border-top"),
            html.Div(id="lab-files-alert", className="mt-2"),
        ], class_name="msp-lab-side"),
        _card("Environment", [html.Div(id="lab-env")], extra=html.Span(id="lab-env-state"),
              class_name="msp-lab-side"),
        html.Div([html.Div("Keep insight connected.", className="msp-display"),
                  html.Div("Your notebook stays with its project and source calculation.")],
                 className="msp-quiet"),
    ]
    return html.Div([
        dcc.Store(id="lab-nb-id", data=notebook_id),
        dcc.Store(id="lab-meta", data=None),
        dcc.Store(id="lab-env-data", data=None),
        dcc.Location(id="lab-redirect", refresh="callback-nav"),
        dcc.Download(id="lab-download"),
        dcc.ConfirmDialog(id="lab-delete-confirm"),
        new_notebook_modal(),
        page_header("Python Lab", eyebrow="Analyze / Explore / Reproduce",
                    lead="Take your results further, in a notebook connected to your research.",
                    actions=[dcc.Dropdown(id="lab-switch", placeholder="Open a notebook…", clearable=False,
                                          className="msp-lab-switch"),
                             dbc.Button("Export notebook ↓", id="lab-export", color="outline-secondary", n_clicks=0,
                                        title="Download the notebook as last saved (.ipynb)")]),
        jupyterlab_card(),
        html.Div(id="lab-empty"),
        dbc.Row([dbc.Col(notebook, lg=8, className="mb-3"), dbc.Col(side, lg=4)], id="lab-main"),
    ])
