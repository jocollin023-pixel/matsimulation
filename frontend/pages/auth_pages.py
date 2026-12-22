"""Login and registration pages (webapp.md 4.1). Users log in with a username; no
email is collected."""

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


def login_layout(**_):
    if auth_session.is_logged_in():
        return _already_logged_in()
    return auth_card(
        "Log in",
        [
            dcc.Location(id="login-redirect", refresh=True),
            field(
                "Username",
                dbc.Input(id="login-username", autocomplete="username", maxLength=32),
            ),
            field(
                "Password",
                dbc.Input(
                    id="login-password",
                    type="password",
                    autocomplete="current-password",
                    maxLength=256,
                    n_submit=0,
                ),
            ),
            dbc.Button(
                "Log in",
                id="login-submit",
                color="primary",
                className="w-100 mb-3",
                n_clicks=0,
            ),
            html.Div(id="login-alert"),
        ],
        [
            "Forgot your password? Contact your administrator. · ",
            dcc.Link("Create an account", href="/register"),
        ],
    )


def register_layout(**_):
    if auth_session.is_logged_in():
        return _already_logged_in()
    return auth_card(
        "Create an account",
        [
            field(
                "Full name",
                dbc.Input(id="register-name", maxLength=200, autocomplete="name"),
            ),
            field(
                "Username",
                dbc.Input(
                    id="register-username", maxLength=32, autocomplete="username"
                ),
            ),
            dbc.FormText(USERNAME_HELP, className="d-block mb-3 mt-n2"),
            dbc.Row(
                [
                    dbc.Col(
                        field(
                            "Company",
                            dbc.Input(
                                id="register-company",
                                maxLength=200,
                                autocomplete="organization",
                            ),
                        ),
                        md=6,
                    ),
                    dbc.Col(
                        field(
                            "Position",
                            dbc.Input(
                                id="register-position",
                                maxLength=200,
                                autocomplete="organization-title",
                            ),
                        ),
                        md=6,
                    ),
                ]
            ),
            field(
                "Password",
                dbc.Input(
                    id="register-password",
                    type="password",
                    maxLength=256,
                    autocomplete="new-password",
                ),
            ),
            field(
                "Confirm password",
                dbc.Input(
                    id="register-confirm",
                    type="password",
                    maxLength=256,
                    autocomplete="new-password",
                ),
            ),
            dbc.FormText(
                "At least 10 characters; avoid common, purely numeric, or name-like"
                " passwords.",
                className="d-block mb-3",
            ),
            dbc.Button(
                "Register",
                id="register-submit",
                color="primary",
                className="w-100 mb-3",
                n_clicks=0,
            ),
            html.Div(id="register-alert"),
        ],
        ["Already registered? ", dcc.Link("Log in", href="/login")],
    )
