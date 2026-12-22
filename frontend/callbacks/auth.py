"""Login, logout and registration callbacks."""

from __future__ import annotations

import contextlib

from dash import Input, Output, State, callback, dcc, html, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, error_message, public_client, session_client
from frontend.components.common import alert


@callback(
    Output("login-alert", "children"),
    Output("login-redirect", "href"),
    Input("login-submit", "n_clicks"),
    Input("login-password", "n_submit"),
    State("login-username", "value"),
    State("login-password", "value"),
    prevent_initial_call=True,
)
def login(_clicks, _submits, username, password):
    if not username or not password:
        return alert("Enter your username and password."), no_update
    try:
        data = public_client().login(username.strip(), password)
    except ApiError as exc:
        return alert(error_message(exc)), no_update
    auth_session.login_session(data, data["user"])
    return None, "/"


@callback(
    Output("global-redirect", "href"),
    Input("logout-button", "n_clicks"),
    # the landing page's header (layouts/shell.py)
    Input("logout-button-home", "n_clicks"),
    prevent_initial_call=True,
)
def logout(n_clicks, n_clicks_home=None):
    if not n_clicks and not n_clicks_home:
        return no_update
    # the session may already be invalid; clear the local one regardless
    with contextlib.suppress(ApiError):
        session_client().logout()
    auth_session.logout_session()
    return "/login"


@callback(
    Output("register-alert", "children"),
    Input("register-submit", "n_clicks"),
    State("register-name", "value"),
    State("register-username", "value"),
    State("register-company", "value"),
    State("register-position", "value"),
    State("register-password", "value"),
    State("register-confirm", "value"),
    prevent_initial_call=True,
)
def register(_clicks, name, username, company, position, password, confirm):
    if not all([name, username, password, confirm]):
        return alert("Please fill in your name, username and password.")
    if password != confirm:
        return alert("Passwords do not match.")
    try:
        public_client().register(
            username=username.strip(),
            password=password,
            full_name=name.strip(),
            company=(company or "").strip(),
            position=(position or "").strip(),
        )
    except ApiError as exc:
        return alert(error_message(exc))
    return alert(
        html.Span(
            [
                "Account created. ",
                dcc.Link("Log in now", href="/login", className="alert-link"),
            ]
        ),
        "success",
    )
