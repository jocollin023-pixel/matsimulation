"""My jobs page callbacks (next.md C2): live table, inline cancel and retry."""

from __future__ import annotations

import math

from dash import ALL, Input, Output, State, callback, ctx, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.components.calculation_table import calculation_table
from frontend.components.common import alert, login_required_notice
from frontend.pages.jobs import PAGE_SIZE


@callback(
    Output("jobs-table", "children"),
    Output("jobs-pagination", "max_value"),
    Output("jobs-count", "children"),
    Input("jobs-filter", "value"),
    Input("jobs-search", "value"),
    Input("jobs-pagination", "active_page"),
    Input("jobs-refresh", "n_intervals"),
    Input("jobs-version", "data"),
    Input("jobs-project", "value"),
)
def refresh_jobs(status, search, page, _n, _version, project=None):
    try:
        data = session_client().list_calculations(search=(search or "").strip(), status=status or None,
                                                  page=page or 1, page_size=PAGE_SIZE, project=project or None)
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice(), no_update, no_update
    except ApiError as exc:
        return alert(error_message(exc), "warning"), no_update, no_update
    count = data.get("count", 0)
    return (calculation_table(data.get("results", []), actions=True), max(1, math.ceil(count / PAGE_SIZE)),
            f"{count} calculation{'s' if count != 1 else ''}")


@callback(
    Output("jobs-alert", "children"),
    Output("jobs-version", "data"),
    Input({"type": "job-cancel", "id": ALL}, "submit_n_clicks"),
    Input({"type": "job-retry", "id": ALL}, "n_clicks"),
    State("jobs-version", "data"),
    prevent_initial_call=True,
)
def job_action(cancel_clicks, retry_clicks, version):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not (any(cancel_clicks or []) or any(retry_clicks or [])):
        return no_update, no_update
    calc_id = trigger["id"]
    try:
        client = session_client()
        if trigger["type"] == "job-cancel":
            calc = client.cancel_calculation(calc_id)
            message = f"{calc_id}: cancellation requested ({calc['status'].replace('_', ' ')})."
        else:
            calc = client.retry_calculation(calc_id)
            message = f"{calc_id}: failed jobs resubmitted ({calc['status'].replace('_', ' ')})."
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice(), no_update
    except ApiError as exc:
        return alert(f"{calc_id}: {error_message(exc)}"), (version or 0) + 1
    return alert(message, "info"), (version or 0) + 1
