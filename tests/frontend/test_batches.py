"""Batch calculations UI (next.md C3)."""

import base64
import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import admin as admin_cb
from frontend.callbacks import batches as cb
from frontend.pages import batches as pages

from .conftest import USER, token_pair

SI = {"material_id": "mat-si", "name": "Si", "formula": "Si2", "n_sites": 2}
FE = {"material_id": "mat-fe", "name": "Fe", "formula": "Fe2", "n_sites": 2}
PAYLOAD = {
    "material_id": "mat-si",
    "program_id": "vasp",
    "properties": ["static"],
    "method_id": "pbe",
    "profile_id": "standard",
    "parameters": {},
}
BATCH = {
    "batch_id": "batch-1",
    "name": "Batch of 2",
    "count": 2,
    "done": 1,
    "status": "active",
    "counts": {"completed": 1, "queued": 1},
    "created_at": None,
    "config": {"program_id": "vasp", "properties": ["static"]},
    "children": [
        {"calculation_id": "calc-a", "status": "completed", "material": "Si2"},
        {
            "calculation_id": "calc-b",
            "status": "queued",
            "material": "Fe2",
            "can_cancel": True,
        },
    ],
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def data_url(text: str) -> str:
    return "data:text/plain;base64," + base64.b64encode(text.encode()).decode()


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/submit"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_split_uploads_separates_zip():
    files, zip_data, errors = cb.split_uploads(
        [data_url("cif text"), "data:application/zip;base64,UEsDBA=="],
        ["si.cif", "more.zip"],
    )
    assert (
        files == [{"filename": "si.cif", "content": "cif text"}]
        and zip_data == "UEsDBA=="
        and errors == []
    )


def test_add_to_batch_collects_materials(logged_in, fake_api):
    results = [
        {"label": "si.cif", "ok": True, "duplicate": False, "material": SI},
        {"label": "bad.cif", "ok": False, "error": "Not a CIF."},
        {"label": "mp-1", "ok": True, "duplicate": False, "material": FE},
    ]
    http = fake_api(
        {
            ("POST", "/materials/bulk/"): (200, {"results": results, "added": 2}),
            ("GET", "/materials/"): (200, {"results": [SI, FE]}),
        },
        cb,
    )
    assert "Choose structure files" in _render(
        cb.add_to_batch(1, None, None, "", [])[1]
    )
    data, view, options, value = cb.add_to_batch(
        1, [data_url("x")], ["si.cif"], "mp-1, ", []
    )
    assert [d["material_id"] for d in data] == [
        "mat-si",
        "mat-fe",
    ] and value == "mat-si"
    assert (
        "Not a CIF." in _render(view)
        and "2 structure(s)" in _render(view)
        and len(options) == 2
    )
    assert http.calls[0][2]["json"] == {
        "files": [{"filename": "si.cif", "content": "x"}],
        "db_ids": ["mp-1"],
    }


def test_batch_button_needs_structures_and_preview():
    assert cb.batch_button([], PAYLOAD) == (True, "Submit as a batch")
    assert cb.batch_button([{"material_id": "a"}], None)[0] is True
    assert cb.batch_button([{"material_id": "a"}, {"material_id": "b"}], PAYLOAD) == (
        False,
        "Submit as a batch (2 structures)",
    )


def test_submit_batch_validates_then_submits(logged_in, fake_api):
    structures = [{"material_id": "mat-si"}, {"material_id": "mat-fe"}]
    report = {"valid": True, "items": []}
    http = fake_api(
        {
            ("POST", "/calculations/batches/validate/"): (200, report),
            ("POST", "/calculations/batches/"): (
                201,
                {"batch": BATCH, "created": True},
            ),
        },
        cb,
    )
    href, alert_ = cb.submit_batch(1, PAYLOAD, structures, "key-12345678")
    assert href == "/batches/batch-1" and alert_ is None
    validate_call, submit_call = http.calls
    assert "material_id" not in validate_call[2]["json"]["config"]
    assert submit_call[2]["json"]["material_ids"] == ["mat-si", "mat-fe"]
    assert submit_call[2]["headers"]["Idempotency-Key"] == "key-12345678"


def test_submit_batch_shows_invalid_structures(logged_in, fake_api):
    report = {
        "valid": False,
        "items": [
            {
                "material_id": "mat-fe",
                "name": "Fe",
                "valid": False,
                "errors": ["properties: not supported"],
            }
        ],
    }
    fake_api({("POST", "/calculations/batches/validate/"): (200, report)}, cb)
    href, alert_ = cb.submit_batch(
        1, PAYLOAD, [{"material_id": "mat-fe"}], "key-12345678"
    )
    assert href is cb.no_update and "Fe: properties: not supported" in _render(alert_)


def test_batch_pages(logged_in, fake_api, monkeypatch):
    fake_api(
        {
            ("GET", "/calculations/batches/"): (200, {"results": [BATCH], "count": 1}),
            ("GET", "/calculations/batches/batch-1/"): (200, {"batch": BATCH}),
            ("POST", "/calculations/batches/batch-1/cancel/"): (
                200,
                {"done": ["calc-b"], "errors": []},
            ),
        },
        cb,
    )
    assert "batches-body" in _render(pages.list_layout()) and "batch-header" in _render(
        pages.detail_layout("b")
    )
    assert "/batches/batch-1" in _render(cb.load_batches(0))
    header, body, stop = cb.load_batch(0, 0, "batch-1")
    assert (
        "Cancel all" in _render(header) and "calc-b" in _render(body) and stop is False
    )
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": "batch-cancel"})())
    alert_, version = cb.batch_action(1, None, "batch-1", 0)
    assert "1 calculation(s) cancelled" in _render(alert_) and version == 1


def test_admin_approvals_show_batches(logged_in, fake_api, monkeypatch):
    pending = {
        "results": [],
        "count": 1,
        "batches": [
            {
                "kind": "batch",
                "batch_id": "batch-1",
                "name": "Screen",
                "count": 5,
                "owner": "ursula",
                "program": "vasp",
                "properties": ["static"],
                "submitted_at": None,
                "estimate": {"total_core_hours": 50},
            }
        ],
    }
    fake_api(
        {
            ("GET", "/admin/approvals/"): (200, pending),
            ("POST", "/admin/approvals/batches/batch-1/approve/"): (
                200,
                {"statuses": {"a": "queued"}},
            ),
        },
        admin_cb,
    )
    auth_session.login_session(token_pair(), {**USER, "role": "admin"})
    out = _render(admin_cb.load_approvals(0, 0))
    assert "batch-1" in out and "5 structures" in out and "approve-batch" in out
    monkeypatch.setattr(
        admin_cb,
        "ctx",
        type(
            "Ctx",
            (),
            {
                "triggered_id": {
                    "type": "admin-approval",
                    "action": "approve-batch",
                    "id": "batch-1",
                }
            },
        )(),
    )
    alert_, version = admin_cb.decide_approval([1, 0], None, 0)
    assert "Batch batch-1 approved (1 calculations)" in _render(alert_) and version == 1
