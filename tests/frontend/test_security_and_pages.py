import json
import re
from pathlib import Path

import plotly

from frontend import session as auth_session
from frontend.api_client import client as client_module
from frontend.layouts.shell import serve_layout
from frontend.pages import account, auth_pages, dashboard, landing
from frontend.security import CSRF_COOKIE, CSRF_HEADER

from .conftest import USER, FakeHttp, iso_in, token_pair


def _login(client):
    pair = token_pair()
    with client.session_transaction() as sess:
        sess.update(
            {
                "access": pair["access"],
                "access_expires_at": pair["access_expires_at"],
                "refresh": pair["refresh"],
                "refresh_expires_at": pair["refresh_expires_at"],
                "user": {
                    "id": "1",
                    "username": "alice",
                    "full_name": "Alice",
                    "role": "user",
                },
            }
        )


def _csrf(client):
    client.get("/login")
    cookie = client.get_cookie(CSRF_COOKIE)
    assert cookie is not None
    return cookie.value


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


# --- server-side guards ---------------------------------------------------------


def test_login_page_public_and_sets_csrf_cookie(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert client.get_cookie(CSRF_COOKIE) is not None
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Content-Security-Policy"] == "frame-ancestors 'none'"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_session_cookie_is_httponly(client):
    _login(client)
    resp = client.get("/")
    cookie_headers = [
        h for h in resp.headers.getlist("Set-Cookie") if h.startswith("mp_session=")
    ]
    assert cookie_headers and all("HttpOnly" in h for h in cookie_headers)


def test_pages_require_login(client):
    for path in ("/account", "/submit", "/jobs", "/dashboard"):
        resp = client.get(path)
        assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")
    assert client.get("/").status_code == 200  # the public landing page
    _login(client)
    assert client.get("/account").status_code == 200
    assert client.get("/dashboard").status_code == 200
    # the landing page stays the first page when logged in
    assert client.get("/").status_code == 200


def test_removed_email_pages_are_not_public(client):
    for path in ("/forgot-password", "/reset-password", "/verify-email"):
        resp = client.get(path)
        assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")


def test_framework_routes_stay_reachable(client):
    assert client.get("/_dash-layout").status_code == 200
    assert client.get("/healthz").json == {"status": "ok"}


def test_post_without_csrf_token_rejected(client):
    _csrf(client)
    assert client.post("/_dash-update-component", json={}).status_code == 403


def test_post_with_wrong_csrf_token_rejected(client):
    _csrf(client)
    resp = client.post(
        "/_dash-update-component", json={}, headers={CSRF_HEADER: "forged"}
    )
    assert resp.status_code == 403


def test_post_from_foreign_origin_rejected(client):
    token = _csrf(client)
    resp = client.post(
        "/_dash-update-component",
        json={},
        headers={CSRF_HEADER: token, "Origin": "https://evil.example"},
    )
    assert resp.status_code == 403


def test_post_with_valid_csrf_passes_guard(client):
    token = _csrf(client)
    resp = client.post(
        "/_dash-update-component",
        json={},
        headers={CSRF_HEADER: token, "Origin": "http://localhost"},
    )
    # reaches Dash (which rejects the empty payload itself)
    assert resp.status_code != 403


# --- session -------------------------------------------------------------------


def test_session_lifetime_follows_refresh_token(app):
    with app.server.test_request_context("/"):
        auth_session.login_session(
            token_pair(access_in=-60), {**USER, "password_hash": "never-stored"}
        )
        assert auth_session.is_logged_in()  # access expired, refresh still valid
        assert auth_session.access_token_expiring()
        assert set(auth_session.current_user()) == {
            "id",
            "username",
            "full_name",
            "role",
        }
        auth_session.login_session(token_pair(refresh_in=-1), USER)
        assert not auth_session.is_logged_in()
        assert (
            auth_session.current_token() is None and auth_session.current_user() is None
        )


def test_session_client_refreshes_proactively(app, monkeypatch):
    new = token_pair(access="fresh", refresh="ref2")
    http = FakeHttp({("POST", "/auth/refresh/"): (200, new)})
    real_init = client_module.ApiClient.__init__
    monkeypatch.setattr(
        client_module.ApiClient,
        "__init__",
        lambda self, *a, **k: real_init(self, *a, **{**k, "http": http}),
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(access="stale", access_in=10), USER)
        c = client_module.session_client()
        assert c.token == "fresh"
        assert auth_session.current_token() == "fresh"
        assert auth_session.current_refresh_token() == "ref2"


# --- layouts -----------------------------------------------------------------------


def test_navbar_reflects_login_state(app):
    with app.server.test_request_context("/"):
        assert "Log in" in _render(serve_layout())
        auth_session.login_session(token_pair(), USER)
        rendered = _render(serve_layout())
        assert "logout-button" in rendered and "Alice" in rendered
        # home header for ``/``
        assert "msp-root" in rendered and "theme-toggle-home" in rendered
        assert "logout-button-home" in rendered


def test_landing_layout_for_visitors_and_members(app):
    with app.server.test_request_context("/"):
        visitor = _render(landing.layout())
        assert (
            "to material insight." in visitor
            and "/register" in visitor
            and "/dashboard" not in visitor
        )
        auth_session.login_session(token_pair(), USER)
        member = _render(landing.layout())
        assert (
            "to material insight." in member
            and "/dashboard" in member
            and "/register" not in member
        )


def test_landing_pictures_exist(app):
    assets = Path(landing.__file__).resolve().parents[1] / "assets"
    with app.server.test_request_context("/"):
        rendered = _render(landing.layout())
    images = set(re.findall(r'"(/assets/figures/[^"]+\.jpg)"', rendered))
    assert (
        "/assets/figures/landing/hpc.jpg" in images
        and "/assets/figures/categories/defects.jpg" in images
    )
    assert "What you can calculate" in rendered and "Image: HPCwire" in rendered
    for src in images:
        assert (assets / src.removeprefix("/assets/")).is_file(), src


def test_dashboard_layout(app):
    with app.server.test_request_context("/dashboard"):
        auth_session.login_session(token_pair(), USER)
        rendered = _render(dashboard.layout())
        for component_id in (
            "stat-total",
            "calc-table",
            "calc-pagination",
            "dashboard-refresh",
            "dash-compute",
        ):
            assert component_id in rendered


def test_auth_page_layouts(app):
    with app.server.test_request_context("/"):
        login = _render(auth_pages.login_layout())
        assert "login-username" in login and "email" not in login.lower()
        register = _render(auth_pages.register_layout())
        for component_id in (
            "register-username",
            "register-company",
            "register-position",
            "register-submit",
        ):
            assert component_id in register
        assert "email" not in register.lower()


def test_account_layout_shows_profile_fields(app, fake_api):
    user = {**USER, "status": "active", "created_at": None, "last_login_at": None}
    fake_api({("GET", "/auth/me/"): (200, {"user": user})}, account)
    with app.server.test_request_context("/account"):
        auth_session.login_session(token_pair(), user)
        rendered = _render(account.layout())
        assert (
            "profile-company" in rendered
            and "Acme" in rendered
            and "Researcher" in rendered
        )
        assert "email" not in rendered.lower()


def test_account_layout_handles_expired_session(app, fake_api):
    fake_api(
        {
            ("GET", "/auth/me/"): (401, {"error": {"code": "x", "message": "expired"}}),
            ("POST", "/auth/refresh/"): (
                401,
                {"error": {"code": "invalid_refresh_token", "message": "x"}},
            ),
        },
        account,
    )
    with app.server.test_request_context("/account"):
        auth_session.login_session(token_pair(), USER)
        assert "Log in again" in _render(account.layout())
        assert auth_session.current_token() is None


def test_layout_includes_crystal_toolkit_stores(app):
    from frontend.components import structure_viewer

    with app.server.test_request_context("/"):
        ids = {getattr(c, "id", None) for c in _walk(serve_layout())}
    assert structure_viewer.data_id() in ids


def _walk(component):
    yield component
    children = getattr(component, "children", None)
    for child in children if isinstance(children, (list, tuple)) else [children]:
        if child is not None and hasattr(child, "to_plotly_json"):
            yield from _walk(child)


def test_registered_pages(app):
    import dash

    paths = {p["path"] for p in dash.page_registry.values()}
    assert {
        "/",
        "/dashboard",
        "/login",
        "/register",
        "/account",
        "/submit",
        "/cluster",
    } <= paths
    assert "/dev/scene-check" not in paths
    assert not paths & {"/forgot-password", "/reset-password", "/verify-email"}


def test_iso_helper_sanity():
    assert iso_in(10) > iso_in(-10)


# --- design system (light/dark theme, shell) ------------------------------------------


def test_shell_has_sidebar_theme_toggle_and_crumb(app):
    from frontend.layouts.shell import page_title

    with app.server.test_request_context("/"):
        public = _render(serve_layout())
        assert (
            "theme-toggle" in public
            and "/assets/logo.svg" in public
            and "Get started" in public
        )
        auth_session.login_session(token_pair(), USER)
        shell = _render(serve_layout())
        assert (
            "msp-sidebar" in shell and "theme-toggle" in shell and "msp-crumb" in shell
        )
        assert "ico-bolt" in shell or "ico-plus" in shell
        # in both logged-in headers the theme switch sits right before the "Log out"
        # button
        for toggle, logout in (
            ("theme-toggle", "logout-button"),
            ("theme-toggle-home", "logout-button-home"),
        ):
            ids = re.findall(r'"id": "([^"]+)"', shell)
            assert ids.index(logout) == ids.index(toggle) + 1, (toggle, ids)
    assert page_title("/jobs") == "My jobs"
    assert page_title("/jobs/calc-1") == "Job"
    assert page_title("/admin/users/u1") == "User"


def test_theme_assets_are_served(client):
    for asset in ("/assets/01-theme.js", "/assets/logo.svg", "/assets/10-app.css"):
        assert client.get(asset).status_code == 200, asset
    css = client.get("/assets/10-app.css").get_data(as_text=True)
    assert '[data-bs-theme="dark"]' in css and "--msp-accent" in css


def test_dashboard_compute_panel(app, fake_api):
    from frontend.callbacks import dashboard as dash_cb

    fake_api(
        {
            ("GET", "/cluster/summary/"): (
                200,
                {
                    "nodes_total": 8,
                    "cpus": {"allocated": 64, "total": 128},
                    "cpu_load": {"load": 40.5, "cpus": 128, "percent": 31.6},
                    "memory": {"total_mb": 262144, "used_mb": 65536, "percent": 25.0},
                    "queue": {"running": 3, "pending": 2},
                },
            )
        },
        dash_cb,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        body, state = dash_cb.compute_panel(0)
        rendered = _render(body)
        assert "64 / 128" in rendered and "Online" in _render(state)
        assert "40.5 on 128 cores" in rendered
        assert "64.0 / 256.0 GB" in rendered


def test_dashboard_compute_panel_without_usage_figures(app, fake_api):
    """An older cached summary (no cpu_load / memory) still renders."""
    from frontend.callbacks import dashboard as dash_cb

    fake_api(
        {
            ("GET", "/cluster/summary/"): (
                200,
                {"nodes_total": 1, "cpus": {"allocated": 0, "total": 8}},
            )
        },
        dash_cb,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        body, _ = dash_cb.compute_panel(0)
        assert "RAM in use" in _render(body) and "0 / 8" in _render(body)


def test_site_needs_no_internet(client):
    """Offline operation: every stylesheet/font is served by the app, nothing points
    to a CDN."""
    import re
    from pathlib import Path

    assets = Path(__file__).resolve().parents[2] / "frontend" / "assets"
    for css in assets.glob("*.css"):
        text = css.read_text(encoding="utf-8")
        urls = re.findall(r"url\(\s*['\"]?([^'\")]+)", text)
        remote = [u for u in urls if u.startswith(("http:", "https:", "//"))]
        assert not remote, (css.name, remote)
        for u in urls:
            if not u.startswith("data:"):
                assert (css.parent / u).is_file(), (css.name, u)
    for font in (
        "Inter-Variable.ttf",
        "InstrumentSerif-Regular.ttf",
        "JetBrainsMono-Variable.ttf",
    ):
        assert client.get(f"/assets/fonts/{font}").status_code == 200
    page = client.get("/").get_data(as_text=True)
    assert not re.search(
        r"""(src|href)=["']https?://""", page
    ), "the page references a remote resource"
