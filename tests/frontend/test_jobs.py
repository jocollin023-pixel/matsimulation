"""My jobs page and readable errors (next.md C2)."""

import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import jobs as cb
from frontend.components.calculation_detail import error_alert
from frontend.pages import jobs as page

from .conftest import USER, token_pair

ROWS = [
    {
        "calculation_id": "calc-f",
        "material": "Si",
        "program": "vasp",
        "properties": ["static"],
        "status": "failed",
        "error_title": "Out of walltime",
        "can_cancel": False,
        "can_retry": True,
    },
    {
        "calculation_id": "calc-r",
        "material": "GaAs",
        "program": "vasp",
        "properties": ["static"],
        "status": "running",
        "can_cancel": True,
        "can_retry": False,
    },
]


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/jobs"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_layout(logged_in):
    assert "jobs-table" in _render(page.layout())


def test_table_shows_actions_and_error_titles(logged_in, fake_api):
    http = fake_api(
        {
            ("GET", "/calculations/"): (
                200,
                {"results": ROWS, "count": 30, "page": 1, "page_size": 25},
            )
        },
        cb,
    )
    table, pages, count = cb.refresh_jobs("failed", " si ", 1, 0, 0)
    out = _render(table)
    assert "Out of walltime" in out and '"job-retry"' in out and '"job-cancel"' in out
    assert pages == 2 and count == "30 calculations"
    assert http.calls[-1][2]["params"] == {
        "page": 1,
        "page_size": 25,
        "search": "si",
        "status": "failed",
    }


def test_inline_retry_and_cancel(logged_in, fake_api, monkeypatch):
    http = fake_api(
        {
            ("POST", "/calculations/calc-f/retry/"): (
                200,
                {"calculation": {"status": "queued"}},
            ),
            ("POST", "/calculations/calc-r/cancel/"): (
                409,
                {"error": {"code": "action_not_allowed", "message": "Too late."}},
            ),
        },
        cb,
    )

    def fake_ctx(kind, calc_id, value):
        return type(
            "Ctx",
            (),
            {
                "triggered_id": {"type": kind, "id": calc_id},
                "triggered": [{"prop_id": "x.n_clicks", "value": value}],
            },
        )()

    monkeypatch.setattr(cb, "ctx", fake_ctx("job-retry", "calc-f", 1))
    alert_, version = cb.job_action([None], [1], 0)
    assert "resubmitted" in _render(alert_) and version == 1
    monkeypatch.setattr(cb, "ctx", fake_ctx("job-cancel", "calc-r", 1))
    alert_, version = cb.job_action([1], [0], 1)
    assert "Too late." in _render(alert_) and version == 2
    # a re-rendered row fires the callback without a click: nothing may happen to it
    monkeypatch.setattr(cb, "ctx", fake_ctx("job-cancel", "calc-f", None))
    assert cb.job_action([1, None], [0, 0], 2) == (cb.no_update, cb.no_update)
    assert [c[0] for c in http.calls] == ["POST", "POST"]


def test_error_alert_has_hint_and_raw_log():
    out = _render(
        error_alert(
            {
                "title": "Out of walltime",
                "hint": "Use a cheaper profile.",
                "raw": "TIME LIMIT",
                "failed_stage": "static",
            }
        )
    )
    assert (
        "Out of walltime" in out
        and "Use a cheaper profile." in out
        and "TIME LIMIT" in out
    )
    assert error_alert(None) is None
