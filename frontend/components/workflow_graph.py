"""Workflow DAG figure (webapp.md 4.3 step 7, 4.4) drawn with Plotly from the backend
plan."""

from __future__ import annotations

import plotly.graph_objects as go

# Design palette (frontend/theme.py).
STATE_COLORS = {
    "completed": "#0f8f7e",
    "running": "#0a63d1",
    "queued": "#d08a1c",
    "pending": "#a7ab9f",
    "failed": "#b3261e",
    "stopped": "#4b5a4d",
}
PREVIEW_COLORS = {"shared": "#5fb3a6", "single": "#0f8f7e", "reusable": "#d08a1c"}


def workflow_figure(
    plan: dict, stage_states: dict[str, str] | None = None, height: int = 320
) -> go.Figure:
    stages = plan.get("stages", [])
    pos = {s["key"]: tuple(s.get("position") or (0, 0)) for s in stages}
    fig = go.Figure()

    for src, dst in plan.get("edges", []):
        (x0, y0), (x1, y1) = pos[src], pos[dst]
        fig.add_annotation(
            x=x1,
            y=y1,
            ax=x0,
            ay=y0,
            xref="x",
            yref="y",
            axref="x",
            ayref="y",
            showarrow=True,
            arrowhead=3,
            arrowsize=1.2,
            arrowwidth=1.5,
            arrowcolor="#8a9087",
            standoff=22,
            startstandoff=22,
            text="",
        )

    colors, hovers, labels = [], [], []
    for s in stages:
        if stage_states is not None:
            state = stage_states.get(s["key"], "pending")
            colors.append(STATE_COLORS.get(state, "#adb5bd"))
            status = f"<br>Status: {state}"
        else:
            kind = (
                "reusable"
                if s.get("reusable_from")
                else ("shared" if s.get("shared") else "single")
            )
            colors.append(PREVIEW_COLORS[kind])
            status = (
                f"<br>Identical completed stage in {s['reusable_from']}"
                if s.get("reusable_from")
                else ""
            )
        props = ", ".join(p.replace("_", " ") for p in s.get("properties", []))
        hovers.append(
            f"<b>{s['label']}</b><br>For: {props}<br>Jobs: {s.get('jobs')} · "
            f"{s.get('nodes')} node(s) · {s.get('walltime_hours_per_job')} h/job · "
            f"{s.get('core_hours')} core-h{status}"
        )
        labels.append(
            s["label"].replace(" (", "<br>(").replace("Non-SCF ", "Non-SCF<br>")
        )

    fig.add_trace(
        go.Scatter(
            x=[pos[s["key"]][0] for s in stages],
            y=[pos[s["key"]][1] for s in stages],
            mode="markers+text",
            marker={
                "size": 34,
                "color": colors,
                "line": {"width": 2, "color": "rgba(255,255,255,0.85)"},
            },
            text=labels,
            textposition="bottom center",
            textfont={"size": 11},
            hovertext=hovers,
            hoverinfo="text",
            showlegend=False,
        )
    )
    xs = [p[0] for p in pos.values()] or [0]
    ys = [p[1] for p in pos.values()] or [0]
    fig.update_layout(
        height=height,
        margin={"l": 20, "r": 20, "t": 10, "b": 10},
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        xaxis={"visible": False, "range": [min(xs) - 0.6, max(xs) + 0.6]},
        yaxis={"visible": False, "range": [min(ys) - 0.9, max(ys) + 0.6]},
        dragmode=False,
    )
    return fig
