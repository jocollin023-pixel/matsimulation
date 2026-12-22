"""Application shell of the design system (design/*.png). Evaluated per request (reads
the session).

* Logged in: a left sidebar (logo, the service navigation from frontend/services.py with
  icons, account/admin links) and a top bar (where you are, theme toggle, unread
  messages, the user and log out) around the page container.
* Logged out: a slim public header (logo, theme toggle, log in / get started).
* ``/`` is the landing page (pages/landing.py) for everyone; the dashboard is
  ``/dashboard``. A logged-in user's layout carries both the app shell and a home
  header; ``home_mode`` (clientside, from the URL) shows the home header without sidebar
  and top bar on ``/``, so moving between the landing page and the app needs no reload.

The light/dark theme is the ``data-bs-theme`` attribute on <html>, set before rendering
by assets/01-theme.js and flipped by the toggle through a clientside callback (no server
round trip).
"""

from __future__ import annotations

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, callback, clientside_callback, dcc, html

from frontend import services
from frontend import session as auth_session
from frontend.components import structure_viewer
from frontend.user_docs import DOCS_URL

BRAND = "Materials Simulation Platform"
ROLE_LABELS = {"user": "Researcher", "expert": "Expert", "admin": "Administrator"}
ICONS = {
    "/dashboard": "overview",
    "/projects": "folder",
    "/submit": "plus",
    "/jobs": "bolt",
    "/batches": "layers",
    "/results": "chart",
    "/workflows": "flow",
    "/tools": "tools",
    "/messages": "chat",
    "/cluster": "server",
    "/lab": "terminal",
    "/account": "user",
    "/admin": "shield",
}


def icon(name: str) -> html.Span:
    return html.Span(className=f"msp-ico ico-{name}", **{"aria-hidden": "true"})


def brand(href: str = "/") -> dcc.Link:
    return dcc.Link(
        [html.Img(src="/assets/logo.svg", alt=""), html.Span(BRAND)],
        href=href,
        className="msp-brand",
    )


def theme_toggle() -> html.Button:
    return html.Button(
        [icon("moon"), icon("sun")],
        id="theme-toggle",
        n_clicks=0,
        title="Switch light / dark theme",
        className="msp-icon-btn msp-theme-toggle",
        **{"aria-label": "Switch light or dark theme"},
    )


# The administration area has its own sidebar menu (shown on /admin pages, see
# shell_mode).
ADMIN_ICONS = {
    "/admin": "shield",
    "/admin/approvals": "bolt",
    "/admin/users": "user",
    "/admin/catalog": "layers",
    "/admin/workflows": "flow",
    "/admin/calculations": "chart",
    "/admin/resources": "gauge",
    "/admin/policies": "tools",
    "/admin/cluster": "server",
    "/admin/audit": "chat",
}


def _nav_link(
    label: str, path: str, *, icon_name: str | None = None, exact: bool = False
) -> dbc.NavLink:
    return dbc.NavLink(
        [icon(icon_name or ICONS.get(path, "overview")), html.Span(label)],
        href=path,
        active="exact" if exact or path == "/dashboard" else "partial",
    )


def admin_nav() -> html.Div:
    """Sidebar menu of the administration area (administrators only)."""
    from frontend.pages.admin import SECTIONS

    links = [
        _nav_link("Statistics", "/admin", icon_name=ADMIN_ICONS["/admin"], exact=True)
    ]
    links += [
        _nav_link(label, href, icon_name=ADMIN_ICONS.get(href, "shield"))
        for _key, label, href in SECTIONS
    ]
    return html.Div(
        [
            html.Div("Administration", className="msp-nav-label"),
            dbc.Nav(links, vertical=True, pills=False),
            html.Div("Workspace", className="msp-nav-label"),
            dbc.Nav(
                [
                    _nav_link(
                        "Back to workspace",
                        "/dashboard",
                        icon_name="overview",
                        exact=True,
                    )
                ],
                vertical=True,
                pills=False,
            ),
        ],
        className="msp-nav-admin",
    )


def _logout_button(button_id: str) -> html.Button:
    return html.Button(
        icon("logout"),
        id=button_id,
        n_clicks=0,
        title="Log out",
        className="msp-icon-btn",
        **{"aria-label": "Log out"},
    )


def _role_label(user: dict) -> str:
    return ROLE_LABELS.get(user.get("role"), user.get("role"))


def home_header(user: dict) -> html.Header:
    """Header of the landing page for a logged-in user (shown on ``/`` only, see
    home_mode)."""
    toggle = html.Button(
        [icon("moon"), icon("sun")],
        id="theme-toggle-home",
        n_clicks=0,
        title="Switch light / dark theme",
        className="msp-icon-btn msp-theme-toggle",
        **{"aria-label": "Switch light or dark theme"},
    )
    workspace_link = dcc.Link(
        dbc.Button("Workspace ↗", color="primary", size="sm"),
        href="/dashboard",
    )
    guide_link = user_guide_link()
    admin_link = None
    if user.get("role") == "admin":
        admin_link = dcc.Link(
            dbc.Button("Administration", color="outline-secondary", size="sm"),
            href="/admin",
        )
    user_name = html.Span(
        user.get("full_name") or user.get("username"),
        className="small text-muted",
    )
    actions = html.Div(
        [
            guide_link,
            workspace_link,
            admin_link,
            user_name,
            toggle,
            _logout_button("logout-button-home"),
        ],
        className="d-flex align-items-center gap-3",
    )
    return html.Header(
        [brand(), actions],
        className="msp-landing-nav msp-landing msp-home-header",
    )


def user_guide_link(label: str = "User guide") -> html.A:
    """Link to the HTML user guide (user_docs.py). A plain anchor, not dcc.Link: /docs/
    is served by Flask, not by a Dash page, so it needs a full page load."""
    return html.A(label, href=DOCS_URL, className="text-reset")


def _public_header() -> html.Header:
    # the theme switch sits at the right end of the header
    actions = html.Div(
        [
            user_guide_link(),
            dcc.Link("Log in", href="/login", className="text-reset"),
            dcc.Link(
                dbc.Button("Get started", color="primary", size="sm"),
                href="/register",
            ),
            theme_toggle(),
        ],
        className="d-flex align-items-center gap-3",
    )
    return html.Header(
        [brand(), actions],
        className="msp-landing-nav msp-landing",
    )


def navbar(user: dict | None, nav: list[dict] | None = None):
    """The sidebar for a logged-in user, or the public header otherwise."""
    if not user:
        return _public_header()

    entries = nav if nav is not None else services.nav_entries()
    links = [_nav_link(entry["label"], entry["path"]) for entry in entries]
    guide_link = dbc.NavLink(
        [icon("folder"), html.Span("User guide")],
        href=DOCS_URL,
        external_link=True,  # served by Flask, not a Dash page
    )
    personal = [_nav_link("Account", "/account"), guide_link]
    workspace = html.Div(
        [
            html.Div("Workspace", className="msp-nav-label"),
            dbc.Nav(links, vertical=True, pills=False),
            html.Div("You", className="msp-nav-label"),
            dbc.Nav(personal, vertical=True, pills=False),
        ],
        className="msp-nav-workspace",
    )
    # Below 992 px the menu folds behind a "Menu" button (assets/40-nav.js toggles
    # .is-open and closes it again when a link is followed). On desktop the button is
    # hidden and the icon rail is used.
    menu_button = html.Button(
        [icon("layers"), html.Span("Menu")],
        type="button",
        className="msp-nav-button",
        title="Show or hide the menu",
        **{"aria-label": "Show or hide the menu"},
    )
    administration = admin_nav() if user.get("role") == "admin" else None
    signed_in_as = html.Div(
        f"{user.get('username')} · {_role_label(user)}",
        className="msp-sidebar-foot",
    )
    return html.Aside(
        [
            html.Div([brand(), menu_button], className="msp-sidebar-head"),
            workspace,
            administration,
            signed_in_as,
        ],
        className="msp-sidebar",
    )


def _area_switch_links(user: dict) -> list:
    """Admins switch areas from the header: "Administration" in the workspace,
    "Workspace" in admin pages (CSS shows the one that applies)."""
    if user.get("role") != "admin":
        return []
    administration = dcc.Link(
        dbc.Button(
            [icon("shield"), "Administration"],
            color="outline-secondary",
            size="sm",
        ),
        href="/admin",
        className="msp-admin-link",
    )
    workspace = dcc.Link(
        dbc.Button(
            [icon("overview"), "Workspace"],
            color="outline-primary",
            size="sm",
        ),
        href="/dashboard",
        className="msp-workspace-link",
    )
    return [administration, workspace]


def topbar(user: dict) -> html.Header:
    name = user.get("full_name") or user.get("username")
    breadcrumbs = html.Div(
        [
            html.Span("Workspace", className="crumb-workspace"),
            html.Span("Administration", className="crumb-admin"),
            html.Span("/", className="sep"),
            html.Span(id="msp-crumb", className="here"),
        ],
        className="msp-crumbs",
    )
    # Unread-messages badge (next.md B3), polled by callbacks/messages.unread_badge.
    unread_poll = dcc.Interval(id="nav-unread-poll", interval=30_000, n_intervals=0)
    unread_badge = dcc.Link(
        dbc.Badge(
            id="nav-unread-messages",
            color="danger",
            pill=True,
            title="Unread messages",
        ),
        href="/messages",
        className="text-decoration-none",
    )
    user_name = html.Div(
        [name, html.Small(_role_label(user))],
        className="msp-user-name",
    )
    user_area = html.Div(
        [
            unread_poll,
            unread_badge,
            *_area_switch_links(user),
            user_name,
            # every header: the theme switch just before "Log out"
            theme_toggle(),
            _logout_button("logout-button"),
        ],
        className="msp-user",
    )
    return html.Header([breadcrumbs, user_area], className="msp-topbar")


def footer() -> html.Footer:
    return html.Footer(
        [
            html.Span(BRAND),
            html.Span("Powered by atomate2 & jobflow-remote"),
            html.Span("Light and dark themes · switch at the top"),
        ],
        className="msp-footer",
    )


def serve_layout():
    user = auth_session.current_user()
    # Crystal Toolkit state
    viewer_state = html.Div(structure_viewer.stores(), style={"display": "none"})
    if not user:
        return html.Div(
            [
                dcc.Location(id="global-redirect", refresh=True),
                navbar(None),
                html.Div(dash.page_container, className="msp-landing pb-5"),
                viewer_state,
            ]
        )
    return html.Div(
        [
            dcc.Location(id="global-redirect", refresh=True),
            home_header(user),
            html.Div(
                [
                    navbar(user),
                    html.Main(
                        [
                            topbar(user),
                            html.Div(dash.page_container, className="msp-content"),
                            footer(),
                        ],
                        className="msp-main",
                    ),
                ],
                className="msp-shell",
            ),
            viewer_state,
        ],
        id="msp-root",
        className="msp-root",
    )


# --- where am I (the top bar's crumb), from the client-side URL -----------------------


def page_title(path: str | None) -> str:
    """Name of the registered page for ``path`` (path templates match on their fixed
    prefix)."""
    path = (path or "/").rstrip("/") or "/"
    best: tuple[int, str] | None = None
    for page in dash.page_registry.values():
        template = page.get("path_template")
        if template:
            prefix = template.split("<", 1)[0].rstrip("/")
            if path.startswith(prefix + "/") and (
                best is None or len(prefix) > best[0]
            ):
                best = (len(prefix), page.get("name") or "")
        elif (page.get("path") or "").rstrip("/") == path or (
            path == "/" and page.get("path") == "/"
        ):
            return page.get("name") or ""
    return best[1] if best else ""


@callback(Output("msp-crumb", "children"), Input("_pages_location", "pathname"))
def crumb(pathname):
    title = page_title(pathname)
    return "Overview" if title in ("Dashboard", "") else title


# Landing page (``/``) inside a logged-in session: hide sidebar, top bar and footer,
# show the home header. Administration (``/admin...``): the sidebar shows the
# administration menu instead of the workspace menu.
clientside_callback(
    """function (pathname) {
        if (pathname === "/") { return "msp-root is-home"; }
        var path = pathname || "";
        return path === "/admin" || path.indexOf("/admin/") === 0 ? "msp-root is-admin" : "msp-root";
    }""",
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
