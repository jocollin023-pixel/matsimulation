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


def _tile(label: str, value, note: str = "", tone: str = "") -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Div(label, className="msp-stat-label"),
                    html.Div(value, className="msp-stat-value"),
                    html.Div(note, className=f"msp-stat-note {tone}") if note else None,
                ]
            ),
            className="h-100 msp-stat",
        ),
        xs=6,
        md=4,
        xl=3,
        className="mb-3",
    )


def _card(title: str, body, subtitle: str = "") -> dbc.Card:
    return dbc.Card(
        dbc.CardBody(
            [
                html.Div(title, className="fw-semibold"),
                (
                    html.Div(subtitle, className="small text-muted mb-2")
                    if subtitle
                    else None
                ),
                body,
            ]
        ),
        className="h-100",
    )


def _num(value) -> str:
    return "—" if value is None else f"{value:,}"


def render(stats: dict) -> html.Div:
    users, calcs, now, totals = (
        stats["users"],
        stats["calculations"],
        stats["now"],
        stats["totals"],
    )
    period = f"last {stats['days']} days" if stats["days"] < 365 else "last 12 months"
    groups = calcs.get("by_group") or {}
    rate = calcs.get("success_rate")
    runtime = calcs.get("avg_runtime_minutes")
    tiles = dbc.Row(
        [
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
                "Calculations", _num(calcs["submitted"]), f"submitted in the {period}"
            ),
            _tile(
                "Success rate",
                "—" if rate is None else f"{rate:.0f}%",
                f"{groups.get('completed', 0)} completed · {groups.get('failed', 0)}"
                " failed",
                (
                    "tone-green"
                    if rate is not None and rate >= 80
                    else ("tone-red" if rate is not None else "")
                ),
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
                _num(calcs["credits"]["consumed"] or calcs["credits"]["estimated"]),
                "consumed" if calcs["credits"]["consumed"] else "estimated",
            ),
            _tile(
                "Average runtime",
                (
                    "—"
                    if runtime is None
                    else (
                        f"{runtime:.0f} min"
                        if runtime < 120
                        else f"{runtime / 60:.1f} h"
                    )
                ),
                "completed calculations",
            ),
        ],
        className="g-3",
    )

    status_rows = [
        {"name": label, "count": groups[key], "color": color}
        for key, label, color in STATUS
        if groups.get(key)
    ]
    empty = html.Div(
        f"No calculations in the {period}.", className="small text-muted py-4"
    )

    def chart(fig):
        return dcc.Graph(
            figure=fig, config=CONFIG, style={"height": f"{fig.layout.height}px"}
        )

    top = calcs.get("top_users") or []
    top_table = (
        dbc.Table(
            [
                html.Thead(
                    html.Tr(
                        [
                            html.Th("User"),
                            html.Th("Calculations", className="text-end"),
                            html.Th("Completed", className="text-end"),
                            html.Th("Credits", className="text-end"),
                        ]
                    )
                ),
                html.Tbody(
                    [
                        html.Tr(
                            [
                                html.Td(u["username"]),
                                html.Td(f"{u['count']:,}", className="text-end"),
                                html.Td(f"{u['completed']:,}", className="text-end"),
                                html.Td(f"{u['credits']:,}", className="text-end"),
                            ]
                        )
                        for u in top
                    ]
                ),
            ],
            size="sm",
            hover=True,
            className="mb-0",
        )
        if top
        else empty
    )

    roles = users.get("by_role") or {}
    totals_list = html.Div(
        [
            html.Div(
                [
                    html.Span(label, className="text-muted"),
                    html.Span(
                        value if isinstance(value, str) else f"{value:,}",
                        className="fw-semibold",
                    ),
                ],
                className="d-flex justify-content-between py-1 border-bottom",
            )
            for label, value in (
                ("Calculations (all time)", totals["calculations"]),
                ("Materials", totals["materials"]),
                ("Projects", totals["projects"]),
                ("Batches", totals["batches"]),
                ("Notebooks", totals["notebooks"]),
                ("Custom workflows", totals["workflows"]),
                ("Messages", totals["messages"]),
                (
                    "Researchers · experts · admins",
                    (
                        f"{roles.get('user', 0)} · {roles.get('expert', 0)} ·"
                        f" {roles.get('admin', 0)}"
                    ),
                ),
            )
        ],
        className="small",
    )

    return html.Div(
        [
            tiles,
            dbc.Row(
                dbc.Col(
                    _card(
                        "Activity",
                        (
                            chart(activity_figure(calcs["daily"]))
                            if calcs["submitted"]
                            else empty
                        ),
                        f"Calculations per day, {period}",
                    )
                ),
                className="mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        _card(
                            "By status",
                            chart(bar_figure(status_rows)) if status_rows else empty,
                            f"Calculations submitted in the {period}",
                        ),
                        lg=4,
                        className="mb-3",
                    ),
                    dbc.Col(
                        _card(
                            "By program",
                            (
                                chart(
                                    bar_figure(
                                        calcs["by_program"],
                                        labels={
                                            "vasp": "VASP",
                                            "qe": "Quantum ESPRESSO",
                                            "cp2k": "CP2K",
                                        },
                                    )
                                )
                                if calcs["by_program"]
                                else empty
                            ),
                            "Modeling programs used",
                        ),
                        lg=4,
                        className="mb-3",
                    ),
                    dbc.Col(
                        _card(
                            "By property",
                            (
                                chart(bar_figure(calcs["by_property"], color="#00a9e0"))
                                if calcs["by_property"]
                                else empty
                            ),
                            "Most requested properties",
                        ),
                        lg=4,
                        className="mb-3",
                    ),
                ]
            ),
            dbc.Row(
                [
                    dbc.Col(
                        _card(
                            "Most active users",
                            top_table,
                            f"By calculations submitted in the {period}",
                        ),
                        lg=7,
                        className="mb-3",
                    ),
                    dbc.Col(
                        _card(
                            "Platform totals",
                            totals_list,
                            "Everything stored on the platform",
                        ),
                        lg=5,
                        className="mb-3",
                    ),
                ]
            ),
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
