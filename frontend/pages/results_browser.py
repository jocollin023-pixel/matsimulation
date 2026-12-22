"""/results (next.md C1): search calculations and their headline results, export
JSON/CIF/CSV."""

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


def _status_options() -> list[dict]:
    options = [{"label": "Any status", "value": ""}]
    for status in WorkflowStatus:
        label = status.value.replace("_", " ").title()
        options.append({"label": label, "value": status.value})
    return options


def _text_filter(filter_id: str, placeholder: str, width: int) -> dbc.Col:
    return dbc.Col(
        dbc.Input(id=filter_id, placeholder=placeholder, debounce=True),
        md=width,
    )


def _filters_card() -> dbc.Card:
    search_row = dbc.Row(
        [
            _text_filter("rb-formula", "Formula, name or id", 3),
            _text_filter("rb-elements", "Elements, e.g. Ga, As", 3),
            _text_filter("rb-program", "Program (vasp, qe, ...)", 2),
            _text_filter("rb-property", "Property (band_structure, ...)", 2),
            dbc.Col(
                dbc.Select(id="rb-status", options=_status_options(), value=""),
                md=2,
            ),
        ],
        className="g-2 mb-2",
    )

    dates = dcc.DatePickerRange(
        id="rb-dates",
        display_format="YYYY-MM-DD",
        clearable=True,
    )
    with_results = dbc.Checklist(
        id="rb-has-results",
        options=[{"label": "Only with results", "value": "1"}],
        value=[],
        switch=True,
    )
    search_button = dbc.Button(
        "Search",
        id="rb-search",
        color="primary",
        size="sm",
        n_clicks=0,
    )
    options_row = dbc.Row(
        [
            dbc.Col(dates, md=4),
            _text_filter("rb-owner", "Owner username (admins)", 3),
            dbc.Col(with_results, md=3, className="pt-2"),
            dbc.Col(search_button, md=2, className="text-md-end pt-1"),
        ],
        className="g-2",
    )
    return dbc.Card(
        dbc.CardBody([search_row, options_row]),
        className="shadow-sm mb-3",
    )


def _export_bar() -> html.Div:
    export_buttons = [
        dbc.Button(
            export_format.upper(),
            id={"type": "rb-export", "format": export_format},
            size="sm",
            color="outline-secondary",
            n_clicks=0,
        )
        for export_format in ("json", "cif", "csv")
    ]
    return html.Div(
        [
            html.Span("Export selected: ", className="small text-muted me-2"),
            dbc.ButtonGroup(export_buttons),
            html.Span(id="rb-selected-count", className="small text-muted ms-2"),
        ],
        className="mb-2",
    )


def _results_table() -> dash_table.DataTable:
    return dash_table.DataTable(
        id="rb-table",
        columns=COLUMNS,
        data=[],
        row_selectable="multi",
        selected_rows=[],
        page_action="none",
        sort_action="native",
        markdown_options={"link_target": "_self"},
        style_table={"overflowX": "auto"},
        style_cell={
            "fontSize": "0.85rem",
            "padding": "4px 8px",
            "textAlign": "left",
        },
        style_header={"fontWeight": "600"},
    )


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    header = page_header(
        "Results",
        icon="chart",
        eyebrow="From calculation to insight",
        lead=(
            "Explore the properties behind your materials. Every result, connected to"
            " its workflow."
        ),
    )
    pagination = dbc.Pagination(
        id="rb-pagination",
        max_value=1,
        active_page=1,
        fully_expanded=False,
        size="sm",
        className="mt-2",
    )
    return html.Div(
        [
            header,
            _filters_card(),
            html.Div(id="rb-alert"),
            _export_bar(),
            dcc.Download(id="rb-download"),
            html.Div(id="rb-count", className="small text-muted mb-1"),
            dcc.Loading(_results_table(), delay_show=400),
            pagination,
        ]
    )
