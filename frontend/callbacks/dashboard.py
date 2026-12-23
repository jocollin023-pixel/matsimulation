"""Dashboard data loading. Polls the API only while the dashboard is open (webapp.md
2.3)."""

from __future__ import annotations

import math

import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, html, no_update

from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.callbacks.common import session_expired
from frontend.components.calculation_table import (
    activity_list,
    calculation_table,
    notification_list,
    notification_toast,
)
from frontend.components.common import alert

PAGE_SIZE = 20
NOTIFICATIONS_PAGE_SIZE = 20
MAX_TOASTS = 5
_STATS = ("total", "running", "queued", "completed", "failed", "pending")


@callback(
    *[Output(f"stat-{k}", "children") for k in _STATS],
    Output("stat-credits", "children"),
    Output("dashboard-activity", "children"),
    Output("dashboard-results", "children"),
    Output("dashboard-notifications", "children"),
    Output("dashboard-unread", "children"),
    Output("dash-notif-latest", "data"),
    Output("dashboard-alert", "children"),
    Input("dashboard-refresh", "n_intervals"),
)
def refresh_summary(_n):
    keep = [no_update] * (len(_STATS) + 6)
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
        data.get("notifications", []),
        None,
    )


# --- notifications: toasts and the "View all" dialog ----------------------------------


def _newest_key(notification: dict) -> list[str]:
    return [notification.get("created_at") or "", notification.get("id") or ""]


@callback(
    Output("dash-toasts", "children"),
    Output("dash-notif-seen", "data"),
    Input("dash-notif-latest", "data"),
    State("dash-notif-seen", "data"),
)
def show_new_notifications(latest, seen):
    """Toasts for notifications newer than the newest one already shown. The first
    load in a browser tab only remembers where the list stands, so opening the
    dashboard does not replay old notifications."""
    if not latest:
        return no_update, no_update
    newest = max(_newest_key(n) for n in latest)
    if not seen:
        return no_update, newest
    fresh = [n for n in latest if _newest_key(n) > list(seen)]
    if not fresh:
        return no_update, no_update
    oldest_first = sorted(fresh, key=_newest_key)[-MAX_TOASTS:]
    return [notification_toast(n) for n in oldest_first], newest


@callback(
    Output("dash-notif-modal", "is_open"),
    Input("dash-notif-open", "n_clicks"),
    prevent_initial_call=True,
)
def open_all_notifications(clicks):
    return bool(clicks)


@callback(
    Output("dash-notif-list", "children"),
    Output("dash-notif-pagination", "max_value"),
    Output("dash-notif-count", "children"),
    Input("dash-notif-modal", "is_open"),
    Input("dash-notif-pagination", "active_page"),
    Input("dash-notif-version", "data"),
)
def load_all_notifications(is_open, page, _version):
    if not is_open:
        return no_update, no_update, no_update
    try:
        data = session_client().notifications(
            page=page or 1, page_size=NOTIFICATIONS_PAGE_SIZE
        )
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(exc.message, "warning"), no_update, no_update
    count = data.get("count", 0)
    unread = data.get("unread", 0)
    summary = f"{count} notification{'s' if count != 1 else ''}, {unread} unread"
    pages = max(1, math.ceil(count / NOTIFICATIONS_PAGE_SIZE))
    return notification_list(data.get("results", [])), pages, summary


@callback(
    Output("dash-notif-version", "data"),
    Output("dashboard-unread", "children", allow_duplicate=True),
    Output("dashboard-alert", "children", allow_duplicate=True),
    Input("dash-notif-mark-all", "n_clicks"),
    State("dash-notif-version", "data"),
    prevent_initial_call=True,
)
def mark_all_notifications_read(clicks, version):
    if not clicks or ctx.triggered_id != "dash-notif-mark-all":
        return no_update, no_update, no_update
    try:
        session_client().mark_notifications_read()
    except AuthExpired:
        return no_update, no_update, session_expired()
    except ApiError as exc:
        return no_update, no_update, alert(exc.message, "warning")
    return (version or 0) + 1, None, None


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
    load = data.get("cpu_load") or {}
    memory = data.get("memory") or {}
    queue = data.get("queue") or {}

    allocated, total = cpus.get("allocated", 0), cpus.get("total", 0) or 0
    usage_bars = [
        _usage_bar(
            "Cores allocated",
            f"{allocated:,} / {total:,}",
            100 * allocated / total if total else None,
        ),
        _usage_bar(
            "CPU load",
            f"{load['load']:g} on {load['cpus']:,} cores" if load.get("cpus") else "—",
            load.get("percent"),
        ),
        _usage_bar(
            "RAM in use",
            (
                f"{_gb(memory['used_mb'])} / {_gb(memory['total_mb'])} GB"
                if memory.get("total_mb")
                else "—"
            ),
            memory.get("percent"),
        ),
    ]
    queue_line = html.Div(
        f"{data.get('nodes_total', 0)} nodes · {queue.get('running', 0)} running · "
        f"{queue.get('pending', 0)} pending jobs on the cluster",
        className="small",
    )
    online = html.Span("Online", className="msp-status s-completed")
    return html.Div([*usage_bars, queue_line]), online


def _usage_bar(label: str, value: str, percent: float | None) -> html.Div:
    """One labelled usage line with a progress bar (no bar when the value is
    unknown)."""
    caption = html.Div(
        [
            html.Span(label),
            html.Span(value, className="font-monospace"),
        ],
        className="d-flex justify-content-between small mb-1",
    )
    bar = (
        dbc.Progress(
            value=round(percent),
            style={"height": "6px"},
            className="mb-2",
        )
        if percent is not None
        else html.Div(className="mb-2")
    )
    return html.Div([caption, bar])


def _gb(megabytes: float) -> str:
    return f"{megabytes / 1024:.1f}"
