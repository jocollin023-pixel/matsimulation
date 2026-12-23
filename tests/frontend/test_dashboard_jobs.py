"""Dashboard notifications (toasts, the "View all" dialog), job pages under /jobs/ and
the job file tree."""

import json

import plotly

from frontend import session as auth_session
from frontend.components import files as fv
from frontend.components.common import job_url

from .conftest import USER, token_pair


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def _note(i: int, **extra) -> dict:
    return {
        "id": f"n{i:02d}",
        "kind": "success",
        "message": f"Calculation calc-{i} completed.",
        "calculation_id": f"calc-{i}",
        "read": False,
        "created_at": f"2026-12-23T01:{i:02d}:00+00:00",
        **extra,
    }


# --- notifications --------------------------------------------------------------------


def test_first_load_only_remembers_the_newest_notification():
    from frontend.callbacks import dashboard as cb

    toasts, seen = cb.show_new_notifications([_note(2), _note(1)], None)
    assert toasts is cb.no_update
    assert seen == [_note(2)["created_at"], "n02"]


def test_new_notifications_appear_as_toasts_oldest_first():
    from frontend.callbacks import dashboard as cb

    seen = [_note(1)["created_at"], "n01"]
    toasts, newest = cb.show_new_notifications([_note(3), _note(2), _note(1)], seen)
    rendered = _render(toasts)
    assert len(toasts) == 2
    assert rendered.index("calc-2 completed") < rendered.index("calc-3 completed")
    assert job_url("calc-3") in rendered and "Completed" in rendered
    assert newest == [_note(3)["created_at"], "n03"]

    again, _ = cb.show_new_notifications([_note(3), _note(2)], newest)
    assert again is cb.no_update


def test_view_all_lists_pages_and_marks_everything_read(app, fake_api, monkeypatch):
    from frontend.callbacks import dashboard as cb

    http = fake_api(
        {
            ("GET", "/notifications/"): (
                200,
                {
                    "results": [_note(i) for i in range(20, 0, -1)],
                    "count": 45,
                    "unread": 7,
                },
            ),
            ("POST", "/notifications/mark-read/"): (200, {"updated": 7}),
        },
        cb,
    )
    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        assert cb.load_all_notifications(False, 1, 0) == (
            cb.no_update,
            cb.no_update,
            cb.no_update,
        )
        listing, pages, summary = cb.load_all_notifications(True, 2, 0)
        assert pages == 3 and summary == "45 notifications, 7 unread"
        assert "calc-20 completed" in _render(listing)

        monkeypatch.setattr(
            cb, "ctx", type("Ctx", (), {"triggered_id": "dash-notif-mark-all"})()
        )
        version, unread, alert_ = cb.mark_all_notifications_read(1, 4)
        assert (version, unread, alert_) == (5, None, None)
    assert any(call[0] == "POST" for call in http.calls)


def test_dashboard_has_the_dialog_and_toast_area(app):
    from frontend.pages import dashboard

    with app.server.test_request_context("/dashboard"):
        auth_session.login_session(token_pair(), USER)
        rendered = _render(dashboard.layout())
    for component_id in (
        "dash-notif-open",
        "dash-notif-modal",
        "dash-notif-pagination",
        "dash-notif-mark-all",
        "dash-toasts",
        "dash-notif-seen",
    ):
        assert component_id in rendered, component_id


# --- job pages --------------------------------------------------------------------------


def test_job_pages_live_under_jobs(app):
    import dash

    page = dash.page_registry["calculation_detail"]
    assert page["path_template"] == "/jobs/<calculation_id>"
    assert page["title"](calculation_id="calc-474da2e5febb") == (
        "Job calc-474da2e5febb · Materials Modeling Platform"
    )
    assert job_url("calc-1") == "/jobs/calc-1"


def test_old_calculation_urls_redirect(client):
    with client.session_transaction() as sess:
        sess.update(
            {
                "access": token_pair()["access"],
                "access_expires_at": token_pair()["access_expires_at"],
                "refresh": token_pair()["refresh"],
                "refresh_expires_at": token_pair()["refresh_expires_at"],
                "user": {"id": "1", "username": "alice", "role": "user"},
            }
        )
    response = client.get("/calculations/calc-474da2e5febb")
    assert response.status_code == 301
    assert response.headers["Location"].endswith("/jobs/calc-474da2e5febb")
    assert client.get("/calculations/bad%20id!").status_code == 404


# --- file tree --------------------------------------------------------------------------


def _file(file_id: str, name: str, stage: str, **extra) -> dict:
    return {
        "file_id": file_id * 32,
        "name": name,
        "stage": stage,
        "category": "output",
        "size": 1024,
        "modified": 0,
        "job_name": stage,
        "job_index": 0,
        **extra,
    }


def test_build_tree_groups_by_stage_job_and_folder():
    files = [
        _file("a", "pw_scf.in", "static"),
        _file("b", "out/pwscf.save/data-file-schema.xml", "static"),
        _file("c", "pw_bands.in", "nscf_line"),
        _file(
            "d", "disp-001/pw.in", "phonon_displacement", job_name="disp", job_index=1
        ),
        _file(
            "e", "disp-002/pw.in", "phonon_displacement", job_name="disp", job_index=2
        ),
    ]
    tree = fv.build_tree(files)

    assert list(tree) == ["static", "nscf_line", "phonon_displacement"]
    static = tree["static"]
    assert [f["name"] for f in static.files] == ["pw_scf.in"]
    assert list(static.folders) == ["out"]
    assert list(static.folders["out"].folders) == ["pwscf.save"]
    # a stage with several jobs gets one folder per job
    assert list(tree["phonon_displacement"].folders) == ["disp #1", "disp #2"]
    assert len(tree["static"].all_files()) == 2


def test_files_view_renders_a_tree_with_download_links():
    listing = {
        "available": True,
        "files": [
            _file("a", "pw_scf.in", "static"),
            _file("b", "out/pwscf.save/charge-density.dat", "static", size=2048),
        ],
    }
    rendered = _render(fv.files_view("calc-1", listing))
    assert "Details" in rendered and "Summary" in rendered
    assert "/downloads/calculations/calc-1/files/" + "b" * 32 in rendered
    assert "charge-density.dat" in rendered and "2 files" in rendered

    # with a filter every folder is opened, so the matches are visible
    filtered = fv.files_view("calc-1", listing, None, "charge")
    assert '"open": false' not in _render(filtered)


def test_delete_buttons_appear_only_when_files_may_be_deleted():
    files = [_file("a", "pw_scf.in", "static")]
    read_only = _render(fv.files_view("calc-1", {"available": True, "files": files}))
    assert "file-delete" not in read_only
    listing = {"available": True, "files": files, "can_delete": True}
    rendered = _render(fv.files_view("calc-1", listing))
    assert json.dumps(fv.file_delete_id("a" * 32)) in rendered
    assert "Delete pw_scf.in" in rendered


def test_deleting_a_file_asks_first_then_refreshes_the_list(app, fake_api, monkeypatch):
    from frontend.callbacks import results as cb

    file_id = "a" * 32
    listing = {"available": True, "files": [_file("a", "pw_scf.in", "static")]}
    http = fake_api(
        {
            ("DELETE", f"/calculations/calc-1/files/{file_id}/"): (
                200,
                {"deleted": "pw_scf.in", "stage": "static"},
            ),
            ("GET", "/calculations/calc-1/files/"): (
                200,
                {"available": True, "files": []},
            ),
        },
        cb,
    )
    trigger = {"type": "file-delete", "file_id": file_id}
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": trigger})())
    # freshly rendered buttons (no clicks yet) do not open the dialog
    assert cb.ask_delete_file([0], [], listing) == (
        cb.no_update,
        cb.no_update,
        cb.no_update,
    )
    target, message, displayed = cb.ask_delete_file([1], [], listing)
    assert (
        target == {"file_id": file_id, "path": None}
        and "pw_scf.in" in message
        and displayed is True
    )

    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        assert cb.delete_file(None, target, "calc-1") == (
            cb.no_update,
            cb.no_update,
        )
        refreshed, feedback = cb.delete_file(1, target, "calc-1")
    assert refreshed == {"available": True, "files": []}
    assert "Deleted pw_scf.in" in _render(feedback)
    assert [call[0] for call in http.calls] == ["DELETE", "GET"]


def test_run_directory_folders_get_a_delete_button():
    files = [
        _file("a", "pw_scf.in", "static"),
        _file("b", "out/pwscf.save/charge-density.dat", "static"),
        _file("c", "out/pwscf.save/wfc1.dat", "static"),
    ]
    rendered = _render(
        fv.files_view("calc-1", {"available": True, "files": files, "can_delete": True})
    )
    assert json.dumps(fv.folder_delete_id("b" * 32, "out")) in rendered
    assert json.dumps(fv.folder_delete_id("b" * 32, "out/pwscf.save")) in rendered
    assert '"path": "static"' not in rendered  # the stage folder is a run directory
    read_only = _render(fv.files_view("calc-1", {"available": True, "files": files}))
    assert "folder-delete" not in read_only

    # several jobs in a stage: the job folders are not deletable, their folders are
    two_jobs = [
        _file("a", "out/x.dat", "nscf", job_index=1),
        _file("b", "out/x.dat", "nscf", job_index=2),
    ]
    tree = fv.build_tree(two_jobs)["nscf"]
    assert all(job.run_path is None for job in tree.folders.values())
    assert {job.folders["out"].run_path for job in tree.folders.values()} == {"out"}


def test_deleting_a_folder_asks_with_its_file_count(app, fake_api, monkeypatch):
    from frontend.callbacks import results as cb

    files = [
        _file("a", "pw_scf.in", "static"),
        _file("b", "out/pwscf.save/charge-density.dat", "static"),
        _file("c", "out/wfc1.dat", "static"),
    ]
    listing = {"available": True, "files": files}
    http = fake_api(
        {
            ("DELETE", f"/calculations/calc-1/files/{'b' * 32}/folder/"): (
                200,
                {"deleted": "out", "stage": "static", "files": 2},
            ),
            ("GET", "/calculations/calc-1/files/"): (200, listing),
        },
        cb,
    )
    trigger = fv.folder_delete_id("b" * 32, "out")
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": trigger})())
    target, message, displayed = cb.ask_delete_file([], [1], listing)
    assert target == {"file_id": "b" * 32, "path": "out"} and displayed is True
    assert "folder out" in message and "2 listed files" in message

    with app.server.test_request_context("/"):
        auth_session.login_session(token_pair(), USER)
        _, feedback = cb.delete_file(1, target, "calc-1")
    assert "Deleted out" in _render(feedback)
    method, url, kwargs = http.calls[0]
    assert method == "DELETE" and kwargs["params"] == {"path": "out"}
