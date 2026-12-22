"""/projects and /projects/<project_id>: projects group a user's calculations (jobs).

Every user has a default project, which holds calculations submitted without a project.
A project can hold any number of calculations and batches; deleting one moves its
calculations to the default project.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

REFRESH_MS = 15_000
PAGE_SIZE = 25


def project_form(prefix: str, title: str, submit_label: str) -> dbc.Modal:
    """Name + description modal (``<prefix>-modal``, ``-name``, ``-description``,
    ``-save``, ``-alert``)."""
    name = dbc.Input(
        id=f"{prefix}-name",
        maxLength=100,
        placeholder="e.g. Silicon band gaps",
        className="mb-3",
    )
    description = dbc.Textarea(
        id=f"{prefix}-description",
        maxLength=2000,
        style={"minHeight": "90px"},
        placeholder="What this project is about",
    )
    body = dbc.ModalBody(
        [
            dbc.Label("Name", html_for=f"{prefix}-name"),
            name,
            dbc.Label("Description (optional)", html_for=f"{prefix}-description"),
            description,
            html.Div(id=f"{prefix}-alert", className="mt-2"),
        ]
    )
    save_button = dbc.Button(
        submit_label,
        id=f"{prefix}-save",
        color="primary",
        n_clicks=0,
    )
    return dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle(title)),
            body,
            dbc.ModalFooter(save_button),
        ],
        id=f"{prefix}-modal",
        is_open=False,
        centered=True,
    )


def list_layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    new_project = dbc.Button(
        "+ New project",
        id="projects-new",
        color="primary",
        n_clicks=0,
    )
    header = page_header(
        "Projects",
        icon="folder",
        eyebrow="Organize your calculations",
        lead=(
            "Group related calculations and batches, follow them together, and keep"
            " your work tidy."
        ),
        actions=[new_project],
    )
    search = dbc.Input(
        id="projects-search",
        placeholder="Filter projects by name",
        size="sm",
        className="mb-3",
        style={"maxWidth": "22rem"},
        debounce=False,
    )
    return html.Div(
        [
            header,
            dcc.Interval(id="projects-refresh", interval=REFRESH_MS, n_intervals=0),
            dcc.Store(id="projects-version", data=0),
            dcc.Location(id="projects-redirect", refresh="callback-nav"),
            search,
            html.Div(id="projects-alert"),
            dcc.Loading(html.Div(id="projects-grid"), delay_show=500),
            project_form("project-create", "New project", "Create project"),
        ]
    )


# --- project detail ---------------------------------------------------------------

STATUS_FILTERS = [
    {"label": "All", "value": ""},
    {"label": "Running", "value": "running"},
    {"label": "Queued", "value": "queued"},
    {"label": "Failed", "value": "failed"},
    {"label": "Completed", "value": "completed"},
]


def _job_filters() -> dbc.Row:
    status_filter = dbc.RadioItems(
        id="project-filter",
        inline=True,
        className="small",
        value="",
        options=STATUS_FILTERS,
    )
    search = dbc.Input(
        id="project-search",
        placeholder="Calculation id or material",
        debounce=True,
        size="sm",
    )
    return dbc.Row(
        [
            dbc.Col(status_filter, md=7),
            dbc.Col(search, md=5),
        ],
        className="g-2 mb-2",
    )


def _move_card() -> dbc.Card:
    calculation_picker = dcc.Dropdown(
        id="project-move-select",
        multi=True,
        placeholder="Choose calculations",
    )
    move_button = dbc.Button(
        "Move here",
        id="project-move",
        color="outline-primary",
        n_clicks=0,
        className="w-100",
    )
    body = dbc.CardBody(
        [
            html.Div("Add calculations to this project", className="fw-semibold mb-1"),
            html.Div(
                "Move calculations from your other projects here. Batches can be moved"
                " by selecting all their calculations.",
                className="small text-muted mb-2",
            ),
            dbc.Row(
                [
                    dbc.Col(calculation_picker, md=9),
                    dbc.Col(move_button, md=3),
                ],
                className="g-2",
            ),
        ]
    )
    return dbc.Card(body, className="mt-4")


def detail_layout(project_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    pagination = dbc.Pagination(
        id="project-pagination",
        max_value=1,
        active_page=1,
        fully_expanded=False,
        size="sm",
        className="mt-2",
    )
    delete_confirm = dcc.ConfirmDialog(
        id="project-delete-confirm",
        message=(
            "Delete this project? Its calculations are kept and move to your default"
            " project."
        ),
    )
    return html.Div(
        [
            dcc.Link("← All projects", href="/projects", className="small"),
            dcc.Store(id="project-id", data=project_id),
            dcc.Store(id="project-version", data=0),
            dcc.Interval(id="project-refresh", interval=REFRESH_MS, n_intervals=0),
            dcc.Location(id="project-redirect", refresh="callback-nav"),
            html.Div(id="project-alert", className="mt-2"),
            html.Div(id="project-header", className="mt-2"),
            html.Div(id="project-stats", className="mb-3"),
            _job_filters(),
            html.Div(id="project-count", className="small text-muted mb-1"),
            dcc.Loading(html.Div(id="project-jobs"), delay_show=600),
            pagination,
            _move_card(),
            project_form("project-edit", "Edit project", "Save"),
            delete_confirm,
        ]
    )
