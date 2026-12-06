"""/tools (next.md E): structure editor and plotter.

* **Structure editor:** load a structure (upload, one of your materials, a materials-database
  ID or the result of a calculation), queue operations (substitute elements, supercell,
  vacancy, substitutional defect, interstitial), apply them, preview in 3D, then export it
  (CIF/POSCAR/JSON) or save it as a material for a calculation.
* **Plotter:** plot band structure, DOS and phonons from a stored result or an uploaded
  pymatgen JSON file, with the same plots as the calculation page.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header
from frontend.components.structure_viewer import viewer_layout

OPERATIONS = [
    ("substitute", "Substitute element (composition)"),
    ("supercell", "Supercell"),
    ("vacancy", "Vacancy (remove a site)"),
    ("substitution_defect", "Substitutional defect (one site)"),
    ("interstitial", "Interstitial (add an atom)"),
]


def _editor():
    load = dbc.Card([dbc.CardHeader("1. Load a structure"), dbc.CardBody([
        dcc.Upload(id="tools-upload", multiple=False,
                   children=html.Div(["Drop a CIF/POSCAR here or ", html.A("choose a file")]),
                   className="border rounded p-2 text-center bg-light mb-2 small",
                   style={"borderStyle": "dashed", "cursor": "pointer"}),
        dcc.Dropdown(id="tools-material", placeholder="…or one of your materials", className="mb-2"),
        dbc.InputGroup([dbc.Input(id="tools-db-id", placeholder="…or a database ID"),
                        dbc.Button("Load", id="tools-db-load", n_clicks=0, color="outline-secondary")],
                       size="sm", className="mb-2"),
        dbc.InputGroup([dbc.Input(id="tools-calc-id", placeholder="…or a calculation ID (its final structure)"),
                        dbc.Button("Load", id="tools-calc-load", n_clicks=0, color="outline-secondary")],
                       size="sm"),
    ])], className="shadow-sm mb-3")
    ops = dbc.Card([dbc.CardHeader("2. Operations"), dbc.CardBody([
        dbc.Select(id="tools-op-type", options=[{"label": label, "value": v} for v, label in OPERATIONS],
                   value="substitute", className="mb-2"),
        dbc.Row([
            dbc.Col(dbc.Input(id="tools-op-a", placeholder="from (e.g. Si) / site / na,nb,nc", size="sm"), md=4),
            dbc.Col(dbc.Input(id="tools-op-b", placeholder="to / species (e.g. Ge)", size="sm"), md=4),
            dbc.Col(dbc.Input(id="tools-op-c", placeholder="fraction / x,y,z", size="sm"), md=4),
        ], className="g-2 mb-1"),
        html.Div(id="tools-op-help", className="small text-muted mb-2"),
        dbc.Button("Add operation", id="tools-op-add", size="sm", color="outline-primary", n_clicks=0,
                   className="me-2"),
        dbc.Button("Clear", id="tools-op-clear", size="sm", color="link", n_clicks=0),
        html.Ol(id="tools-op-list", className="small mt-2 mb-2"),
        dbc.Button("Apply operations", id="tools-apply", color="primary", size="sm", n_clicks=0),
    ])], className="shadow-sm mb-3")
    out = dbc.Card([dbc.CardHeader("3. Use the result"), dbc.CardBody([
        dbc.ButtonGroup([dbc.Button(f.upper(), id={"type": "tools-export", "format": f}, size="sm",
                                    color="outline-secondary", n_clicks=0) for f in ("cif", "poscar", "json")],
                        className="me-2"),
        dcc.Download(id="tools-download"),
        dbc.InputGroup([dbc.Input(id="tools-save-name", placeholder="Material name (optional)"),
                        dbc.Button("Save as material", id="tools-save", n_clicks=0, color="success")],
                       size="sm", className="mt-2"),
        html.Div(id="tools-save-alert", className="mt-2 small"),
    ])], className="shadow-sm")
    return dbc.Row([
        dbc.Col([load, ops, out], lg=5),
        dbc.Col([html.Div(id="tools-alert"), html.Div(id="tools-summary", className="mb-2"),
                 dbc.Card(dbc.CardBody(viewer_layout("Load a structure to edit it.", name="tools")),
                          className="shadow-sm")], lg=7),
    ])


def _plotter():
    return html.Div([
        dbc.Row([
            dbc.Col(dcc.Upload(id="plot-upload", multiple=False,
                               children=html.Div(["Drop a pymatgen JSON (BandStructureSymmLine, Dos, CompleteDos, "
                                                  "PhononBandStructureSymmLine, PhononDos) or ",
                                                  html.A("choose a file")]),
                               className="border rounded p-3 text-center bg-light small",
                               style={"borderStyle": "dashed", "cursor": "pointer"}), md=7),
            dbc.Col(dbc.InputGroup([dbc.Input(id="plot-calc-id", placeholder="…or a calculation ID"),
                                    dbc.Button("Plot results", id="plot-calc-load", n_clicks=0,
                                               color="outline-secondary")], size="sm"), md=5),
        ], className="g-2 mb-3"),
        html.Div(id="plot-alert"),
        dcc.Loading(html.Div(id="plot-body"), delay_show=300),
    ])


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div([
        page_header("Tools", icon="tools", eyebrow="Edit / plot / export",
                    lead="Shape a structure before you calculate it, and plot band structures, DOS and phonons."),
        dcc.Store(id="tools-original"),          # the loaded structure
        dcc.Store(id="tools-ops", data=[]),      # queued operations
        dcc.Store(id="tools-current"),           # the loaded structure with the operations applied
        dbc.Tabs([dbc.Tab(_editor(), label="Structure editor", tab_id="editor", className="pt-3"),
                  dbc.Tab(_plotter(), label="Plotter", tab_id="plot", className="pt-3")],
                 id="tools-tabs", active_tab="editor"),
    ])
