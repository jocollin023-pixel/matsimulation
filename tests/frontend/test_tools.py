"""Tools page (next.md E)."""

import base64
import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import tools as cb
from frontend.pages import tools as page

from .conftest import USER, token_pair

SI = {"@class": "Structure", "lattice": {}, "sites": []}
SUMMARY = {"formula": "Si8", "n_sites": 8, "spacegroup": {"symbol": "Fd-3m"}}
DOS = {
    "energies_ev": [-1, 0, 1],
    "total": {"up": [0, 1, 0]},
    "elements": {},
    "orbitals": {},
    "efermi_ev": 0.0,
    "zero_energy_ev": 0.0,
    "energy_reference": "Fermi level",
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/tools"):
        auth_session.login_session(token_pair(), USER)
        yield


def set_trigger(monkeypatch, trigger):
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": trigger})())


def test_layout(logged_in):
    out = _render(page.layout())
    assert "tools-apply" in out and "plot-upload" in out and "Structure editor" in out


@pytest.mark.parametrize(
    "kind, a, b, c, expected",
    [
        (
            "substitute",
            "Si",
            "Ge",
            "",
            {"type": "substitute", "from": "Si", "to": "Ge"},
        ),
        (
            "substitute",
            "Si",
            "Ge",
            "0.25",
            {"type": "substitute", "from": "Si", "to": "Ge", "fraction": 0.25},
        ),
        ("supercell", "2, 2,1", None, None, {"type": "supercell", "matrix": [2, 2, 1]}),
        ("vacancy", "3", None, None, {"type": "vacancy", "site": 3}),
        (
            "substitution_defect",
            "0",
            "P",
            None,
            {"type": "substitution_defect", "site": 0, "species": "P"},
        ),
        (
            "interstitial",
            None,
            "H",
            "0.5 0.5 0.5",
            {"type": "interstitial", "species": "H", "frac_coords": [0.5, 0.5, 0.5]},
        ),
    ],
)
def test_make_op(kind, a, b, c, expected):
    op = cb.make_op(kind, a, b, c)
    assert op == expected and cb.describe(op)


@pytest.mark.parametrize(
    "kind, a, b, c",
    [
        ("supercell", "2,2", None, None),
        ("vacancy", "x", None, None),
        ("substitute", "Si", None, None),
        ("interstitial", None, "H", "1,2"),
    ],
)
def test_make_op_rejects_incomplete(kind, a, b, c):
    with pytest.raises(ValueError):
        cb.make_op(kind, a, b, c)


def test_load_upload_then_apply(logged_in, fake_api, monkeypatch):
    http = fake_api(
        {
            ("POST", "/tools/structure/parse/"): (
                200,
                {"structure": SI, "summary": SUMMARY},
            ),
            ("POST", "/tools/structure/transform/"): (
                200,
                {"structure": SI, "summary": SUMMARY},
            ),
        },
        cb,
    )
    set_trigger(monkeypatch, "tools-upload")
    upload = "data:text/plain;base64," + base64.b64encode(b"data_si\n").decode()
    original, ops, alert_ = cb.load_structure(upload, None, 0, 0, "si.cif", None, None)
    assert original == SI and ops == [] and alert_ is None
    set_trigger(monkeypatch, "tools-apply")
    ops = [{"type": "supercell", "matrix": [2, 2, 2]}]
    current, summary, _ = cb.apply_ops(original, 1, ops)
    assert current == SI and "Si8" in _render(summary)
    assert http.calls[-1][2]["json"] == {"structure": SI, "ops": ops}


def test_add_op_validation(monkeypatch):
    set_trigger(monkeypatch, "tools-op-add")
    ops, alert_ = cb.edit_ops(1, 0, "vacancy", "", None, None, [])
    assert ops is cb.no_update and "site number" in _render(alert_)
    ops, _ = cb.edit_ops(1, 0, "vacancy", "4", None, None, [])
    assert ops == [{"type": "vacancy", "site": 4}]


def test_export_and_save(logged_in, fake_api, monkeypatch):
    fake_api(
        {
            ("POST", "/tools/structure/export/"): (
                200,
                b"data_Si",
                {"Content-Disposition": 'attachment; filename="Si.cif"'},
            ),
            ("POST", "/tools/structure/save/"): (
                201,
                {
                    "material": {"material_id": "mat-1", "name": "Si edited"},
                    "duplicate": False,
                },
            ),
        },
        cb,
    )
    set_trigger(monkeypatch, {"type": "tools-export", "format": "cif"})
    download, _ = cb.export([1, 0, 0], SI)
    assert download["filename"] == "Si.cif"
    assert "Load a structure" in _render(cb.export([1, 0, 0], None)[1])
    assert "was saved" in _render(cb.save(1, SI, "Si edited"))


def test_plot_upload_and_calculation(logged_in, fake_api, monkeypatch):
    fake_api(
        {
            ("POST", "/tools/plot/parse/"): (200, {"kind": "dos", "data": DOS}),
            ("GET", "/calculations/calc-1/results/dos/"): (
                200,
                {
                    "items": [
                        {"stage": "nscf_uniform", "stage_label": "DOS", "data": DOS}
                    ]
                },
            ),
            ("GET", "/calculations/calc-1/results/band_structure/"): (
                200,
                {"items": []},
            ),
            ("GET", "/calculations/calc-1/results/phonons/"): (200, {"items": []}),
        },
        cb,
    )
    set_trigger(monkeypatch, "plot-upload")
    body, alert_ = cb.plot(
        "data:application/json;base64," + base64.b64encode(b"{}").decode(),
        0,
        "dos.json",
        None,
    )
    assert "dos.json" in _render(body) and alert_ is None
    set_trigger(monkeypatch, "plot-calc-load")
    body, _ = cb.plot(None, 1, None, "calc-1")
    out = _render(body)
    assert "Dos \\u00b7 DOS" in out and "DOS (states/eV)" in out
