"""/jobs: "My jobs" (next.md C2).

Every calculation the user can see, with live status and inline cancel/retry. Refreshes
every 15 s; failed rows show the readable error title, and the full explanation is on
the calculation page.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.api_client import ApiError, session_client
from frontend.components.common import login_required_notice, page_header
from shared.enums import WorkflowStatus

REFRESH_MS = 15_000
PAGE_SIZE = 25

# Quick filters: label -> status value sent to the API ("" = all).
ACTIVE_FILTERS = [
    ("All", ""),
    ("Awaiting approval", WorkflowStatus.PENDING_APPROVAL),
    ("Queued", WorkflowStatus.QUEUED),
    ("Running", WorkflowStatus.RUNNING),
    ("Failed", WorkflowStatus.FAILED),
    ("Completed", WorkflowStatus.COMPLETED),
]


def _project_options() -> list[dict]:
    try:
        projects = session_client().projects()
    except ApiError:
        return []
    return [
        {"label": project["name"], "value": project["project_id"]}
        for project in projects
    ]


def _filters(projects: list[dict], project: str | None) -> dbc.Row:
    status_options = [
        {"label": label, "value": str(value)} for label, value in ACTIVE_FILTERS
    ]
    status_filter = dbc.RadioItems(
        id="jobs-filter",
        options=status_options,
        value="",
        inline=True,
        className="small",
    )

    known_project = any(option["value"] == project for option in projects)
    project_filter = dcc.Dropdown(
        id="jobs-project",
        options=projects,
        placeholder="All projects",
        value=project if known_project else None,
        className="msp-dropdown-sm",
    )
    search = dbc.Input(
        id="jobs-search",
        placeholder="Calculation id or material",
        debounce=True,
        size="sm",
    )
    return dbc.Row(
        [
            dbc.Col(status_filter, lg=6),
            dbc.Col(project_filter, lg=3),
            dbc.Col(search, lg=3),
        ],
        className="g-2 mb-2",
    )


def layout(project: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    projects = _project_options()

    new_calculation = dcc.Link(
        dbc.Button("+ New calculation", color="primary"),
        href="/submit",
    )
    header = page_header(
        "Calculations",
        icon="bolt",
        eyebrow="Your computational workspace",
        lead="Track every workflow, from the first submission to the final result.",
        actions=[new_calculation],
    )
    pagination = dbc.Pagination(
        id="jobs-pagination",
        max_value=1,
        active_page=1,
        fully_expanded=False,
        size="sm",
        className="mt-2",
    )
    return html.Div(
        [
            header,
            dcc.Interval(id="jobs-refresh", interval=REFRESH_MS, n_intervals=0),
            dcc.Store(id="jobs-version", data=0),
            _filters(projects, project),
            html.Div(id="jobs-alert"),
            html.Div(id="jobs-count", className="small text-muted mb-1"),
            dcc.Loading(html.Div(id="jobs-table"), delay_show=600),
            pagination,
        ]
    )
