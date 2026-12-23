"""Calculation table (webapp.md 4.2) built from normalized API rows."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend.components.common import fmt_time, job_url, status_badge

COLUMNS = [
    "Calculation ID",
    "Material",
    "Program",
    "Properties",
    "Method",
    "Status",
    "Submitted",
    "Completed",
    "Credits",
]


def _status_cell(r: dict):
    """Status badge plus the readable error title of failed calculations (next.md
    C2)."""
    title = r.get("error_title")
    return [
        status_badge(r.get("status")),
        html.Div(title, className="small text-danger") if title else None,
    ]


def _actions_cell(r: dict):
    calc_id = r.get("calculation_id")
    buttons = []
    if r.get("can_cancel"):
        buttons.append(
            dcc.ConfirmDialogProvider(
                dbc.Button(
                    "Cancel", size="sm", color="outline-danger", className="me-1"
                ),
                id={"type": "job-cancel", "id": calc_id},
                message=f"Cancel {calc_id}? Running jobs will be stopped.",
            )
        )
    if r.get("can_retry"):
        buttons.append(
            dbc.Button(
                "Retry",
                id={"type": "job-retry", "id": calc_id},
                size="sm",
                color="outline-primary",
                n_clicks=0,
            )
        )
    return html.Div(buttons, className="d-flex")


def calculation_table(rows: list[dict], *, actions: bool = False) -> html.Div:
    """Calculation rows; with ``actions`` a Cancel/Retry column is added (the My jobs
    page)."""
    if not rows:
        return html.Div("No calculations found.", className="text-muted py-3")
    columns = COLUMNS + (["Actions"] if actions else [])
    body = [
        html.Tr(
            [
                html.Td(
                    dcc.Link(
                        html.Code(r.get("calculation_id") or "—"),
                        href=job_url(r.get("calculation_id")),
                    )
                ),
                html.Td(r.get("material") or "—"),
                html.Td((r.get("program") or "—").upper()),
                html.Td(
                    ", ".join(p.replace("_", " ") for p in r.get("properties") or [])
                    or "—"
                ),
                html.Td(r.get("method") or "—"),
                html.Td(_status_cell(r)),
                html.Td(fmt_time(r.get("submitted_at"))),
                html.Td(fmt_time(r.get("completed_at"))),
                html.Td("—" if r.get("credits") is None else str(r["credits"])),
                html.Td(_actions_cell(r)) if actions else None,
            ]
        )
        for r in rows
    ]
    return dbc.Table(
        [html.Thead(html.Tr([html.Th(c) for c in columns])), html.Tbody(body)],
        hover=True,
        responsive=True,
        size="sm",
        className="align-middle",
    )


def _activity_item(row: dict) -> dbc.ListGroupItem:
    calculation_id = row.get("calculation_id")
    changed_at = fmt_time(row.get("updated_at") or row.get("completed_at"))
    calculation = html.Div(
        [
            dcc.Link(
                html.Code(calculation_id),
                href=job_url(calculation_id),
            ),
            " ",
            html.Span(row.get("material") or ""),
        ]
    )
    status = html.Div(
        [
            status_badge(row.get("status")),
            html.Small(" " + changed_at, className="text-muted"),
        ]
    )
    return dbc.ListGroupItem(
        html.Div(
            [calculation, status],
            className="d-flex justify-content-between flex-wrap gap-2",
        )
    )


def activity_list(rows: list[dict], empty: str) -> html.Div:
    if not rows:
        return html.Div(empty, className="text-muted small")
    items = [_activity_item(row) for row in rows]
    return dbc.ListGroup(items, flush=True)


KIND_LABELS = {
    "success": "Completed",
    "warning": "Attention",
    "danger": "Failed",
    "info": "Information",
}


def notification_list(rows: list[dict]) -> html.Div:
    if not rows:
        return html.Div("No notifications.", className="text-muted small")
    return dbc.ListGroup(
        [_notification_item(n) for n in rows],
        flush=True,
    )


def _notification_item(notification: dict) -> dbc.ListGroupItem:
    message = html.Div(
        notification.get("message"),
        className="" if notification.get("read") else "fw-semibold",
    )
    details = [
        html.Small(fmt_time(notification.get("created_at")), className="text-muted")
    ]
    if notification.get("calculation_id"):
        details.append(
            dcc.Link(
                "Open job",
                href=job_url(notification["calculation_id"]),
                className="small ms-2",
            )
        )
    return dbc.ListGroupItem([message, html.Div(details)])


def notification_toast(notification: dict) -> dbc.Toast:
    """A new notification as a toast; it closes by itself after 10 s."""
    kind = notification.get("kind") or "info"
    body = [html.Div(notification.get("message"))]
    if notification.get("calculation_id"):
        body.append(
            dcc.Link(
                "Open job",
                href=job_url(notification["calculation_id"]),
                className="small",
            )
        )
    return dbc.Toast(
        body,
        id={"type": "dash-toast", "id": notification.get("id")},
        header=KIND_LABELS.get(kind, "Notification"),
        icon=kind if kind in KIND_LABELS else "info",
        is_open=True,
        dismissable=True,
        duration=10_000,
        className="mb-2",
    )
