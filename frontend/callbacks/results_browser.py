"""Results browser callbacks (next.md C1): search, selection and JSON/CIF/CSV export."""

from __future__ import annotations

import math

from dash import ALL, Input, Output, State, callback, ctx, dcc, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.common import alert, fmt_time
from frontend.pages.results_browser import PAGE_SIZE


def _round(value, digits=3):
    return None if value is None else round(float(value), digits)


def table_rows(results: list[dict]) -> list[dict]:
    rows = []
    for r in results:
        summary = r.get("result_summary") or {}
        rows.append(
            {
                "calculation_id": r["calculation_id"],
                "material": r.get("material"),
                "elements": " ".join(r.get("elements") or []),
                "program": (r.get("program") or "").upper(),
                "properties": ", ".join(
                    p.replace("_", " ") for p in r.get("properties") or []
                ),
                "status": (r.get("status") or "").replace("_", " "),
                "energy_per_atom_ev": _round(summary.get("energy_per_atom_ev")),
                "band_gap_ev": _round(summary.get("band_gap_ev")),
                "owner": "you" if r.get("is_owner") else r.get("owner"),
                "submitted": fmt_time(r.get("submitted_at")),
            }
        )
    return rows


@callback(
    Output("rb-table", "data"),
    Output("rb-table", "selected_rows"),
    Output("rb-pagination", "max_value"),
    Output("rb-count", "children"),
    Output("rb-alert", "children"),
    Input("rb-search", "n_clicks"),
    Input("rb-pagination", "active_page"),
    State("rb-formula", "value"),
    State("rb-elements", "value"),
    State("rb-program", "value"),
    State("rb-property", "value"),
    State("rb-status", "value"),
    State("rb-dates", "start_date"),
    State("rb-dates", "end_date"),
    State("rb-owner", "value"),
    State("rb-has-results", "value"),
)
def search(
    _n, page, formula, elements, program, prop, status, start, end, owner, has_results
):
    params = {
        "formula": (formula or "").strip(),
        "elements": (elements or "").strip(),
        "program": (program or "").strip().lower(),
        "property": (prop or "").strip().lower(),
        "status": status or "",
        "from": (start or "")[:10],
        "to": (end or "")[:10],
        "owner": (owner or "").strip(),
        "has_results": "1" if has_results else "",
        "page": page or 1,
        "page_size": PAGE_SIZE,
    }
    try:
        data = session_client().search_results(**params)
    except AuthExpired:
        return [], [], no_update, no_update, session_expired()
    except ApiError as exc:
        return (
            no_update,
            no_update,
            no_update,
            no_update,
            alert(error_message(exc), "warning"),
        )
    count = data.get("count", 0)
    return (
        table_rows(data["results"]),
        [],
        max(1, math.ceil(count / PAGE_SIZE)),
        f"{count} calculation{'s' if count != 1 else ''}",
        None,
    )


@callback(
    Output("rb-selected-count", "children"),
    Input("rb-table", "selected_rows"),
)
def selected_count(selected):
    return f"{len(selected)} selected" if selected else "select rows in the table"


@callback(
    Output("rb-download", "data"),
    Output("rb-alert", "children", allow_duplicate=True),
    Input({"type": "rb-export", "format": ALL}, "n_clicks"),
    State("rb-table", "data"),
    State("rb-table", "selected_rows"),
    prevent_initial_call=True,
)
def export(clicks, data, selected):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not any(clicks or []):
        return no_update, no_update
    ids = [data[i]["calculation_id"] for i in (selected or []) if i < len(data or [])]
    if not ids:
        return no_update, alert("Select at least one calculation to export.", "warning")
    try:
        client = session_client()
        if len(ids) == 1:
            filename, content = client.export_calculation(ids[0], trigger["format"])
        else:
            filename, content = client.export_calculations(ids, trigger["format"])
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return dcc.send_bytes(content, filename), None


# --- single export on the calculation page --------------------------------------------


@callback(
    Output("calc-export-download", "data"),
    Output("calc-action-alert", "children", allow_duplicate=True),
    Input({"type": "calc-export", "format": ALL}, "n_clicks"),
    State("calc-id", "data"),
    prevent_initial_call=True,
)
def export_one(clicks, calc_id):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not any(clicks or []) or not calc_id:
        return no_update, no_update
    try:
        filename, content = session_client().export_calculation(
            calc_id, trigger["format"]
        )
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return dcc.send_bytes(content, filename), None
