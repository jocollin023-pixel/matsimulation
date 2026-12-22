"""External materials database: HTTP client contract and import by ID (next.md C4)."""

import pytest
import requests
from django.conf import settings

from backend.common.db import collection
from backend.integrations.materials_db.client import (
    HttpMaterialsDb,
    MaterialNotFound,
    MaterialsDbError,
    MaterialsDbSettings,
    MaterialsDbUnavailable,
    override_client,
)
from backend.integrations.mongodb.collections import AUDIT_LOGS

from . import structures as st
from .fake_materials_db import FakeMaterialsDb

IMPORT = "/api/v1/materials/import/"


# --- HTTP client ----------------------------------------------------------------------


class FakeResp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class FakeSession:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def client(replies, **kw):
    session = FakeSession(replies)
    cfg = MaterialsDbSettings(base_url="https://db.example/", api_key="k3y", **kw)
    return HttpMaterialsDb(cfg, session=session), session


def entry(material_id="mp-149"):
    return {
        "id": material_id,
        "formula": "Si2",
        "structure": st.silicon().as_dict(),
        "source": "db",
        "updated_at": "2026-11-01",
    }


def test_get_structure_sends_key_and_parses():
    db, session = client([FakeResp(200, entry())])
    result = db.get_structure("mp-149")
    assert result.id == "mp-149" and result.structure["@class"] == "Structure"
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("GET", "https://db.example/api/v1/structures/mp-149")
    assert kwargs["headers"]["X-API-Key"] == "k3y" and kwargs["timeout"] == 10.0


def test_batch_splits_found_and_missing():
    db, session = client(
        [FakeResp(200, {"results": [entry("a-1")], "missing": ["b-2"]})]
    )
    found, missing = db.get_structures(["a-1", "b-2", "bad id!"])
    assert [f.id for f in found] == ["a-1"] and set(missing) == {"b-2", "bad id!"}
    assert session.calls[0][2]["json"] == {"ids": ["a-1", "b-2"]}


@pytest.mark.parametrize(
    "reply, error",
    [
        (FakeResp(404, {}), MaterialNotFound),
        (FakeResp(503, {}), MaterialsDbUnavailable),
        (FakeResp(401, {}), MaterialsDbUnavailable),
        (requests.ConnectionError("refused"), MaterialsDbUnavailable),
        (FakeResp(200, None), MaterialsDbError),
        (FakeResp(200, {"id": "mp-149", "structure": "nope"}), MaterialsDbError),
        (
            FakeResp(200, {"id": "mp-149", "structure": {"@class": "Molecule"}}),
            MaterialsDbError,
        ),
    ],
)
def test_errors_are_classified(reply, error):
    db, _ = client([reply])
    with pytest.raises(error):
        db.get_structure("mp-149")


def test_unconfigured_client_is_unavailable():
    db = HttpMaterialsDb(MaterialsDbSettings(base_url=""), session=FakeSession([]))
    with pytest.raises(MaterialsDbUnavailable):
        db.get_structure("mp-149")


# --- import endpoint ------------------------------------------------------------------


@pytest.fixture
def fake_db(monkeypatch):
    monkeypatch.setitem(settings.MATERIALS_DB, "URL", "https://db.example")
    fake = FakeMaterialsDb(
        {
            "mp-149": st.silicon().as_dict(),
            "mp-22862": st.rocksalt().as_dict(),
            "too-close": _too_close(),
        }
    )
    override_client(fake)
    yield fake
    override_client(None)


def _too_close():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(4.0), ["Si", "Si"], [[0, 0, 0], [0.01, 0, 0]]
    ).as_dict()


def test_import_reports_each_id(auth_client, fake_db):
    client_, user = auth_client()
    resp = client_.post(
        IMPORT,
        {"ids": ["mp-149", "mp-404", "too-close", "mp-22862", "bad id!"]},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    results = {r["db_id"]: r for r in resp.json()["results"]}
    assert resp.json()["imported"] == 2
    assert (
        results["mp-149"]["ok"]
        and results["mp-149"]["material"]["source"]["db_id"] == "mp-149"
    )
    assert results["mp-149"]["material"]["name"].endswith("(mp-149)")
    assert not results["mp-404"]["ok"] and "Not found" in results["mp-404"]["error"]
    assert not results["too-close"]["ok"] and "apart" in results["too-close"]["error"]
    assert not results["bad id!"]["ok"]
    assert collection(AUDIT_LOGS).count_documents({"action": "material.imported"}) == 2
    # the imported material is a normal material of the user
    mid = results["mp-149"]["material"]["material_id"]
    assert client_.get(f"/api/v1/materials/{mid}/structure/").status_code == 200


def test_reimport_is_deduplicated(auth_client, fake_db):
    client_, _ = auth_client()
    first = client_.post(IMPORT, {"ids": ["mp-149"]}, format="json").json()["results"][
        0
    ]
    again = client_.post(IMPORT, {"ids": ["mp-149"]}, format="json").json()["results"][
        0
    ]
    assert (
        again["duplicate"]
        and again["material"]["material_id"] == first["material"]["material_id"]
    )


def test_import_validation_and_outage(auth_client, fake_db, monkeypatch):
    client_, _ = auth_client()
    assert client_.post(IMPORT, {"ids": []}, format="json").status_code == 400
    monkeypatch.setitem(settings.MATERIALS_DB, "MAX_IMPORT", 2)
    assert (
        client_.post(IMPORT, {"ids": ["a-1", "a-2", "a-3"]}, format="json").status_code
        == 400
    )
    fake_db.unavailable = True
    resp = client_.post(IMPORT, {"ids": ["mp-149"]}, format="json")
    assert (
        resp.status_code == 503
        and resp.json()["error"]["code"] == "materials_db_unavailable"
    )


def test_import_status_endpoint(auth_client, monkeypatch):
    client_, _ = auth_client()
    monkeypatch.setitem(settings.MATERIALS_DB, "URL", "")
    assert client_.get(IMPORT).json() == {"enabled": False}
    monkeypatch.setitem(settings.MATERIALS_DB, "URL", "https://db.example")
    assert client_.get(IMPORT).json() == {"enabled": True}
