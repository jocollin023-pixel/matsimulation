"""Plotly theme of the design system (design/*.png): one template that reads well on the light and
the dark page background, because Plotly figures are rendered once and do not follow the CSS theme.

* transparent paper/plot backgrounds (the card colour shows through),
* neutral mid-grey text and translucent grid lines,
* the design's colourway: forest green, terracotta, sage, then quieter tones.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

GREEN = "#3e684d"
ACCENT = "#c94b29"
SAGE = "#82997a"
AMBER = "#b8863b"
INK = "#4b5a4d"
MUTED = "#8a9087"
COLORWAY = [GREEN, ACCENT, SAGE, AMBER, "#6f8fa6", "#a5704f", "#8b7aa8", "#5b8c86"]
GRID = "rgba(138, 144, 135, 0.22)"
TEMPLATE = "msp"


def register() -> None:
    """Install the "msp" template and make it the default for every figure."""
    pio.templates[TEMPLATE] = go.layout.Template(layout=go.Layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, Segoe UI, system-ui, sans-serif", "color": MUTED, "size": 12},
        colorway=COLORWAY,
        xaxis={"gridcolor": GRID, "zerolinecolor": GRID, "linecolor": GRID, "tickcolor": GRID},
        yaxis={"gridcolor": GRID, "zerolinecolor": GRID, "linecolor": GRID, "tickcolor": GRID},
        legend={"bgcolor": "rgba(0,0,0,0)"},
        hoverlabel={"font": {"family": "Inter, Segoe UI, sans-serif"}},
    ))
    pio.templates.default = f"plotly_white+{TEMPLATE}"
