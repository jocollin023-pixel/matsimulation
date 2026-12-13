"""Account / profile page (webapp.md 4.7)."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import html

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.components.common import field, fmt_time, login_required_notice, page_header


def layout(**_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    try:
        user = session_client().me()
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice()
    except ApiError as exc:
        return dbc.Alert(exc.message, color="danger")

    info = dbc.Card([
        dbc.CardHeader("Account information"),
        dbc.CardBody(html.Dl([
            html.Dt("Username"), html.Dd(user["username"]),
            html.Dt("Role"), html.Dd(user["role"].title()),
            html.Dt("Status"), html.Dd(user["status"].title()),
            html.Dt("Member since"), html.Dd(fmt_time(user.get("created_at"))),
            html.Dt("Last login"), html.Dd(fmt_time(user.get("last_login_at"))),
        ], className="mb-0")),
    ], className="shadow-sm mb-3")

    credits = dbc.Card([
        dbc.CardHeader("Credits and subscription"),
        dbc.CardBody(html.Div("The credit system is not enabled yet.", className="text-muted")),
    ], className="shadow-sm mb-3")

    profile = dbc.Card([
        dbc.CardHeader("Profile"),
        dbc.CardBody([
            field("Full name", dbc.Input(id="profile-name", value=user.get("full_name", ""), maxLength=200)),
            dbc.Row([
                dbc.Col(field("Company", dbc.Input(id="profile-company", value=user.get("company", ""),
                                                   maxLength=200)), md=6),
                dbc.Col(field("Position", dbc.Input(id="profile-position", value=user.get("position", ""),
                                                    maxLength=200)), md=6),
            ]),
            dbc.Button("Save profile", id="profile-save", color="primary", n_clicks=0, className="mb-3"),
            html.Div(id="profile-alert"),
        ]),
    ], className="shadow-sm mb-3")

    password = dbc.Card([
        dbc.CardHeader("Change password"),
        dbc.CardBody([
            field("Current password", dbc.Input(id="pw-current", type="password", maxLength=256,
                                                autocomplete="current-password")),
            field("New password", dbc.Input(id="pw-new", type="password", maxLength=256, autocomplete="new-password")),
            field("Confirm new password", dbc.Input(id="pw-confirm", type="password", maxLength=256,
                                                    autocomplete="new-password")),
            dbc.Button("Change password", id="pw-save", color="secondary", n_clicks=0, className="mb-3"),
            html.Div(id="pw-alert"),
        ]),
    ], className="shadow-sm mb-3")

    return html.Div([
        page_header("Account", icon="user", eyebrow="You", lead="Your profile, password and sessions."),
        dbc.Row([dbc.Col([info, credits], md=5), dbc.Col([profile, password], md=7)]),
    ])
