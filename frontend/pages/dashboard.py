"""User dashboard (webapp.md 4.2)."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, stat_card
from shared.enums import WorkflowStatus

REFRESH_MS = 30_000  # polls only while this page is open (webapp.md 2.3)


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    user = auth_session.current_user() or {}
    status_options = [{"label": "All statuses", "value": ""}] + [
        {"label": s.value.replace("_", " ").title(), "value": s.value} for s in WorkflowStatus
    ]
    return html.Div([
        dcc.Interval(id="dashboard-refresh", interval=REFRESH_MS, n_intervals=0),
        html.H2(f"Welcome, {user.get('full_name') or user.get('username', '')}", className="mb-4"),
        html.Div(id="dashboard-alert"),
        dbc.Row([
            stat_card("Total", "stat-total"),
            stat_card("Awaiting approval", "stat-pending", "warning"),
            stat_card("Running", "stat-running", "primary"),
            stat_card("Queued", "stat-queued", "secondary"),
            stat_card("Completed", "stat-completed", "success"),
            stat_card("Failed", "stat-failed", "danger"),
            stat_card("Credits", "stat-credits", "info"),
        ]),
        dbc.Row([
            dbc.Col(dbc.Card([dbc.CardHeader("Recent activity"), dbc.CardBody(id="dashboard-activity")],
                             className="h-100 shadow-sm"), md=4, className="mb-3"),
            dbc.Col(dbc.Card([dbc.CardHeader("Recent results"), dbc.CardBody(id="dashboard-results")],
                             className="h-100 shadow-sm"), md=4, className="mb-3"),
            dbc.Col(dbc.Card([dbc.CardHeader(["Notifications ", dbc.Badge(id="dashboard-unread", color="danger",
                                                                          pill=True)]),
                              dbc.CardBody(id="dashboard-notifications")],
                             className="h-100 shadow-sm"), md=4, className="mb-3"),
        ]),
        dbc.Card([
            dbc.CardHeader(html.Div([
                html.Span("Calculations", className="fw-semibold"),
                html.Small(id="calc-count", className="text-muted"),
            ], className="d-flex justify-content-between")),
            dbc.CardBody([
                dbc.Row([
                    dbc.Col(dbc.Input(id="calc-search", placeholder="Search by ID, formula or material name",
                                      debounce=True, maxLength=100), md=8, className="mb-2"),
                    dbc.Col(dbc.Select(id="calc-status", options=status_options, value=""), md=4, className="mb-2"),
                ]),
                html.Div(id="calc-table"),
                dbc.Pagination(id="calc-pagination", max_value=1, active_page=1, fully_expanded=False,
                               first_last=True, previous_next=True, className="mt-2"),
            ]),
        ], className="shadow-sm"),
    ])
