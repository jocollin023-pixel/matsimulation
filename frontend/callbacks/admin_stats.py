"""Administration overview: platform statistics (GET /api/v1/admin/stats/,
pages/admin.overview_layout).

Charts follow the platform's chart rules: one axis, thin marks (2px lines, bars at most
24px thick with rounded ends), recessive grid, a legend whenever there are two or more
series, and values in hover tooltips. Status bars always carry their status word, so
colour is never the only cue.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import Input, Output, callback, dcc, html

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.common import alert
from frontend.theme import ACCENT, GREEN, GRID, MUTED

RED = "#d92d20"
AMBER = "#b4690e"
STATUS = [
    ("completed", "Completed", GREEN),
    ("running", "Running", ACCENT),
    ("queued", "Queued", "#00a9e0"),
    ("pending", "Awaiting approval", AMBER),
    ("failed", "Failed", RED),
    ("other", "Cancelled or rejected", MUTED),
]
CONFIG = {"displayModeBar": False, "responsive": True}
FONT = {"family": "Inter, Segoe UI, system-ui, sans-serif", "size": 12, "color": MUTED}


def _layout(fig: go.Figure, height: int, *, legend: bool = False) -> go.Figure:
    fig.update_layout(
        height=height,
        margin={"l": 8, "r": 16, "t": 8, "b": 8},
        font=FONT,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        showlegend=legend,
        legend={"orientation": "h", "y": 1.12, "x": 0, "font": {"size": 12}},
        hoverlabel={"font": {"family": FONT["family"]}},
    )
    fig.update_xaxes(
        gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID, tickfont={"size": 11}
    )
    fig.update_yaxes(
        gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID, tickfont={"size": 11}
    )
    return fig


def activity_figure(daily: list[dict]) -> go.Figure:
    """Calculations per day: submitted, completed and failed (one axis, three 2px
    lines)."""
    dates = [d["date"] for d in daily]
    fig = go.Figure()
    for key, label, color in (
        ("submitted", "Submitted", ACCENT),
        ("completed", "Completed", GREEN),
        ("failed", "Failed", RED),
    ):
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=[d[key] for d in daily],
                name=label,
                mode="lines",
                line={"color": color, "width": 2},
                hovertemplate=f"{label}: %{{y}}<extra></extra>",
            )
        )
    fig.update_layout(hovermode="x unified")
    fig.update_yaxes(rangemode="tozero", tickformat=",d", showgrid=True)
    fig.update_xaxes(showgrid=False)
    return _layout(fig, 260, legend=True)


def bar_figure(
    rows: list[dict], *, color: str = ACCENT, labels: dict | None = None
) -> go.Figure:
    """Horizontal bars, largest first, value at the tip; one series, so no legend."""
    rows = list(reversed(rows))
    names = [
        (labels or {}).get(r["name"], str(r["name"]).replace("_", " ")) for r in rows
    ]
    colors = [r.get("color", color) for r in rows]
    fig = go.Figure(
        go.Bar(
            x=[r["count"] for r in rows],
            y=names,
            orientation="h",
            marker={"color": colors, "cornerradius": 4},
            text=[f"{r['count']:,}" for r in rows],
            textposition="outside",
            cliponaxis=False,
            textfont={"size": 11, "color": MUTED},
            hovertemplate="%{y}: %{x:,}<extra></extra>",
        )
    )
    fig.update_layout(bargap=0.42)
    fig.update_xaxes(showgrid=False, showticklabels=False, rangemode="tozero")
    fig.update_yaxes(showgrid=False, automargin=True)
    return _layout(fig, 34 * len(rows) + 30)


PROGRAM_LABELS = {"vasp": "VASP", "qe": "Quantum ESPRESSO", "cp2k": "CP2K"}


def _tile(label: str, value, note: str = "", tone: str = "") -> dbc.Col:
    note_line = html.Div(note, className=f"msp-stat-note {tone}") if note else None
    body = dbc.CardBody(
        [
            html.Div(label, className="msp-stat-label"),
            html.Div(value, className="msp-stat-value"),
            note_line,
        ]
    )
    return dbc.Col(
        dbc.Card(body, className="h-100 msp-stat"),
        xs=6,
        md=4,
        xl=3,
        className="mb-3",
    )


def _card(title: str, body, subtitle: str = "") -> dbc.Card:
    subtitle_line = None
    if subtitle:
        subtitle_line = html.Div(subtitle, className="small text-muted mb-2")
    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(title, className="fw-semibold"),
                subtitle_line,
                body,
            ]
        ),
        className="h-100",
    )


def _num(value) -> str:
    return "—" if value is None else f"{value:,}"


def _chart(fig) -> dcc.Graph:
    return dcc.Graph(
        figure=fig,
        config=CONFIG,
        style={"height": f"{fig.layout.height}px"},
    )


def _runtime_text(minutes) -> str:
    if minutes is None:
        return "—"
    if minutes < 120:
        return f"{minutes:.0f} min"
    return f"{minutes / 60:.1f} h"


def _success_tone(rate) -> str:
    if rate is None:
        return ""
    return "tone-green" if rate >= 80 else "tone-red"


def _summary_tiles(stats: dict, period: str) -> dbc.Row:
    users = stats["users"]
    calcs = stats["calculations"]
    now = stats["now"]
    groups = calcs.get("by_group") or {}
    rate = calcs.get("success_rate")
    credits = calcs["credits"]

    completed_failed = (
        f"{groups.get('completed', 0)} completed · {groups.get('failed', 0)} failed"
    )
    tiles = [
        _tile(
            "Users",
            _num(users["total"]),
            f"+{users['new']} new · {users['signed_in']} signed in",
        ),
        _tile(
            "Active researchers",
            _num(users["submitting"]),
            f"submitted in the {period}",
        ),
        _tile(
            "Calculations",
            _num(calcs["submitted"]),
            f"submitted in the {period}",
        ),
        _tile(
            "Success rate",
            "—" if rate is None else f"{rate:.0f}%",
            completed_failed,
            _success_tone(rate),
        ),
        _tile(
            "Awaiting approval",
            _num(now["pending_approvals"]),
            "right now",
            "tone-amber" if now["pending_approvals"] else "",
        ),
        _tile(
            "On the cluster",
            _num(now["running"] + now["queued"]),
            f"{now['running']} running · {now['queued']} queued",
        ),
        _tile(
            "Credits",
            _num(credits["consumed"] or credits["estimated"]),
            "consumed" if credits["consumed"] else "estimated",
        ),
        _tile(
            "Average runtime",
            _runtime_text(calcs.get("avg_runtime_minutes")),
            "completed calculations",
        ),
    ]
    return dbc.Row(tiles, className="g-3")


def _top_users_table(top_users: list[dict], empty) -> dbc.Table:
    if not top_users:
        return empty
    header = html.Tr(
        [
            html.Th("User"),
            html.Th("Calculations", className="text-end"),
            html.Th("Completed", className="text-end"),
            html.Th("Credits", className="text-end"),
        ]
    )
    rows = [
        html.Tr(
            [
                html.Td(user["username"]),
                html.Td(f"{user['count']:,}", className="text-end"),
                html.Td(f"{user['completed']:,}", className="text-end"),
                html.Td(f"{user['credits']:,}", className="text-end"),
            ]
        )
        for user in top_users
    ]
    return dbc.Table(
        [html.Thead(header), html.Tbody(rows)],
        size="sm",
        hover=True,
        className="mb-0",
    )


def _totals_list(totals: dict, roles: dict) -> html.Div:
    role_counts = (
        f"{roles.get('user', 0)} · {roles.get('expert', 0)} · {roles.get('admin', 0)}"
    )
    entries = [
        ("Calculations (all time)", totals["calculations"]),
        ("Materials", totals["materials"]),
        ("Projects", totals["projects"]),
        ("Batches", totals["batches"]),
        ("Notebooks", totals["notebooks"]),
        ("Custom workflows", totals["workflows"]),
        ("Messages", totals["messages"]),
        ("Researchers · experts · admins", role_counts),
    ]
    lines = []
    for label, value in entries:
        shown = value if isinstance(value, str) else f"{value:,}"
        line = html.Div(
            [
                html.Span(label, className="text-muted"),
                html.Span(shown, className="fw-semibold"),
            ],
            className="d-flex justify-content-between py-1 border-bottom",
        )
        lines.append(line)
    return html.Div(lines, className="small")


def render(stats: dict) -> html.Div:
    # --- data ---
    calcs = stats["calculations"]
    if stats["days"] < 365:
        period = f"last {stats['days']} days"
    else:
        period = "last 12 months"
    groups = calcs.get("by_group") or {}
    status_rows = [
        {"name": label, "count": groups[key], "color": color}
        for key, label, color in STATUS
        if groups.get(key)
    ]
    empty = html.Div(
        f"No calculations in the {period}.",
        className="small text-muted py-4",
    )

    # --- charts ---
    activity_chart = empty
    if calcs["submitted"]:
        activity_chart = _chart(activity_figure(calcs["daily"]))
    status_chart = _chart(bar_figure(status_rows)) if status_rows else empty
    program_chart = empty
    if calcs["by_program"]:
        program_chart = _chart(bar_figure(calcs["by_program"], labels=PROGRAM_LABELS))
    property_chart = empty
    if calcs["by_property"]:
        property_chart = _chart(bar_figure(calcs["by_property"], color="#00a9e0"))

    # --- layout ---
    activity_row = dbc.Row(
        dbc.Col(_card("Activity", activity_chart, f"Calculations per day, {period}")),
        className="mb-3",
    )
    breakdown_row = dbc.Row(
        [
            dbc.Col(
                _card(
                    "By status",
                    status_chart,
                    f"Calculations submitted in the {period}",
                ),
                lg=4,
                className="mb-3",
            ),
            dbc.Col(
                _card("By program", program_chart, "Modeling programs used"),
                lg=4,
                className="mb-3",
            ),
            dbc.Col(
                _card("By property", property_chart, "Most requested properties"),
                lg=4,
                className="mb-3",
            ),
        ]
    )
    top_users = _top_users_table(calcs.get("top_users") or [], empty)
    totals = _totals_list(stats["totals"], stats["users"].get("by_role") or {})
    people_row = dbc.Row(
        [
            dbc.Col(
                _card(
                    "Most active users",
                    top_users,
                    f"By calculations submitted in the {period}",
                ),
                lg=7,
                className="mb-3",
            ),
            dbc.Col(
                _card("Platform totals", totals, "Everything stored on the platform"),
                lg=5,
                className="mb-3",
            ),
        ]
    )
    return html.Div(
        [
            _summary_tiles(stats, period),
            activity_row,
            breakdown_row,
            people_row,
        ]
    )


@callback(
    Output("admin-stats-body", "children"),
    Input("admin-stats-days", "value"),
    Input("admin-stats-refresh", "n_intervals"),
)
def load_stats(days, _n):
    try:
        stats = session_client().admin_stats(int(days or 30))
    except AuthExpired:
        return session_expired()
    except ApiError as exc:
        return alert(error_message(exc))
    return render(stats)
