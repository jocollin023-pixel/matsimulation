"""Python Lab Package Manager (pages/lab.py "Packages" card and window,
callbacks/lab_packages.py)."""

from frontend.callbacks import lab_packages as cb
from frontend.pages import lab as page

from .test_lab import _ctx, _render, expert  # noqa: F401

META = {"notebook_id": "nb-1", "project": "Silicon study"}
NO_ENV = {
    "project": "Silicon study",
    "index_configured": True,
    "index_url": "http://127.0.0.1:8765/simple/",
    "environment": {"exists": False, "busy": None},
    "installed": [],
}
WITH_ENV = {
    **NO_ENV,
    "environment": {
        "exists": True,
        "busy": None,
        "python": "3.12.10",
        "size_mb": 120.4,
        "max_env_mb": 3072,
        "requirements": ["six==1.17.0"],
    },
    "installed": [
        {"name": "six", "version": "1.16.0"},
        {"name": "pip", "version": "25.0"},
    ],
}
INDEX = {
    "total": 45,
    "offset": 0,
    "results": [
        {
            "name": "six",
            "normalized": "six",
            "latest": "1.17.0",
            "versions": 2,
            "summary": "Py2/3 compat",
        },
        {
            "name": "PyYAML",
            "normalized": "pyyaml",
            "latest": "6.0.2",
            "versions": 1,
            "summary": "YAML",
        },
    ],
}
SIX = {
    "name": "six",
    "summary": "Py2/3 compat",
    "versions": [
        {"version": "1.17.0", "installable": True},
        {"version": "1.16.0", "installable": True},
    ],
}


def test_layout_has_the_card_and_the_window(expert):  # noqa: F811
    rendered = _render(page.layout("nb-1"))
    for component_id in (
        "lab-pkg-summary",
        "lab-pkg-create",
        "lab-pkg-open",
        "lab-pkg-modal",
        "lab-pkg-search",
        "lab-pkg-results",
        "lab-pkg-installed",
        "lab-pkg-poll",
        "lab-pkg-delete-confirm",
    ):
        assert component_id in rendered, component_id


def test_blocked_reason():
    assert "not available" in cb.blocked_reason(None, False)
    assert "MPP_INDEX_URL" in cb.blocked_reason(
        {**NO_ENV, "index_configured": False}, False
    )
    assert "Create the project environment" in cb.blocked_reason(NO_ENV, False)
    assert "running" in cb.blocked_reason(WITH_ENV, True)
    assert cb.blocked_reason(WITH_ENV, False) == ""


def test_refresh_loads_status_and_resumes_a_running_operation(
    expert, fake_api, monkeypatch  # noqa: F811
):
    busy = {
        **WITH_ENV,
        "environment": {
            **WITH_ENV["environment"],
            "busy": {"op_id": "op-7", "op": "install"},
        },
    }
    fake_api({("GET", "/pylab/notebooks/nb-1/packages/"): (200, busy)}, cb)
    monkeypatch.setattr(cb, "ctx", _ctx("lab-meta"))
    data, op = cb.refresh(META, None)
    assert (
        data == busy
        and op["id"] == "op-7"
        and op["state"] == "running"
        and op["notebook_id"] == "nb-1"
    )
    monkeypatch.setattr(cb, "ctx", _ctx("lab-pkg-op"))
    assert cb.refresh(META, {**op, "state": "running"}) == (cb.no_update, cb.no_update)


def test_status_without_and_with_an_environment():
    summary, state, create_style, *_ = cb.render_status(NO_ENV, None)
    assert "default Python Lab environment" in _render(summary) and create_style == {}
    out = cb.render_status(WITH_ENV, None)
    assert "2 packages" in _render(out[0]) and out[2] == {"display": "none"}
    assert out[6] == "Package manager · Silicon study" and out[7] == "Installed (2)"
    assert '"lab-pkg-remove"' in _render(out[8]) and '"delete"' in _render(out[5])
    no_index = cb.render_status({**NO_ENV, "index_configured": False}, None)
    assert "MPP_INDEX_URL" in _render(no_index[0]) and no_index[2] == {
        "display": "none"
    }


def test_catalog_marks_installed_and_outdated_packages(expert, fake_api):  # noqa: F811
    http = fake_api({("GET", "/pylab/packages/"): (200, INDEX)}, cb)
    rows, count, pages, prev_off, next_off, total, hint = cb.catalog(
        True, "", 0, WITH_ENV, False
    )
    text = _render(rows)
    assert "installed 1.16.0" in text and "Update" in text  # six is outdated
    assert (
        '"name": "PyYAML", "type": "lab-pkg-install"' in text
        or '"type": "lab-pkg-install", "name": "PyYAML"' in text
    )
    assert count == "1–20 of 45 on the private index" and pages == "Page 1 of 3"
    assert prev_off and not next_off and total == 45 and hint is None
    assert http.calls[-1][2]["params"] == {"q": "", "offset": 0, "limit": cb.PAGE_SIZE}
    # without an environment the Install buttons are disabled and the window says why
    rows, *_, hint = cb.catalog(True, "", 0, NO_ENV, False)
    assert '"disabled": true' in _render(
        rows
    ) and "Create the project environment" in _render(hint)
    assert cb.catalog(False, "", 0, NO_ENV, False)[0] is cb.no_update


def test_install_picks_the_newest_installable_version(
    expert, fake_api, monkeypatch  # noqa: F811
):
    http = fake_api(
        {
            ("GET", "/pylab/packages/six/"): (200, SIX),
            ("POST", "/pylab/notebooks/nb-1/packages/"): (202, {"op_id": "op-1"}),
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", _ctx({"type": "lab-pkg-install", "name": "six"}))
    op, alert1, alert2 = cb.start(None, [], None, [1], [], [], [], None, META)
    assert (
        op["id"] == "op-1"
        and op["op"] == "install"
        and op["packages"] == ["six==1.17.0"]
    )
    assert http.calls[-1][2]["json"] == {
        "op": "install",
        "packages": [{"name": "six", "version": "1.17.0"}],
    }
    # a chosen version from the Versions panel
    monkeypatch.setattr(cb, "ctx", _ctx({"type": "lab-pkg-install-version", "n": 0}))
    op, *_ = cb.start(None, [], None, [], [1], [], ["1.16.0"], "six", META)
    assert op["packages"] == ["six==1.16.0"]


def test_delete_asks_first_and_rerenders_do_not_start_anything(
    expert, fake_api, monkeypatch  # noqa: F811
):
    http = fake_api(
        {("POST", "/pylab/notebooks/nb-1/packages/"): (202, {"op_id": "op-2"})}, cb
    )
    monkeypatch.setattr(cb, "ctx", _ctx({"type": "lab-pkg-envop", "op": "delete"}))
    assert cb.ask_delete([1]) is True
    assert cb.start(None, [1], None, [], [], [], [], None, META) == (cb.no_update,) * 3
    # re-render
    monkeypatch.setattr(
        cb, "ctx", _ctx({"type": "lab-pkg-install", "name": "six"}, value=0)
    )
    assert cb.start(None, [], None, [0], [], [], [], None, META) == (cb.no_update,) * 3
    assert not http.calls
    monkeypatch.setattr(cb, "ctx", _ctx("lab-pkg-delete-confirm"))
    op, *_ = cb.start(None, [], 1, [], [], [], [], None, META)
    assert op["op"] == "delete" and http.calls[-1][2]["json"]["op"] == "delete"


def test_errors_are_shown(expert, fake_api, monkeypatch):  # noqa: F811
    fake_api(
        {
            ("POST", "/pylab/notebooks/nb-1/packages/"): (
                409,
                {
                    "error": {
                        "code": "busy",
                        "message": "Another operation is running on this environment.",
                    }
                },
            )
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", _ctx({"type": "lab-pkg-envop", "op": "check"}))
    op, msg, _ = cb.start(None, [1], None, [], [], [], [], None, META)
    assert op is cb.no_update and "Another operation" in _render(msg)


def test_poll_progress_never_goes_backwards(expert, fake_api):  # noqa: F811
    running = {
        "id": "op-1",
        "op": "install",
        "state": "running",
        "notebook_id": "nb-1",
        "packages": ["six==1.17.0"],
        "progress": {"percent": 60, "phase": "Downloading"},
    }
    http = fake_api(
        {
            ("GET", "/pylab/notebooks/nb-1/packages/ops/op-1/"): (
                200,
                {
                    "state": "running",
                    "progress": {"percent": 40, "phase": "Installing"},
                    "log": "...",
                },
            )
        },
        cb,
    )
    op = cb.poll(1, running)
    assert (
        op["progress"] == {"percent": 60, "phase": "Installing"}
        and op["state"] == "running"
    )
    http.routes["GET", "/pylab/notebooks/nb-1/packages/ops/op-1/"] = (
        200,
        {
            "state": "done",
            "progress": {"percent": 100, "phase": "Finished"},
            "log": "ok",
            "message": None,
        },
    )
    op = cb.poll(2, op)
    assert op["state"] == "done" and op["progress"]["percent"] == 100
    assert cb.poll(3, op) is cb.no_update
    view = _render(cb.progress_view(op, with_log=True))
    assert (
        "100%" in view
        and "Installing six==1.17.0" in view
        and "Show the pip log" in view
    )
    assert cb.busy_flag(op, True) == (False, True) and cb.busy_flag(running, False) == (
        True,
        False,
    )
