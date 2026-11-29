"""Application shell of the design system (design/*.png). Evaluated per request (reads the session).

* Logged in: a left sidebar (logo, the service navigation from frontend/services.py with icons,
  account/admin links) and a top bar (where you are, theme toggle, unread messages, the user and
  log out) around the page container.
* Logged out: a slim public header (logo, theme toggle, log in / get started).
* ``/`` is the landing page (pages/landing.py) for everyone; the dashboard is ``/dashboard``. A
  logged-in user's layout carries both the app shell and a home header; ``home_mode`` (clientside,
  from the URL) shows the home header without sidebar and top bar on ``/``, so moving between the
  landing page and the app needs no reload.

The light/dark theme is the ``data-bs-theme`` attribute on <html>, set before rendering by
assets/01-theme.js and flipped by the toggle through a clientside callback (no server round trip).
"""

from __future__ import annotations

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, callback, clientside_callback, dcc, html

from frontend import services
from frontend import session as auth_session
from frontend.components import structure_viewer

BRAND = "Materials Simulation Platform"
ROLE_LABELS = {"user": "Researcher", "expert": "Expert", "admin": "Administrator"}
ICONS = {"/dashboard": "overview", "/submit": "plus", "/jobs": "bolt", "/batches": "layers", "/results": "chart",
         "/workflows": "flow", "/tools": "tools", "/messages": "chat", "/cluster": "server", "/account": "user",
         "/admin": "shield"}


def icon(name: str) -> html.Span:
    return html.Span(className=f"msp-ico ico-{name}", **{"aria-hidden": "true"})


def brand(href: str = "/") -> dcc.Link:
    return dcc.Link([html.Img(src="/assets/logo.svg", alt=""), html.Span(BRAND)], href=href, className="msp-brand")


def theme_toggle() -> html.Button:
    return html.Button([icon("moon"), icon("sun")], id="theme-toggle", n_clicks=0, title="Switch light / dark theme",
                       className="msp-icon-btn msp-theme-toggle", **{"aria-label": "Switch light or dark theme"})


def _nav_link(label: str, path: str) -> dbc.NavLink:
    return dbc.NavLink([icon(ICONS.get(path, "overview")), html.Span(label)], href=path,
                       active="exact" if path == "/dashboard" else "partial")


def home_header(user: dict) -> html.Header:
    """Header of the landing page for a logged-in user (shown on ``/`` only, see home_mode)."""
    toggle = html.Button([icon("moon"), icon("sun")], id="theme-toggle-home", n_clicks=0,
                         title="Switch light / dark theme", className="msp-icon-btn msp-theme-toggle",
                         **{"aria-label": "Switch light or dark theme"})
    return html.Header([
        brand(),
        html.Div([dcc.Link(dbc.Button("Workspace ↗", color="primary", size="sm"), href="/dashboard"),
                  html.Span(user.get("full_name") or user.get("username"), className="small text-muted"),
                  toggle],
                 className="d-flex align-items-center gap-3"),
    ], className="msp-landing-nav msp-landing msp-home-header")


def navbar(user: dict | None, nav: list[dict] | None = None):
    """The sidebar for a logged-in user, or the public header otherwise."""
    if not user:
        return html.Header([
            brand(),
            html.Div([theme_toggle(), dcc.Link("Log in", href="/login", className="text-reset"),
                      dcc.Link(dbc.Button("Get started", color="primary", size="sm"), href="/register")],
                     className="d-flex align-items-center gap-3"),
        ], className="msp-landing-nav msp-landing")
    entries = nav if nav is not None else services.nav_entries()
    links = [_nav_link(e["label"], e["path"]) for e in entries]
    personal = [_nav_link("Account", "/account")]
    if user.get("role") == "admin":
        personal.append(_nav_link("Administration", "/admin"))
    return html.Aside([
        brand(),
        html.Div("Workspace", className="msp-nav-label"),
        dbc.Nav(links, vertical=True, pills=False),
        html.Div("You", className="msp-nav-label"),
        dbc.Nav(personal, vertical=True, pills=False),
        html.Div([
            html.Div("Built for discovery.", className="msp-display"),
            html.Div("Reuse hand-edited inputs as custom workflows, or edit structures and plot results in Tools."),
            dcc.Link("Explore workflows →", href="/workflows", className="d-inline-block mt-2"),
        ], className="msp-sidebar-card"),
        html.Div(f"{user.get('username')} · {ROLE_LABELS.get(user.get('role'), user.get('role'))}",
                 className="msp-sidebar-foot"),
    ], className="msp-sidebar")


def topbar(user: dict) -> html.Header:
    name = user.get("full_name") or user.get("username")
    return html.Header([
        html.Div([html.Span("Workspace"), html.Span("/", className="sep"),
                  html.Span(id="msp-crumb", className="here")], className="msp-crumbs"),
        html.Div([
            theme_toggle(),
            # Unread-messages badge (next.md B3), polled by callbacks/messages.unread_badge.
            dcc.Interval(id="nav-unread-poll", interval=30_000, n_intervals=0),
            dcc.Link(dbc.Badge(id="nav-unread-messages", color="danger", pill=True, title="Unread messages"),
                     href="/messages", className="text-decoration-none"),
            html.Div([name, html.Small(ROLE_LABELS.get(user.get("role"), user.get("role")))],
                     className="msp-user-name"),
            html.Button(icon("logout"), id="logout-button", n_clicks=0, title="Log out",
                        className="msp-icon-btn", **{"aria-label": "Log out"}),
        ], className="msp-user"),
    ], className="msp-topbar")


def footer() -> html.Footer:
    return html.Footer([html.Span(BRAND), html.Span("Powered by atomate2 & jobflow-remote"),
                        html.Span("Light and dark themes · switch at the top")], className="msp-footer")


def serve_layout():
    user = auth_session.current_user()
    viewer_state = html.Div(structure_viewer.stores(), style={"display": "none"})  # Crystal Toolkit state
    if not user:
        return html.Div([dcc.Location(id="global-redirect", refresh=True), navbar(None),
                         html.Div(dash.page_container, className="msp-landing pb-5"), viewer_state])
    return html.Div([
        dcc.Location(id="global-redirect", refresh=True),
        home_header(user),
        html.Div([
            navbar(user),
            html.Main([topbar(user), html.Div(dash.page_container, className="msp-content"), footer()],
                      className="msp-main"),
        ], className="msp-shell"),
        viewer_state,
    ], id="msp-root", className="msp-root")


# --- where am I (the top bar's crumb), from the client-side URL -------------------------------------

def page_title(path: str | None) -> str:
    """Name of the registered page for ``path`` (path templates match on their fixed prefix)."""
    path = (path or "/").rstrip("/") or "/"
    best: tuple[int, str] | None = None
    for page in dash.page_registry.values():
        template = page.get("path_template")
        if template:
            prefix = template.split("<", 1)[0].rstrip("/")
            if path.startswith(prefix + "/") and (best is None or len(prefix) > best[0]):
                best = (len(prefix), page.get("name") or "")
        elif (page.get("path") or "").rstrip("/") == path or (path == "/" and page.get("path") == "/"):
            return page.get("name") or ""
    return best[1] if best else ""


@callback(Output("msp-crumb", "children"), Input("_pages_location", "pathname"))
def crumb(pathname):
    title = page_title(pathname)
    return "Overview" if title in ("Dashboard", "") else title


# Landing page (``/``) inside a logged-in session: hide sidebar, top bar and footer, show the home header.
clientside_callback(
    """function (pathname) { return pathname === "/" ? "msp-root is-home" : "msp-root"; }""",
    Output("msp-root", "className"),
    Input("_pages_location", "pathname"),
)

clientside_callback(
    """function (n) {
        if (n && window.mspToggleTheme) { window.mspToggleTheme(); }
        return window.dash_clientside.no_update;
    }""",
    Output("theme-toggle-home", "title"),
    Input("theme-toggle-home", "n_clicks"),
    prevent_initial_call=True,
)

clientside_callback(
    """function (n) {
        if (n && window.mspToggleTheme) { window.mspToggleTheme(); }
        return window.dash_clientside.no_update;
    }""",
    Output("theme-toggle", "title"),
    Input("theme-toggle", "n_clicks"),
    prevent_initial_call=True,
)
