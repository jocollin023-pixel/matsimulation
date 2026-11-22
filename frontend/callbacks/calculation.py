"""Calculation detail page callbacks: on-demand refresh, cancel, retry."""

from __future__ import annotations

from dash import Input, Output, State, callback, ctx, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.components.calculation_detail import TERMINAL, detail_view
from frontend.components.common import alert, login_required_notice


@callback(
    Output("calc-detail-body", "children"),
    Output("calc-refresh", "disabled"),
    Input("calc-refresh", "n_intervals"),
    Input("calc-version", "data"),
    State("calc-id", "data"),
)
def refresh(_n, _version, calc_id):
    if not calc_id:
        return alert("No calculation selected."), True
    try:
        client = session_client()
        calc = client.calculation(calc_id)
        usage = None
        if calc.get("slurm_job_ids"):
            try:
                usage = client.calculation_resource_usage(calc_id)
            except ApiError:
                usage = {"available": False, "reason": "accounting query failed"}
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice(), True
    except ApiError as exc:
        return alert(exc.message), exc.status == 404
    return detail_view(calc, usage), calc["status"] in TERMINAL  # stop polling once terminal


@callback(
    Output("calc-action-alert", "children"),
    Output("calc-version", "data"),
    Input("calc-cancel", "submit_n_clicks"),
    Input("calc-retry", "n_clicks"),
    State("calc-id", "data"),
    State("calc-version", "data"),
    prevent_initial_call=True,
)
def act(cancel_clicks, retry_clicks, calc_id, version):
    trigger = ctx.triggered_id
    if trigger not in ("calc-cancel", "calc-retry") or not (cancel_clicks or retry_clicks):
        return no_update, no_update
    try:
        client = session_client()
        if trigger == "calc-cancel":
            calc = client.cancel_calculation(calc_id)
            message = f"Cancellation requested. Status: {calc['status'].replace('_', ' ')}."
        else:
            calc = client.retry_calculation(calc_id)
            message = f"Failed jobs resubmitted. Status: {calc['status'].replace('_', ' ')}."
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice(), no_update
    except ApiError as exc:
        return alert(error_message(exc)), (version or 0) + 1
    return alert(message, "info"), (version or 0) + 1
