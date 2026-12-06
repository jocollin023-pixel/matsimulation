"""Projects: named groups of a user's calculations (jobs)."""

import pytest

from backend.common.db import collection
from backend.integrations.mongodb.collections import AUDIT_LOGS, CALCULATIONS
from shared.enums import UserRole

from .test_batches import submit_batch, three  # noqa: F401  (fixture)
from .test_catalog_and_requests import req
from .test_submission import gateway, no_sync_throttle, setup, submit, submitted  # noqa: F401  (fixtures)

P = "/api/v1/projects"
CALCS = "/api/v1/calculations/"


def projects(client) -> dict:
    resp = client.get(f"{P}/")
    assert resp.status_code == 200, resp.json()
    return {p["name"]: p for p in resp.json()["results"]}


def create(client, name, description=""):
    resp = client.post(f"{P}/", {"name": name, "description": description}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()["project"]


def jobs_of(client, project_id) -> list[str]:
    resp = client.get(CALCS, {"project": project_id})
    assert resp.status_code == 200, resp.json()
    return [r["calculation_id"] for r in resp.json()["results"]]


def test_every_user_has_a_default_project(auth_client):
    client, _ = auth_client("dora")
    listed = projects(client)
    assert list(listed) == ["Default project"] and listed["Default project"]["is_default"]
    assert listed["Default project"]["jobs"]["total"] == 0
    assert len(projects(client)) == 1                                   # created once


def test_create_rename_and_validate(auth_client):
    client, _ = auth_client("dora")
    proj = create(client, "  Silicon   study ", "Band gaps")
    assert proj["name"] == "Silicon study" and proj["description"] == "Band gaps" and not proj["is_default"]
    assert client.post(f"{P}/", {"name": "silicon STUDY"}, format="json").status_code == 409
    assert client.post(f"{P}/", {"name": "  "}, format="json").status_code == 400
    assert client.post(f"{P}/", {"name": "x" * 101}, format="json").status_code == 400
    resp = client.patch(f"{P}/{proj['project_id']}/", {"name": "Si gaps"}, format="json")
    assert resp.status_code == 200 and resp.json()["project"]["name"] == "Si gaps"
    assert collection(AUDIT_LOGS).find_one({"action": "project.created", "target_id": proj["project_id"]})


def test_projects_are_private(auth_client):
    alice, _ = auth_client("alice")
    bob, _ = auth_client("bob")
    proj = create(alice, "Secret")
    assert bob.get(f"{P}/{proj['project_id']}/").status_code == 404
    assert bob.patch(f"{P}/{proj['project_id']}/", {"name": "x"}, format="json").status_code == 404
    assert bob.delete(f"{P}/{proj['project_id']}/").status_code == 404
    assert bob.get(CALCS, {"project": proj["project_id"]}).status_code == 404
    assert "Secret" not in projects(bob)


def test_submit_into_a_project_and_move_jobs(setup):
    client, user, mid = setup
    proj = create(client, "Silicon study")
    inside = submitted(client, {**req(mid, ["static"]), "project_id": proj["project_id"]})
    outside = submitted(client, req(mid))
    assert inside["project_id"] == proj["project_id"]
    default = projects(client)["Default project"]
    assert outside["project_id"] == default["project_id"]
    assert jobs_of(client, proj["project_id"]) == [inside["calculation_id"]]
    assert jobs_of(client, default["project_id"]) == [outside["calculation_id"]]
    listed = projects(client)
    assert listed["Silicon study"]["jobs"]["total"] == 1 and listed["Silicon study"]["last_submitted_at"]

    # a project that is not the user's is refused
    assert submit(client, {**req(mid, ["static", "band_structure"]), "project_id": "proj-nothere"}).status_code == 400

    # older calculations without a project belong to the default project
    collection(CALCULATIONS).update_one({"calculation_id": outside["calculation_id"]}, {"$unset": {"project_id": 1}})
    assert jobs_of(client, default["project_id"]) == [outside["calculation_id"]]

    resp = client.post(f"{P}/{proj['project_id']}/jobs/", {"calculation_ids": [outside["calculation_id"]]},
                       format="json")
    assert resp.status_code == 200 and resp.json()["moved"] == 1
    assert resp.json()["project"]["jobs"]["total"] == 2
    assert sorted(jobs_of(client, proj["project_id"])) == sorted([inside["calculation_id"],
                                                                   outside["calculation_id"]])
    assert client.post(f"{P}/{proj['project_id']}/jobs/", {"calculation_ids": []}, format="json").status_code == 400


def test_only_own_jobs_can_be_moved(setup, auth_client):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    bob, _ = auth_client("bob")
    target = create(bob, "Mine")
    resp = bob.post(f"{P}/{target['project_id']}/jobs/", {"calculation_ids": [calc["calculation_id"]]}, format="json")
    assert resp.status_code == 200 and resp.json()["moved"] == 0


def test_deleting_a_project_keeps_its_jobs(setup):
    client, _, mid = setup
    proj = create(client, "Temporary")
    calc = submitted(client, {**req(mid, ["static"]), "project_id": proj["project_id"]})
    default = projects(client)["Default project"]
    assert client.delete(f"{P}/{default['project_id']}/").status_code == 409
    resp = client.delete(f"{P}/{proj['project_id']}/")
    assert resp.status_code == 200 and resp.json()["moved"] == 1
    assert "Temporary" not in projects(client)
    assert jobs_of(client, default["project_id"]) == [calc["calculation_id"]]


def test_a_batch_goes_into_one_project(expert, three):  # noqa: F811
    client, _ = expert
    proj = create(client, "Screening")
    resp = submit_batch(client, three, project_id=proj["project_id"])
    assert resp.status_code == 201, resp.json()
    assert len(jobs_of(client, proj["project_id"])) == 3
    assert projects(client)["Screening"]["jobs"]["total"] == 3


@pytest.fixture
def expert(auth_client, catalog, gateway):  # noqa: F811
    client, user = auth_client("erin", role=UserRole.EXPERT)
    return client, user

