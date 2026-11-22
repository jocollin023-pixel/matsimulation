"""Application shell: navbar + page container. Evaluated per request (reads the session)."""

from __future__ import annotations

import dash
import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components import structure_viewer


def navbar(user: dict | None) -> dbc.Navbar:
    # external_link=True -> full page loads, so the server-side login guard always applies.
    if user:
        links = [
            dbc.NavItem(dbc.NavLink("Dashboard", href="/", external_link=True)),
            dbc.NavItem(dbc.NavLink("Submit calculation", href="/submit", external_link=True)),
            dbc.NavItem(dbc.NavLink("Cluster", href="/cluster", external_link=True)),
            dbc.NavItem(dbc.NavLink("Account", href="/account", external_link=True)),
        ]
        right = [
            html.Span(user.get("full_name") or user.get("username"), className="navbar-text me-3 small"),
            dbc.Button("Log out", id="logout-button", color="light", size="sm", outline=True),
        ]
    else:
        links = [
            dbc.NavItem(dbc.NavLink("Log in", href="/login", external_link=True)),
            dbc.NavItem(dbc.NavLink("Register", href="/register", external_link=True)),
        ]
        right = []
    return dbc.Navbar(
        dbc.Container([
            dbc.NavbarBrand("Materials Modeling Platform", href="/", external_link=True),
            dbc.Nav(links, navbar=True, className="me-auto"),
            html.Div(right, className="d-flex align-items-center"),
        ], fluid=True),
        color="dark", dark=True, className="mb-4",
    )


def serve_layout():
    return html.Div([
        dcc.Location(id="global-redirect", refresh=True),
        navbar(auth_session.current_user()),
        dbc.Container(dash.page_container, fluid="lg", className="pb-5"),
        html.Div(structure_viewer.stores(), style={"display": "none"}),  # Crystal Toolkit state
    ])
