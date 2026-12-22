"""Custom workflows (next.md D): /workflows (list), /workflows/<workflow_id> (editor).

The editor shows one card per step. A step has a program, hand-edited input files
(prefilled from the program's template, with placeholders such as {{ATOMIC_POSITIONS}}
filled on the compute node, plus further files the user adds or uploads, several at a
time), the outputs it takes from earlier steps (structure, charge density, wavefunction,
or all their result files), and its resources. Choosing or uploading a material imports
its structure (species, cell, atomic positions) into every QE step (pw.in) and VASP step
(POSCAR). ``/workflows/new`` starts an empty workflow. Every save creates a new version;
runs record the version they used. Experts and administrators also get "+ Add step": a
generic step (``run.sh`` plus a blank input file) for any program installed on the
cluster; the backend refuses generic steps from other users.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # as on the Submit page

LIMITED_VALIDATION = (
    "Hand-edited inputs are run as written: the platform checks the workflow's"
    " structure, files and resources, not the physics of your inputs."
)


def list_layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div(
        [
            page_header(
                "Custom workflows",
                icon="flow",
                eyebrow="Build / reuse / reproduce",
                lead=(
                    "Hand-edited Quantum ESPRESSO and VASP inputs, wired into workflows"
                    " you can save, share and run on any of your materials."
                ),
                actions=[
                    dcc.Link(
                        dbc.Button("+ New workflow", color="primary"),
                        href="/workflows/new",
                    )
                ],
            ),
            dcc.Interval(id="wf-list-refresh", interval=60_000, n_intervals=0),
            dcc.Loading(html.Div(id="wf-list-body"), delay_show=400),
        ]
    )


def can_add_generic(user: dict | None) -> bool:
    return bool(user) and user.get("role") in ("expert", "admin")


def editor_layout(workflow_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    generic = can_add_generic(auth_session.current_user())
    stored_id = None if workflow_id == "new" else workflow_id

    side_cards = [
        _graph_card(),
        _material_card(),
        _run_card(),
        _share_card(),
    ]
    return html.Div(
        [
            dcc.Link("← All workflows", href="/workflows", className="small"),
            dcc.Store(id="wf-id", data=stored_id),
            dcc.Store(id="wf-steps", data=[]),
            dcc.Store(id="wf-templates"),
            dcc.Location(id="wf-redirect", refresh="callback-nav"),
            dbc.Alert(LIMITED_VALIDATION, color="warning", className="py-2 small mt-2"),
            _name_row(),
            html.Div(id="wf-meta", className="small text-muted mb-2"),
            _toolbar(generic),
            html.Div(id="wf-alert"),
            dbc.Row(
                [
                    dbc.Col(html.Div(id="wf-step-cards"), lg=8),
                    dbc.Col(side_cards, lg=4),
                ]
            ),
        ]
    )


# --- editor parts -----------------------------------------------------------------


def _name_row() -> dbc.Row:
    name = dbc.Input(id="wf-name", placeholder="Workflow name", maxLength=200)
    description = dbc.Input(
        id="wf-description",
        placeholder="Description (optional)",
        maxLength=2000,
    )
    return dbc.Row(
        [
            dbc.Col(name, md=5),
            dbc.Col(description, md=7),
        ],
        className="g-2 mb-2",
    )


def _toolbar_button(label: str, button_id, color: str, class_name: str = "", **kw):
    if class_name:
        kw["className"] = class_name
    return dbc.Button(
        label,
        id=button_id,
        size="sm",
        color=color,
        n_clicks=0,
        **kw,
    )


def _toolbar(generic: bool) -> html.Div:
    generic_step = None
    if generic:
        generic_step = _toolbar_button(
            "+ Add step",
            {"type": "wf-add", "program": "generic"},
            "outline-primary",
            "me-1",
            title=(
                "A blank step: your own run.sh and input file, for any program on the"
                " cluster"
            ),
        )
    qe_step = _toolbar_button(
        "+ QE step",
        {"type": "wf-add", "program": "qe"},
        "outline-primary",
        "me-1",
    )
    vasp_step = _toolbar_button(
        "+ VASP step",
        {"type": "wf-add", "program": "vasp"},
        "outline-primary",
        "me-3",
    )
    check = _toolbar_button("Check", "wf-validate", "outline-secondary", "me-1")
    save = _toolbar_button("Save new version", "wf-save", "success", "me-1")
    duplicate = _toolbar_button("Duplicate", "wf-duplicate", "outline-secondary")
    return html.Div(
        [generic_step, qe_step, vasp_step, check, save, duplicate],
        className="mb-2",
    )


def _side_card(title: str, body, class_name: str = "shadow-sm mb-3") -> dbc.Card:
    return dbc.Card(
        [
            dbc.CardHeader(title),
            dbc.CardBody(body),
        ],
        className=class_name,
    )


def _graph_card() -> dbc.Card:
    return _side_card("Workflow graph", html.Div(id="wf-graph"))


def _material_card() -> dbc.Card:
    upload = dcc.Upload(
        id="wf-material-upload",
        max_size=MAX_UPLOAD_BYTES,
        multiple=False,
        children=html.Div(
            [
                "Drop a structure file or ",
                html.A("choose one"),
            ],
            className="small",
        ),
        className="msp-dropzone mb-1",
    )
    body = [
        upload,
        html.Div(
            "CIF, POSCAR or CONTCAR. It is added to your materials.",
            className="small text-muted mb-2",
        ),
        html.Div(id="wf-material-upload-alert"),
        dbc.Label(
            "Or choose one of your materials",
            html_for="wf-run-material",
            className="small mb-1",
        ),
        dcc.Dropdown(id="wf-run-material", placeholder="Material", className="mb-2"),
        html.Div(id="wf-material-info", className="small"),
    ]
    return _side_card("Material", body)


def _run_card() -> dbc.Card:
    body = [
        html.Div(
            "Runs the saved workflow on the material above.",
            className="small text-muted mb-2",
        ),
        dbc.Button(
            "Run saved workflow",
            id="wf-run",
            color="primary",
            size="sm",
            n_clicks=0,
        ),
        dcc.Store(id="wf-run-key"),
        html.Div(id="wf-run-alert", className="mt-2"),
        html.Div(id="wf-runs", className="mt-2"),
    ]
    return _side_card("Run", body)


def _share_card() -> dbc.Card:
    share_form = dbc.InputGroup(
        [
            dbc.Input(id="wf-share-user", placeholder="Expert username"),
            dbc.Button(
                "Share",
                id="wf-share",
                n_clicks=0,
                color="outline-primary",
            ),
        ],
        size="sm",
    )
    body = [
        share_form,
        html.Div(id="wf-share-alert", className="mt-2 small"),
    ]
    return _side_card("Share with experts", body, class_name="shadow-sm")
