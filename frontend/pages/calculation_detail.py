"""/jobs/<calculation_id> (webapp.md 4.4; /calculations/<id> redirects here). Polls
while the calculation is active (webapp.md 2.3).

Three tabs: Overview (status, stages, diagnostics, history), Results (normalized
results, calculated structure, plots) and Files (job files with downloads). Results and
files are loaded when their tab is opened.

Inactive tab panes are moved off-screen instead of being hidden with ``display: none``:
the Results tab holds a Crystal Toolkit 3D scene whose camera controls must start with a
real size (see ``structure_viewer.viewer_layout``).
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice
from frontend.components.files import FILE_CATEGORIES
from frontend.components.structure_viewer import viewer_layout

REFRESH_MS = 15_000
TABS = ("overview", "results", "files")


def share_card() -> dbc.Card:
    """Owner/administrator only: share the calculation with experts (next.md B1)."""
    share_form = dbc.InputGroup(
        [
            dbc.Input(id="share-username", placeholder="Expert username"),
            dbc.Button(
                "Share",
                id="share-add",
                n_clicks=0,
                color="outline-primary",
            ),
        ],
        size="sm",
        className="mb-2",
    )
    body = dbc.CardBody(
        [
            html.Div(
                "Experts you share with can view this calculation and its results.",
                className="small text-muted mb-2",
            ),
            share_form,
            html.Div(id="share-alert"),
            html.Div(id="share-list"),
        ]
    )
    return dbc.Card(
        [
            dbc.CardHeader(html.Span("Share with experts", className="fw-semibold")),
            body,
        ],
        id="share-card",
        className="shadow-sm mb-3",
    )


# --- tab panes --------------------------------------------------------------------


def _overview_pane() -> html.Div:
    return html.Div(
        [
            dcc.Loading(html.Div(id="calc-detail-body"), delay_show=600),
            share_card(),
        ],
        id="pane-overview",
        className="calc-pane",
    )


def _results_toolbar() -> html.Div:
    export_buttons = [
        dbc.Button(
            export_format.upper(),
            id={"type": "calc-export", "format": export_format},
            size="sm",
            color="outline-secondary",
            n_clicks=0,
        )
        for export_format in ("json", "cif", "csv")
    ]
    refresh_button = dbc.Button(
        "Refresh results",
        id="results-refresh",
        size="sm",
        color="outline-secondary",
        n_clicks=0,
    )
    actions = html.Div(
        [
            html.Span("Export: ", className="small text-muted me-1"),
            dbc.ButtonGroup(export_buttons, className="me-2"),
            refresh_button,
        ],
        className="d-flex align-items-center",
    )
    return html.Div(
        [
            html.Span(
                "Results are read from the workflow outputs when a stage finishes.",
                className="small text-muted",
            ),
            actions,
        ],
        className="d-flex justify-content-between align-items-center mb-2",
    )


def _results_pane() -> html.Div:
    structure_card = dbc.Card(
        [
            dbc.CardHeader(html.Span("Calculated structure", className="fw-semibold")),
            dbc.CardBody(
                viewer_layout(
                    "The calculated structure appears when the relaxation or static"
                    " stage has finished.",
                    name="result",
                )
            ),
        ],
        className="shadow-sm mb-3",
    )
    structure_row = dbc.Row(
        [
            dbc.Col(structure_card, lg=5),
            dbc.Col(html.Div(id="results-lattice"), lg=7),
        ]
    )
    return html.Div(
        [
            _results_toolbar(),
            dcc.Loading(html.Div(id="results-summary"), delay_show=400),
            structure_row,
            dcc.Loading(html.Div(id="results-body"), delay_show=400),
        ],
        id="pane-results",
        className="calc-pane calc-pane-offscreen",
    )


def _files_pane() -> html.Div:
    category_options = [
        {"label": category.capitalize(), "value": category}
        for category in FILE_CATEGORIES
    ]
    category_filter = dcc.Dropdown(
        id="files-category",
        multi=True,
        placeholder="All file types",
        options=category_options,
    )
    name_filter = dbc.Input(
        id="files-search",
        placeholder="Filter by name or stage",
        debounce=True,
    )
    refresh_button = dbc.Button(
        "Refresh",
        id="files-refresh",
        size="sm",
        color="outline-secondary",
        n_clicks=0,
    )
    filters = dbc.Row(
        [
            dbc.Col(category_filter, md=4),
            dbc.Col(name_filter, md=5),
            dbc.Col(refresh_button, md=3, className="text-md-end"),
        ],
        className="g-2 mb-2",
    )
    return html.Div(
        [
            filters,
            dcc.Store(id="files-data"),
            dcc.Store(id="files-delete-target"),
            dcc.ConfirmDialog(id="files-delete-confirm"),
            html.Div(id="files-feedback", className="mb-2"),
            dcc.Loading(html.Div(id="files-body"), delay_show=400),
        ],
        id="pane-files",
        className="calc-pane calc-pane-offscreen",
    )


def layout(calculation_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    tabs = dbc.Tabs(
        [
            dbc.Tab(label="Overview", tab_id="overview"),
            dbc.Tab(label="Results", tab_id="results"),
            dbc.Tab(label="Files", tab_id="files"),
        ],
        id="calc-tabs",
        active_tab="overview",
        className="mb-3",
    )
    panes = html.Div(
        [_overview_pane(), _results_pane(), _files_pane()],
        className="calc-panes",
    )
    return html.Div(
        [
            dcc.Store(id="calc-id", data=calculation_id),
            dcc.Store(id="calc-version", data=0),
            dcc.Download(id="calc-export-download"),
            dcc.Interval(id="calc-refresh", interval=REFRESH_MS, n_intervals=0),
            html.Div(id="calc-action-alert"),
            tabs,
            panes,
        ]
    )
