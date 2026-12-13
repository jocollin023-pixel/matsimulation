"""/workflows (list) and /workflows/<workflow_id> (editor) for custom workflows (next.md D).

The editor shows one card per step. A step has a program, hand-edited input files (prefilled
from the program's template, with placeholders such as {{ATOMIC_POSITIONS}} filled on the
compute node, plus further files the user adds or uploads, several at a time), the outputs it
takes from earlier steps (structure, charge density, wavefunction, or all their result files),
and its resources. Choosing or uploading a material
imports its structure (species, cell, atomic positions) into every QE step (pw.in) and VASP step (POSCAR).
``/workflows/new`` starts an empty workflow. Every save creates a new version; runs record the version they used.
Experts and administrators also get "+ Add step": a generic step (``run.sh`` plus a blank input file)
for any program installed on the cluster; the backend refuses generic steps from other users.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

MAX_UPLOAD_BYTES = 2 * 1024 * 1024   # as on the Submit page

LIMITED_VALIDATION = ("Hand-edited inputs are run as written: the platform checks the workflow's structure, files "
                      "and resources, not the physics of your inputs.")


def list_layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div([
        page_header("Custom workflows", icon="flow", eyebrow="Build / reuse / reproduce",
                    lead="Hand-edited Quantum ESPRESSO and VASP inputs, wired into workflows you can save, share "
                         "and run on any of your materials.",
                    actions=[dcc.Link(dbc.Button("+ New workflow", color="primary"), href="/workflows/new")]),
        dcc.Interval(id="wf-list-refresh", interval=60_000, n_intervals=0),
        dcc.Loading(html.Div(id="wf-list-body"), delay_show=400),
    ])


def can_add_generic(user: dict | None) -> bool:
    return bool(user) and user.get("role") in ("expert", "admin")


def editor_layout(workflow_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    generic = can_add_generic(auth_session.current_user())
    return html.Div([
        dcc.Link("← All workflows", href="/workflows", className="small"),
        dcc.Store(id="wf-id", data=None if workflow_id == "new" else workflow_id),
        dcc.Store(id="wf-steps", data=[]),
        dcc.Store(id="wf-templates"),
        dcc.Location(id="wf-redirect", refresh="callback-nav"),
        dbc.Alert(LIMITED_VALIDATION, color="warning", className="py-2 small mt-2"),
        dbc.Row([
            dbc.Col(dbc.Input(id="wf-name", placeholder="Workflow name", maxLength=200), md=5),
            dbc.Col(dbc.Input(id="wf-description", placeholder="Description (optional)", maxLength=2000), md=7),
        ], className="g-2 mb-2"),
        html.Div(id="wf-meta", className="small text-muted mb-2"),
        html.Div([
            dbc.Button("+ Add step", id={"type": "wf-add", "program": "generic"}, size="sm",
                       color="outline-primary", n_clicks=0, className="me-1",
                       title="A blank step: your own run.sh and input file, for any program on the cluster")
            if generic else None,
            dbc.Button("+ QE step", id={"type": "wf-add", "program": "qe"}, size="sm", color="outline-primary",
                       n_clicks=0, className="me-1"),
            dbc.Button("+ VASP step", id={"type": "wf-add", "program": "vasp"}, size="sm", color="outline-primary",
                       n_clicks=0, className="me-3"),
            dbc.Button("Check", id="wf-validate", size="sm", color="outline-secondary", n_clicks=0,
                       className="me-1"),
            dbc.Button("Save new version", id="wf-save", size="sm", color="success", n_clicks=0, className="me-1"),
            dbc.Button("Duplicate", id="wf-duplicate", size="sm", color="outline-secondary", n_clicks=0),
        ], className="mb-2"),
        html.Div(id="wf-alert"),
        dbc.Row([
            dbc.Col(html.Div(id="wf-step-cards"), lg=8),
            dbc.Col([
                dbc.Card([dbc.CardHeader("Workflow graph"), dbc.CardBody(html.Div(id="wf-graph"))],
                         className="shadow-sm mb-3"),
                dbc.Card([dbc.CardHeader("Material"), dbc.CardBody([
                    dcc.Upload(id="wf-material-upload", max_size=MAX_UPLOAD_BYTES, multiple=False,
                               children=html.Div(["Drop a structure file or ", html.A("choose one")],
                                                 className="small"),
                               className="msp-dropzone mb-1"),
                    html.Div("CIF, POSCAR or CONTCAR. It is added to your materials.",
                             className="small text-muted mb-2"),
                    html.Div(id="wf-material-upload-alert"),
                    dbc.Label("Or choose one of your materials", html_for="wf-run-material", className="small mb-1"),
                    dcc.Dropdown(id="wf-run-material", placeholder="Material", className="mb-2"),
                    html.Div(id="wf-material-info", className="small"),
                ])], className="shadow-sm mb-3"),
                dbc.Card([dbc.CardHeader("Run"), dbc.CardBody([
                    html.Div("Runs the saved workflow on the material above.", className="small text-muted mb-2"),
                    dbc.Button("Run saved workflow", id="wf-run", color="primary", size="sm", n_clicks=0),
                    dcc.Store(id="wf-run-key"),
                    html.Div(id="wf-run-alert", className="mt-2"),
                    html.Div(id="wf-runs", className="mt-2"),
                ])], className="shadow-sm mb-3"),
                dbc.Card([dbc.CardHeader("Share with experts"), dbc.CardBody([
                    dbc.InputGroup([dbc.Input(id="wf-share-user", placeholder="Expert username"),
                                    dbc.Button("Share", id="wf-share", n_clicks=0, color="outline-primary")],
                                   size="sm"),
                    html.Div(id="wf-share-alert", className="mt-2 small"),
                ])], className="shadow-sm"),
            ], lg=4),
        ]),
    ])
