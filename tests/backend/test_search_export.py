"""Results browser search and JSON/CIF/CSV export (next.md C1)."""

import csv
import io
import json
import zipfile

import pytest
from django.core.management import call_command

from backend.common.db import collection
from backend.integrations.mongodb.collections import AUDIT_LOGS, CALCULATIONS
from shared.enums import UserRole

from . import structures as st
from .helpers import complete_flow, detail, req, submitted, upload, vasp_task

C = "/api/v1/calculations"


@pytest.fixture
def finished(setup, gateway):
    """One completed static calculation on Si (with results read once) and one queued
    on NaCl."""
    client, user, mid = setup
    done = submitted(client, req(mid, ["static"]))
    complete_flow(
        gateway, {"relax": vasp_task(st.silicon()), "static": vasp_task(st.silicon())}
    )
    assert detail(client, done["calculation_id"])["status"] == "completed"
    client.get(f"{C}/{done['calculation_id']}/results/")  # caches result_summary
    nacl = upload(client, "nacl.cif", st.cif(st.rocksalt())).json()["material"][
        "material_id"
    ]
    queued = submitted(client, req(nacl, ["static"]))
    return client, user, done["calculation_id"], queued["calculation_id"]


def test_new_records_carry_search_fields(finished):
    _, _, done, queued = finished
    doc = collection(CALCULATIONS).find_one({"calculation_id": queued})
    assert doc["material"]["elements"] == ["Cl", "Na"]
    summary = collection(CALCULATIONS).find_one({"calculation_id": done})[
        "result_summary"
    ]
    assert summary["energy_ev"] == -43.4 and "convergence" in summary["available"]


@pytest.mark.parametrize(
    "params, expected",
    [
        ({}, {"done", "queued"}),
        ({"elements": "si"}, {"done"}),
        ({"elements": "Na,cl"}, {"queued"}),
        ({"elements": "Na Si"}, set()),
        ({"formula": "NaCl"}, {"queued"}),
        ({"status": "completed"}, {"done"}),
        ({"property": "static"}, {"done", "queued"}),
        ({"property": "phonons"}, set()),
        ({"program": "vasp"}, {"done", "queued"}),
        ({"has_results": "1"}, {"done"}),
    ],
)
def test_search_filters(finished, params, expected):
    client, _, done, queued = finished
    ids = {"done": done, "queued": queued}
    body = client.get(f"{C}/search/", params).json()
    assert {r["calculation_id"] for r in body["results"]} == {ids[e] for e in expected}


def test_search_rows_include_result_summary(finished):
    client, _, done, _ = finished
    row = next(
        r
        for r in client.get(f"{C}/search/").json()["results"]
        if r["calculation_id"] == done
    )
    assert (
        row["result_summary"]["energy_ev"] == -43.4
        and row["is_owner"]
        and row["elements"] == ["Si"]
    )


def test_search_validation(finished):
    client, *_ = finished
    assert client.get(f"{C}/search/", {"elements": "Xx1"}).status_code == 400
    assert client.get(f"{C}/search/", {"from": "29/11/2026"}).status_code == 400


def test_search_scope(finished, auth_client):
    client, owner, done, queued = finished
    other, _ = auth_client("ursula")
    assert other.get(f"{C}/search/").json()["count"] == 0
    erin, _ = auth_client("erin", role=UserRole.EXPERT)
    client.post(f"{C}/{done}/share/", {"usernames": ["erin"]}, format="json")
    assert [
        r["calculation_id"] for r in erin.get(f"{C}/search/").json()["results"]
    ] == [done]
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    assert admin.get(f"{C}/search/").json()["count"] == 2
    assert admin.get(f"{C}/search/", {"owner": owner.username}).json()["count"] == 2
    assert admin.get(f"{C}/search/", {"mine": "1"}).json()["count"] == 0


def test_export_json_cif_csv(finished):
    client, _, done, _ = finished
    resp = client.get(f"{C}/{done}/export/", {"as": "json"})
    assert (
        resp.status_code == 200
        and resp["Content-Disposition"] == f'attachment; filename="{done}.json"'
    )
    body = json.loads(resp.content)
    assert (
        body["calculation"]["calculation_id"] == done
        and body["results_overview"]["energy_ev"] == -43.4
    )
    assert "convergence" in body["results"] and body["structures"]["final"]

    cif = client.get(f"{C}/{done}/export/", {"as": "cif"})
    assert cif.status_code == 200 and b"_cell_length_a" in cif.content

    rows = list(
        csv.DictReader(
            io.StringIO(
                client.get(f"{C}/{done}/export/", {"as": "csv"}).content.decode()
            )
        )
    )
    assert rows[0]["calculation_id"] == done and float(rows[0]["energy_ev"]) == -43.4
    assert client.get(f"{C}/{done}/export/", {"as": "xml"}).status_code == 400
    assert (
        collection(AUDIT_LOGS).count_documents({"action": "calculation.exported"}) == 3
    )


def test_bulk_export(finished):
    client, _, done, queued = finished
    resp = client.post(
        f"{C}/export/", {"ids": [done, queued], "format": "csv"}, format="json"
    )
    rows = list(csv.DictReader(io.StringIO(resp.content.decode())))
    assert [r["calculation_id"] for r in rows] == [done, queued] and rows[1][
        "energy_ev"
    ] == ""

    archive = zipfile.ZipFile(
        io.BytesIO(
            client.post(
                f"{C}/export/", {"ids": [done, queued], "format": "cif"}, format="json"
            ).content
        )
    )
    # the queued calculation has no calculated structure yet: its input structure is
    # exported
    assert sorted(archive.namelist()) == sorted([f"{done}.cif", f"{queued}.cif"])

    assert (
        client.post(
            f"{C}/export/", {"ids": [], "format": "csv"}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"{C}/export/", {"ids": ["calc-nope"], "format": "csv"}, format="json"
        ).status_code
        == 404
    )


def test_export_hidden_from_other_users(finished, auth_client):
    _, _, done, _ = finished
    other, _ = auth_client("mallory")
    assert other.get(f"{C}/{done}/export/", {"as": "json"}).status_code == 404
    assert (
        other.post(
            f"{C}/export/", {"ids": [done], "format": "csv"}, format="json"
        ).status_code
        == 404
    )


def test_backfill_command(finished):
    _, _, done, _ = finished
    collection(CALCULATIONS).update_one(
        {"calculation_id": done},
        {"$unset": {"material.elements": "", "result_summary": ""}},
    )
    out = io.StringIO()
    call_command("backfill_search_fields", "--results", stdout=out)
    doc = collection(CALCULATIONS).find_one({"calculation_id": done})
    assert (
        doc["material"]["elements"] == ["Si"]
        and doc["result_summary"]["energy_ev"] == -43.4
    )
    assert "Search fields added to 1" in out.getvalue()
