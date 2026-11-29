"""Python Lab page and callbacks (pages/lab.py, callbacks/lab.py)."""

import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import lab as cb
from frontend.pages import lab as page

from .conftest import USER, token_pair

EXPERT = {**USER, "role": "expert"}
CELLS = [{"cell_id": "c1", "cell_type": "markdown", "source": "# Silicon", "outputs": [], "execution_count": None},
         {"cell_id": "c2", "cell_type": "code", "source": "x = 1\nx", "execution_count": 1,
          "outputs": [{"type": "text", "text": "1"}]}]
NOTEBOOK = {"notebook_id": "nb-1", "name": "si.ipynb", "project": "Silicon study", "connected": None, "cells": CELLS}
ENV = {"python": "3.12.10", "packages": {"pandas": "3.1.1"}, "memory_mb": 4096, "cpus": 2,
       "cell_timeout_seconds": 45, "idle_minutes": 30}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def _ctx(trigger, value=1):
    return type("Ctx", (), {"triggered_id": trigger, "triggered": [{"value": value}]})()


@pytest.fixture
def expert(app):
    with app.server.test_request_context("/lab"):
        auth_session.login_session(token_pair(), EXPERT)
        yield


def test_layout_is_for_experts_and_admins(app):
    with app.server.test_request_context("/lab"):
        auth_session.login_session(token_pair(), USER)
        assert "experts and administrators" in _render(page.layout())
        auth_session.login_session(token_pair(), EXPERT)
        rendered = _render(page.layout("nb-1"))
        for component_id in ("lab-cells-view", "lab-run-all", "lab-connect", "lab-files", "lab-env", "lab-export"):
            assert component_id in rendered


def test_outputs_render_text_tables_images_and_errors():
    cell = {**CELLS[1], "outputs": [
        {"type": "stream", "name": "stdout", "text": "hello\n"},
        {"type": "table", "columns": ["energy_ev", "dos"], "index": ["0"], "rows": [[-6.0, 0.2]], "shape": [25, 2]},
        {"type": "image", "format": "png", "data": "iVBORw0KGgo="},
        {"type": "error", "ename": "NameError", "evalue": "name 'y' is not defined", "traceback": "tb"}]}
    out = _render(cb.cell_view(cell, []))
    assert "hello" in out and "energy_ev" in out and "25 rows" in out and "first 1 shown" in out
    assert "data:image/png;base64,iVBORw0KGgo=" in out and "NameError: name 'y' is not defined" in out
    assert "[1]:" in out and "[*]:" in _render(cb.cell_view(CELLS[1], ["c2"]))
    rendered_md = _render(cb.cell_view(CELLS[0], []))
    assert "# Silicon" in rendered_md and "lab-src" not in rendered_md          # shown as markdown, not edited
    assert "lab-src" in _render(cb.cell_view({**CELLS[0], "editing": True}, []))


def test_collect_keeps_typed_text():
    ids = [{"type": "lab-src", "cell": "c2"}]
    collected = cb.collect(CELLS, ids, ["edited"])
    assert collected[1]["source"] == "edited" and collected[0]["source"] == "# Silicon"


def test_load_redirects_to_the_latest_notebook(expert, fake_api):
    fake_api({("GET", "/pylab/notebooks/"): (200, {"results": [{**NOTEBOOK, "n_cells": 2}]})}, cb)
    result = cb.load(None)
    assert result[4] == "/lab/nb-1"


def test_load_a_notebook(expert, fake_api):
    fake_api({("GET", "/pylab/notebooks/"): (200, {"results": [{**NOTEBOOK, "n_cells": 2},
                                                              {**NOTEBOOK, "notebook_id": "nb-2", "project": "Other"}]}),
              ("GET", "/pylab/notebooks/nb-1/"): (200, {"notebook": NOTEBOOK}),
              ("GET", "/pylab/environment/"): (200, {"environment": ENV}),
              ("GET", "/calculations/"): (200, {"results": [{"calculation_id": "calc-1", "material": "Si",
                                                             "method": "PBE", "status": "completed"}]})}, cb)
    cells, meta, env, options, href, empty, style = cb.load("nb-1")
    assert cells == CELLS and env == ENV and options == [{"label": "Si · PBE · calc-1", "value": "calc-1"}]
    assert [n["notebook_id"] for n in meta["notebooks"]] == ["nb-1"] and meta["projects"] == ["Other", "Silicon study"]
    tabs, note, connected, value, projects = cb.render_meta(meta)
    assert "si.ipynb" in _render(tabs) and note == "Project: Silicon study" and value is None


def test_empty_state_when_there_are_no_notebooks(expert, fake_api):
    fake_api({("GET", "/pylab/notebooks/"): (200, {"results": []})}, cb)
    *_, empty, style = cb.load(None)
    assert "Start your first notebook" in _render(empty) and style == {"display": "none"}


def test_run_all_queues_every_cell_and_runs_one_per_tick(expert, fake_api, monkeypatch):
    monkeypatch.setattr(cb, "ctx", _ctx("lab-run-all"))
    queue, disabled = cb.enqueue(1, [], CELLS, [])
    assert queue == ["c1", "c2"] and disabled is False
    ran = {**CELLS[1], "source": "x = 2\nx", "execution_count": 2, "outputs": [{"type": "text", "text": "2"}]}
    http = fake_api({("POST", "/pylab/notebooks/nb-1/execute/"): (200, {"cell": ran, "status": "ok",
                                                                        "restarted": False})}, cb)
    ids, values = [{"type": "lab-src", "cell": "c2"}], ["x = 2\nx"]
    cells, rest, disabled, _alert, _saved = cb.execute_next(1, ["c2"], CELLS, "nb-1", ids, values)
    assert cells[1]["outputs"][0]["text"] == "2" and rest == [] and disabled is True
    assert http.calls[-1][2]["json"] == {"cell_id": "c2", "source": "x = 2\nx"}


def test_a_failing_cell_stops_run_all(expert, fake_api):
    failed = {**CELLS[1], "outputs": [{"type": "error", "ename": "TimeoutError", "evalue": "too long"}]}
    fake_api({("POST", "/pylab/notebooks/nb-1/execute/"): (200, {"cell": failed, "status": "timeout",
                                                                 "restarted": True})}, cb)
    cells, rest, disabled, note, _ = cb.execute_next(1, ["c2", "c1"], CELLS, "nb-1", [], [])
    assert rest == [] and disabled is True and "kernel was restarted" in _render(note)


def test_add_cell_saves_and_keeps_typed_text(expert, fake_api, monkeypatch):
    saved = {**NOTEBOOK, "cells": CELLS + [{"cell_id": "c3", "cell_type": "code", "source": "", "outputs": [],
                                            "execution_count": None}]}
    http = fake_api({("PUT", "/pylab/notebooks/nb-1/"): (200, {"notebook": saved})}, cb)
    monkeypatch.setattr(cb, "ctx", _ctx("lab-add-code"))
    cells, status = cb.edit_cells(1, 0, [], [], [], [], CELLS, "nb-1", [{"type": "lab-src", "cell": "c2"}], ["typed"])
    sent = http.calls[-1][2]["json"]["cells"]
    assert sent[1]["source"] == "typed" and sent[2] == {"cell_id": None, "cell_type": "code", "source": ""}
    assert [c["cell_id"] for c in cells] == ["c1", "c2", "c3"] and status == "All changes saved"


def test_files_tree(expert, fake_api, monkeypatch):
    monkeypatch.setattr(cb, "ctx", _ctx("lab-meta"))
    listing = {"project": "Silicon study", "notebooks": [{"notebook_id": "nb-1", "name": "si.ipynb"}],
               "files": [{"path": "data/silicon_dos.csv", "size": 400, "rows": 25, "columns": 2}]}
    fake_api({("GET", "/pylab/notebooks/nb-1/files/"): (200, listing)}, cb)
    view, count, _ = cb.files({"notebook_id": "nb-1"}, None, [], None, "nb-1")
    out = _render(view)
    assert "silicon_dos.csv" in out and "25 rows" in out and "si.ipynb" in out and count == "2 items"
