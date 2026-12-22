"""Projects pages (pages/projects.py): project cards, create/edit/delete, a project's
calculations."""

from __future__ import annotations

import math

import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, dcc, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.calculation_table import calculation_table
from frontend.components.common import alert, fmt_time, page_header
from frontend.pages.projects import PAGE_SIZE

STATS = (
    ("total", "Calculations", ""),
    ("running", "Running", "info"),
    ("queued", "Queued", "secondary"),
    ("completed", "Completed", "success"),
    ("failed", "Failed", "danger"),
)


def job_counts(jobs: dict) -> html.Div:
    """Small status chips: 12 calculations · 2 running · 9 completed · 1 failed."""
    chips = [
        html.Span(
            f"{jobs.get('total', 0)}"
            f" calculation{'s' if jobs.get('total', 0) != 1 else ''}",
            className="fw-semibold",
        )
    ]
    for key, label, color in STATS[1:]:
        if jobs.get(key):
            chips.append(
                html.Span(
                    f"{jobs[key]} {label.lower()}",
                    className=f"msp-proj-chip text-{color}",
                )
            )
    if jobs.get("pending"):
        chips.append(
            html.Span(
                f"{jobs['pending']} awaiting approval",
                className="msp-proj-chip text-warning",
            )
        )
    return html.Div(chips, className="msp-proj-counts")


def project_card(p: dict) -> dbc.Col:
    badge = (
        html.Span("default", className="msp-proj-default")
        if p.get("is_default")
        else None
    )
    return dbc.Col(
        dcc.Link(
            html.Div(
                [
                    html.Div(
                        [
                            html.Span(className="msp-ico ico-folder msp-proj-icon"),
                            html.Span(
                                p["name"], className="msp-proj-name text-truncate"
                            ),
                            badge,
                        ],
                        className="d-flex align-items-center gap-2",
                    ),
                    html.Div(
                        p.get("description") or "No description.",
                        className="msp-proj-desc",
                    ),
                    job_counts(p.get("jobs") or {}),
                    html.Div(
                        (
                            f"Last submission {fmt_time(p['last_submitted_at'])}"
                            if p.get("last_submitted_at")
                            else f"Created {fmt_time(p.get('created_at'))}"
                        ),
                        className="small text-muted mt-auto",
                    ),
                ],
                className="msp-proj-card",
            ),
            href=f"/projects/{p['project_id']}",
            className="text-reset text-decoration-none",
        ),
        md=6,
        xl=4,
        className="mb-3",
    )


# --- list -----------------------------------------------------------------------------


@callback(
    Output("projects-grid", "children"),
    Input("projects-refresh", "n_intervals"),
    Input("projects-version", "data"),
    Input("projects-search", "value"),
)
def load_projects(_n, _version, query):
    try:
        projects = session_client().projects()
    except AuthExpired:
        return session_expired()
    except ApiError as exc:
        return alert(error_message(exc))
    query = (query or "").strip().casefold()
    shown = [
        p
        for p in projects
        if query in p["name"].casefold()
        or query in (p.get("description") or "").casefold()
    ]
    if not shown:
        return html.Div(
            "No project matches." if query else "No projects yet.",
            className="text-muted",
        )
    return dbc.Row([project_card(p) for p in shown])


@callback(
    Output("project-create-modal", "is_open"),
    Input("projects-new", "n_clicks"),
    prevent_initial_call=True,
)
def open_create(n):
    return bool(n)


@callback(
    Output("projects-redirect", "href"),
    Output("project-create-alert", "children"),
    Input("project-create-save", "n_clicks"),
    State("project-create-name", "value"),
    State("project-create-description", "value"),
    prevent_initial_call=True,
)
def create_project(n, name, description):
    if not n:
        return no_update, no_update
    if not (name or "").strip():
        return no_update, alert("Give the project a name.", "warning")
    try:
        project = session_client().create_project(
            name.strip(), (description or "").strip()
        )
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return f"/projects/{project['project_id']}", None


# --- one project ----------------------------------------------------------------------


@callback(
    Output("project-header", "children"),
    Output("project-stats", "children"),
    Output("project-move-select", "options"),
    Input("project-id", "data"),
    Input("project-version", "data"),
    Input("project-refresh", "n_intervals"),
)
def load_project(project_id, _version, _n):
    try:
        client = session_client()
        project = client.project(project_id)
        # the move list is refreshed on load and after changes, not on every timer tick
        others = (
            None
            if ctx.triggered_id == "project-refresh"
            else client.list_calculations(page_size=100)["results"]
        )
    except AuthExpired:
        return session_expired(), None, no_update
    except ApiError as exc:
        return alert(error_message(exc)), None, no_update
    actions = [
        dcc.Link(
            dbc.Button("+ New calculation", color="primary"),
            href=f"/submit?project={project_id}",
        ),
        dbc.Button(
            "Edit", id="project-edit-open", color="outline-secondary", n_clicks=0
        ),
    ]
    if not project.get("is_default"):
        actions.append(
            dbc.Button(
                "Delete", id="project-delete", color="outline-danger", n_clicks=0
            )
        )
    else:
        # keeps the callback's input present
        actions.append(html.Span(id="project-delete"))
    header = page_header(
        project["name"],
        eyebrow="Project" + (" · default" if project.get("is_default") else ""),
        lead=project.get("description") or "",
        actions=actions,
        icon="folder",
    )
    jobs = project.get("jobs") or {}
    stats = html.Div(
        [
            html.Div(
                [
                    html.Div(
                        str(jobs.get(key, 0)),
                        className=f"msp-proj-stat-value text-{color}",
                    ),
                    html.Div(label, className="msp-proj-stat-label"),
                ],
                className="msp-proj-stat",
            )
            for key, label, color in STATS
        ],
        className="msp-proj-stats",
    )
    options = no_update
    if others is not None:
        options = [
            {
                "label": (
                    f"{c['calculation_id']} · {c.get('material') or '—'} · "
                    f"{', '.join(p.replace('_', ' ') for p in c.get('properties') or [])}"
                ),
                "value": c["calculation_id"],
            }
            for c in others
            if c.get("is_owner", True) and c.get("project_id") != project_id
        ]
    return header, stats, options


@callback(
    Output("project-jobs", "children"),
    Output("project-pagination", "max_value"),
    Output("project-count", "children"),
    Input("project-id", "data"),
    Input("project-filter", "value"),
    Input("project-search", "value"),
    Input("project-pagination", "active_page"),
    Input("project-refresh", "n_intervals"),
    Input("project-version", "data"),
)
def load_jobs(project_id, status, search, page, _n, _version):
    try:
        data = session_client().list_calculations(
            project=project_id,
            status=status or None,
            search=(search or "").strip(),
            page=page or 1,
            page_size=PAGE_SIZE,
        )
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(error_message(exc), "warning"), no_update, no_update
    count = data.get("count", 0)
    table = (
        calculation_table(data.get("results", []))
        if count
        else html.Div(
            [
                "No calculations in this project yet. ",
                dcc.Link("Submit one", href=f"/submit?project={project_id}"),
                " or move existing ones here below.",
            ],
            className="text-muted py-3",
        )
    )
    return (
        table,
        max(1, math.ceil(count / PAGE_SIZE)),
        f"{count} calculation{'s' if count != 1 else ''}",
    )


@callback(
    Output("project-edit-modal", "is_open"),
    Output("project-edit-name", "value"),
    Output("project-edit-description", "value"),
    Input("project-edit-open", "n_clicks"),
    State("project-id", "data"),
    prevent_initial_call=True,
)
def open_edit(n, project_id):
    if not n:
        return no_update, no_update, no_update
    try:
        project = session_client().project(project_id)
    except (AuthExpired, ApiError):
        return True, no_update, no_update
    return True, project["name"], project.get("description") or ""


@callback(
    Output("project-edit-modal", "is_open", allow_duplicate=True),
    Output("project-edit-alert", "children"),
    Output("project-version", "data", allow_duplicate=True),
    Input("project-edit-save", "n_clicks"),
    State("project-id", "data"),
    State("project-edit-name", "value"),
    State("project-edit-description", "value"),
    State("project-version", "data"),
    prevent_initial_call=True,
)
def save_edit(n, project_id, name, description, version):
    if not n:
        return no_update, no_update, no_update
    try:
        session_client().update_project(
            project_id,
            name=(name or "").strip(),
            description=(description or "").strip(),
        )
    except AuthExpired:
        return no_update, session_expired(), no_update
    except ApiError as exc:
        return no_update, alert(error_message(exc)), no_update
    return False, None, (version or 0) + 1


@callback(
    Output("project-delete-confirm", "displayed"),
    Input("project-delete", "n_clicks"),
    prevent_initial_call=True,
)
def ask_delete(n):
    return bool(n)


@callback(
    Output("project-redirect", "href"),
    Output("project-alert", "children"),
    Input("project-delete-confirm", "submit_n_clicks"),
    State("project-id", "data"),
    prevent_initial_call=True,
)
def delete_project(n, project_id):
    if not n:
        return no_update, no_update
    try:
        session_client().delete_project(project_id)
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return "/projects", None


@callback(
    Output("project-alert", "children", allow_duplicate=True),
    Output("project-version", "data", allow_duplicate=True),
    Output("project-move-select", "value"),
    Input("project-move", "n_clicks"),
    State("project-id", "data"),
    State("project-move-select", "value"),
    State("project-version", "data"),
    prevent_initial_call=True,
)
def move_jobs(n, project_id, selected, version):
    if not n or not selected:
        return (
            alert("Choose calculations to move.", "warning") if n else no_update,
            no_update,
            no_update,
        )
    try:
        moved = session_client().move_to_project(project_id, list(selected))["moved"]
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(error_message(exc)), no_update, no_update
    note = f"{moved} calculation{'s' if moved != 1 else ''} moved into this project."
    if moved < len(selected):
        note += " Calculations shared with you stay in their owner's project."
    return alert(note, "info"), (version or 0) + 1, []
