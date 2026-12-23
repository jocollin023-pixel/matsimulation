"""Small building blocks used on every page: status badges, time formatting, cards,
alerts."""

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


JOB_URL_PREFIX = "/jobs"


def job_url(calculation_id: str) -> str:
    """Address of a calculation's page (pages/calculation_detail.py)."""
    return f"{JOB_URL_PREFIX}/{calculation_id}"


def status_badge(status: str | None) -> html.Span:
    """Soft tinted status pill of the design system (``.msp-status.s-<status>`` in
    assets/10-app.css)."""
    status = status or "unknown"
    return html.Span(
        status.replace("_", " ").capitalize(), className=f"msp-status s-{status}"
    )


def fmt_time(value: str | None) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return value


TONES = {
    "primary": "",
    "secondary": "",
    "warning": "tone-amber",
    "success": "tone-green",
    "danger": "tone-red",
    "info": "",
    "accent": "tone-accent",
}


def stat_card(
    label: str,
    value_id: str,
    color: str = "primary",
    note: str | None = None,
    *,
    width: dict | None = None,
) -> dbc.Col:
    """Design-system stat card: label, large number, optional coloured note."""
    tone = TONES.get(color, "")
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Div(label, className="msp-stat-label"),
                    html.Div("…", id=value_id, className="msp-stat-value"),
                    html.Div(note, className=f"msp-stat-note {tone}") if note else None,
                ]
            ),
            className="h-100 msp-stat",
        ),
        **(width or {"xs": 6, "md": 4, "xl": 2}),
        className="mb-3",
    )


def page_header(
    title: str,
    *,
    eyebrow: str | None = None,
    lead: str | None = None,
    actions=None,
    icon: str | None = None,
) -> html.Div:
    """Page title block of the design: mono eyebrow, serif title (after the page's
    sidebar icon), lead text, actions on the right."""
    heading = (
        html.H2(
            [
                html.Span(
                    html.Span(className=f"msp-ico ico-{icon}"),
                    className="msp-page-icon",
                    **{"aria-hidden": "true"},
                ),
                html.Span(title),
            ]
        )
        if icon
        else html.H2(title)
    )
    return html.Div(
        [
            html.Div(
                [
                    html.Div(eyebrow, className="msp-eyebrow") if eyebrow else None,
                    heading,
                    html.P(lead, className="lead") if lead else None,
                ]
            ),
            html.Div(actions, className="d-flex gap-2 flex-wrap") if actions else None,
        ],
        className="msp-page-head",
    )


def auth_card(title: str, body: list, footer: list | None = None) -> dbc.Row:
    card = [dbc.CardHeader(html.H4(title, className="mb-0")), dbc.CardBody(body)]
    if footer:
        card.append(dbc.CardFooter(footer, className="small"))
    return html.Div(
        [
            html.Div(
                html.Img(
                    src="/assets/logo.svg",
                    alt="",
                    style={"width": "52px", "height": "52px"},
                ),
                className="text-center mb-3",
            ),
            dbc.Card(card),
        ],
        className="msp-auth",
    )


def field(label: str, component) -> html.Div:
    return html.Div(
        [dbc.Label(label, html_for=getattr(component, "id", None)), component],
        className="mb-3",
    )


def login_required_notice() -> dbc.Alert:
    return dbc.Alert(
        [
            "Your session has ended. ",
            html.A("Log in again", href="/login", className="alert-link"),
            ".",
        ],
        color="warning",
    )


def alert(message: str, color: str = "danger") -> dbc.Alert:
    return dbc.Alert(message, color=color, className="mb-0")
