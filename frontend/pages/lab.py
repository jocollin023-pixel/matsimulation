"""/lab and /lab/<notebook_id>: the Python Lab (design: Python Lab.png). Experts and administrators.

A notebook editor in the centre (tabs of the project's notebooks, toolbar, code and markdown cells
with their outputs) and three cards on the right: the connected calculation result, the project's
files and the kernel's environment. Cells run on the backend in the notebook's kernel; "Run all"
runs them one request at a time (callbacks/lab.py), so no request outlives the server timeouts.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

EXEC_TICK_MS = 250


def can_use_lab(user: dict | None) -> bool:
    return bool(user) and user.get("role") in ("expert", "admin")


def _card(title, body, *, extra=None, class_name="") -> dbc.Card:
    head = html.Div([html.Span(title, className="fw-semibold"), extra], className="msp-lab-card-head")
    return dbc.Card(dbc.CardBody([head, *body]), className=f"mb-3 {class_name}".strip())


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
    toolbar = html.Div([
        dbc.Button("▷ Run all", id="lab-run-all", color="primary", size="sm", n_clicks=0),
        dbc.Button("+ Cell", id="lab-add-code", color="outline-secondary", size="sm", n_clicks=0),
        dbc.Button("+ Text", id="lab-add-md", color="outline-secondary", size="sm", n_clicks=0),
        dbc.Button("↻ Restart", id="lab-restart", color="link", size="sm", n_clicks=0, className="text-muted"),
        html.Span(id="lab-python", className="msp-lab-python ms-auto"),
        html.Span(id="lab-kernel-state", className="msp-lab-state"),
    ], className="msp-lab-toolbar")
    notebook = html.Div([
        html.Div([html.Div(id="lab-tabs", className="msp-lab-tabs"),
                  html.Button("+", id="lab-new-open", n_clicks=0, title="New notebook", className="msp-lab-tab-add"),
                  html.Span(id="lab-saved", className="msp-lab-saved ms-auto")], className="msp-lab-tabbar"),
        toolbar,
        html.Div(id="lab-alert"),
        dcc.Loading(html.Div(id="lab-cells-view", className="msp-lab-cells"), delay_show=600, type="dot"),
        html.Div([html.Span(id="lab-executed"), html.Span(id="lab-project-note")], className="msp-lab-foot"),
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
        dcc.Store(id="lab-cells", data=[]),
        dcc.Store(id="lab-meta", data=None),
        dcc.Store(id="lab-queue", data=[]),
        dcc.Store(id="lab-env-data", data=None),
        dcc.Interval(id="lab-exec", interval=EXEC_TICK_MS, disabled=True),
        dcc.Interval(id="lab-poll", interval=15_000, n_intervals=0),
        dcc.Location(id="lab-redirect", refresh="callback-nav"),
        dcc.Download(id="lab-download"),
        new_notebook_modal(),
        page_header("Python Lab", eyebrow="Analyze / Explore / Reproduce",
                    lead="Take your results further, in a notebook connected to your research.",
                    actions=[dbc.Button("Export notebook ↓", id="lab-export", color="outline-secondary", n_clicks=0)]),
        html.Div(id="lab-empty"),
        dbc.Row([dbc.Col(notebook, lg=8, className="mb-3"), dbc.Col(side, lg=4)], id="lab-main"),
    ])
