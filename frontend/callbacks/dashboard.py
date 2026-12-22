"""Dashboard data loading. Polls the API only while the dashboard is open (webapp.md
2.3)."""

from __future__ import annotations

import math

import dash_bootstrap_components as dbc
from dash import Input, Output, callback, html, no_update

from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.callbacks.common import session_expired
from frontend.components.calculation_table import (
    activity_list,
    calculation_table,
    notification_list,
)
from frontend.components.common import alert

PAGE_SIZE = 20
_STATS = ("total", "running", "queued", "completed", "failed", "pending")


@callback(
    *[Output(f"stat-{k}", "children") for k in _STATS],
    Output("stat-credits", "children"),
    Output("dashboard-activity", "children"),
    Output("dashboard-results", "children"),
    Output("dashboard-notifications", "children"),
    Output("dashboard-unread", "children"),
    Output("dashboard-alert", "children"),
    Input("dashboard-refresh", "n_intervals"),
)
def refresh_summary(_n):
    keep = [no_update] * (len(_STATS) + 5)
    try:
        data = session_client().dashboard_summary()
    except AuthExpired:
        return (*keep, session_expired())
    except ApiError as exc:
        return (*keep, alert(exc.message, "warning"))

    counts = data.get("counts", {})
    credits = data.get("credits") or {}
    credit_text = str(credits.get("available")) if credits.get("enabled") else "—"
    unread = data.get("unread_notifications") or 0
    return (
        *[str(counts.get(k, 0)) for k in _STATS],
        credit_text,
        activity_list(data.get("recent_activity", []), "No recent activity."),
        activity_list(data.get("recent_results", []), "No results yet."),
        notification_list(data.get("notifications", [])),
        str(unread) if unread else None,
        None,
    )


@callback(
    Output("calc-pagination", "active_page"),
    Input("calc-search", "value"),
    Input("calc-status", "value"),
    prevent_initial_call=True,
)
def reset_page_on_filter_change(_search, _status):
    return 1


@callback(
    Output("calc-table", "children"),
    Output("calc-pagination", "max_value"),
    Output("calc-count", "children"),
    Input("calc-search", "value"),
    Input("calc-status", "value"),
    Input("calc-pagination", "active_page"),
    Input("dashboard-refresh", "n_intervals"),
)
def refresh_table(search, status, page, _n):
    try:
        data = session_client().list_calculations(
            search=(search or "").strip(),
            status=status or None,
            page=page or 1,
            page_size=PAGE_SIZE,
        )
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(exc.message, "warning"), no_update, no_update
    count = data.get("count", 0)
    return (
        calculation_table(data.get("results", [])),
        max(1, math.ceil(count / PAGE_SIZE)),
        f"{count} calculation{'s' if count != 1 else ''}",
    )


# --- connected compute panel (design: Dashboard.png) ----------------------------------


@callback(
    Output("dash-compute", "children"),
    Output("dash-compute-state", "children"),
    Input("dashboard-refresh", "n_intervals"),
)
def compute_panel(_n):
    """Live, aggregated cluster numbers from the read-only SLURM monitor (no per-user
    data)."""
    try:
        data = session_client().cluster_summary()
    except ApiError:
        return html.Div(
            "Cluster status is not available right now.", className="small"
        ), html.Span("Unknown", className="msp-status s-cancelled")
    if data.get("available") is False:
        return html.Div(
            f"Cluster monitoring unavailable: {data.get('reason', '')}",
            className="small",
        ), html.Span("Unavailable", className="msp-status s-cancelled")
    cpus = data.get("cpus") or {}
    queue = data.get("queue") or {}
    used, total = cpus.get("allocated", 0), cpus.get("total", 0) or 0
    share = round(100 * used / total) if total else 0
    return html.Div(
        [
            html.Div(
                [
                    html.Span("Cores in use"),
                    html.Span(f"{used:,} / {total:,}", className="font-monospace"),
                ],
                className="d-flex justify-content-between small mb-1",
            ),
            dbc.Progress(value=share, style={"height": "6px"}, className="mb-2"),
            html.Div(
                f"{data.get('nodes_total', 0)} nodes · {queue.get('running', 0)} running · "
                f"{queue.get('pending', 0)} pending jobs on the cluster",
                className="small",
            ),
        ]
    ), html.Span("Online", className="msp-status s-completed")
