"""Optional tests against a real MongoDB server (mongomock cannot prove server
behaviour).

Skipped unless MONGODB_TEST_URI is set, e.g.:

    MONGODB_TEST_URI=mongodb://127.0.0.1:27017 pytest tests/backend/test_real_mongodb.py

Each run uses a throwaway database named ``mp_test_<random>`` and drops only that
database afterwards. Never point this at a production database name.
"""

import os
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from pymongo import MongoClient
from rest_framework.test import APIClient

from backend.common.timeutils import utc_now
from backend.integrations.mongodb.client import override_client
from backend.integrations.mongodb.indexes import ensure_indexes, inspect_database

from .conftest import PASSWORD

URI = os.environ.get("MONGODB_TEST_URI")
pytestmark = pytest.mark.skipif(not URI, reason="MONGODB_TEST_URI not set")


@pytest.fixture
def real_db(monkeypatch):
    client = MongoClient(URI, tz_aware=True, serverSelectionTimeoutMS=3000)
    name = f"mp_test_{uuid.uuid4().hex[:12]}"
    override_client(client)
    monkeypatch.setitem(settings.MONGODB, "APP_DB", name)
    db = client[name]
    ensure_indexes(db, "app_")
    yield db
    assert name.startswith("mp_test_")  # never drop anything else
    client.drop_database(name)
    override_client(None)
    client.close()


def test_server_version_and_indexes(real_db):
    version = real_db.client.server_info()["version"]
    assert int(version.split(".")[0]) >= 6
    info = real_db["app_auth_sessions"].index_information()
    assert info["ttl_expires_at"]["expireAfterSeconds"] == 0
    assert info["uniq_sid"]["unique"] is True
    ensure_indexes(real_db, "app_")  # idempotent on a real server
    assert inspect_database(real_db, "app_").planned_new_collections == []


def test_full_auth_flow_on_real_server(real_db):
    api = APIClient()
    resp = api.post(
        "/api/v1/auth/register/",
        {
            "username": "realuser",
            "password": PASSWORD,
            "full_name": "Real User",
            "company": "Lab",
            "position": "PI",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    # unique index enforced by the server
    assert (
        api.post(
            "/api/v1/auth/register/",
            {"username": "RealUser", "password": PASSWORD, "full_name": "X"},
            format="json",
        ).status_code
        == 409
    )

    tokens = api.post(
        "/api/v1/auth/login/",
        {"username": "realuser", "password": PASSWORD},
        format="json",
    ).json()
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert client.get("/api/v1/auth/me/").json()["user"]["company"] == "Lab"

    refreshed = api.post(
        "/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json"
    )
    assert refreshed.status_code == 200
    # ms precision round-trip
    assert refreshed.json()["refresh_expires_at"] == tokens["refresh_expires_at"]

    session = real_db["app_auth_sessions"].find_one({})
    assert session["expires_at"].tzinfo is not None
    assert session["expires_at"] > utc_now() + timedelta(hours=1)

    assert client.post("/api/v1/auth/logout/").status_code == 204
    assert client.get("/api/v1/auth/me/").status_code == 401
    assert real_db["app_auth_sessions"].count_documents({}) == 0


def test_rate_limit_counters_on_real_server(real_db):
    api = APIClient()
    for _ in range(3):
        api.post(
            "/api/v1/auth/login/",
            {"username": "nobody", "password": "x" * 12},
            format="json",
        )
    doc = real_db["app_rate_limits"].find_one({"key": {"$regex": "^auth_login:"}})
    assert doc["count"] == 3 and doc["expires_at"] > utc_now()
