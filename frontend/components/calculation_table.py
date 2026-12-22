"""Calculation table (webapp.md 4.2) built from normalized API rows."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend.components.common import fmt_time, status_badge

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
                        href=f"/calculations/{r.get('calculation_id')}",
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
                href=f"/calculations/{calculation_id}",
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


def notification_list(rows: list[dict]) -> html.Div:
    if not rows:
        return html.Div("No notifications.", className="text-muted small")
    return dbc.ListGroup(
        [
            dbc.ListGroupItem(
                [
                    html.Div(
                        n.get("message"),
                        className="fw-semibold" if not n.get("read") else "",
                    ),
                    html.Small(fmt_time(n.get("created_at")), className="text-muted"),
                ]
            )
            for n in rows
        ],
        flush=True,
    )
