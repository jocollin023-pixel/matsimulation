"""Calculation detail page callbacks: on-demand refresh, cancel, retry."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.calculation_detail import TERMINAL, detail_view
from frontend.components.common import alert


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
        if calc.get("slurm_job_ids") or calc.get("submitted_at"):
            try:
                usage = client.calculation_resource_usage(calc_id)
            except ApiError:
                usage = {"available": False, "reason": "accounting query failed"}
    except AuthExpired:
        return session_expired(), True
    except ApiError as exc:
        return alert(exc.message), exc.status == 404
    # stop polling once terminal
    return (
        detail_view(calc, usage),
        calc["status"] in TERMINAL,
    )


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
    if trigger not in ("calc-cancel", "calc-retry") or not (
        cancel_clicks or retry_clicks
    ):
        return no_update, no_update
    try:
        client = session_client()
        if trigger == "calc-cancel":
            calc = client.cancel_calculation(calc_id)
            message = (
                f"Cancellation requested. Status: {calc['status'].replace('_', ' ')}."
            )
        else:
            calc = client.retry_calculation(calc_id)
            message = (
                f"Failed jobs resubmitted. Status: {calc['status'].replace('_', ' ')}."
            )
    except AuthExpired:
        return session_expired(), no_update
    except ApiError as exc:
        return alert(error_message(exc)), (version or 0) + 1
    return alert(message, "info"), (version or 0) + 1


# --- sharing with experts (next.md B1) ------------------------------------------------


def _share_list(shares: list[dict]):
    if not shares:
        return html.Div("Not shared with anyone.", className="small text-muted")
    return html.Ul(
        [
            html.Li(
                [
                    html.Span(s.get("full_name") or s["username"], className="me-2"),
                    html.Code(s["username"], className="me-2"),
                    dbc.Button(
                        "Remove",
                        id={"type": "share-remove", "username": s["username"]},
                        size="sm",
                        color="link",
                        className="p-0",
                        n_clicks=0,
                    ),
                ]
            )
            for s in shares
        ],
        className="list-unstyled small mb-0",
    )


@callback(
    Output("share-list", "children"),
    Output("share-card", "style"),
    Input("calc-id", "data"),
)
def load_shares(calc_id):
    if not calc_id:
        return None, {"display": "none"}
    try:
        shares = session_client().calculation_shares(calc_id)
    except ApiError:
        # Not the owner (404) or not logged in: sharing is owner/administrator only.
        return None, {"display": "none"}
    return _share_list(shares), {}


@callback(
    Output("share-list", "children", allow_duplicate=True),
    Output("share-alert", "children"),
    Output("share-username", "value"),
    Input("share-add", "n_clicks"),
    Input({"type": "share-remove", "username": ALL}, "n_clicks"),
    State("share-username", "value"),
    State("calc-id", "data"),
    prevent_initial_call=True,
)
def change_shares(add_clicks, remove_clicks, username, calc_id):
    trigger = ctx.triggered_id
    try:
        client = session_client()
        if trigger == "share-add":
            if not add_clicks or not (username or "").strip():
                return (
                    no_update,
                    alert("Enter an expert's username.", "warning"),
                    no_update,
                )
            shares = client.share_calculation(calc_id, [username.strip()])
            return (
                _share_list(shares),
                alert(f"Shared with {username.strip()}.", "success"),
                "",
            )
        if isinstance(trigger, dict) and any(remove_clicks or []):
            shares = client.unshare_calculation(calc_id, [trigger["username"]])
            return _share_list(shares), None, no_update
    except AuthExpired:
        return no_update, session_expired(), no_update
    except ApiError as exc:
        return no_update, alert(error_message(exc)), no_update
    return no_update, no_update, no_update
