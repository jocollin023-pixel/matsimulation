"""Plotly theme of the design system (design/*.png): one template that reads well on the
light and the dark page background, because Plotly figures are rendered once and do not
follow the CSS theme.

* transparent paper/plot backgrounds (the card colour shows through),
* neutral mid-grey text and translucent grid lines,
* the colourway of the modern theme (assets/20-modern.css): teal, blue, light teal, then
  quieter tones.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

GREEN = "#0f8f7e"
ACCENT = "#0a63d1"
SAGE = "#5fb3a6"
AMBER = "#d08a1c"
INK = "#4b5a4d"
MUTED = "#8e9098"
COLORWAY = [GREEN, ACCENT, SAGE, AMBER, "#6f8fa6", "#a5704f", "#8b7aa8", "#5b8c86"]
GRID = "rgba(142, 144, 152, 0.2)"
TEMPLATE = "msp"


def register() -> None:
    """Install the "msp" template and make it the default for every figure."""
    pio.templates[TEMPLATE] = go.layout.Template(
        layout=go.Layout(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={
                "family": "Inter, Segoe UI, system-ui, sans-serif",
                "color": MUTED,
                "size": 12,
            },
            colorway=COLORWAY,
            xaxis={
                "gridcolor": GRID,
                "zerolinecolor": GRID,
                "linecolor": GRID,
                "tickcolor": GRID,
            },
            yaxis={
                "gridcolor": GRID,
                "zerolinecolor": GRID,
                "linecolor": GRID,
                "tickcolor": GRID,
            },
            legend={"bgcolor": "rgba(0,0,0,0)"},
            hoverlabel={"font": {"family": "Inter, Segoe UI, sans-serif"}},
        )
    )
    pio.templates.default = f"plotly_white+{TEMPLATE}"
