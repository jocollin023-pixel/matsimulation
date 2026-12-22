import json

import plotly
from dash import no_update

from frontend import session as auth_session
from frontend.callbacks import account as account_cb
from frontend.callbacks import auth as auth_cb
from frontend.callbacks import dashboard as dash_cb

from .conftest import USER, token_pair


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def test_login_success_stores_jwt_pair_and_redirects(app, fake_api):
    http = fake_api(
        {
            ("POST", "/auth/login/"): (
                200,
                {**token_pair(access="A", refresh="R"), "user": USER},
            )
        },
        auth_cb,
    )
    with app.server.test_request_context("/"):
        alert, href = auth_cb.login(1, 0, " alice ", "pw")
        assert alert is None and href == "/"
        assert auth_session.current_token() == "A"
        assert auth_session.current_refresh_token() == "R"
        assert auth_session.current_user()["username"] == "alice"
    assert http.calls[0][2]["json"] == {"username": "alice", "password": "pw"}


def test_login_failure_shows_message(app, fake_api):
    fake_api(
        {
            ("POST", "/auth/login/"): (
                401,
                {
                    "error": {
                        "code": "invalid_credentials",
                        "message": "Invalid username or password.",
                    }
                },
            )
        },
        auth_cb,
    )
    with app.server.test_request_context("/"):
        alert, href = auth_cb.login(1, 0, "alice", "bad")
        assert href is no_update
        assert "Invalid username or password." in _render(alert)
        assert auth_session.current_token() is None


def test_login_requires_fields(app):
    with app.server.test_request_context("/"):
        alert, href = auth_cb.login(1, 0, "", "")
        assert href is no_update and "Enter your username" in _render(alert)


def test_logout_clears_session_even_if_api_fails(app, fake_api):
    fake_api({("POST", "/auth/logout/"): (500, {})}, auth_cb)
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        assert auth_cb.logout(1) == "/login"
        assert auth_session.current_token() is None
        # the landing page header's button
        auth_session.login_session(token_pair(), USER)
        assert (
            auth_cb.logout(None, 1) == "/login" and auth_session.current_token() is None
        )


def test_register_password_mismatch_never_calls_api(app, fake_api):
    http = fake_api({}, auth_cb)
    with app.server.test_request_context("/"):
        assert "do not match" in _render(
            auth_cb.register(1, "A", "alice", "", "", "pw1", "pw2")
        )
    assert http.calls == []


def test_register_sends_profile_fields(app, fake_api):
    http = fake_api({("POST", "/auth/register/"): (201, {"user": USER})}, auth_cb)
    with app.server.test_request_context("/"):
        out = auth_cb.register(1, " Alice ", " alice ", " Acme ", None, "pw", "pw")
    assert "Account created" in _render(out)
    assert http.calls[0][2]["json"] == {
        "username": "alice",
        "password": "pw",
        "full_name": "Alice",
        "company": "Acme",
        "position": "",
    }


def test_register_shows_validation_errors(app, fake_api):
    body = {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"username": ["3-32 characters"]},
        }
    }
    fake_api({("POST", "/auth/register/"): (400, body)}, auth_cb)
    with app.server.test_request_context("/"):
        assert "3-32 characters" in _render(
            auth_cb.register(1, "A", "a", "", "", "pw", "pw")
        )


def test_dashboard_summary_callback(app, fake_api):
    summary = {
        "counts": {
            "total": 3,
            "running": 1,
            "queued": 1,
            "completed": 1,
            "failed": 0,
            "pending": 2,
        },
        "credits": {"enabled": False, "available": None},
        "recent_activity": [
            {"calculation_id": "calc-1", "material": "Si", "status": "running"}
        ],
        "recent_results": [],
        "notifications": [],
        "unread_notifications": 0,
    }
    fake_api({("GET", "/dashboard/summary/"): (200, summary)}, dash_cb)
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        out = dash_cb.refresh_summary(0)
    # total, running, queued, completed, failed, pending
    assert out[:6] == (
        "3",
        "1",
        "1",
        "1",
        "0",
        "2",
    )
    assert out[6] == "—"  # credits disabled
    assert "calc-1" in _render(out[7])
    assert out[-1] is None


def test_dashboard_expired_session(app, fake_api):
    fake_api(
        {
            ("GET", "/dashboard/summary/"): (
                401,
                {"error": {"code": "x", "message": "expired"}},
            ),
            ("POST", "/auth/refresh/"): (
                401,
                {"error": {"code": "invalid_refresh_token", "message": "x"}},
            ),
        },
        dash_cb,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        out = dash_cb.refresh_summary(0)
        assert "Log in again" in _render(out[-1])
        assert auth_session.current_token() is None


def test_calculation_table_callback(app, fake_api):
    rows = [
        {
            "calculation_id": f"calc-{i}",
            "material": "Si",
            "program": "vasp",
            "properties": ["band_structure"],
            "method": "PBE",
            "status": "completed",
            "submitted_at": None,
            "completed_at": None,
            "credits": 5,
        }
        for i in range(3)
    ]
    http = fake_api(
        {("GET", "/calculations/"): (200, {"results": rows, "count": 45})}, dash_cb
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        table, max_page, count = dash_cb.refresh_table(" Si ", "completed", 2, 0)
    assert max_page == 3 and count == "45 calculations"
    assert "calc-2" in _render(table) and "band structure" in _render(table).lower()
    assert http.calls[0][2]["params"] == {
        "page": 2,
        "page_size": 20,
        "search": "Si",
        "status": "completed",
    }


def test_profile_and_password_callbacks(app, fake_api):
    updated = {**USER, "full_name": "Alice B.", "company": "New Co", "position": "Lead"}
    http = fake_api(
        {
            ("PATCH", "/auth/me/"): (200, {"user": updated}),
            ("POST", "/auth/change-password/"): (200, {"detail": "Password changed."}),
        },
        account_cb,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        assert "Profile saved" in _render(
            account_cb.save_profile(1, "Alice B.", " New Co ", "Lead")
        )
        assert auth_session.current_user()["full_name"] == "Alice B."
        assert "cannot be empty" in _render(account_cb.save_profile(1, "  ", "", ""))
        assert "do not match" in _render(
            account_cb.change_password(1, "old", "new1", "new2")
        )
        assert "Password changed" in _render(
            account_cb.change_password(1, "old", "new", "new")
        )
    assert http.calls[0][2]["json"] == {
        "full_name": "Alice B.",
        "company": "New Co",
        "position": "Lead",
    }
