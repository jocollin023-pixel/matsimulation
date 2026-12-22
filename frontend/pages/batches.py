"""/batches and /batches/<batch_id> (next.md C3). Both refresh every 15 s while work
is running."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

REFRESH_MS = 15_000


def list_layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div(
        [
            page_header(
                "Batches",
                icon="layers",
                eyebrow="One setup, many structures",
                lead="Follow every structure of a batch calculation from one place.",
                actions=[
                    dcc.Link(dbc.Button("+ New batch", color="primary"), href="/submit")
                ],
            ),
            dcc.Interval(id="batches-refresh", interval=REFRESH_MS, n_intervals=0),
            dcc.Loading(html.Div(id="batches-body"), delay_show=400),
        ]
    )


def detail_layout(batch_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div(
        [
            dcc.Link("← All batches", href="/batches", className="small"),
            dcc.Store(id="batch-id", data=batch_id),
            dcc.Store(id="batch-version", data=0),
            dcc.Interval(id="batch-refresh", interval=REFRESH_MS, n_intervals=0),
            html.Div(id="batch-alert", className="mt-2"),
            html.Div(id="batch-header", className="mt-2"),
            dcc.Loading(html.Div(id="batch-children"), delay_show=600),
        ]
    )


def submit_panel():
    """Step 1 of the Submit page: optional extra structures that turn the request
    into a batch."""
    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(
                    "Batch: run the same calculation on many structures",
                    className="fw-semibold mb-1",
                ),
                html.Div(
                    "Add several CIF/POSCAR files, a ZIP of them, or database IDs."
                    " Configure the calculation below, preview it on one structure, then"
                    " submit it for all of them.",
                    className="small text-muted mb-2",
                ),
                dcc.Upload(
                    id="batch-upload",
                    multiple=True,
                    children=html.Div(
                        ["Drop files or a ZIP here, or ", html.A("choose files")]
                    ),
                    className="border rounded p-2 text-center bg-light mb-2 small",
                    style={"borderStyle": "dashed", "cursor": "pointer"},
                ),
                dbc.Textarea(
                    id="batch-db-ids",
                    placeholder="Database IDs (optional), separated by spaces or commas",
                    className="mb-2",
                    style={"minHeight": "60px"},
                ),
                dbc.Button(
                    "Add to batch",
                    id="batch-add",
                    size="sm",
                    color="outline-primary",
                    n_clicks=0,
                    className="me-2",
                ),
                dbc.Button(
                    "Clear", id="batch-clear", size="sm", color="link", n_clicks=0
                ),
                dcc.Store(id="batch-structures", data=[]),
                html.Div(id="batch-structures-view", className="mt-2"),
            ]
        ),
        className="mb-3 border-info",
    )
