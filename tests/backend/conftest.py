"""Backend test setup. Runs in the backend venv: ``pytest tests/backend``.

MongoDB is replaced by mongomock (in-memory, test-only) for every test.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["APP_ENV"] = "testing"
os.environ["DJANGO_SETTINGS_MODULE"] = "backend.config.settings"

import django  # noqa: E402

django.setup()

import mongomock  # noqa: E402
import pytest  # noqa: E402
from django.contrib.auth.hashers import make_password  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from backend.apps.users.repository import UserRepository  # noqa: E402
from backend.common.db import app_db, collection, mongo_settings  # noqa: E402
from backend.integrations.mongodb.client import override_client  # noqa: E402
from backend.integrations.mongodb.indexes import ensure_indexes  # noqa: E402
from shared.enums import AccountStatus, UserRole  # noqa: E402

PASSWORD = "Correct-Horse-Battery-42"


@pytest.fixture(autouse=True)
def mongo():
    client = mongomock.MongoClient(tz_aware=True)
    override_client(client)
    ensure_indexes(app_db(), mongo_settings().collection_prefix)
    yield client
    override_client(None)


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def make_user():
    def _make(username="alice", password=PASSWORD, *, role=UserRole.USER, status=AccountStatus.ACTIVE,
              full_name="Alice Example", company="Acme Labs", position="Researcher"):
        return UserRepository().create(username=username, password_hash=make_password(password),
                                       full_name=full_name, company=company, position=position,
                                       role=role, status=status)
    return _make


def login_tokens(api: APIClient, username: str, password: str = PASSWORD) -> dict:
    resp = api.post("/api/v1/auth/login/", {"username": username, "password": password}, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def login(api: APIClient, username: str, password: str = PASSWORD) -> str:
    """Return the access token."""
    return login_tokens(api, username, password)["access"]


@pytest.fixture
def auth_client(make_user):
    """Return (client, user) logged in as a fresh user."""
    def _auth(username="alice", **kwargs):
        user = make_user(username, **kwargs)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login(client, username)}")
        return client, user
    return _auth


@pytest.fixture
def col():
    return collection


@pytest.fixture
def catalog():
    from io import StringIO

    from django.core.management import call_command
    call_command("seed_catalog", stdout=StringIO())
