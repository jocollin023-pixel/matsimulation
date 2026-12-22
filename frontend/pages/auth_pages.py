"""Login and registration pages (webapp.md 4.1).

Users log in with a username; no email is collected.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import auth_card, field

USERNAME_HELP = "3-32 characters: letters, digits, '.', '_' or '-'."


def _already_logged_in():
    return dbc.Alert(
        [
            "You are already logged in. ",
            dcc.Link("Go to the dashboard", href="/dashboard", className="alert-link"),
        ],
        color="info",
    )


def _password_input(input_id: str, autocomplete: str, **kw) -> dbc.Input:
    return dbc.Input(
        id=input_id,
        type="password",
        autocomplete=autocomplete,
        maxLength=256,
        **kw,
    )


def _submit_button(label: str, button_id: str) -> dbc.Button:
    return dbc.Button(
        label,
        id=button_id,
        color="primary",
        className="w-100 mb-3",
        n_clicks=0,
    )


def login_layout(**_):
    if auth_session.is_logged_in():
        return _already_logged_in()

    username = dbc.Input(id="login-username", autocomplete="username", maxLength=32)
    password = _password_input("login-password", "current-password", n_submit=0)
    form = [
        dcc.Location(id="login-redirect", refresh=True),
        field("Username", username),
        field("Password", password),
        _submit_button("Log in", "login-submit"),
        html.Div(id="login-alert"),
    ]
    footer = [
        "Forgot your password? Contact your administrator. · ",
        dcc.Link("Create an account", href="/register"),
    ]
    return auth_card("Log in", form, footer)


def register_layout(**_):
    if auth_session.is_logged_in():
        return _already_logged_in()

    full_name = dbc.Input(id="register-name", maxLength=200, autocomplete="name")
    username = dbc.Input(id="register-username", maxLength=32, autocomplete="username")
    company = dbc.Input(
        id="register-company",
        maxLength=200,
        autocomplete="organization",
    )
    position = dbc.Input(
        id="register-position",
        maxLength=200,
        autocomplete="organization-title",
    )
    organisation_row = dbc.Row(
        [
            dbc.Col(field("Company", company), md=6),
            dbc.Col(field("Position", position), md=6),
        ]
    )
    password_rules = dbc.FormText(
        "At least 10 characters; avoid common, purely numeric, or name-like passwords.",
        className="d-block mb-3",
    )
    form = [
        field("Full name", full_name),
        field("Username", username),
        dbc.FormText(USERNAME_HELP, className="d-block mb-3 mt-n2"),
        organisation_row,
        field("Password", _password_input("register-password", "new-password")),
        field(
            "Confirm password",
            _password_input("register-confirm", "new-password"),
        ),
        password_rules,
        _submit_button("Register", "register-submit"),
        html.Div(id="register-alert"),
    ]
    footer = ["Already registered? ", dcc.Link("Log in", href="/login")]
    return auth_card("Create an account", form, footer)
