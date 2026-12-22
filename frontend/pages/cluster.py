"""Cluster status page (webapp.md 4.8): aggregated, read-only; refreshes only while
open."""

from __future__ import annotations

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import fmt_time, login_required_notice, page_header

REFRESH_MS = 30_000
STATE_COLORS = {
    "idle": "#198754",
    "mixed": "#0dcaf0",
    "allocated": "#0d6efd",
    "drained": "#ffc107",
    "down": "#dc3545",
    "reserved": "#6f42c1",
    "other": "#adb5bd",
}


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div(
        [
            page_header(
                "Cluster",
                icon="server",
                eyebrow="Connected compute",
                lead=(
                    "Nodes, cores and the queue of your HPC cluster (read-only,"
                    " aggregated)."
                ),
            ),
            dcc.Interval(id="cluster-refresh", interval=REFRESH_MS, n_intervals=0),
            dcc.Loading(html.Div(id="cluster-body"), delay_show=600),
        ]
    )


def _card(label, value, note=None, tone=""):
    """The design system's stat card (same look as the dashboard): label, large
    number, optional note."""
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
        md=3,
        className="mb-3",
    )


def cluster_view(data: dict) -> html.Div:
    if not data.get("available"):
        return dbc.Alert(
            [
                "Cluster information is unavailable: ",
                data.get("reason", "unknown reason"),
            ],
            color="secondary",
        )
    cpus, queue, states = data["cpus"], data["queue"], data["node_states"]
    used = round(100 * cpus["allocated"] / cpus["total"]) if cpus["total"] else 0
    cards = dbc.Row(
        [
            _card(
                "Nodes",
                data["nodes_total"],
                ", ".join(f"{n} {s}" for s, n in states.items() if n),
            ),
            _card(
                "CPUs in use",
                f"{cpus['allocated']} / {cpus['total']}",
                f"{used}% allocated",
                "tone-amber" if used >= 90 else "",
            ),
            _card(
                "Running jobs",
                queue["running"],
                "on the cluster",
                "tone-green" if queue["running"] else "",
            ),
            _card(
                "Pending jobs",
                queue["pending"],
                "waiting for resources" if queue["pending"] else "nothing waiting",
            ),
        ]
    )
    node_fig = go.Figure(
        go.Bar(
            x=list(states.values()),
            y=list(states),
            orientation="h",
            marker_color=[STATE_COLORS.get(s, "#adb5bd") for s in states],
        )
    )
    node_fig.update_layout(
        height=220, margin={"l": 10, "r": 10, "t": 10, "b": 10}, xaxis_title="nodes"
    )
    parts = data["partitions"]
    cpu_fig = go.Figure(
        [
            go.Bar(
                name="allocated",
                x=[p["partition"] for p in parts],
                y=[p["cpus_allocated"] for p in parts],
                marker_color="#0a63d1",
            ),
            go.Bar(
                name="idle",
                x=[p["partition"] for p in parts],
                y=[p["cpus_idle"] for p in parts],
                marker_color="#5fb3a6",
            ),
        ]
    )
    cpu_fig.update_layout(
        barmode="stack",
        height=220,
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
        yaxis_title="CPUs",
        legend={"orientation": "h"},
    )
    rows = [
        html.Tr(
            [
                html.Td(p["partition"] + (" (default)" if p.get("default") else "")),
                html.Td(p["nodes"]),
                html.Td(f"{p['cpus_allocated']} / {p['cpus_total']}"),
                html.Td(
                    f"{(p['free_memory_mb'] or 0) / 1024:.0f} /"
                    f" {(p['memory_mb'] or 0) / 1024:.0f} GB"
                ),
                html.Td(
                    ", ".join(
                        f"{k}: {v}"
                        for k, v in queue["by_partition"]
                        .get(p["partition"], {})
                        .items()
                    )
                    or "—"
                ),
            ]
        )
        for p in parts
    ]
    reasons = (
        html.Ul(
            [html.Li(f"{r}: {n}") for r, n in queue.get("pending_reasons", [])],
            className="small mb-0",
        )
        if queue.get("pending_reasons")
        else html.Div("None", className="small text-muted")
    )
    return html.Div(
        [
            cards,
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("Node states"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        figure=node_fig,
                                        config={"displayModeBar": False},
                                    )
                                ),
                            ],
                            className="shadow-sm",
                        ),
                        md=6,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("CPUs per partition"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        figure=cpu_fig, config={"displayModeBar": False}
                                    )
                                ),
                            ],
                            className="shadow-sm",
                        ),
                        md=6,
                        className="mb-3",
                    ),
                ]
            ),
            dbc.Card(
                [
                    dbc.CardHeader("Partitions"),
                    dbc.CardBody(
                        dbc.Table(
                            [
                                html.Thead(
                                    html.Tr(
                                        [
                                            html.Th(h)
                                            for h in (
                                                "Partition",
                                                "Nodes",
                                                "CPUs used",
                                                "Free / total memory",
                                                "Jobs",
                                            )
                                        ]
                                    )
                                ),
                                html.Tbody(rows),
                            ],
                            size="sm",
                            responsive=True,
                        )
                    ),
                ],
                className="shadow-sm mb-3",
            ),
            dbc.Card(
                [dbc.CardHeader("Most common pending reasons"), dbc.CardBody(reasons)],
                className="shadow-sm mb-3",
            ),
            html.Div(
                "Data as of"
                f" {fmt_time(data.get('as_of')) if data.get('as_of') else '?'}{' (cached)' if data.get('cached') else ''}."
                f" Refreshes every {REFRESH_MS // 1000} s.",
                className="small text-muted",
            ),
        ]
    )
