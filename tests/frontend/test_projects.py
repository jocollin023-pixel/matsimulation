"""Projects pages (pages/projects.py, callbacks/projects.py) and the project picker
on Submit and My jobs."""

import pytest

from frontend import session as auth_session
from frontend.callbacks import projects as cb
from frontend.pages import jobs as jobs_page
from frontend.pages import projects as page
from frontend.pages import submit as submit_page

from .conftest import USER, token_pair
from .test_lab import _ctx, _render

DEFAULT = {
    "project_id": "proj-d1",
    "name": "Default project",
    "description": "",
    "is_default": True,
    "created_at": "2026-12-01T10:00:00+00:00",
    "last_submitted_at": None,
    "jobs": {
        "total": 0,
        "pending": 0,
        "queued": 0,
        "running": 0,
        "completed": 0,
        "failed": 0,
    },
}
SILICON = {
    **DEFAULT,
    "project_id": "proj-si",
    "name": "Silicon study",
    "description": "Band gaps",
    "is_default": False,
    "last_submitted_at": "2026-12-05T09:00:00+00:00",
    "jobs": {
        "total": 3,
        "pending": 0,
        "queued": 0,
        "running": 1,
        "completed": 2,
        "failed": 0,
    },
}
CALCS = {
    "count": 2,
    "page": 1,
    "page_size": 100,
    "results": [
        {
            "calculation_id": "calc-a",
            "project_id": "proj-si",
            "material": "Si",
            "properties": ["static"],
            "status": "completed",
            "is_owner": True,
        },
        {
            "calculation_id": "calc-b",
            "project_id": "proj-d1",
            "material": "NaCl",
            "properties": ["band_structure"],
            "status": "running",
            "is_owner": True,
        },
        {
            "calculation_id": "calc-shared",
            "project_id": "proj-other",
            "material": "Fe",
            "properties": ["static"],
            "status": "completed",
            "is_owner": False,
        },
    ],
}


@pytest.fixture
def user(app):
    with app.server.test_request_context("/projects"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_layouts(user):
    assert all(
        i in _render(page.list_layout())
        for i in ("projects-grid", "projects-new", "project-create-modal")
    )
    detail = _render(page.detail_layout("proj-si"))
    for component_id in (
        "project-header",
        "project-jobs",
        "project-move-select",
        "project-edit-modal",
        "project-delete-confirm",
    ):
        assert component_id in detail


def test_project_cards_and_filter(user, fake_api):
    fake_api({("GET", "/projects/"): (200, {"results": [DEFAULT, SILICON]})}, cb)
    grid = _render(cb.load_projects(0, 0, ""))
    assert (
        "Silicon study" in grid
        and "Default project" in grid
        and "/projects/proj-si" in grid
    )
    assert "1 running" in grid and "2 completed" in grid and "default" in grid
    filtered = _render(cb.load_projects(0, 0, "band"))
    assert "Silicon study" in filtered and "Default project" not in filtered
    assert "No project matches" in _render(cb.load_projects(0, 0, "nothing"))


def test_create_project_goes_to_it(user, fake_api):
    http = fake_api({("POST", "/projects/"): (201, {"project": SILICON})}, cb)
    assert cb.create_project(1, "Silicon study", " Band gaps ") == (
        "/projects/proj-si",
        None,
    )
    assert http.calls[-1][2]["json"] == {
        "name": "Silicon study",
        "description": "Band gaps",
    }
    href, msg = cb.create_project(1, "  ", "")
    assert href is cb.no_update and "name" in _render(msg)
    http.routes["POST", "/projects/"] = (
        409,
        {
            "error": {
                "code": "project_name_taken",
                "message": "You already have a project with this name.",
            }
        },
    )
    assert "already have" in _render(cb.create_project(1, "Silicon study", "")[1])


def test_project_page(user, fake_api, monkeypatch):
    fake_api(
        {
            ("GET", "/projects/proj-si/"): (200, {"project": SILICON}),
            ("GET", "/calculations/"): (200, CALCS),
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", _ctx("project-id"))
    header, stats, options = cb.load_project("proj-si", 0, 0)
    assert "Silicon study" in _render(header) and "/submit?project=proj-si" in _render(
        header
    )
    assert '"project-delete"' in _render(header) and "Running" in _render(stats)
    # not already here, not someone else's
    assert [o["value"] for o in options] == ["calc-b"]
    monkeypatch.setattr(cb, "ctx", _ctx("project-refresh"))
    # the timer does not reset the selection
    assert cb.load_project("proj-si", 0, 3)[2] is cb.no_update


def test_default_project_cannot_be_deleted_from_the_page(user, fake_api, monkeypatch):
    fake_api(
        {
            ("GET", "/projects/proj-d1/"): (200, {"project": DEFAULT}),
            ("GET", "/calculations/"): (200, CALCS),
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", _ctx("project-id"))
    header = _render(cb.load_project("proj-d1", 0, 0)[0])
    assert "Delete" not in header and "default" in header


def test_jobs_of_a_project(user, fake_api):
    http = fake_api(
        {
            ("GET", "/calculations/"): (
                200,
                {**CALCS, "count": 1, "results": CALCS["results"][:1]},
            )
        },
        cb,
    )
    table, pages, count = cb.load_jobs("proj-si", "", "", 1, 0, 0)
    assert "calc-a" in _render(table) and pages == 1 and count == "1 calculation"
    assert http.calls[-1][2]["params"]["project"] == "proj-si"
    http.routes["GET", "/calculations/"] = (200, {"count": 0, "results": []})
    assert "No calculations in this project yet" in _render(
        cb.load_jobs("proj-si", "", "", 1, 0, 0)[0]
    )


def test_move_edit_and_delete(user, fake_api):
    http = fake_api(
        {
            ("POST", "/projects/proj-si/jobs/"): (
                200,
                {"moved": 1, "project": SILICON},
            ),
            ("PATCH", "/projects/proj-si/"): (200, {"project": SILICON}),
            ("DELETE", "/projects/proj-si/"): (200, {"deleted": "proj-si", "moved": 3}),
        },
        cb,
    )
    msg, version, cleared = cb.move_jobs(1, "proj-si", ["calc-b", "calc-shared"], 4)
    assert (
        "1 calculation moved" in _render(msg)
        and "owner" in _render(msg)
        and version == 5
        and cleared == []
    )
    assert http.calls[-1][2]["json"] == {"calculation_ids": ["calc-b", "calc-shared"]}
    assert "Choose calculations" in _render(cb.move_jobs(1, "proj-si", [], 4)[0])
    assert cb.save_edit(1, "proj-si", " Si ", "", 2) == (False, None, 3)
    assert http.calls[-1][2]["json"] == {"name": "Si", "description": ""}
    assert cb.delete_project(1, "proj-si") == ("/projects", None)


def test_submit_page_preselects_the_project(user, fake_api):
    fake_api(
        {
            ("GET", "/materials/"): (200, {"results": []}),
            ("GET", "/modeling-programs/"): (200, {"results": []}),
            ("GET", "/projects/"): (200, {"results": [DEFAULT, SILICON]}),
        },
        submit_page,
    )
    picker = _render(submit_page.project_picker([DEFAULT, SILICON], "proj-si"))
    assert '"value": "proj-si"' in picker and "Default project (default)" in picker
    assert '"value": "proj-d1"' in _render(
        submit_page.project_picker([DEFAULT, SILICON], "proj-unknown")
    )


def test_submission_carries_the_project(user, fake_api):
    from frontend.callbacks import submission

    http = fake_api(
        {
            ("POST", "/calculations/submit/"): (
                201,
                {"calculation": {"calculation_id": "calc-n"}},
            )
        },
        submission,
    )
    assert (
        submission.submit_calculation(1, {"material_id": "mat-1"}, "k" * 32, "proj-si")[
            0
        ]
        == "/calculations/calc-n"
    )
    assert http.calls[-1][2]["json"]["project_id"] == "proj-si"


def test_jobs_page_has_a_project_filter(user, fake_api):
    fake_api({("GET", "/projects/"): (200, {"results": [DEFAULT, SILICON]})}, jobs_page)
    rendered = _render(jobs_page.layout(project="proj-si"))
    assert '"id": "jobs-project"' in rendered and '"value": "proj-si"' in rendered
