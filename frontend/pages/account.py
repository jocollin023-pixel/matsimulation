"""Account / profile page (webapp.md 4.7)."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import html

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.components.common import (
    field,
    fmt_time,
    login_required_notice,
    page_header,
)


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

    header = page_header(
        "Account",
        icon="user",
        eyebrow="You",
        lead="Your profile, password and sessions.",
    )
    left_column = dbc.Col([_info_card(user), _credits_card()], md=5)
    right_column = dbc.Col([_profile_card(user), _password_card()], md=7)
    return html.Div(
        [
            header,
            dbc.Row([left_column, right_column]),
        ]
    )


def _card(title: str, body) -> dbc.Card:
    return dbc.Card(
        [
            dbc.CardHeader(title),
            dbc.CardBody(body),
        ],
        className="shadow-sm mb-3",
    )


def _info_card(user: dict) -> dbc.Card:
    details = [
        ("Username", user["username"]),
        ("Role", user["role"].title()),
        ("Status", user["status"].title()),
        ("Member since", fmt_time(user.get("created_at"))),
        ("Last login", fmt_time(user.get("last_login_at"))),
    ]
    rows = []
    for label, value in details:
        rows.append(html.Dt(label))
        rows.append(html.Dd(value))
    return _card("Account information", html.Dl(rows, className="mb-0"))


def _credits_card() -> dbc.Card:
    notice = html.Div("The credit system is not enabled yet.", className="text-muted")
    return _card("Credits and subscription", notice)


def _profile_input(input_id: str, value: str) -> dbc.Input:
    return dbc.Input(id=input_id, value=value, maxLength=200)


def _profile_card(user: dict) -> dbc.Card:
    full_name = field(
        "Full name",
        _profile_input("profile-name", user.get("full_name", "")),
    )
    company = field(
        "Company",
        _profile_input("profile-company", user.get("company", "")),
    )
    position = field(
        "Position",
        _profile_input("profile-position", user.get("position", "")),
    )
    save_button = dbc.Button(
        "Save profile",
        id="profile-save",
        color="primary",
        n_clicks=0,
        className="mb-3",
    )
    body = [
        full_name,
        dbc.Row(
            [
                dbc.Col(company, md=6),
                dbc.Col(position, md=6),
            ]
        ),
        save_button,
        html.Div(id="profile-alert"),
    ]
    return _card("Profile", body)


def _password_input(input_id: str, autocomplete: str) -> dbc.Input:
    return dbc.Input(
        id=input_id,
        type="password",
        maxLength=256,
        autocomplete=autocomplete,
    )


def _password_card() -> dbc.Card:
    save_button = dbc.Button(
        "Change password",
        id="pw-save",
        color="secondary",
        n_clicks=0,
        className="mb-3",
    )
    body = [
        field("Current password", _password_input("pw-current", "current-password")),
        field("New password", _password_input("pw-new", "new-password")),
        field("Confirm new password", _password_input("pw-confirm", "new-password")),
        save_button,
        html.Div(id="pw-alert"),
    ]
    return _card("Change password", body)
