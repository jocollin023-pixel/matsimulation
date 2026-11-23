"""Calculation table (webapp.md 4.2) built from normalized API rows."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend.components.common import fmt_time, status_badge

COLUMNS = ["Calculation ID", "Material", "Program", "Properties", "Method", "Status", "Submitted", "Completed",
           "Credits"]


def calculation_table(rows: list[dict]) -> html.Div:
    if not rows:
        return html.Div("No calculations found.", className="text-muted py-3")
    body = [
        html.Tr([
            html.Td(dcc.Link(html.Code(r.get("calculation_id") or "—"), href=f"/calculations/{r.get('calculation_id')}")),
            html.Td(r.get("material") or "—"),
            html.Td((r.get("program") or "—").upper()),
            html.Td(", ".join(p.replace("_", " ") for p in r.get("properties") or []) or "—"),
            html.Td(r.get("method") or "—"),
            html.Td(status_badge(r.get("status"))),
            html.Td(fmt_time(r.get("submitted_at"))),
            html.Td(fmt_time(r.get("completed_at"))),
            html.Td("—" if r.get("credits") is None else str(r["credits"])),
        ])
        for r in rows
    ]
    return dbc.Table(
        [html.Thead(html.Tr([html.Th(c) for c in COLUMNS])), html.Tbody(body)],
        hover=True, responsive=True, size="sm", className="align-middle",
    )


def activity_list(rows: list[dict], empty: str) -> html.Div:
    if not rows:
        return html.Div(empty, className="text-muted small")
    return dbc.ListGroup(
        [
            dbc.ListGroupItem(
                html.Div([
                    html.Div([dcc.Link(html.Code(r.get("calculation_id")), href=f"/calculations/{r.get('calculation_id')}"),
                              " ", html.Span(r.get("material") or "")]),
                    html.Div([status_badge(r.get("status")),
                              html.Small(" " + fmt_time(r.get("updated_at") or r.get("completed_at")),
                                         className="text-muted")]),
                ], className="d-flex justify-content-between flex-wrap gap-2")
            )
            for r in rows
        ],
        flush=True,
    )


def notification_list(rows: list[dict]) -> html.Div:
    if not rows:
        return html.Div("No notifications.", className="text-muted small")
    return dbc.ListGroup(
        [
            dbc.ListGroupItem(
                [html.Div(n.get("message"), className="fw-semibold" if not n.get("read") else ""),
                 html.Small(fmt_time(n.get("created_at")), className="text-muted")]
            )
            for n in rows
        ],
        flush=True,
    )
