"""/results: search calculations and their headline results, export JSON/CIF/CSV (next.md C1)."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dash_table, dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header
from shared.enums import WorkflowStatus

PAGE_SIZE = 50
COLUMNS = [
    {"name": "Calculation", "id": "calculation_id"},
    {"name": "Material", "id": "material"},
    {"name": "Elements", "id": "elements"},
    {"name": "Program", "id": "program"},
    {"name": "Properties", "id": "properties"},
    {"name": "Status", "id": "status"},
    {"name": "E/atom (eV)", "id": "energy_per_atom_ev", "type": "numeric"},
    {"name": "Band gap (eV)", "id": "band_gap_ev", "type": "numeric"},
    {"name": "Owner", "id": "owner"},
    {"name": "Submitted", "id": "submitted"},
]


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    status_options = [{"label": "Any status", "value": ""}] + [
        {"label": s.value.replace("_", " ").title(), "value": s.value} for s in WorkflowStatus]
    filters = dbc.Card(dbc.CardBody([
        dbc.Row([
            dbc.Col(dbc.Input(id="rb-formula", placeholder="Formula, name or id", debounce=True), md=3),
            dbc.Col(dbc.Input(id="rb-elements", placeholder="Elements, e.g. Ga, As", debounce=True), md=3),
            dbc.Col(dbc.Input(id="rb-program", placeholder="Program (vasp, qe, ...)", debounce=True), md=2),
            dbc.Col(dbc.Input(id="rb-property", placeholder="Property (band_structure, ...)", debounce=True), md=2),
            dbc.Col(dbc.Select(id="rb-status", options=status_options, value=""), md=2),
        ], className="g-2 mb-2"),
        dbc.Row([
            dbc.Col(dcc.DatePickerRange(id="rb-dates", display_format="YYYY-MM-DD", clearable=True), md=4),
            dbc.Col(dbc.Input(id="rb-owner", placeholder="Owner username (admins)", debounce=True), md=3),
            dbc.Col(dbc.Checklist(id="rb-has-results", options=[{"label": "Only with results", "value": "1"}],
                                  value=[], switch=True), md=3, className="pt-2"),
            dbc.Col(dbc.Button("Search", id="rb-search", color="primary", size="sm", n_clicks=0), md=2,
                    className="text-md-end pt-1"),
        ], className="g-2"),
    ]), className="shadow-sm mb-3")
    export = html.Div([
        html.Span("Export selected: ", className="small text-muted me-2"),
        dbc.ButtonGroup([dbc.Button(fmt.upper(), id={"type": "rb-export", "format": fmt}, size="sm",
                                    color="outline-secondary", n_clicks=0) for fmt in ("json", "cif", "csv")]),
        html.Span(id="rb-selected-count", className="small text-muted ms-2"),
    ], className="mb-2")
    return html.Div([
        page_header("Results", icon="chart", eyebrow="From calculation to insight",
                    lead="Explore the properties behind your materials. Every result, connected to its workflow."),
        filters,
        html.Div(id="rb-alert"),
        export,
        dcc.Download(id="rb-download"),
        html.Div(id="rb-count", className="small text-muted mb-1"),
        dcc.Loading(dash_table.DataTable(
            id="rb-table", columns=COLUMNS, data=[], row_selectable="multi", selected_rows=[],
            page_action="none", sort_action="native", markdown_options={"link_target": "_self"},
            style_table={"overflowX": "auto"}, style_cell={"fontSize": "0.85rem", "padding": "4px 8px",
                                                           "textAlign": "left"},
            style_header={"fontWeight": "600"},
        ), delay_show=400),
        dbc.Pagination(id="rb-pagination", max_value=1, active_page=1, fully_expanded=False, size="sm",
                       className="mt-2"),
    ])
