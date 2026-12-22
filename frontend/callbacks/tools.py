"""Tools page callbacks (next.md E): structure editor and plotter."""

from __future__ import annotations

from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.callbacks.submission import decode_upload
from frontend.components import structure_viewer
from frontend.components.common import alert
from frontend.components.results import band_structure_view, card, dos_view, phonon_view
from frontend.components.submission import material_option

HIDDEN, SHOWN = {"display": "none"}, {}
HELP = {
    "substitute": (
        "from = element to replace, to = new element, fraction = share of those sites"
        " (default 1)."
    ),
    "supercell": "na,nb,nc multiples of the cell, e.g. 2,2,2.",
    "vacancy": "from = number of the site to remove (0-based, see the summary).",
    "substitution_defect": "from = site number, to = new element.",
    "interstitial": "to = element to add, x,y,z = fractional coordinates.",
}


def _numbers(text: str | None, n: int | None = None, cast=float) -> list:
    values = [
        cast(v)
        for v in (text or "").replace(";", ",").replace(" ", ",").split(",")
        if v.strip()
    ]
    if n is not None and len(values) != n:
        raise ValueError
    return values


def make_op(kind: str, a, b, c) -> dict:
    """An operation for the API from the three generic inputs (raises ValueError if
    incomplete)."""
    if kind == "substitute":
        if not a or not b:
            raise ValueError("Give the element to replace and the new element.")
        op = {"type": kind, "from": a.strip(), "to": b.strip()}
        if c:
            op["fraction"] = float(c)
        return op
    if kind == "supercell":
        try:
            return {"type": kind, "matrix": _numbers(a, 3, int)}
        except ValueError:
            raise ValueError("Give three multiples, e.g. 2,2,2.") from None
    if kind == "vacancy":
        if not (a or "").strip().isdigit():
            raise ValueError("Give the site number to remove.")
        return {"type": kind, "site": int(a)}
    if kind == "substitution_defect":
        if not (a or "").strip().isdigit() or not b:
            raise ValueError("Give the site number and the new element.")
        return {"type": kind, "site": int(a), "species": b.strip()}
    if kind == "interstitial":
        try:
            coords = _numbers(c, 3)
        except ValueError:
            raise ValueError(
                "Give the element and three fractional coordinates x,y,z."
            ) from None
        if not b:
            raise ValueError("Give the element to add.")
        return {"type": kind, "species": b.strip(), "frac_coords": coords}
    raise ValueError("Unknown operation.")


def describe(op: dict) -> str:
    kind = op["type"]
    if kind == "substitute":
        return f"Replace {op['from']} by {op['to']}" + (
            f" ({op['fraction']:g} of the sites)" if "fraction" in op else ""
        )
    if kind == "supercell":
        return "Supercell " + " x ".join(str(x) for x in op["matrix"])
    if kind == "vacancy":
        return f"Remove site {op['site']}"
    if kind == "substitution_defect":
        return f"Site {op['site']} becomes {op['species']}"
    return f"Add {op['species']} at {', '.join(f'{x:g}' for x in op['frac_coords'])}"


def summary_view(summary: dict | None):
    if not summary:
        return None
    sg = (
        (summary.get("spacegroup") or {}).get("symbol")
        if isinstance(summary.get("spacegroup"), dict)
        else summary.get("spacegroup_symbol")
    )
    return html.Div(
        [
            html.Strong(summary.get("formula")),
            html.Span(f" · {summary.get('n_sites')} sites"),
            html.Span(f" · {sg}" if sg else "", className="text-muted"),
        ]
    )


# --- editor: loading ------------------------------------------------------------------


@callback(Output("tools-material", "options"), Input("tools-tabs", "active_tab"))
def load_materials(_tab):
    try:
        return [
            material_option(m)
            for m in session_client().list_materials().get("results", [])
        ]
    except ApiError:
        return []


@callback(
    Output("tools-original", "data"),
    Output("tools-ops", "data"),
    Output("tools-alert", "children"),
    Input("tools-upload", "contents"),
    Input("tools-material", "value"),
    Input("tools-db-load", "n_clicks"),
    Input("tools-calc-load", "n_clicks"),
    State("tools-upload", "filename"),
    State("tools-db-id", "value"),
    State("tools-calc-id", "value"),
    prevent_initial_call=True,
)
def load_structure(contents, material_id, _db, _calc, filename, db_id, calc_id):
    trigger = ctx.triggered_id
    try:
        client = session_client()
        if trigger == "tools-upload" and contents:
            structure = client.tools_parse(
                filename or "upload.cif", decode_upload(contents)
            )["structure"]
        elif trigger == "tools-material" and material_id:
            structure = client.material_structure(material_id)
        elif trigger == "tools-db-load" and (db_id or "").strip():
            result = client.import_materials([db_id.strip()])["results"][0]
            if not result["ok"]:
                return (
                    no_update,
                    no_update,
                    alert(f"{result['db_id']}: {result.get('error')}"),
                )
            structure = client.material_structure(result["material"]["material_id"])
        elif trigger == "tools-calc-load" and (calc_id or "").strip():
            data = client.calculation_structures(calc_id.strip())
            structure = data.get("final") or data.get("initial")
            if not structure:
                return (
                    no_update,
                    no_update,
                    alert("That calculation has no structure yet.", "warning"),
                )
        else:
            return no_update, no_update, no_update
    except AuthExpired:
        return no_update, no_update, session_expired()
    except (ApiError, ValueError) as exc:
        return (
            no_update,
            no_update,
            alert(error_message(exc) if isinstance(exc, ApiError) else str(exc)),
        )
    return structure, [], None


# --- editor: operations ---------------------------------------------------------------


@callback(Output("tools-op-help", "children"), Input("tools-op-type", "value"))
def op_help(kind):
    return HELP.get(kind, "")


@callback(
    Output("tools-ops", "data", allow_duplicate=True),
    Output("tools-alert", "children", allow_duplicate=True),
    Input("tools-op-add", "n_clicks"),
    Input("tools-op-clear", "n_clicks"),
    State("tools-op-type", "value"),
    State("tools-op-a", "value"),
    State("tools-op-b", "value"),
    State("tools-op-c", "value"),
    State("tools-ops", "data"),
    prevent_initial_call=True,
)
def edit_ops(add, clear, kind, a, b, c, ops):
    if ctx.triggered_id == "tools-op-clear":
        return [], None
    if not add:
        return no_update, no_update
    try:
        op = make_op(kind, a, b, c)
    except ValueError as exc:
        return no_update, alert(str(exc), "warning")
    return (ops or []) + [op], None


@callback(Output("tools-op-list", "children"), Input("tools-ops", "data"))
def show_ops(ops):
    return [html.Li(describe(op)) for op in ops or []] or [
        html.Li("No operations yet.", className="text-muted")
    ]


@callback(
    Output("tools-current", "data"),
    Output("tools-summary", "children"),
    Output("tools-alert", "children", allow_duplicate=True),
    Input("tools-original", "data"),
    Input("tools-apply", "n_clicks"),
    State("tools-ops", "data"),
    prevent_initial_call=True,
)
def apply_ops(original, _n, ops):
    if not original:
        return None, None, no_update
    try:
        body = session_client().tools_transform(
            original, ops if ctx.triggered_id == "tools-apply" else []
        )
    except AuthExpired:
        return no_update, no_update, session_expired()
    except ApiError as exc:
        return no_update, no_update, alert(error_message(exc))
    return body["structure"], summary_view(body["summary"]), None


@callback(
    Output(structure_viewer.data_id("tools"), "data"),
    Output(structure_viewer.placeholder_id("tools"), "style"),
    Input("tools-current", "data"),
)
def preview(structure):
    return (structure, HIDDEN) if structure else (no_update, SHOWN)


# --- editor: results ------------------------------------------------------------------


@callback(
    Output("tools-download", "data"),
    Output("tools-save-alert", "children"),
    Input({"type": "tools-export", "format": ALL}, "n_clicks"),
    State("tools-current", "data"),
    prevent_initial_call=True,
)
def export(clicks, structure):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not any(clicks or []):
        return no_update, no_update
    if not structure:
        return no_update, alert("Load a structure first.", "warning")
    try:
        filename, content = session_client().tools_export(structure, trigger["format"])
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return dcc.send_bytes(content, filename), None


@callback(
    Output("tools-save-alert", "children", allow_duplicate=True),
    Input("tools-save", "n_clicks"),
    State("tools-current", "data"),
    State("tools-save-name", "value"),
    prevent_initial_call=True,
)
def save(n, structure, name):
    if not n:
        return no_update
    if not structure:
        return alert("Load a structure first.", "warning")
    try:
        body = session_client().tools_save(structure, (name or "").strip())
    except AuthExpired:
        return session_expired()
    except ApiError as exc:
        return alert(error_message(exc))
    m = body["material"]
    verb = "is already one of your materials" if body["duplicate"] else "was saved"
    return alert(
        [
            "“",
            m["name"],
            f"” {verb}. ",
            dcc.Link("Use it in a calculation", href="/submit"),
        ],
        "success",
    )


# --- plotter --------------------------------------------------------------------------


def plot_view(kind: str, data: dict, title: str):
    builders = {
        "band_structure": band_structure_view,
        "dos": dos_view,
        "phonons": phonon_view,
    }
    return card(title, builders[kind](data))


@callback(
    Output("plot-body", "children"),
    Output("plot-alert", "children"),
    Input("plot-upload", "contents"),
    Input("plot-calc-load", "n_clicks"),
    State("plot-upload", "filename"),
    State("plot-calc-id", "value"),
    prevent_initial_call=True,
)
def plot(contents, _n, filename, calc_id):
    try:
        client = session_client()
        if ctx.triggered_id == "plot-upload" and contents:
            body = client.tools_plot(decode_upload(contents))
            return (
                plot_view(body["kind"], body["data"], filename or "Uploaded file"),
                None,
            )
        if ctx.triggered_id == "plot-calc-load" and (calc_id or "").strip():
            views = []
            for kind in ("band_structure", "dos", "phonons"):
                for item in client.calculation_result(calc_id.strip(), kind):
                    if item.get("data"):
                        views.append(
                            plot_view(
                                kind,
                                item["data"],
                                f"{kind.replace('_', ' ').capitalize()} · "
                                f"{item.get('stage_label') or item['stage']}",
                            )
                        )
            return (
                views
                or html.Div(
                    "This calculation has no band structure, DOS or phonon results"
                    " yet.",
                    className="text-muted",
                )
            ), None
    except AuthExpired:
        return no_update, session_expired()
    except (ApiError, ValueError) as exc:
        return no_update, alert(
            error_message(exc) if isinstance(exc, ApiError) else str(exc)
        )
    return no_update, no_update
