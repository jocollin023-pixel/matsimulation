"""Navigation from the backend's service registry (next.md A2)."""

import json

import plotly

from frontend import services
from frontend import session as auth_session
from frontend.layouts.shell import navbar

from .conftest import USER, token_pair

SERVICES = {
    "services": [
        {
            "id": "calculations",
            "name": "Calculations",
            "nav": [
                {"label": "Dashboard", "path": "/dashboard", "order": 10},
                {"label": "Submit calculation", "path": "/submit", "order": 20},
            ],
        },
        {
            "id": "tools",
            "name": "Tools",
            "nav": [{"label": "Tools", "path": "/tools", "order": 50}],
        },
    ]
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def test_nav_from_services_sorts_and_dedupes():
    duplicate = {
        "id": "dup",
        "nav": [{"label": "Again", "path": "/dashboard", "order": 1}],
    }
    services_list = [*SERVICES["services"], duplicate]
    paths = [e["path"] for e in services.nav_from_services(services_list)]
    assert paths == ["/dashboard", "/submit", "/tools"]


def test_nav_is_fetched_once_and_cached(app, fake_api):
    http = fake_api({("GET", "/services/"): (200, SERVICES)}, services)
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        first = services.nav_entries()
        second = services.nav_entries()
        assert first == second and [e["path"] for e in first] == [
            "/dashboard",
            "/submit",
            "/tools",
        ]
        assert len([c for c in http.calls if c[1].endswith("/services/")]) == 1
        assert "/tools" in _render(navbar(USER))


def test_nav_falls_back_when_backend_is_down(app, fake_api):
    fake_api(
        {("GET", "/services/"): (503, {"error": {"code": "down", "message": "down"}})},
        services,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        assert services.nav_entries() == services.FALLBACK_NAV
        # not cached: retried on the next page load
        assert auth_session.current_nav() is None


# --- an administrator's role change reaches a logged-in user without a new login ------


def test_role_change_applies_without_logging_in_again(app, fake_api, monkeypatch):
    import time

    expert = {**USER, "role": "expert"}
    http = fake_api({("GET", "/auth/me/"): (200, {"user": expert})}, services)
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        auth_session.set_nav(
            [{"label": "Dashboard", "path": "/dashboard", "order": 10}]
        )
        services.refresh_user()
        assert http.calls == []  # just logged in: nothing to check yet
        monkeypatch.setattr(time, "time", lambda: 1e12)  # a minute later (and more)
        services.refresh_user()
        assert auth_session.current_user()["role"] == "expert"
        assert auth_session.current_nav() is None  # rebuilt with the expert's entries
        services.refresh_user()
        assert len(http.calls) == 1  # at most once a minute


def test_a_new_service_appears_without_logging_in_again(app, fake_api, monkeypatch):
    import time

    fake_api(
        {
            ("GET", "/auth/me/"): (200, {"user": USER}),
            ("GET", "/services/"): (
                200,
                {
                    "services": [
                        {
                            "id": "calculations",
                            "nav": [
                                {
                                    "label": "Dashboard",
                                    "path": "/dashboard",
                                    "order": 10,
                                },
                                {"label": "Projects", "path": "/projects", "order": 15},
                            ],
                        }
                    ]
                },
            ),
        },
        services,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        # cached at login
        auth_session.set_nav(
            [{"label": "Dashboard", "path": "/dashboard", "order": 10}]
        )
        monkeypatch.setattr(time, "time", lambda: 1e12)  # a minute later
        services.refresh_user()  # same role
        assert [e["path"] for e in services.nav_entries()] == [
            "/dashboard",
            "/projects",
        ]


def test_a_disabled_account_ends_the_session(app, fake_api, monkeypatch):
    import time

    disabled = (401, {"error": {"code": "account_disabled", "message": "Disabled."}})
    fake_api(
        {("GET", "/auth/me/"): disabled, ("POST", "/auth/refresh/"): disabled}, services
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        monkeypatch.setattr(time, "time", lambda: 1e12)
        services.refresh_user()
        assert not auth_session.is_logged_in()


def test_unreachable_backend_keeps_the_session(app, fake_api, monkeypatch):
    import time

    fake_api(
        {
            ("GET", "/auth/me/"): (
                503,
                {"error": {"code": "unavailable", "message": "Down."}},
            )
        },
        services,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        monkeypatch.setattr(time, "time", lambda: 1e12)
        services.refresh_user()
        assert auth_session.current_user()["role"] == "user"
