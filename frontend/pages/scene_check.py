"""Development page: CrystalToolkitScene compatibility check under Dash 4 (webapp.md 2.4, Phase 1).

Open /dev/scene-check in a browser. If an interactive rock-salt cell appears,
dash-mp-components renders correctly with the installed Dash release.
Disabled unless ENABLE_DEV_PAGES is true.
"""

from __future__ import annotations

import itertools

import dash
import dash_bootstrap_components as dbc
import dash_mp_components as dmc
from dash import html

from frontend.config import get_settings

A = 5.64  # NaCl conventional lattice parameter (Å)


def sample_scene() -> dict:
    """Minimal scene in the Crystal Toolkit JSON format (spheres + unit-cell lines)."""
    fcc = [(0, 0, 0), (0.5, 0.5, 0), (0.5, 0, 0.5), (0, 0.5, 0.5)]
    na = [[A * x, A * y, A * z] for x, y, z in fcc]
    cl = [[A * ((x + 0.5) % 1), A * y, A * z] for x, y, z in fcc]
    corners = list(itertools.product((0, A), repeat=3))
    edges = []
    for p, q in itertools.combinations(corners, 2):
        if sum(a != b for a, b in zip(p, q)) == 1:
            edges.extend([list(p), list(q)])
    half = -A / 2
    return {
        "name": "NaCl",
        "origin": [half, half, half],
        "contents": [
            {"name": "atoms", "contents": [
                {"type": "spheres", "positions": na, "color": "#f9dc3c", "radius": 0.6},
                {"type": "spheres", "positions": cl, "color": "#31fc02", "radius": 0.9},
            ]},
            {"name": "unit_cell", "contents": [{"type": "lines", "positions": edges, "color": "#333333"}]},
        ],
    }


def layout(**_):
    if not get_settings().enable_dev_pages:
        return html.H4("Page not found.")
    return html.Div([
        html.H2("CrystalToolkitScene compatibility check"),
        dbc.Alert(f"Dash {dash.__version__} · dash-mp-components. If an interactive NaCl cell is shown below, "
                  "the 3D structure viewer works with this Dash release.", color="info"),
        html.Div(dmc.CrystalToolkitScene(id="scene-check", data=sample_scene(), sceneSize="500px"),
                 style={"height": "520px", "border": "1px solid #ddd"}),
    ])
