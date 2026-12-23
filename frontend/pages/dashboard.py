"""User dashboard at ``/dashboard`` (webapp.md 4.2; design: Dashboard.png).

``/`` is the landing page (pages/landing.py) for everyone; /dashboard needs a login
(frontend/security.py).
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend.components.common import page_header, stat_card
from shared.enums import WorkflowStatus

REFRESH_MS = 30_000  # polls only while this page is open (webapp.md 2.3)
WIDE = {"xs": 6, "xl": 3}


def _status_options() -> list[dict]:
    options = [{"label": "All statuses", "value": ""}]
    for status in WorkflowStatus:
        label = status.value.replace("_", " ").capitalize()
        options.append({"label": label, "value": status.value})
    return options


def _ink_stat(label: str, value_id: str) -> dbc.Col:
    return dbc.Col(
        [
            html.Div("…", id=value_id, className="msp-stat-value"),
            html.Div(label, className="small"),
        ],
        xs=4,
    )


def _summary_stats() -> dbc.Row:
    cards = [
        stat_card(
            "Calculations",
            "stat-total",
            note="All you own or can see",
            width=WIDE,
        ),
        stat_card(
            "Running",
            "stat-running",
            "accent",
            note="Currently on your cluster",
            width=WIDE,
        ),
        stat_card(
            "Completed",
            "stat-completed",
            "success",
            note="Results ready to explore",
            width=WIDE,
        ),
        stat_card(
            "Failed",
            "stat-failed",
            "danger",
            note="Review calculation errors",
            width=WIDE,
        ),
    ]
    return dbc.Row(cards)


def _compute_card() -> dbc.Card:
    header = html.Div(
        [
            html.Div("Connected compute", className="msp-eyebrow on-ink mb-0"),
            html.Div(id="dash-compute-state"),
        ],
        className="d-flex justify-content-between align-items-center",
    )
    queue_stats = dbc.Row(
        [
            _ink_stat("Queued", "stat-queued"),
            _ink_stat("Awaiting approval", "stat-pending"),
            _ink_stat("Credits", "stat-credits"),
        ],
        className="mb-3",
    )
    cluster_link = html.Div(
        dcc.Link("Cluster status ↗", href="/cluster"),
        className="mt-3",
    )
    body = dbc.CardBody(
        [
            header,
            html.H3("Your HPC cluster", className="mt-3 mb-1"),
            html.Div("SLURM / jobflow-remote", className="font-monospace small mb-3"),
            html.Hr(),
            queue_stats,
            html.Div(id="dash-compute"),
            cluster_link,
        ]
    )
    return dbc.Card(body, className="msp-ink h-100")


def _calculations_card() -> dbc.Card:
    title = html.Div(
        [
            html.Div("Recent calculations"),
            html.Div(
                "Your latest workflows, from submission to result.",
                className="small text-muted fw-normal",
            ),
        ]
    )
    header = dbc.CardHeader(
        html.Div(
            [
                title,
                dcc.Link("View all calculations →", href="/jobs", className="small"),
            ],
            className="d-flex justify-content-between align-items-start",
        )
    )

    search = dbc.Input(
        id="calc-search",
        placeholder="Search by ID, formula or material name",
        debounce=True,
        maxLength=100,
    )
    status_filter = dbc.Select(
        id="calc-status",
        options=_status_options(),
        value="",
    )
    filters = dbc.Row(
        [
            dbc.Col(search, md=8, className="mb-2"),
            dbc.Col(status_filter, md=4, className="mb-2"),
        ]
    )
    pagination = dbc.Pagination(
        id="calc-pagination",
        max_value=1,
        active_page=1,
        fully_expanded=False,
        first_last=True,
        previous_next=True,
        className="mt-2",
    )
    body = dbc.CardBody(
        [
            filters,
            html.Div(id="calc-count", className="small text-muted mb-1"),
            html.Div(id="calc-table"),
            pagination,
        ]
    )
    return dbc.Card([header, body], className="h-100")


def _feed_card(header, body_id: str) -> dbc.Col:
    card = dbc.Card(
        [
            dbc.CardHeader(header),
            dbc.CardBody(id=body_id),
        ],
        className="h-100",
    )
    return dbc.Col(card, md=4, className="mb-3")


def _feeds_row() -> dbc.Row:
    view_all = dbc.Button(
        "View all",
        id="dash-notif-open",
        color="link",
        size="sm",
        n_clicks=0,
        className="p-0",
    )
    notifications_header = html.Div(
        [
            html.Span(
                [
                    "Notifications ",
                    dbc.Badge(id="dashboard-unread", color="danger", pill=True),
                ]
            ),
            view_all,
        ],
        className="d-flex justify-content-between align-items-center",
    )
    return dbc.Row(
        [
            _feed_card("Recent activity", "dashboard-activity"),
            _feed_card("Recent results", "dashboard-results"),
            _feed_card(notifications_header, "dashboard-notifications"),
        ]
    )


def _notifications_modal() -> dbc.Modal:
    """Every notification of the user, newest first, a page at a time
    (callbacks/dashboard.py)."""
    mark_all = dbc.Button(
        "Mark all as read",
        id="dash-notif-mark-all",
        color="outline-secondary",
        size="sm",
        n_clicks=0,
    )
    pagination = dbc.Pagination(
        id="dash-notif-pagination",
        max_value=1,
        active_page=1,
        fully_expanded=False,
        previous_next=True,
        className="mb-0",
    )
    body = dbc.ModalBody(
        [
            html.Div(id="dash-notif-count", className="small text-muted mb-2"),
            dcc.Loading(html.Div(id="dash-notif-list"), delay_show=300),
        ]
    )
    footer = dbc.ModalFooter(
        [pagination, mark_all],
        className="justify-content-between",
    )
    return dbc.Modal(
        [
            dbc.ModalHeader(dbc.ModalTitle("All notifications")),
            body,
            footer,
        ],
        id="dash-notif-modal",
        is_open=False,
        size="lg",
        scrollable=True,
    )


def _toast_area() -> html.Div:
    """New notifications appear here as toasts while the dashboard is open."""
    return html.Div(
        id="dash-toasts",
        className="msp-toast-area",
        **{"aria-live": "polite"},
    )


def layout(**_):
    new_calculation = dcc.Link(
        dbc.Button("+ New calculation", color="primary"),
        href="/submit",
    )
    header = page_header(
        "Workspace overview",
        icon="overview",
        eyebrow="Your research, at a glance",
        lead="Follow your calculations, explore results, and keep discovery moving.",
        actions=[new_calculation],
    )
    main_row = dbc.Row(
        [
            dbc.Col(_calculations_card(), lg=8, className="mb-3"),
            dbc.Col(_compute_card(), lg=4, className="mb-3"),
        ]
    )

    return html.Div(
        [
            dcc.Interval(id="dashboard-refresh", interval=REFRESH_MS, n_intervals=0),
            # newest notifications of the last refresh, and the newest one already
            # shown (kept for the browser tab, so a revisit does not repeat toasts)
            dcc.Store(id="dash-notif-latest"),
            dcc.Store(id="dash-notif-seen", storage_type="session"),
            dcc.Store(id="dash-notif-version", data=0),
            _notifications_modal(),
            _toast_area(),
            header,
            html.Div(id="dashboard-alert"),
            _summary_stats(),
            main_row,
            _feeds_row(),
        ]
    )
