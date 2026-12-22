"""Python Lab page and callbacks (pages/lab.py, callbacks/lab.py, lab_ws.py). The
notebook itself runs in the browser (assets/lab-notebook.js); the backend's WebSocket is
tested in tests/backend/test_pylab.py.
"""

import json
from dataclasses import replace

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import lab as cb
from frontend.config import pylab_ws_base
from frontend.pages import lab as page

from .conftest import TEST_SETTINGS, USER, token_pair

EXPERT = {**USER, "role": "expert"}
NOTEBOOK = {
    "notebook_id": "nb-1",
    "name": "si.ipynb",
    "project": "Silicon study",
    "connected": None,
    "path": "1/silicon-study/si.ipynb",
}
ENV = {
    "python": "3.12.10",
    "kernel": "IPython 9.18.1",
    "packages": {"ipykernel": "7.4.0", "pandas": "3.1.1"},
    "memory_mb": 4096,
    "cpus": 2,
    "idle_minutes": 30,
    "memory_limit_enforced": True,
}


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
        assert (
            '"data-notebook-id": "nb-1"' in rendered and '"id": "lab-cells"' in rendered
        )
        for component_id in (
            "lab-run-all",
            "lab-add-code",
            "lab-add-md",
            "lab-interrupt",
            "lab-restart",
            "lab-save",
            "lab-saved",
            "lab-kernel-state",
            "lab-connect",
            "lab-files",
            "lab-env",
            "lab-export",
        ):
            assert component_id in rendered, component_id


def test_monaco_is_served_but_not_loaded_on_every_page(app):
    import re

    client = app.server.test_client()
    scripts = re.findall(r'src="([^"]+)"', client.get("/login").get_data(as_text=True))
    assert any("lab-notebook.js" in s for s in scripts) and not any(
        "vendor" in s for s in scripts
    )
    assert client.get("/assets/vendor/monaco/vs/loader.js").status_code == 200


def test_websocket_address():
    assert pylab_ws_base(TEST_SETTINGS) == "ws://api.test"  # development: the backend
    assert (
        pylab_ws_base(
            replace(TEST_SETTINGS, backend_api_url="https://lab.example.org/api/v1")
        )
        == "wss://lab.example.org"
    )
    assert pylab_ws_base(replace(TEST_SETTINGS, pylab_ws_url="same-origin")) == ""
    assert (
        pylab_ws_base(replace(TEST_SETTINGS, pylab_ws_url="wss://lab.example.org"))
        == "wss://lab.example.org"
    )


def test_ticket_route(app, client, fake_api):
    import frontend.lab_ws as lab_ws

    fake_api(
        {
            ("POST", "/pylab/notebooks/nb-1/ticket/"): (
                200,
                {"ticket": "signed", "expires_in": 60},
            )
        },
        lab_ws,
    )
    # not logged in: to /login
    assert client.get("/pylab-ws/ticket/nb-1").status_code in (
        302,
        401,
    )
    with client.session_transaction() as sess:
        pair = token_pair()
        sess.update(
            {
                "access": pair["access"],
                "access_expires_at": pair["access_expires_at"],
                "refresh": pair["refresh"],
                "refresh_expires_at": pair["refresh_expires_at"],
                "user": EXPERT,
            }
        )
    resp = client.get("/pylab-ws/ticket/nb-1")
    assert resp.status_code == 200 and resp.headers["Cache-Control"] == "no-store"
    assert resp.get_json() == {
        "ticket": "signed",
        "ws_base": "ws://api.test",
        "path": "/ws/pylab/nb-1/",
    }
    assert client.get("/pylab-ws/ticket/not-a-notebook").status_code == 404


def test_load_redirects_to_the_latest_notebook(expert, fake_api):
    fake_api({("GET", "/pylab/notebooks/"): (200, {"results": [NOTEBOOK]})}, cb)
    assert cb.load(None)[3] == "/lab/nb-1"


def test_load_a_notebook(expert, fake_api):
    fake_api(
        {
            ("GET", "/pylab/notebooks/"): (
                200,
                {
                    "results": [
                        NOTEBOOK,
                        {**NOTEBOOK, "notebook_id": "nb-2", "project": "Other"},
                    ]
                },
            ),
            ("GET", "/pylab/notebooks/nb-1/"): (200, {"notebook": NOTEBOOK}),
            ("GET", "/pylab/environment/"): (200, {"environment": ENV}),
            ("GET", "/calculations/"): (
                200,
                {
                    "results": [
                        {
                            "calculation_id": "calc-1",
                            "material": "Si",
                            "method": "PBE",
                            "status": "completed",
                        }
                    ]
                },
            ),
        },
        cb,
    )
    meta, env, options, href, empty, style, switch, current = cb.load("nb-1")
    assert env == ENV and options == [{"label": "Si · PBE · calc-1", "value": "calc-1"}]
    assert [n["notebook_id"] for n in meta["notebooks"]] == ["nb-1"] and meta[
        "projects"
    ] == ["Other", "Silicon study"]
    assert [o["label"] for o in switch] == [
        "Other / si.ipynb",
        "Silicon study / si.ipynb",
    ] and current == "nb-1"
    tabs, note, connected, value, projects = cb.render_meta(meta)
    assert (
        "si.ipynb" in _render(tabs)
        and note == "Project: Silicon study"
        and value is None
    )
    assert '"type": "lab-delete"' in _render(tabs)


def test_environment_card():
    view, python = cb.environment(ENV)
    out = _render(view)
    assert (
        python == "Python 3.12.10"
        and "IPython 9.18.1 kernel" in out
        and "ipykernel" in out
    )
    assert "not enforced" not in out
    assert "not enforced" in _render(
        cb.environment({**ENV, "memory_limit_enforced": False})[0]
    )


def test_empty_state_when_there_are_no_notebooks(expert, fake_api):
    fake_api({("GET", "/pylab/notebooks/"): (200, {"results": []})}, cb)
    *_, empty, style, _switch, _value = cb.load(None)
    assert "Start your first notebook" in _render(empty) and style == {
        "display": "none"
    }


def test_files_tree(expert, fake_api, monkeypatch):
    monkeypatch.setattr(cb, "ctx", _ctx("lab-meta"))
    listing = {
        "project": "Silicon study",
        "notebooks": [{"notebook_id": "nb-1", "name": "si.ipynb"}],
        "files": [
            {"path": "data/silicon_dos.csv", "size": 400, "rows": 25, "columns": 2}
        ],
    }
    fake_api({("GET", "/pylab/notebooks/nb-1/files/"): (200, listing)}, cb)
    view, count, _ = cb.files({"notebook_id": "nb-1"}, None, [], None, "nb-1")
    out = _render(view)
    assert (
        "silicon_dos.csv" in out
        and "25 rows" in out
        and "si.ipynb" in out
        and count == "2 items"
    )


def test_upload_names_are_cleaned_and_large_files_sent_in_parts(
    expert, fake_api, monkeypatch
):
    assert cb.safe_file_name("data (1).csv") == "data _1_.csv"
    assert cb.safe_file_name("C:\\fakepath\\Si DOS.csv") == "Si DOS.csv"
    assert (
        cb.safe_file_name(".hidden") == "hidden"
        and cb.safe_file_name(None) == "upload.dat"
    )
    listing = {"project": "Silicon study", "notebooks": [], "files": []}
    http = fake_api({("POST", "/pylab/notebooks/nb-1/files/"): (201, listing)}, cb)
    monkeypatch.setattr(cb, "ctx", _ctx("lab-upload"))
    from frontend.api_client.client import ApiClient

    monkeypatch.setattr(ApiClient, "LAB_UPLOAD_CHUNK", 8)
    payload = "QUJDREVGR0hJSktMTU5PUFFSU1RVVg=="  # 32 base64 characters
    cb.files(
        {"notebook_id": "nb-1"},
        f"data:text/csv;base64,{payload}",
        [],
        "my data (1).csv",
        "nb-1",
    )
    sent = [c[2]["json"] for c in http.calls]
    assert [s["append"] for s in sent] == [False, True, True, True]
    assert (
        "".join(s["content_base64"] for s in sent) == payload
        and sent[0]["path"] == "my data _1_.csv"
    )


def test_refreshing_files_after_connecting_keeps_the_message(
    expert, fake_api, monkeypatch
):
    fake_api(
        {
            ("GET", "/pylab/notebooks/nb-1/files/"): (
                200,
                {"project": "P", "notebooks": [], "files": []},
            )
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", _ctx("lab-meta"))
    _view, _count, note = cb.files({"notebook_id": "nb-1"}, None, [], None, "nb-1")
    assert note is cb.no_update


def test_switch_and_delete_notebooks(expert, fake_api, monkeypatch):
    assert (
        cb.switch_notebook("nb-2", "nb-1") == "/lab/nb-2"
        and cb.switch_notebook("nb-1", "nb-1") is cb.no_update
    )
    monkeypatch.setattr(cb, "ctx", _ctx({"type": "lab-delete", "nb": "nb-1"}))
    shown, message = cb.ask_delete([1], {"name": "si.ipynb"})
    assert shown is True and "si.ipynb" in message
    http = fake_api({("DELETE", "/pylab/notebooks/nb-1/"): (204, None)}, cb)
    assert (
        cb.delete_notebook(1, "nb-1") == ("/lab", None)
        and http.calls[-1][0] == "DELETE"
    )
    assert cb.delete_notebook(None, "nb-1") == (cb.no_update, cb.no_update)


# --- JupyterLab on the cluster --------------------------------------------------------
def test_jupyterlab_card_hidden_until_the_hub_is_configured(app, fake_api):
    from frontend.callbacks import lab as lab_cb

    fake_api(
        {
            ("GET", "/lab/status/"): (
                200,
                {"configured": False, "can_launch": False, "account": None},
            )
        },
        lab_cb,
    )
    with app.server.test_request_context("/lab"):
        auth_session.login_session(token_pair(), {**USER, "role": "expert"})
        style, _text, _state, disabled = lab_cb.hub_status(0)
    assert style == {"display": "none"} and disabled


def test_jupyterlab_card_states_and_launch(app, fake_api):
    from frontend.callbacks import lab as lab_cb

    status = {
        "configured": True,
        "can_launch": True,
        "reason": "",
        "account": {"unix_username": "eve", "uid": 5001},
        "policy": {"max_cores": 4, "max_memory_gb": 16.0, "max_hours": 8.0},
    }
    http = fake_api(
        {
            ("GET", "/lab/status/"): (200, status),
            ("POST", "/lab/launch/"): (
                201,
                {
                    "action": "https://lab.example.org/hub/mpp-login",
                    "ticket": "tkt",
                    "expires_at": "soon",
                },
            ),
        },
        lab_cb,
    )
    with app.server.test_request_context("/lab"):
        auth_session.login_session(token_pair(), {**USER, "role": "expert"})
        style, text, state, disabled = lab_cb.hub_status(0)
        assert (
            style == {}
            and not disabled
            and state is None
            and "eve" in text
            and "4 cores" in text
        )
        launch, alert_ = lab_cb.hub_launch(1)
        assert (
            launch
            == {
                "action": "https://lab.example.org/hub/mpp-login",
                "ticket": "tkt",
            }
            and alert_ is None
        )
        assert http.calls[-1][0] == "POST"

        http.routes["GET", "/lab/status/"] = (
            200,
            {**status, "can_launch": False, "reason": "Your Unix account is locked."},
        )
        _style, _text, state, disabled = lab_cb.hub_status(0)
        assert disabled and "locked" in json.dumps(
            state, cls=plotly.utils.PlotlyJSONEncoder
        )
        http.routes["POST", "/lab/launch/"] = (
            403,
            {
                "error": {
                    "code": "permission_denied",
                    "message": "Your Unix account is locked.",
                }
            },
        )
        launch, alert_ = lab_cb.hub_launch(1)
        assert launch == {"error": True} and "locked" in json.dumps(
            alert_, cls=plotly.utils.PlotlyJSONEncoder
        )
