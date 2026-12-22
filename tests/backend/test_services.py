"""Service registry, engine registry and the example "hello" service (next.md A2)."""

import pytest

from backend.engines.base import TaskEngine, TaskState
from backend.engines.echo import EchoEngine
from backend.engines.registry import get_engine, override_engine, register_engine
from backend.integrations.jobflow_remote.gateway import override_gateway
from backend.services.base import Mount, NavEntry, ServiceDescriptor
from backend.services.registry import load_services, visible_services
from shared.enums import UserRole, role_at_least

from .fake_gateway import FakeGateway


def test_configured_services_are_loaded():
    services = load_services()
    assert {"calculations", "cluster", "hello"} <= set(services)


def test_existing_api_paths_are_unchanged(auth_client):
    client, _ = auth_client()
    # Mounted by the calculations and cluster services; same URLs as before the
    # registry.
    for url in (
        "/api/v1/calculations/",
        "/api/v1/modeling-programs/",
        "/api/v1/cluster/summary/",
    ):
        assert client.get(url).status_code != 404, url


def test_services_endpoint_lists_navigation(auth_client):
    client, _ = auth_client()
    body = client.get("/api/v1/services/").json()
    ids = [s["id"] for s in body["services"]]
    assert "calculations" in ids
    calc = next(s for s in body["services"] if s["id"] == "calculations")
    assert [n["path"] for n in calc["nav"]] == [
        "/dashboard",
        "/projects",
        "/submit",
        "/jobs",
        "/batches",
        "/results",
    ]


def test_services_endpoint_requires_login(api):
    assert api.get("/api/v1/services/").status_code == 401


def test_service_visibility_follows_role():
    admin_only = ServiceDescriptor(
        id="x",
        name="X",
        required_role=UserRole.ADMIN,
        nav=(NavEntry("X", "/x"), NavEntry("Y", "/y", min_role=UserRole.ADMIN)),
    )
    assert not admin_only.visible_to(UserRole.USER)
    assert admin_only.visible_to(UserRole.ADMIN)
    open_service = ServiceDescriptor(
        id="o",
        name="O",
        nav=(NavEntry("A", "/a"), NavEntry("B", "/b", min_role=UserRole.ADMIN)),
    )
    assert [n["path"] for n in open_service.to_public_dict(UserRole.USER)["nav"]] == [
        "/a"
    ]
    assert [n["path"] for n in open_service.to_public_dict(UserRole.ADMIN)["nav"]] == [
        "/a",
        "/b",
    ]
    assert all(s.visible_to(UserRole.USER) for s in visible_services(UserRole.USER))


def test_role_ranking():
    assert role_at_least(UserRole.ADMIN, UserRole.USER)
    assert not role_at_least(UserRole.USER, UserRole.ADMIN)
    assert not role_at_least("nonsense", UserRole.USER)


def test_hello_service_round_trip(auth_client):
    client, _ = auth_client()
    created = client.post("/api/v1/hello/tasks/", {"message": "hi"}, format="json")
    assert created.status_code == 201
    task = client.get(f"/api/v1/hello/tasks/{created.json()['handle']}/").json()
    assert task["state"] == "completed" and task["result"] == {"echo": "HI"}
    assert client.get("/api/v1/hello/tasks/missing/").status_code == 404


def test_echo_engine_is_a_task_engine():
    engine = EchoEngine()
    assert isinstance(engine, TaskEngine)
    handle = engine.submit({"message": 3})
    assert engine.status(handle).state == TaskState.FAILED


def test_engine_override_and_duplicate_registration():
    fake = EchoEngine()
    override_engine("echo", fake)
    try:
        assert get_engine("echo") is fake
    finally:
        override_engine("echo", None)
    assert get_engine("echo") is not fake
    with pytest.raises(ValueError):
        register_engine("echo", EchoEngine)


def test_calculations_engine_uses_gateway_override():
    fake = FakeGateway()
    override_gateway(fake)
    try:
        assert get_engine("jobflow_remote").gateway() is fake
        assert get_engine("jobflow_remote").health()["available"] is True
    finally:
        override_gateway(None)


def test_duplicate_mount_prefix_is_rejected(monkeypatch):
    from backend.services import registry

    clash = ServiceDescriptor(
        id="clash",
        name="Clash",
        mounts=(Mount("calculations/", "backend.apps.hello.urls"),),
    )
    monkeypatch.setitem(registry._services, "clash", clash)
    with pytest.raises(ValueError):
        registry.service_urlpatterns()
