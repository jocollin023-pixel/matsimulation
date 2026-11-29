"""Application shell: navbar + page container. Evaluated per request (reads the session)."""

from __future__ import annotations

import dash
import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import services
from frontend import session as auth_session
from frontend.components import structure_viewer


def navbar(user: dict | None, nav: list[dict] | None = None) -> dbc.Navbar:
    # In-app navigation (no page reload): every page layout checks the session itself and shows
    # the login notice when it has ended. Login and logout still do a full page load, because
    # the navbar is built per request from the session.
    if user:
        # Service pages come from the backend's service registry (frontend/services.py);
        # Account and Admin are core pages.
        links = [
            dbc.NavItem(dbc.NavLink(e["label"], href=e["path"], active="exact"))
            for e in (nav if nav is not None else services.nav_entries())
        ]
        links.append(dbc.NavItem(dbc.NavLink("Account", href="/account", active="exact")))
        if user.get("role") == "admin":
            links.append(dbc.NavItem(dbc.NavLink("Admin", href="/admin", active="partial")))
        right = [
            # Unread-messages badge (next.md B3), polled by callbacks/messages.unread_badge. The
            # "Messages" link itself comes from the messaging service's nav entry.
            dcc.Interval(id="nav-unread-poll", interval=30_000, n_intervals=0),
            dcc.Link(dbc.Badge(id="nav-unread-messages", color="danger", pill=True, title="Unread messages"),
                     href="/messages", className="me-3 text-decoration-none"),
            html.Span(user.get("full_name") or user.get("username"), className="navbar-text me-3 small"),
            dbc.Button("Log out", id="logout-button", color="light", size="sm", outline=True),
        ]
    else:
        links = [
            dbc.NavItem(dbc.NavLink("Log in", href="/login", active="exact")),
            dbc.NavItem(dbc.NavLink("Register", href="/register", active="exact")),
        ]
        right = []
    return dbc.Navbar(
        dbc.Container([
            dbc.NavbarBrand(dcc.Link("Materials Modeling Platform", href="/", className="navbar-brand-link")),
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
