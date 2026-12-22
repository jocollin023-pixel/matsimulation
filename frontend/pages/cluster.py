"""Cluster status page (webapp.md 4.8): aggregated, read-only; refreshes only while
the page is open."""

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


GRAPH_CONFIG = {"displayModeBar": False}
GRAPH_MARGIN = {"l": 10, "r": 10, "t": 10, "b": 10}
PARTITION_COLUMNS = (
    "Partition",
    "Nodes",
    "CPUs used",
    "Free / total memory",
    "Jobs",
)


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    header = page_header(
        "Cluster",
        icon="server",
        eyebrow="Connected compute",
        lead="Nodes, cores and the queue of your HPC cluster (read-only, aggregated).",
    )
    return html.Div(
        [
            header,
            dcc.Interval(id="cluster-refresh", interval=REFRESH_MS, n_intervals=0),
            dcc.Loading(html.Div(id="cluster-body"), delay_show=600),
        ]
    )


def _card(label, value, note=None, tone=""):
    """The design system's stat card (same look as the dashboard): label, large
    number, optional note."""
    note_line = None
    if note:
        note_line = html.Div(note, className=f"msp-stat-note {tone}")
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
        md=3,
        className="mb-3",
    )


# --- data preparation -------------------------------------------------------------


def _stat_cards(data: dict) -> dbc.Row:
    cpus = data["cpus"]
    queue = data["queue"]
    states = data["node_states"]

    used = 0
    if cpus["total"]:
        used = round(100 * cpus["allocated"] / cpus["total"])
    state_summary = ", ".join(
        f"{count} {state}" for state, count in states.items() if count
    )
    pending_note = "waiting for resources" if queue["pending"] else "nothing waiting"

    return dbc.Row(
        [
            _card("Nodes", data["nodes_total"], state_summary),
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
            _card("Pending jobs", queue["pending"], pending_note),
        ]
    )


def _node_state_figure(states: dict) -> go.Figure:
    colors = [STATE_COLORS.get(state, "#adb5bd") for state in states]
    figure = go.Figure(
        go.Bar(
            x=list(states.values()),
            y=list(states),
            orientation="h",
            marker_color=colors,
        )
    )
    figure.update_layout(height=220, margin=GRAPH_MARGIN, xaxis_title="nodes")
    return figure


def _partition_cpu_figure(partitions: list[dict]) -> go.Figure:
    names = [partition["partition"] for partition in partitions]
    allocated = [partition["cpus_allocated"] for partition in partitions]
    idle = [partition["cpus_idle"] for partition in partitions]
    figure = go.Figure(
        [
            go.Bar(name="allocated", x=names, y=allocated, marker_color="#0a63d1"),
            go.Bar(name="idle", x=names, y=idle, marker_color="#5fb3a6"),
        ]
    )
    figure.update_layout(
        barmode="stack",
        height=220,
        margin=GRAPH_MARGIN,
        yaxis_title="CPUs",
        legend={"orientation": "h"},
    )
    return figure


def _partition_row(partition: dict, jobs_by_partition: dict) -> html.Tr:
    name = partition["partition"]
    if partition.get("default"):
        name += " (default)"
    free_gb = (partition["free_memory_mb"] or 0) / 1024
    total_gb = (partition["memory_mb"] or 0) / 1024
    job_counts = jobs_by_partition.get(partition["partition"], {})
    jobs = ", ".join(f"{state}: {count}" for state, count in job_counts.items())
    return html.Tr(
        [
            html.Td(name),
            html.Td(partition["nodes"]),
            html.Td(f"{partition['cpus_allocated']} / {partition['cpus_total']}"),
            html.Td(f"{free_gb:.0f} / {total_gb:.0f} GB"),
            html.Td(jobs or "—"),
        ]
    )


def _pending_reasons(queue: dict):
    reasons = queue.get("pending_reasons")
    if not reasons:
        return html.Div("None", className="small text-muted")
    items = [html.Li(f"{reason}: {count}") for reason, count in reasons]
    return html.Ul(items, className="small mb-0")


def _freshness_note(data: dict) -> str:
    as_of = fmt_time(data.get("as_of")) if data.get("as_of") else "?"
    cached = " (cached)" if data.get("cached") else ""
    return f"Data as of {as_of}{cached}. Refreshes every {REFRESH_MS // 1000} s."


# --- UI ---------------------------------------------------------------------------


def _graph_card(title: str, figure: go.Figure) -> dbc.Col:
    card = dbc.Card(
        [
            dbc.CardHeader(title),
            dbc.CardBody(dcc.Graph(figure=figure, config=GRAPH_CONFIG)),
        ],
        className="shadow-sm",
    )
    return dbc.Col(card, md=6, className="mb-3")


def cluster_view(data: dict) -> html.Div:
    if not data.get("available"):
        return dbc.Alert(
            [
                "Cluster information is unavailable: ",
                data.get("reason", "unknown reason"),
            ],
            color="secondary",
        )

    queue = data["queue"]
    partitions = data["partitions"]
    partition_rows = [
        _partition_row(partition, queue["by_partition"]) for partition in partitions
    ]

    graphs = dbc.Row(
        [
            _graph_card("Node states", _node_state_figure(data["node_states"])),
            _graph_card("CPUs per partition", _partition_cpu_figure(partitions)),
        ]
    )
    partition_table = dbc.Table(
        [
            html.Thead(html.Tr([html.Th(column) for column in PARTITION_COLUMNS])),
            html.Tbody(partition_rows),
        ],
        size="sm",
        responsive=True,
    )
    partitions_card = dbc.Card(
        [
            dbc.CardHeader("Partitions"),
            dbc.CardBody(partition_table),
        ],
        className="shadow-sm mb-3",
    )
    reasons_card = dbc.Card(
        [
            dbc.CardHeader("Most common pending reasons"),
            dbc.CardBody(_pending_reasons(queue)),
        ],
        className="shadow-sm mb-3",
    )
    return html.Div(
        [
            _stat_cards(data),
            graphs,
            partitions_card,
            reasons_card,
            html.Div(_freshness_note(data), className="small text-muted"),
        ]
    )
