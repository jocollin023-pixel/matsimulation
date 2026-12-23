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
    def _make(
        username="alice",
        password=PASSWORD,
        *,
        role=UserRole.USER,
        status=AccountStatus.ACTIVE,
        full_name="Alice Example",
        company="Acme Labs",
        position="Researcher",
    ):
        return UserRepository().create(
            username=username,
            password_hash=make_password(password),
            full_name=full_name,
            company=company,
            position=position,
            role=role,
            status=status,
        )

    return _make


def login_tokens(api: APIClient, username: str, password: str = PASSWORD) -> dict:
    resp = api.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password},
        format="json",
    )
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
def reference_cluster(monkeypatch):
    """Cluster limits of the API-level property tests: 8 nodes x 32 cores, 48 h (the
    same as ``LIMITS`` in test_programs.py), independent of the site default in
    ``settings.CLUSTER_LIMITS``. The catalog's default estimates of the heaviest
    supercell stages (MD, NEB) exceed 48 h per job on a smaller cluster, and these
    tests check planning and building, not cluster capacity."""
    from django.conf import settings

    monkeypatch.setattr(
        settings,
        "CLUSTER_LIMITS",
        {
            **settings.CLUSTER_LIMITS,
            "CORES_PER_NODE": 32,
            "MAX_NODES": 8,
            "MAX_CONCURRENT_JOBS": 8,
            "MAX_WALLTIME_HOURS": 48.0,
            "SINGLE_NODE_WALLTIME_HOURS": 12.0,
        },
    )


@pytest.fixture
def catalog():
    from io import StringIO

    from django.core.management import call_command

    call_command("seed_catalog", stdout=StringIO())


# --- calculations (shared by the submission, results, admin and program tests) --------


@pytest.fixture
def gateway():
    """A fake jobflow-remote gateway in place of the real one."""
    from backend.integrations.jobflow_remote.gateway import override_gateway

    from .fake_gateway import FakeGateway

    fake = FakeGateway()
    override_gateway(fake)
    yield fake
    override_gateway(None)


@pytest.fixture(autouse=True)
def no_sync_throttle(monkeypatch):
    """Status sync on every read (tests that check the throttle set their own
    interval)."""
    from django.conf import settings

    monkeypatch.setitem(settings.JOBFLOW_REMOTE, "STATUS_SYNC_MIN_INTERVAL_SECONDS", 0)


@pytest.fixture
def setup(auth_client, catalog, gateway):
    """(client, user, material id) of an expert with silicon uploaded. Experts'
    calculations go straight to the queue; the approval gate for plain users is
    tested in test_approval.py."""
    from . import structures as st
    from .helpers import upload

    client, user = auth_client(role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    return client, user, mid


@pytest.fixture
def expert(auth_client, catalog, gateway):
    """(client, user) of an expert named erin."""
    return auth_client("erin", role=UserRole.EXPERT)


@pytest.fixture
def three(expert):
    """Material ids of three structures uploaded by ``expert`` (silicon, rock salt,
    iron)."""
    from . import structures as st
    from .helpers import add_structures, zip_of

    client, _ = expert
    results = add_structures(
        client,
        files=[
            {"filename": "si.cif", "content": st.cif(st.silicon())},
            {"filename": "POSCAR", "content": st.poscar(st.rocksalt())},
        ],
        zip=zip_of({"fe.cif": st.cif(st.iron()), "notes.txt": "hello"}),
    )
    ok = [r for r in results if r["ok"]]
    assert len(ok) == 3
    return [r["material"]["material_id"] for r in ok]


@pytest.fixture
def pseudo_root(tmp_path, monkeypatch):
    """A fake SSSP_efficiency pseudopotential library (QE_PSEUDO_DIR)."""
    from backend.engines.workflow.adapters.qe import inputs

    lib = tmp_path / "pseudo" / "SSSP_efficiency"
    lib.mkdir(parents=True)
    for name in ("Cu_pbe_v1.2.uspp.F.UPF", "si_pbe_v1.uspp.F.UPF", "Si.extra.txt"):
        (lib / name).write_text("fake")
    monkeypatch.setenv(inputs.PSEUDO_ENV, str(tmp_path / "pseudo"))
    return lib
