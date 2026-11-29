"""Navigation from the backend's service registry (next.md A2)."""

import json

import plotly

from frontend import services
from frontend import session as auth_session
from frontend.layouts.shell import navbar

from .conftest import USER, token_pair

SERVICES = {"services": [
    {"id": "calculations", "name": "Calculations", "nav": [
        {"label": "Dashboard", "path": "/dashboard", "order": 10},
        {"label": "Submit calculation", "path": "/submit", "order": 20}]},
    {"id": "tools", "name": "Tools", "nav": [{"label": "Tools", "path": "/tools", "order": 50}]},
]}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def test_nav_from_services_sorts_and_dedupes():
    services_list = SERVICES["services"] + [{"id": "dup", "nav": [{"label": "Again", "path": "/dashboard", "order": 1}]}]
    paths = [e["path"] for e in services.nav_from_services(services_list)]
    assert paths == ["/dashboard", "/submit", "/tools"]


def test_nav_is_fetched_once_and_cached(app, fake_api):
    http = fake_api({("GET", "/services/"): (200, SERVICES)}, services)
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        first = services.nav_entries()
        second = services.nav_entries()
        assert first == second and [e["path"] for e in first] == ["/dashboard", "/submit", "/tools"]
        assert len([c for c in http.calls if c[1].endswith("/services/")]) == 1
        assert "/tools" in _render(navbar(USER))


def test_nav_falls_back_when_backend_is_down(app, fake_api):
    fake_api({("GET", "/services/"): (503, {"error": {"code": "down", "message": "down"}})}, services)
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        assert services.nav_entries() == services.FALLBACK_NAV
        assert auth_session.current_nav() is None  # not cached: retried on the next page load
