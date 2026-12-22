"""/tools (next.md E): structure editor and plotter.

* **Structure editor:** load a structure (upload, one of your materials, a
  materials-database ID or the result of a calculation), queue operations (substitute
  elements, supercell, vacancy, substitutional defect, interstitial), apply them,
  preview in 3D, then export it (CIF/POSCAR/JSON) or save it as a material for a
  calculation.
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


DROPZONE_STYLE = {"borderStyle": "dashed", "cursor": "pointer"}


def _load_button_group(input_id: str, placeholder: str, button_id: str, **kw):
    """An input with a "Load" button next to it."""
    return dbc.InputGroup(
        [
            dbc.Input(id=input_id, placeholder=placeholder),
            dbc.Button(
                "Load",
                id=button_id,
                n_clicks=0,
                color="outline-secondary",
            ),
        ],
        size="sm",
        **kw,
    )


def _editor_card(title: str, body: list, class_name: str) -> dbc.Card:
    return dbc.Card(
        [
            dbc.CardHeader(title),
            dbc.CardBody(body),
        ],
        className=class_name,
    )


# --- structure editor -------------------------------------------------------------


def _load_card() -> dbc.Card:
    upload = dcc.Upload(
        id="tools-upload",
        multiple=False,
        children=html.Div(["Drop a CIF/POSCAR here or ", html.A("choose a file")]),
        className="border rounded p-2 text-center bg-light mb-2 small",
        style=DROPZONE_STYLE,
    )
    my_materials = dcc.Dropdown(
        id="tools-material",
        placeholder="…or one of your materials",
        className="mb-2",
    )
    from_database = _load_button_group(
        "tools-db-id",
        "…or a database ID",
        "tools-db-load",
        className="mb-2",
    )
    from_calculation = _load_button_group(
        "tools-calc-id",
        "…or a calculation ID (its final structure)",
        "tools-calc-load",
    )
    return _editor_card(
        "1. Load a structure",
        [upload, my_materials, from_database, from_calculation],
        "shadow-sm mb-3",
    )


def _operations_card() -> dbc.Card:
    operation_options = [
        {"label": label, "value": value} for value, label in OPERATIONS
    ]
    operation_type = dbc.Select(
        id="tools-op-type",
        options=operation_options,
        value="substitute",
        className="mb-2",
    )

    # the meaning of the three fields depends on the operation (tools-op-help)
    field_placeholders = [
        ("tools-op-a", "from (e.g. Si) / site / na,nb,nc"),
        ("tools-op-b", "to / species (e.g. Ge)"),
        ("tools-op-c", "fraction / x,y,z"),
    ]
    field_columns = [
        dbc.Col(
            dbc.Input(id=field_id, placeholder=placeholder, size="sm"),
            md=4,
        )
        for field_id, placeholder in field_placeholders
    ]
    fields = dbc.Row(field_columns, className="g-2 mb-1")

    add_button = dbc.Button(
        "Add operation",
        id="tools-op-add",
        size="sm",
        color="outline-primary",
        n_clicks=0,
        className="me-2",
    )
    clear_button = dbc.Button(
        "Clear",
        id="tools-op-clear",
        size="sm",
        color="link",
        n_clicks=0,
    )
    apply_button = dbc.Button(
        "Apply operations",
        id="tools-apply",
        color="primary",
        size="sm",
        n_clicks=0,
    )
    return _editor_card(
        "2. Operations",
        [
            operation_type,
            fields,
            html.Div(id="tools-op-help", className="small text-muted mb-2"),
            add_button,
            clear_button,
            html.Ol(id="tools-op-list", className="small mt-2 mb-2"),
            apply_button,
        ],
        "shadow-sm mb-3",
    )


def _result_card() -> dbc.Card:
    export_buttons = [
        dbc.Button(
            file_format.upper(),
            id={"type": "tools-export", "format": file_format},
            size="sm",
            color="outline-secondary",
            n_clicks=0,
        )
        for file_format in ("cif", "poscar", "json")
    ]
    save_form = dbc.InputGroup(
        [
            dbc.Input(id="tools-save-name", placeholder="Material name (optional)"),
            dbc.Button(
                "Save as material",
                id="tools-save",
                n_clicks=0,
                color="success",
            ),
        ],
        size="sm",
        className="mt-2",
    )
    return _editor_card(
        "3. Use the result",
        [
            dbc.ButtonGroup(export_buttons, className="me-2"),
            dcc.Download(id="tools-download"),
            save_form,
            html.Div(id="tools-save-alert", className="mt-2 small"),
        ],
        "shadow-sm",
    )


def _editor():
    viewer = dbc.Card(
        dbc.CardBody(viewer_layout("Load a structure to edit it.", name="tools")),
        className="shadow-sm",
    )
    preview = dbc.Col(
        [
            html.Div(id="tools-alert"),
            html.Div(id="tools-summary", className="mb-2"),
            viewer,
        ],
        lg=7,
    )
    steps = dbc.Col([_load_card(), _operations_card(), _result_card()], lg=5)
    return dbc.Row([steps, preview])


# --- plotter ----------------------------------------------------------------------


def _plotter():
    upload = dcc.Upload(
        id="plot-upload",
        multiple=False,
        children=html.Div(
            [
                (
                    "Drop a pymatgen JSON (BandStructureSymmLine, Dos, CompleteDos,"
                    " PhononBandStructureSymmLine, PhononDos) or "
                ),
                html.A("choose a file"),
            ]
        ),
        className="border rounded p-3 text-center bg-light small",
        style=DROPZONE_STYLE,
    )
    from_calculation = dbc.InputGroup(
        [
            dbc.Input(id="plot-calc-id", placeholder="…or a calculation ID"),
            dbc.Button(
                "Plot results",
                id="plot-calc-load",
                n_clicks=0,
                color="outline-secondary",
            ),
        ],
        size="sm",
    )
    sources = dbc.Row(
        [
            dbc.Col(upload, md=7),
            dbc.Col(from_calculation, md=5),
        ],
        className="g-2 mb-3",
    )
    return html.Div(
        [
            sources,
            html.Div(id="plot-alert"),
            dcc.Loading(html.Div(id="plot-body"), delay_show=300),
        ]
    )


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()

    header = page_header(
        "Tools",
        icon="tools",
        eyebrow="Edit / plot / export",
        lead=(
            "Shape a structure before you calculate it, and plot band structures, DOS"
            " and phonons."
        ),
    )
    tabs = dbc.Tabs(
        [
            dbc.Tab(
                _editor(),
                label="Structure editor",
                tab_id="editor",
                className="pt-3",
            ),
            dbc.Tab(_plotter(), label="Plotter", tab_id="plot", className="pt-3"),
        ],
        id="tools-tabs",
        active_tab="editor",
    )
    return html.Div(
        [
            header,
            # the loaded structure
            dcc.Store(id="tools-original"),
            # queued operations
            dcc.Store(id="tools-ops", data=[]),
            # the loaded structure with the operations applied
            dcc.Store(id="tools-current"),
            tabs,
        ]
    )
