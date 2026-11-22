"""/calculations/<calculation_id> (webapp.md 4.4). Polls while the calculation is active (webapp.md 2.3)."""

from __future__ import annotations

from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice

REFRESH_MS = 15_000


def layout(calculation_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div([
        dcc.Store(id="calc-id", data=calculation_id),
        dcc.Store(id="calc-version", data=0),
        dcc.Interval(id="calc-refresh", interval=REFRESH_MS, n_intervals=0),
        html.Div(id="calc-action-alert"),
        dcc.Loading(html.Div(id="calc-detail-body"), delay_show=600),
    ])
