"""Guided calculation submission (webapp.md 4.3): steps 1-8 on one page."""

from __future__ import annotations

import uuid

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.components.common import login_required_notice, page_header
from frontend.components.structure_viewer import viewer_layout
from frontend.components.submission import material_option, program_options, step_card
from frontend.pages import batches as batches_page

MAX_UPLOAD_BYTES = 2 * 1024 * 1024


def db_import_panel():
    """Import by ID from the external materials database (next.md C4); shown when it
    is configured."""
    import_form = dbc.InputGroup(
        [
            dbc.Input(
                id="material-db-id",
                placeholder="Database ID, e.g. mp-149",
                maxLength=100,
            ),
            dbc.Button(
                "Import",
                id="material-db-import",
                color="outline-primary",
                n_clicks=0,
            ),
        ],
        size="sm",
        className="mb-2",
    )
    return html.Div(
        [
            dbc.Label("Or import from the materials database"),
            import_form,
        ]
    )


def _project_label(project: dict) -> str:
    suffix = " (default)" if project.get("is_default") else ""
    return project["name"] + suffix


def project_picker(projects: list[dict], wanted: str | None) -> html.Div:
    """Which project the calculation (or batch) goes into; preselected from
    ``/submit?project=<id>``."""
    project_ids = [project["project_id"] for project in projects]
    default = next(
        (project["project_id"] for project in projects if project.get("is_default")),
        None,
    )
    value = wanted if wanted in project_ids else default
    options = [
        {"label": _project_label(project), "value": project["project_id"]}
        for project in projects
    ]

    dropdown = dcc.Dropdown(
        id="submit-project",
        value=value,
        clearable=False,
        style={"minWidth": "18rem"},
        options=options,
    )
    return html.Div(
        [
            dbc.Label("Project", html_for="submit-project", className="mb-1"),
            html.Div(
                [
                    dropdown,
                    dcc.Link("Manage projects", href="/projects", className="small"),
                ],
                className="d-flex align-items-center gap-3 flex-wrap",
            ),
        ],
        className="msp-submit-project mb-3",
    )


# --- steps ------------------------------------------------------------------------


def _material_step(materials: list[dict], db_import: bool):
    upload = dcc.Upload(
        id="material-upload",
        max_size=MAX_UPLOAD_BYTES,
        multiple=False,
        children=html.Div(["Drag and drop or ", html.A("choose a file")]),
        className="border border-2 rounded p-3 text-center bg-light mb-2",
        style={"borderStyle": "dashed", "cursor": "pointer"},
    )
    name = dbc.Input(
        id="material-name",
        placeholder="Name (optional, defaults to the formula)",
        maxLength=200,
        className="mb-2",
    )
    previous_materials = dcc.Dropdown(
        id="material-select",
        options=[material_option(material) for material in materials],
        placeholder="Select a material",
        className="mb-3",
    )
    sources = dbc.Col(
        [
            dbc.Label("Upload a structure (CIF, POSCAR or CONTCAR)"),
            upload,
            name,
            db_import_panel() if db_import else None,
            batches_page.submit_panel(),
            html.Div(id="material-upload-alert", className="mb-3"),
            dbc.Label("Or select a previously uploaded material"),
            previous_materials,
            html.Div(id="material-summary"),
        ],
        lg=5,
    )
    return step_card(
        1,
        "Select a material",
        [dbc.Row([dbc.Col(viewer_layout(), lg=7), sources])],
    )


def _program_step(programs: list[dict]):
    # a single program is preselected
    preselected = programs[0]["program_id"] if len(programs) == 1 else None
    no_programs = None
    if not programs:
        no_programs = html.Div(
            "No modeling programs are available yet. Ask an administrator to seed the"
            " catalog.",
            className="text-muted",
        )
    return step_card(
        2,
        "Select a modeling program",
        [
            dbc.RadioItems(
                id="program-select",
                value=preselected,
                options=program_options(programs),
                className="msp-program-select",
            ),
            no_programs,
        ],
    )


def _properties_step():
    return step_card(
        3,
        "Select properties",
        [
            html.Div(
                "Select a program first.",
                id="property-hint",
                className="small text-muted mb-2",
            ),
            # selected property ids of all group cards
            dcc.Store(id="property-select", data=[]),
            dbc.Row(id="property-cards", className="g-3"),
        ],
    )


def _method_and_profile_steps() -> dbc.Row:
    """Steps 4 and 5 side by side (stacked on narrow screens)."""
    method = step_card(
        4,
        "Select a calculation method",
        [dbc.RadioItems(id="method-select", options=[], value=None)],
    )
    profile = step_card(
        5,
        "Select a calculation profile",
        [dbc.RadioItems(id="profile-select", options=[], value=None)],
    )
    return dbc.Row(
        [
            dbc.Col(method, lg=6),
            dbc.Col(profile, lg=6),
        ],
        className="g-3 msp-step-row",
    )


def _parameters_step():
    return step_card(
        6,
        "Parameters",
        [
            dcc.Store(id="param-schema"),
            html.Div(
                "Select a program, properties and profile to see the parameters.",
                id="parameter-form",
                className="text-muted",
            ),
        ],
    )


def _reuse_question() -> html.Div:
    """Asked when the project already holds an identical, completed geometry
    optimization (filled in by the preview callback)."""
    choice = dbc.RadioItems(
        id="reuse-relax-choice",
        options=[
            {"label": "Yes, start from its optimized structure", "value": "reuse"},
            {"label": "No, optimize the geometry again", "value": "rerun"},
        ],
        value=None,
        className="small",
    )
    return html.Div(
        [
            dcc.Store(id="reuse-relax-candidate"),
            html.Div(id="reuse-relax-question", className="mb-2"),
            choice,
        ],
        id="reuse-relax-box",
        className="msp-reuse-question mt-3",
        hidden=True,
    )


def _review_step():
    estimate_button = dbc.Button(
        "Preview workflow and estimate",
        id="estimate-button",
        color="primary",
        n_clicks=0,
        className="me-2",
    )
    submit_button = dbc.Button(
        "Submit calculation",
        id="submit-button",
        color="success",
        disabled=True,
        n_clicks=0,
        className="me-2",
    )
    batch_button = dbc.Button(
        "Submit as a batch",
        id="batch-submit",
        color="info",
        disabled=True,
        n_clicks=0,
    )
    return step_card(
        7,
        "Workflow preview, review and submit",
        [
            dcc.Store(id="plan-payload"),
            dcc.Store(id="idempotency-key"),
            # one batch per page visit: re-clicks are idempotent
            dcc.Store(id="batch-key", data=uuid.uuid4().hex),
            # in-app navigation to the new calculation
            dcc.Location(id="submit-redirect", refresh="callback-nav"),
            html.P(
                "The backend validates the full request, plans the workflow (shared"
                " stages run once) and estimates resources, runtime and credits.",
                className="small text-muted",
            ),
            estimate_button,
            submit_button,
            batch_button,
            html.Div(
                "Preview the workflow first; then confirm the summary and submit.",
                id="submit-hint",
                className="small text-muted mt-2",
            ),
            html.Div(id="submit-alert", className="mt-2"),
            _reuse_question(),
            dcc.Loading(html.Div(id="estimate-result", className="mt-3")),
        ],
    )


def layout(project: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    # --- data ---
    try:
        client = session_client()
        materials = client.list_materials().get("results", [])
        programs = client.programs()
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice()
    except ApiError as exc:
        return dbc.Alert(exc.message, color="danger")

    try:
        projects = client.projects()
    except ApiError:
        projects = []  # the calculation then goes into the default project
    try:
        db_import = client.materials_import_enabled()
    except ApiError:
        db_import = False  # import by ID is optional: never block the page on it

    # --- page ---
    header = page_header(
        "Submit",
        icon="plus",
        eyebrow="Calculations / submit",
        lead="Start with a material. Define the physics. Run on your cluster.",
    )
    if projects:
        picker = project_picker(projects, project)
    else:
        picker = dcc.Store(id="submit-project")

    return html.Div(
        [
            header,
            picker,
            _material_step(materials, db_import),
            _program_step(programs),
            _properties_step(),
            _method_and_profile_steps(),
            _parameters_step(),
            _review_step(),
        ],
        className="msp-submit-page",
    )
