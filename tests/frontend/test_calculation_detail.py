import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import calculation as cb
from frontend.components.workflow_graph import (
    PREVIEW_COLORS,
    STATE_COLORS,
    workflow_figure,
)
from frontend.pages import calculation_detail

from .conftest import USER, token_pair
from .test_submission import PLAN

CALC = {
    "calculation_id": "calc-1",
    "status": "running",
    "outcome": None,
    "material": {"name": "Si", "formula": "Si8"},
    "program": "vasp",
    "properties": ["band_structure"],
    "method": "PBE",
    "profile_id": "standard",
    "parameters": {"encut": 520},
    "credits": 6.0,
    "plan": PLAN,
    "workflow_id": "flow-uuid",
    "workflow_version": "v1",
    "slurm_job_ids": ["4242"],
    "submitted_at": None,
    "started_at": None,
    "completed_at": None,
    "synced_at": None,
    "retry_count": 0,
    "completed_properties": [],
    "stages": [
        {
            "key": "relax",
            "label": "Geometry optimization",
            "properties": ["band_structure"],
            "state": "running",
            "jobs": [
                {
                    "name": "relax",
                    "state": "RUNNING",
                    "slurm_job_id": "4242",
                    "worker": "vasp_single",
                }
            ],
        },
        {
            "key": "static",
            "label": "Static SCF",
            "properties": ["band_structure"],
            "state": "queued",
            "jobs": [],
        },
    ],
    "diagnostics": {"errors": [], "failed_stage": None},
    "history": [{"at": None, "event": "queued"}],
    "can_cancel": True,
    "can_retry": False,
    "sync_error": None,
    "submission_error": None,
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/calculations/calc-1"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_workflow_figure_colors_by_state():
    fig = workflow_figure(PLAN, {"relax": "completed", "static": "failed"})
    marker_colors = fig.data[0].marker.color
    assert (
        marker_colors == (STATE_COLORS["completed"], STATE_COLORS["failed"])
        and len(fig.layout.annotations) == 1
    )
    preview = workflow_figure(PLAN)
    # reusable stage highlighted
    assert preview.data[0].marker.color[0] == PREVIEW_COLORS["reusable"]


def test_detail_page_layout(logged_in):
    out = _render(calculation_detail.layout(calculation_id="calc-1"))
    assert "calc-detail-body" in out and '"data": "calc-1"' in out


def test_refresh_renders_detail_and_keeps_polling_while_active(logged_in, fake_api):
    fake_api({("GET", "/calculations/calc-1/"): (200, {"calculation": CALC})}, cb)
    body, disabled = cb.refresh(0, 0, "calc-1")
    out = _render(body)
    assert disabled is False
    for text in (
        "calc-1",
        "4242",
        "flow-uuid",
        "Geometry optimization",
        "calc-cancel",
        "vasp_single",
    ):
        assert text in out
    assert "calc-retry" not in out


def test_refresh_stops_polling_when_terminal(logged_in, fake_api):
    failed = {
        **CALC,
        "status": "failed",
        "outcome": "walltime_exceeded",
        "can_cancel": False,
        "can_retry": True,
        "diagnostics": {"errors": ["DUE TO TIME LIMIT"], "failed_stage": "static"},
    }
    fake_api({("GET", "/calculations/calc-1/"): (200, {"calculation": failed})}, cb)
    body, disabled = cb.refresh(1, 0, "calc-1")
    out = _render(body)
    assert (
        disabled is True
        and "DUE TO TIME LIMIT" in out
        and "calc-retry" in out
        and "calc-cancel" not in out
    )


def test_refresh_not_found(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/calculations/calc-x/"): (
                404,
                {"error": {"code": "not_found", "message": "Calculation not found."}},
            )
        },
        cb,
    )
    body, disabled = cb.refresh(0, 0, "calc-x")
    assert "not found" in _render(body) and disabled is True


def test_cancel_and_retry_actions(logged_in, fake_api, monkeypatch):
    http = fake_api(
        {
            ("POST", "/calculations/calc-1/cancel/"): (
                200,
                {"calculation": {**CALC, "status": "cancelled"}},
            ),
            ("POST", "/calculations/calc-1/retry/"): (
                409,
                {
                    "error": {
                        "code": "action_not_allowed",
                        "message": "Nothing to retry.",
                    }
                },
            ),
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": "calc-cancel"})())
    alert_, version = cb.act(1, None, "calc-1", 0)
    assert "cancelled" in _render(alert_) and version == 1
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": "calc-retry"})())
    alert_, version = cb.act(None, 1, "calc-1", 1)
    assert "Nothing to retry" in _render(alert_) and version == 2
    assert [c[0] for c in http.calls] == ["POST", "POST"]


# --- sharing with experts (next.md B1) ------------------------------------------------


def test_share_card_hidden_for_non_owners(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/calculations/calc-1/share/"): (
                404,
                {"error": {"code": "not_found", "message": "Calculation not found."}},
            )
        },
        cb,
    )
    _, style = cb.load_shares("calc-1")
    assert style == {"display": "none"}


def test_share_and_unshare(logged_in, fake_api, monkeypatch):
    erin = {"id": "u2", "username": "erin", "full_name": "Erin Expert"}
    http = fake_api(
        {
            ("GET", "/calculations/calc-1/share/"): (200, {"shared_with": []}),
            ("POST", "/calculations/calc-1/share/"): (200, {"shared_with": [erin]}),
            ("DELETE", "/calculations/calc-1/share/"): (200, {"shared_with": []}),
        },
        cb,
    )
    listing, style = cb.load_shares("calc-1")
    assert style == {} and "Not shared" in _render(listing)
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": "share-add"})())
    listing, alert_, value = cb.change_shares(1, [], " erin ", "calc-1")
    assert (
        "Erin Expert" in _render(listing)
        and "Shared with erin" in _render(alert_)
        and value == ""
    )
    assert http.calls[-1][2]["json"] == {"usernames": ["erin"]}
    monkeypatch.setattr(
        cb,
        "ctx",
        type(
            "Ctx", (), {"triggered_id": {"type": "share-remove", "username": "erin"}}
        )(),
    )
    listing, _, _ = cb.change_shares(1, [1], None, "calc-1")
    assert "Not shared" in _render(listing) and http.calls[-1][0] == "DELETE"


def test_detail_shows_approval_state():
    from frontend.components.calculation_detail import detail_view

    pending = {
        **CALC,
        "status": "pending_approval",
        "can_cancel": True,
        "approval": {"decision": None},
    }
    assert "Waiting for an administrator" in _render(detail_view(pending))
    rejected = {
        **CALC,
        "status": "rejected",
        "can_cancel": False,
        "approval": {"decision": "rejected", "reason": "Use a smaller cell."},
    }
    assert "Use a smaller cell." in _render(detail_view(rejected))
