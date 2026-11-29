"""User dashboard (webapp.md 4.2; design: Dashboard.png). ``/`` shows the public landing page
(pages/landing.py) to visitors who are not logged in."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import page_header, stat_card
from frontend.pages import landing
from shared.enums import WorkflowStatus

REFRESH_MS = 30_000  # polls only while this page is open (webapp.md 2.3)
WIDE = {"xs": 6, "xl": 3}


def _ink_stat(label: str, value_id: str) -> dbc.Col:
    return dbc.Col([html.Div("…", id=value_id, className="msp-stat-value"),
                    html.Div(label, className="small")], xs=4)


def layout(**_):
    if not auth_session.is_logged_in():
        return landing.layout()
    status_options = [{"label": "All statuses", "value": ""}] + [
        {"label": s.value.replace("_", " ").capitalize(), "value": s.value} for s in WorkflowStatus
    ]
    compute = dbc.Card(dbc.CardBody([
        html.Div([html.Div("Connected compute", className="msp-eyebrow on-ink mb-0"),
                  html.Div(id="dash-compute-state")], className="d-flex justify-content-between align-items-center"),
        html.H3("Your HPC cluster", className="mt-3 mb-1"),
        html.Div("SLURM / jobflow-remote", className="font-monospace small mb-3"),
        html.Hr(),
        dbc.Row([_ink_stat("Queued", "stat-queued"), _ink_stat("Awaiting approval", "stat-pending"),
                 _ink_stat("Credits", "stat-credits")], className="mb-3"),
        html.Div(id="dash-compute"),
        html.Div(dcc.Link("Cluster status ↗", href="/cluster"), className="mt-3"),
    ]), className="msp-ink h-100")

    return html.Div([
        dcc.Interval(id="dashboard-refresh", interval=REFRESH_MS, n_intervals=0),
        page_header("Workspace overview", eyebrow="Your research, at a glance",
                    lead="Follow your calculations, explore results, and keep discovery moving.",
                    actions=[dcc.Link(dbc.Button("+ New calculation", color="primary"), href="/submit")]),
        html.Div(id="dashboard-alert"),
        dbc.Row([
            stat_card("Calculations", "stat-total", note="All you own or can see", width=WIDE),
            stat_card("Running", "stat-running", "accent", note="Currently on your cluster", width=WIDE),
            stat_card("Completed", "stat-completed", "success", note="Results ready to explore", width=WIDE),
            stat_card("Failed", "stat-failed", "danger", note="Review calculation errors", width=WIDE),
        ]),
        dbc.Row([
            dbc.Col(dbc.Card([
                dbc.CardHeader(html.Div([
                    html.Div([html.Div("Recent calculations"),
                              html.Div("Your latest workflows, from submission to result.",
                                       className="small text-muted fw-normal")]),
                    dcc.Link("View all calculations →", href="/jobs", className="small"),
                ], className="d-flex justify-content-between align-items-start")),
                dbc.CardBody([
                    dbc.Row([
                        dbc.Col(dbc.Input(id="calc-search", placeholder="Search by ID, formula or material name",
                                          debounce=True, maxLength=100), md=8, className="mb-2"),
                        dbc.Col(dbc.Select(id="calc-status", options=status_options, value=""), md=4,
                                className="mb-2"),
                    ]),
                    html.Div(id="calc-count", className="small text-muted mb-1"),
                    html.Div(id="calc-table"),
                    dbc.Pagination(id="calc-pagination", max_value=1, active_page=1, fully_expanded=False,
                                   first_last=True, previous_next=True, className="mt-2"),
                ]),
            ], className="h-100"), lg=8, className="mb-3"),
            dbc.Col(compute, lg=4, className="mb-3"),
        ]),
        dbc.Row([
            dbc.Col(dbc.Card([dbc.CardHeader("Recent activity"), dbc.CardBody(id="dashboard-activity")],
                             className="h-100"), md=4, className="mb-3"),
            dbc.Col(dbc.Card([dbc.CardHeader("Recent results"), dbc.CardBody(id="dashboard-results")],
                             className="h-100"), md=4, className="mb-3"),
            dbc.Col(dbc.Card([dbc.CardHeader(["Notifications ", dbc.Badge(id="dashboard-unread", color="danger",
                                                                          pill=True)]),
                              dbc.CardBody(id="dashboard-notifications")], className="h-100"),
                    md=4, className="mb-3"),
        ]),
    ])
