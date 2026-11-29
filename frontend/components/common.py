"""Small building blocks used on every page: status badges, time formatting, cards, alerts."""

from __future__ import annotations

from datetime import datetime

import dash_bootstrap_components as dbc
from dash import html

STATUS_COLORS = {
    "draft": "light",
    "pending_approval": "warning",
    "rejected": "dark",
    "submitted": "info",
    "validating": "info",
    "queued": "secondary",
    "running": "primary",
    "partially_completed": "warning",
    "completed": "success",
    "failed": "danger",
    "cancellation_requested": "warning",
    "cancelled": "dark",
    "recovery_required": "danger",
}


def status_badge(status: str | None) -> dbc.Badge:
    status = status or "unknown"
    return dbc.Badge(status.replace("_", " ").title(), color=STATUS_COLORS.get(status, "light"), className="text-wrap")


def fmt_time(value: str | None) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return value


def stat_card(label: str, value_id: str, color: str = "primary") -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody([
                html.Div(label, className="text-muted small text-uppercase"),
                html.H3("…", id=value_id, className=f"mb-0 text-{color}"),
            ]),
            className="h-100 shadow-sm",
        ),
        xs=6, md=4, xl=2, className="mb-3",
    )


def auth_card(title: str, body: list, footer: list | None = None) -> dbc.Row:
    card = [dbc.CardHeader(html.H4(title, className="mb-0")), dbc.CardBody(body)]
    if footer:
        card.append(dbc.CardFooter(footer, className="small"))
    return dbc.Row(dbc.Col(dbc.Card(card, className="shadow-sm"), md=8, lg=5), justify="center")


def field(label: str, component) -> html.Div:
    return html.Div([dbc.Label(label, html_for=getattr(component, "id", None)), component], className="mb-3")


def login_required_notice() -> dbc.Alert:
    return dbc.Alert(
        ["Your session has ended. ", html.A("Log in again", href="/login", className="alert-link"), "."],
        color="warning",
    )


def alert(message: str, color: str = "danger") -> dbc.Alert:
    return dbc.Alert(message, color=color, className="mb-0")
