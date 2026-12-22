"""Phase 6: administration API (users, catalog, workflows, calculations, policies,
cluster, audit)."""

import pytest
from django.conf import settings
from rest_framework.test import APIClient

from backend.apps.cluster import monitor as monitor_module
from backend.common.db import collection
from backend.integrations.mongodb.collections import (
    AUDIT_LOGS,
    CALCULATIONS,
    MODELING_PROGRAMS,
    PROPERTIES,
)
from backend.integrations.slurm_monitoring import parsers
from shared.enums import UserRole

from . import structures as st
from .conftest import PASSWORD, login
from .helpers import req, submit, submitted, upload

ADMIN = "/api/v1/admin"


def test_platform_statistics(admin, auth_client, gateway):  # noqa: F811
    from datetime import timedelta

    from backend.common.timeutils import utc_now

    admin_client, _ = admin
    erin, _ = auth_client("erin", role=UserRole.EXPERT)
    gina, _ = auth_client("gina")
    mid = upload(erin, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    done = submitted(erin, req(mid, ["static"]))
    submitted(erin, req(mid))
    gmid = upload(gina, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    submitted(gina, req(gmid, ["static"]))  # a plain user's: awaiting approval
    now = utc_now()
    collection(CALCULATIONS).update_one(
        {"calculation_id": done["calculation_id"]},
        {
            "$set": {
                "status": "completed",
                "started_at": now - timedelta(minutes=30),
                "completed_at": now,
            }
        },
    )
    collection(CALCULATIONS).insert_one(
        {
            "calculation_id": "calc-old",
            "owner_id": "x",
            "status": "failed",
            "submitted_at": now - timedelta(days=60),
            "properties": ["static"],
        }
    )

    body = admin_client.get(f"{ADMIN}/stats/", {"days": 30}).json()
    calcs = body["calculations"]
    assert (
        calcs["submitted"] == 3
        and calcs["by_group"]["completed"] == 1
        and calcs["by_group"]["pending"] == 1
    )
    assert calcs["success_rate"] == 100.0 and calcs["avg_runtime_minutes"] == 30.0
    assert calcs["by_program"] == [{"name": "vasp", "count": 3}]
    assert {"name": "static", "count": 2} in calcs["by_property"]
    assert (
        len(calcs["daily"]) == 30
        and calcs["daily"][-1]["submitted"] == 3
        and calcs["daily"][-1]["completed"] == 1
    )
    assert [u["username"] for u in calcs["top_users"]] == ["erin", "gina"] and calcs[
        "top_users"
    ][0]["completed"] == 1
    assert (
        body["users"]["total"] == 3
        and body["users"]["submitting"] == 2
        and body["users"]["by_role"]["expert"] == 1
    )
    assert body["now"]["pending_approvals"] == 1 and body["totals"]["calculations"] == 4
    assert body["totals"]["materials"] == 2
    assert (
        admin_client.get(f"{ADMIN}/stats/", {"days": 365}).json()["calculations"][
            "submitted"
        ]
        == 4
    )
    assert admin_client.get(f"{ADMIN}/stats/", {"days": 12}).status_code == 400


@pytest.fixture
def admin(auth_client, catalog):
    client, user = auth_client("root", role=UserRole.ADMIN)
    return client, user


def actions():
    return [a["action"] for a in collection(AUDIT_LOGS).find().sort("created_at", 1)]


# --- access ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "users/",
        "catalog/",
        "workflows/",
        "calculations/",
        "policies/",
        "usage/",
        "stats/",
        "cluster/queue/",
        "cluster/health/",
        "audit-logs/",
    ],
)
def test_admin_endpoints_require_admin_role(auth_client, catalog, path):
    client, _ = auth_client()
    assert client.get(f"{ADMIN}/{path}").status_code == 403
    assert APIClient().get(f"{ADMIN}/{path}").status_code == 401


# --- users (5.1) ----------------------------------------------------------------------


def test_user_search_and_detail(admin, make_user):
    client, _ = admin
    make_user(
        "bob", full_name="Bob Builder", company="Quantum Corp", position="Engineer"
    )
    make_user("carol", full_name="Carol", company="Acme", position="Physicist")

    def names(query):
        results = client.get(f"{ADMIN}/users/", {"search": query}).json()["results"]
        return {user["username"] for user in results}

    assert (
        names("quantum") == {"bob"}
        and names("physic") == {"carol"}
        and names("BUILDER") == {"bob"}
    )
    assert names(".*") == set()  # regex characters are escaped
    bob = client.get(f"{ADMIN}/users/", {"search": "bob"}).json()["results"][0]
    detail = client.get(f"{ADMIN}/users/{bob['id']}/").json()
    assert detail["user"]["company"] == "Quantum Corp" and "password_hash" not in str(
        detail
    )
    assert (
        detail["calculations"]["total"] == 0 and detail["credits"]["available"] is False
    )
    assert client.get(f"{ADMIN}/users/000000000000000000000000/").status_code == 404


def test_disable_revokes_sessions_and_blocks_login(admin, make_user):
    client, _ = admin
    bob = make_user("bob")
    bob_client = APIClient()
    bob_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login(bob_client, 'bob')}")
    assert bob_client.get("/api/v1/auth/me/").status_code == 200
    resp = client.patch(
        f"{ADMIN}/users/{bob.id}/", {"status": "disabled"}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["user"]["status"] == "disabled"
    assert bob_client.get("/api/v1/auth/me/").status_code == 401  # session revoked
    assert (
        APIClient()
        .post(
            "/api/v1/auth/login/",
            {"username": "bob", "password": PASSWORD},
            format="json",
        )
        .status_code
        == 403
    )
    client.patch(f"{ADMIN}/users/{bob.id}/", {"status": "active"}, format="json")
    assert (
        APIClient()
        .post(
            "/api/v1/auth/login/",
            {"username": "bob", "password": PASSWORD},
            format="json",
        )
        .status_code
        == 200
    )
    assert "user.disabled" in actions() and "user.enabled" in actions()


def test_role_changes_and_admin_safeguards(admin, make_user):
    client, root = admin
    bob = make_user("bob")
    assert (
        client.patch(
            f"{ADMIN}/users/{root.id}/", {"role": "user"}, format="json"
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"{ADMIN}/users/{root.id}/", {"status": "disabled"}, format="json"
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"{ADMIN}/users/{bob.id}/", {"role": "superuser"}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"{ADMIN}/users/{bob.id}/", {"password_hash": "x"}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"{ADMIN}/users/{bob.id}/", {"role": "admin"}, format="json"
        ).json()["user"]["role"]
        == "admin"
    )
    # with a second admin, root may now be demoted by bob
    bob_client = APIClient()
    bob_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login(bob_client, 'bob')}")
    assert (
        bob_client.patch(
            f"{ADMIN}/users/{root.id}/", {"role": "user"}, format="json"
        ).status_code
        == 200
    )
    # bob is now the last active admin
    assert (
        bob_client.patch(
            f"{ADMIN}/users/{bob.id}/", {"role": "user"}, format="json"
        ).status_code
        == 409
    )
    roles = list(collection(AUDIT_LOGS).find({"action": "user.role_changed"}))
    assert {(r["details"]["from"], r["details"]["to"]) for r in roles} == {
        ("user", "admin"),
        ("admin", "user"),
    }


def test_admin_password_reset(admin, make_user):
    client, _ = admin
    bob = make_user("bob")
    url = f"{ADMIN}/users/{bob.id}/reset-password/"
    assert client.post(url, {"new_password": "short"}, format="json").status_code == 400
    assert client.post(url, {"new_password": "bob"}, format="json").status_code == 400
    resp = client.post(url, {"new_password": "Fresh-Lattice-Phonon-42"}, format="json")
    assert resp.status_code == 200
    anon = APIClient()
    assert (
        anon.post(
            "/api/v1/auth/login/",
            {"username": "bob", "password": PASSWORD},
            format="json",
        ).status_code
        == 401
    )
    assert (
        anon.post(
            "/api/v1/auth/login/",
            {"username": "bob", "password": "Fresh-Lattice-Phonon-42"},
            format="json",
        ).status_code
        == 200
    )
    entry = collection(AUDIT_LOGS).find_one({"action": "user.password_reset"})
    assert entry["details"]["via"] == "admin interface" and "Fresh" not in str(entry)


# --- catalog (5.2, 5.3) ---------------------------------------------------------------


def test_catalog_overview_includes_disabled_entries(admin):
    client, _ = admin
    collection(PROPERTIES).update_one(
        {"program_id": "vasp", "property_id": "dos"}, {"$set": {"enabled": False}}
    )
    body = client.get(f"{ADMIN}/catalog/").json()
    vasp = next(p for p in body["programs"] if p["program_id"] == "vasp")
    assert vasp["adapter_registered"] and "nscf_line" in vasp["adapter_stages"]
    assert any(
        p["property_id"] == "dos" and p["enabled"] is False for p in vasp["properties"]
    )
    assert {"cp2k", "abinit", "aims", "forcefields", "qe", "lammps"} <= set(
        body["registered_adapters"]
    )


def test_program_update_is_validated_and_audited(admin):
    client, _ = admin
    url = f"{ADMIN}/catalog/programs/vasp/"
    ok = client.patch(
        url,
        {
            "description": "VASP 6.4 on the cluster",
            "credits_per_core_hour": 1.5,
            "max_sites": 150,
            "exec_config": "vasp_6.4",
            "estimation_model": {
                "stage_core_hours": {"relax": 5.0},
                "size_exponent": 2.2,
            },
        },
        format="json",
    )
    assert ok.status_code == 200, ok.json()
    doc = collection(MODELING_PROGRAMS).find_one({"program_id": "vasp"})
    assert (
        doc["pricing"]["credits_per_core_hour"] == 1.5
        and doc["resource_constraints"]["max_sites"] == 150
    )
    assert (
        doc["execution"]["exec_config"] == "vasp_6.4"
        and doc["estimation_model"]["stage_core_hours"]["relax"] == 5.0
    )
    # other stages untouched
    assert doc["estimation_model"]["stage_core_hours"]["static"] == 1.0
    bad = client.patch(
        url,
        {
            "credits_per_core_hour": -1,
            "exec_config": "x; rm -rf /",
            "estimation_model": {"stage_core_hours": {"made_up": 1}},
            "workflow_implementation": "cp2k",
            "parameter_schema": [{"key": "new_param", "default": 1}],
        },
        format="json",
    )
    assert bad.status_code == 400
    assert set(bad.json()["error"]["details"]) >= {
        "credits_per_core_hour",
        "exec_config",
        "workflow_implementation",
        "estimation_model.stage_core_hours.made_up",
        "parameter_schema.new_param",
    }
    entry = collection(AUDIT_LOGS).find_one({"action": "catalog.program_updated"})
    assert entry["details"]["changes"]["pricing.credits_per_core_hour"] == {
        "from": 1.0,
        "to": 1.5,
    }


def test_parameter_schema_edits(admin):
    client, _ = admin
    url = f"{ADMIN}/catalog/programs/vasp/"
    ok = client.patch(
        url,
        {
            "parameter_schema": [
                {"key": "encut", "max": 900, "description": "Cutoff (eV)."}
            ]
        },
        format="json",
    )
    assert ok.status_code == 200
    spec = next(
        s for s in ok.json()["program"]["parameter_schema"] if s["key"] == "encut"
    )
    assert spec["max"] == 900 and spec["type"] == "float"
    # min > max
    assert (
        client.patch(
            url, {"parameter_schema": [{"key": "encut", "min": 1000}]}, format="json"
        ).status_code
        == 400
    )
    # type is fixed in code
    assert (
        client.patch(
            url, {"parameter_schema": [{"key": "encut", "type": "int"}]}, format="json"
        ).status_code
        == 400
    )
    # default out of range
    assert (
        client.patch(
            url,
            {"parameter_schema": [{"key": "encut", "default": 5000}]},
            format="json",
        ).status_code
        == 400
    )


def test_property_publication_and_stages(admin):
    client, _ = admin
    url = f"{ADMIN}/catalog/programs/vasp/properties/dos/"
    assert (
        client.patch(
            url, {"validation_status": "validated", "base_credits": 3}, format="json"
        ).status_code
        == 200
    )
    assert "workflow.published" in actions()
    assert (
        client.patch(
            url, {"stages": ["static", "warp_drive"]}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.patch(
            url,
            {"stages": ["static", "nscf_uniform"], "relaxation": "never"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        client.patch(url, {"validation_status": "approved"}, format="json").status_code
        == 400
    )
    assert (
        client.patch(
            f"{ADMIN}/catalog/programs/vasp/properties/nope/",
            {"enabled": False},
            format="json",
        ).status_code
        == 404
    )


def test_method_and_profile_updates(admin):
    client, _ = admin
    m = f"{ADMIN}/catalog/programs/vasp/methods/hse06/"
    assert (
        client.patch(
            m,
            {"cost_factor": 30, "supported_properties": ["static", "dos"]},
            format="json",
        ).status_code
        == 200
    )
    assert (
        client.patch(
            m, {"supported_properties": ["teleportation"]}, format="json"
        ).status_code
        == 400
    )
    assert (
        client.patch(
            m, {"program_settings": {"LHFCALC": False}}, format="json"
        ).status_code
        == 400
    )
    p = f"{ADMIN}/catalog/programs/vasp/profiles/standard/"
    ok = client.patch(p, {"defaults": {"encut": 550}}, format="json")
    assert ok.status_code == 200 and ok.json()["item"]["defaults"]["encut"] == 550
    assert ok.json()["item"]["defaults"]["kspacing"] == 0.25  # other defaults kept
    assert client.patch(p, {"defaults": {"encut": 5}}, format="json").status_code == 400
    assert client.patch(p, {"defaults": {"bogus": 1}}, format="json").status_code == 400


def test_disabled_program_is_hidden_from_users(admin, auth_client):
    client, _ = admin
    client.patch(f"{ADMIN}/catalog/programs/cp2k/", {"enabled": False}, format="json")
    user_client, _ = auth_client("dave")
    listed = [
        p["program_id"]
        for p in user_client.get("/api/v1/modeling-programs/").json()["results"]
    ]
    assert "cp2k" not in listed and "vasp" in listed


# --- workflows (5.5) ------------------------------------------------------------------


def test_workflow_overview(admin):
    client, _ = admin
    body = client.get(f"{ADMIN}/workflows/").json()
    vasp = next(w for w in body["workflows"] if w["implementation"] == "vasp")
    stages = {s["key"]: s for s in vasp["stages"]}
    assert stages["nscf_line"]["depends_on"] == ["static"]
    assert stages["nscf_line"]["results"] == ["band_structure", "band_analysis"]
    assert (
        vasp["workflow_version"].startswith("vasp-atomate2")
        and vasp["programs"][0]["program_id"] == "vasp"
    )
    assert any(p["property_id"] == "phonons" for p in vasp["properties"])


# --- policies (5.6) -------------------------------------------------------------------


def test_policies_validation_and_audit(admin):
    client, _ = admin
    body = client.get(f"{ADMIN}/policies/").json()
    assert (
        body["values"]["max_walltime_hours"]
        == settings.CLUSTER_LIMITS["MAX_WALLTIME_HOURS"]
    )
    assert (
        client.patch(f"{ADMIN}/policies/", {"max_nodes": 0}, format="json").status_code
        == 400
    )
    assert (
        client.patch(
            f"{ADMIN}/policies/",
            {"single_node_walltime_hours": 100, "max_walltime_hours": 24},
            format="json",
        ).status_code
        == 400
    )
    assert (
        client.patch(f"{ADMIN}/policies/", {"unknown": 1}, format="json").status_code
        == 400
    )
    ok = client.patch(
        f"{ADMIN}/policies/",
        {"max_walltime_hours": 24, "max_active_calculations_per_user": 3},
        format="json",
    )
    assert ok.status_code == 200 and ok.json()["values"]["max_walltime_hours"] == 24
    assert "policy.updated" in actions()


def test_policies_limit_submissions(admin, auth_client, gateway):  # noqa: F811
    admin_client, _ = admin
    admin_client.patch(
        f"{ADMIN}/policies/", {"max_active_calculations_per_user": 1}, format="json"
    )
    client, _ = auth_client("erin")
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    submitted(client, req(mid, ["static"]))
    resp = submit(client, req(mid, ["dos"]))
    assert (
        resp.status_code == 429
        and resp.json()["error"]["code"] == "submission_limit_reached"
    )
    admin_client.patch(
        f"{ADMIN}/policies/",
        {
            "max_active_calculations_per_user": 0,
            "max_core_hours_per_calculation": 0.001,
        },
        format="json",
    )
    resp = submit(client, req(mid, ["dos"]))
    assert resp.status_code == 429 and "core-hours" in resp.json()["error"]["message"]


def test_policy_walltime_applies_to_estimates(admin, auth_client):
    admin_client, _ = admin
    client, _ = auth_client("frank")
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = req(mid, ["phonons"], profile="custom", phonon_min_length=25)
    assert (
        client.post("/api/v1/calculations/validate/", body, format="json").json()[
            "valid"
        ]
        is True
    )
    admin_client.patch(
        f"{ADMIN}/policies/",
        {
            "max_walltime_hours": 0.25,
            "single_node_walltime_hours": 0.25,
            "max_nodes": 1,
        },
        format="json",
    )
    result = client.post("/api/v1/calculations/validate/", body, format="json").json()
    assert result["valid"] is False and any(
        "limit" in e["message"] for e in result["errors"]
    )


# --- calculations (5.4) and usage (5.7) -----------------------------------------------


def test_admin_calculation_list_filters(admin, auth_client, gateway):  # noqa: F811
    admin_client, _ = admin
    client, _ = auth_client("gina")
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    calc = submitted(client, req(mid, ["static"]))
    rows = admin_client.get(f"{ADMIN}/calculations/", {"user": "gina"}).json()
    assert rows["count"] == 1 and rows["results"][0]["owner"] == "gina"
    assert (
        admin_client.get(f"{ADMIN}/calculations/", {"user": "nobody"}).json()["count"]
        == 0
    )
    assert (
        admin_client.get(f"{ADMIN}/calculations/", {"program": "cp2k"}).json()["count"]
        == 0
    )
    assert (
        admin_client.get(f"{ADMIN}/calculations/", {"property": "static"}).json()[
            "count"
        ]
        == 1
    )
    assert (
        admin_client.get(
            f"{ADMIN}/calculations/", {"search": calc["calculation_id"][-6:]}
        ).json()["count"]
        == 1
    )
    assert (
        admin_client.get(f"{ADMIN}/calculations/", {"from": "2026-13-01"}).status_code
        == 400
    )


@pytest.fixture
def fake_slurm_admin():
    sacct_text = (
        "4242|relax|COMPLETED|01:00:00|30:00:00|32|1|2G|0:0\n"
        "4242.batch|batch|COMPLETED|01:00:00|30:00:00|32|1|2500000K|0:0\n"
    )
    squeue_text = (
        "4242|svc_mp|relax|RUNNING|cpu|1|32|4G|10:00|12:00:00|None|2026-11-22T10:00:00\n"
        "5000|bob|other|PENDING|cpu|2|64|8G|0:00|1-00:00:00|Resources|2026-11-22T11:00:00\n"
    )
    sreport_text = (
        "--------------------------------------------------------------------------------\nCluster"
        " Utilization 2026-11-01T00:00:00 - 2026-11-21T23:59:59\nUsage reported in CPU"
        " Hours\nCluster|Allocate|Down|PLND"
        " Dow|Idle|Planned|Reported\nhpc|12000|100|0|3900|0|16000\n"
    )
    monitor_module.override_runners(
        {
            "sacct": lambda cfg, ids: sacct_text if "4242" in ids else "",
            "squeue_jobs": lambda cfg: squeue_text,
            "version": lambda cfg: "slurm 23.11.4\n",
            "sacct_probe": lambda cfg: "",
            "sreport": lambda cfg, start, end: sreport_text,
        }
    )
    yield
    monitor_module.override_runners(None)


def test_usage_report_maps_jobs_to_users_programs_properties(
    admin, auth_client, fake_slurm_admin
):
    admin_client, _ = admin
    client, user = auth_client("hank")
    collection(CALCULATIONS).insert_one(
        {
            "calculation_id": "calc-usage",
            "owner_id": user.id,
            "program_id": "vasp",
            "properties": ["band_structure", "dos"],
            "status": "completed",
            "submitted_at": (
                __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
            ),
            "slurm_job_ids": ["4242"],
            "stages": [
                {
                    "key": "static",
                    "properties": ["band_structure", "dos"],
                    "jobs": [{"slurm_job_id": "4242"}],
                }
            ],
        }
    )
    body = admin_client.get(f"{ADMIN}/usage/").json()
    assert body["jobs_found"] == 1 and body["totals"]["cpu_hours"] == 32.0
    assert (
        body["by_user"][0]["key"] == "hank" and body["by_program"][0]["key"] == "vasp"
    )
    props = {r["key"]: r["cpu_hours"] for r in body["by_property"]}
    # shared stage split
    assert props == {
        "vasp/band_structure": 16.0,
        "vasp/dos": 16.0,
    }
    assert body["low_efficiency_jobs"][0]["cpu_efficiency"] == pytest.approx(
        30 / 32, abs=1e-3
    )
    assert (
        admin_client.get(
            f"{ADMIN}/usage/", {"from": "2026-01-01", "to": "2026-12-31"}
        ).status_code
        == 400
    )


def test_queue_health_and_utilization(admin, fake_slurm_admin):
    admin_client, _ = admin
    collection(CALCULATIONS).insert_one(
        {"calculation_id": "calc-q", "owner_id": "x", "slurm_job_ids": ["4242"]}
    )
    queue = admin_client.get(f"{ADMIN}/cluster/queue/").json()
    jobs = {j["job_id"]: j for j in queue["jobs"]}
    assert queue["platform_jobs"] == 1 and jobs["4242"]["calculation_id"] == "calc-q"
    assert jobs["5000"]["platform"] is False and jobs["5000"]["reason"] == "Resources"
    health = admin_client.get(f"{ADMIN}/cluster/health/").json()
    assert (
        health["slurm_version"] == "23.11.4" and health["accounting_available"] is True
    )
    util = admin_client.get(
        f"{ADMIN}/cluster/utilization/", {"from": "2026-11-01", "to": "2026-11-21"}
    ).json()
    assert (
        util["clusters"][0]["allocated"] == 12000
        and util["clusters"][0]["utilization"] == 0.75
    )
    assert (
        admin_client.get(
            f"{ADMIN}/cluster/utilization/", {"from": "2026-11-21", "to": "2026-11-01"}
        ).status_code
        == 400
    )


def test_sreport_parser_handles_version_differences():
    rows = parsers.parse_sreport_utilization(
        "Cluster|Allocated|Down|PLND Down|Idle|Reserved|Reported\nc1|50|0|0|50|0|100\n"
    )
    assert rows == [
        {
            "cluster": "c1",
            "allocated": 50,
            "down": 0,
            "planned_down": 0,
            "idle": 50,
            "reserved": 0,
            "reported": 100,
            "utilization": 0.5,
        }
    ]


# --- audit logs (5.8) -----------------------------------------------------------------


def test_audit_log_listing(admin, make_user):
    client, root = admin
    bob = make_user("bob")
    client.patch(f"{ADMIN}/users/{bob.id}/", {"role": "admin"}, format="json")
    client.patch(f"{ADMIN}/policies/", {"max_nodes": 4}, format="json")
    body = client.get(f"{ADMIN}/audit-logs/").json()
    assert body["count"] >= 2 and "user.role_changed" in body["actions"]
    role = client.get(f"{ADMIN}/audit-logs/", {"action": "user."}).json()["results"]
    assert role[0]["actor"] == "root" and role[0]["target"] == "bob"
    assert client.get(f"{ADMIN}/audit-logs/", {"actor": "bob"}).json()["count"] == 0
    assert client.get(f"{ADMIN}/audit-logs/", {"action": "policy"}).json()["count"] == 1
