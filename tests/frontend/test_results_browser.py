"""Results browser and export (next.md C1)."""

import base64
import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import results_browser as cb
from frontend.pages import results_browser as page

from .conftest import USER, token_pair

ROW = {
    "calculation_id": "calc-1",
    "material": "Si8",
    "elements": ["Si"],
    "program": "vasp",
    "properties": ["band_structure"],
    "status": "completed",
    "is_owner": True,
    "owner": "alice",
    "submitted_at": "2026-11-29T10:00:00+00:00",
    "result_summary": {"energy_per_atom_ev": -5.4251, "band_gap_ev": 0.61234},
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/results"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_layout(logged_in):
    out = _render(page.layout())
    assert "rb-table" in out and "rb-download" in out


def test_search_sends_filters_and_formats_rows(logged_in, fake_api):
    http = fake_api(
        {
            ("GET", "/calculations/search/"): (
                200,
                {"results": [ROW], "count": 1, "page": 1, "page_size": 50},
            )
        },
        cb,
    )
    data, selected, pages, count, alert_ = cb.search(
        1,
        1,
        " Si ",
        "si",
        "VASP",
        "",
        "completed",
        "2026-11-01T00:00:00",
        None,
        "",
        ["1"],
    )
    assert data == [
        {
            "calculation_id": "calc-1",
            "material": "Si8",
            "elements": "Si",
            "program": "VASP",
            "properties": "band structure",
            "status": "completed",
            "energy_per_atom_ev": -5.425,
            "band_gap_ev": 0.612,
            "owner": "you",
            "submitted": "2026-11-29 10:00 UTC",
        }
    ]
    assert selected == [] and pages == 1 and count == "1 calculation" and alert_ is None
    assert http.calls[-1][2]["params"] == {
        "formula": "Si",
        "elements": "si",
        "program": "vasp",
        "status": "completed",
        "from": "2026-11-01",
        "has_results": "1",
        "page": 1,
        "page_size": 50,
    }


def test_export_needs_selection_and_downloads(logged_in, fake_api, monkeypatch):
    headers = {"Content-Disposition": 'attachment; filename="calculations-cif.zip"'}
    http = fake_api(
        {
            ("POST", "/calculations/export/"): (200, b"PK-zip-bytes", headers),
            ("GET", "/calculations/calc-1/export/"): (
                200,
                b"{}",
                {"Content-Disposition": 'attachment; filename="calc-1.json"'},
            ),
        },
        cb,
    )
    monkeypatch.setattr(
        cb,
        "ctx",
        type("Ctx", (), {"triggered_id": {"type": "rb-export", "format": "cif"}})(),
    )
    rows = [{"calculation_id": "calc-1"}, {"calculation_id": "calc-2"}]
    _, alert_ = cb.export([0, 1, 0], rows, [])
    assert "Select at least one" in _render(alert_)
    download, alert_ = cb.export([0, 1, 0], rows, [0, 1])
    assert (
        download["filename"] == "calculations-cif.zip"
        and base64.b64decode(download["content"]) == b"PK-zip-bytes"
    )
    assert http.calls[-1][2]["json"] == {"ids": ["calc-1", "calc-2"], "format": "cif"}

    monkeypatch.setattr(
        cb,
        "ctx",
        type("Ctx", (), {"triggered_id": {"type": "rb-export", "format": "json"}})(),
    )
    download, _ = cb.export([1, 0, 0], rows, [0])
    assert download["filename"] == "calc-1.json" and http.calls[-1][2]["params"] == {
        "as": "json"
    }


def test_export_errors_are_shown(logged_in, fake_api, monkeypatch):
    fake_api(
        {
            ("GET", "/calculations/calc-1/export/"): (
                404,
                {
                    "error": {
                        "code": "not_found",
                        "message": "No structure is available.",
                    }
                },
            )
        },
        cb,
    )
    monkeypatch.setattr(
        cb,
        "ctx",
        type("Ctx", (), {"triggered_id": {"type": "calc-export", "format": "cif"}})(),
    )
    download, alert_ = cb.export_one([0, 1, 0], "calc-1")
    assert download is cb.no_update and "No structure" in _render(alert_)
