"""/jobs: "My jobs" (next.md C2). Every calculation the user can see, with live status and
inline cancel/retry. Refreshes every 15 s; failed rows show the readable error title, and the
full explanation is on the calculation page."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header
from shared.enums import WorkflowStatus

REFRESH_MS = 15_000
PAGE_SIZE = 25

# Quick filters: label -> status value sent to the API ("" = all).
ACTIVE_FILTERS = [("All", ""), ("Awaiting approval", WorkflowStatus.PENDING_APPROVAL),
                  ("Queued", WorkflowStatus.QUEUED), ("Running", WorkflowStatus.RUNNING),
                  ("Failed", WorkflowStatus.FAILED), ("Completed", WorkflowStatus.COMPLETED)]


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div([
        page_header("Calculations", eyebrow="Your computational workspace",
                    lead="Track every workflow, from the first submission to the final result.",
                    actions=[dcc.Link(dbc.Button("+ New calculation", color="primary"), href="/submit")]),
        dcc.Interval(id="jobs-refresh", interval=REFRESH_MS, n_intervals=0),
        dcc.Store(id="jobs-version", data=0),
        dbc.Row([
            dbc.Col(dbc.RadioItems(id="jobs-filter", options=[{"label": label, "value": str(value)}
                                                              for label, value in ACTIVE_FILTERS],
                                   value="", inline=True, className="small"), md=8),
            dbc.Col(dbc.Input(id="jobs-search", placeholder="Calculation id or material", debounce=True,
                              size="sm"), md=4),
        ], className="g-2 mb-2"),
        html.Div(id="jobs-alert"),
        html.Div(id="jobs-count", className="small text-muted mb-1"),
        dcc.Loading(html.Div(id="jobs-table"), delay_show=600),
        dbc.Pagination(id="jobs-pagination", max_value=1, active_page=1, fully_expanded=False, size="sm",
                       className="mt-2"),
    ])
