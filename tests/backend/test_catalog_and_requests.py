from io import StringIO

import pytest
from django.conf import settings
from django.core.management import call_command

from backend.common.db import collection
from backend.engines.workflow.adapters import registry
from backend.engines.workflow.adapters.vasp.adapter import VaspAdapter
from backend.integrations.mongodb.collections import (
    METHODS,
    MODELING_PROGRAMS,
    PROFILES,
    PROPERTIES,
)

from . import structures as st
from .helpers import req, upload


@pytest.fixture
def user_with_si(auth_client, catalog):
    client, user = auth_client()
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    return client, mid


def fields(body, kind="errors"):
    return {e["field"] for e in body[kind]}


# --- catalog seeding ---------------------------------------------------------------


def test_seed_is_idempotent_and_keeps_admin_edits(catalog):
    from backend.apps.administration.management.commands.seed_catalog import CATALOGS

    assert collection(MODELING_PROGRAMS).count_documents({}) == 7
    assert collection(PROPERTIES).count_documents({}) == sum(
        len(m.PROPERTIES) for m in CATALOGS
    )
    assert collection(METHODS).count_documents({}) == sum(
        len(m.METHODS) for m in CATALOGS
    )
    assert collection(PROFILES).count_documents({}) == 35
    collection(MODELING_PROGRAMS).update_one(
        {"program_id": "vasp"}, {"$set": {"pricing.credits_per_core_hour": 3}}
    )
    out = StringIO()
    call_command("seed_catalog", stdout=out)
    total = sum(
        len(m.PROPERTIES) + len(m.METHODS) + len(m.PROFILES) + 1 for m in CATALOGS
    )
    assert f"{total} unchanged" in out.getvalue()
    assert (
        collection(MODELING_PROGRAMS).find_one({"program_id": "vasp"})["pricing"][
            "credits_per_core_hour"
        ]
        == 3
    )
    call_command("seed_catalog", "--update", stdout=StringIO())
    assert (
        collection(MODELING_PROGRAMS).find_one({"program_id": "vasp"})["pricing"][
            "credits_per_core_hour"
        ]
        == 1.0
    )


def test_seed_refreshes_selected_fields_of_one_program(catalog):
    from django.core.management.base import CommandError

    from backend.engines.workflow.adapters.qe import catalog as qe_catalog

    qe = {"program_id": "qe"}
    collection(MODELING_PROGRAMS).update_one(
        qe,
        {
            "$set": {
                "execution.exec_config": "qe",
                "enabled": False,
                "parameter_schema": [],
            }
        },
    )
    collection(MODELING_PROGRAMS).update_one(
        {"program_id": "vasp"}, {"$set": {"parameter_schema": []}}
    )
    collection(PROPERTIES).delete_one({"program_id": "qe", "property_id": "surfaces"})
    out = StringIO()
    call_command(
        "seed_catalog",
        "--program",
        "qe",
        "--fields",
        "parameter_schema,estimation_model",
        stdout=out,
    )
    doc = collection(MODELING_PROGRAMS).find_one(qe)
    assert len(doc["parameter_schema"]) == len(qe_catalog.PROGRAM["parameter_schema"])
    # admin edits kept
    assert doc["execution"]["exec_config"] == "qe" and doc["enabled"] is False
    # other program
    assert (
        collection(MODELING_PROGRAMS).find_one({"program_id": "vasp"})[
            "parameter_schema"
        ]
        == []
    )
    # missing: inserted
    assert collection(PROPERTIES).find_one(
        {"program_id": "qe", "property_id": "surfaces"}
    )
    assert "1 created" in out.getvalue() and "1 updated" in out.getvalue()
    with pytest.raises(CommandError):
        call_command("seed_catalog", "--program", "nope", stdout=StringIO())
    with pytest.raises(CommandError):
        call_command(
            "seed_catalog",
            "--update",
            "--fields",
            "parameter_schema",
            stdout=StringIO(),
        )


# --- catalog API ---------------------------------------------------------------------


def test_program_and_property_listing(auth_client, catalog):
    client, _ = auth_client()
    programs = client.get("/api/v1/modeling-programs/").json()["results"]
    assert [p["program_id"] for p in programs] == [
        "vasp",
        "qe",
        "cp2k",
        "abinit",
        "aims",
        "forcefields",
        "lammps",
    ]
    assert (
        "estimation_model" not in programs[0] and "parameter_schema" not in programs[0]
    )
    props = client.get("/api/v1/modeling-programs/vasp/properties/").json()["results"]
    assert [p["property_id"] for p in props][:4] == [
        "relaxation",
        "static",
        "band_structure",
        "dos",
    ]
    assert len(props) == 27 and {"gw", "bse", "raman_ir", "magnetic_anisotropy"} <= {
        p["property_id"] for p in props
    }
    assert all(p["validated"] is False for p in props)


def test_unvalidated_properties_hidden_in_production_mode(
    auth_client, catalog, monkeypatch
):
    client, _ = auth_client()
    monkeypatch.setitem(settings.CATALOG, "INCLUDE_UNVALIDATED", False)
    assert client.get("/api/v1/modeling-programs/").json()["results"] == []
    collection(PROPERTIES).update_one(
        {"property_id": "relaxation"}, {"$set": {"validation_status": "validated"}}
    )
    props = client.get("/api/v1/modeling-programs/vasp/properties/").json()["results"]
    assert [p["property_id"] for p in props] == ["relaxation"] and props[0][
        "validated"
    ] is True


def test_disabled_or_unimplemented_programs_are_hidden(auth_client, catalog):
    client, _ = auth_client()
    collection(MODELING_PROGRAMS).insert_one(
        {
            "program_id": "siesta",
            "name": "SIESTA",
            "enabled": True,
            "workflow_implementation": "siesta",
            "parameter_schema": [],
        }
    )
    # no code adapter
    assert client.get("/api/v1/modeling-programs/siesta/").status_code == 404
    collection(MODELING_PROGRAMS).update_one(
        {"program_id": "vasp"}, {"$set": {"enabled": False}}
    )
    assert client.get("/api/v1/modeling-programs/vasp/properties/").status_code == 404
    listed = [
        p["program_id"]
        for p in client.get("/api/v1/modeling-programs/").json()["results"]
    ]
    assert "vasp" not in listed and "siesta" not in listed


def test_methods_filtered_by_properties(auth_client, catalog):
    client, _ = auth_client()
    all_methods = client.get("/api/v1/modeling-programs/vasp/methods/").json()[
        "results"
    ]
    assert {m["method_id"] for m in all_methods} == {"pbe", "pbesol", "r2scan", "hse06"}
    phonon = client.get(
        "/api/v1/modeling-programs/vasp/methods/", {"properties": "dos,phonons"}
    ).json()["results"]
    assert "hse06" not in {m["method_id"] for m in phonon}
    assert (
        client.get(
            "/api/v1/modeling-programs/vasp/methods/", {"properties": "a;b"}
        ).status_code
        == 400
    )


def test_parameter_schema_depends_on_properties_and_profile(auth_client, catalog):
    client, _ = auth_client()
    body = client.get(
        "/api/v1/modeling-programs/vasp/parameters/",
        {"properties": "band_structure", "profile": "accurate"},
    ).json()
    keys = {p["key"]: p for p in body["parameters"]}
    assert "band_line_density" in keys and "relax_first" in keys
    assert not {"phonon_min_length", "dos_kspacing"} & set(keys)
    assert "ediffg" in keys  # band structure relaxes first by default
    assert keys["encut"]["default"] == 600 and keys["encut"]["unit"] == "eV"
    assert (
        keys["encut"]["min"] == 300
        and keys["encut"]["recommended"] == 520
        and keys["encut"]["description"]
    )
    assert body["editable"] is False
    assert (
        client.get(
            "/api/v1/modeling-programs/vasp/parameters/phonons/", {"profile": "custom"}
        ).json()["editable"]
        is True
    )
    assert (
        client.get(
            "/api/v1/modeling-programs/vasp/parameters/", {"properties": "nonsense"}
        ).status_code
        == 404
    )


def test_parameter_schemas_are_program_specific(auth_client, catalog, monkeypatch):
    client, _ = auth_client()
    monkeypatch.setitem(registry.ADAPTERS, "otherprog", VaspAdapter())
    collection(MODELING_PROGRAMS).insert_one(
        {
            "program_id": "otherprog",
            "name": "Other",
            "enabled": True,
            "workflow_implementation": "otherprog",
            "parameter_schema": [
                {
                    "key": "cutoff",
                    "label": "Cutoff",
                    "type": "float",
                    "default": 400,
                    "min": 100,
                    "max": 1000,
                    "applies_to": ["*"],
                }
            ],
        }
    )
    collection(PROPERTIES).insert_one(
        {
            "program_id": "otherprog",
            "property_id": "static",
            "name": "Energy",
            "enabled": True,
            "validation_status": "testing",
            "stages": ["static"],
        }
    )
    keys = {
        p["key"]
        for p in client.get(
            "/api/v1/modeling-programs/otherprog/parameters/", {"properties": "static"}
        ).json()["parameters"]
    }
    assert keys == {"cutoff"}


# --- validation ---------------------------------------------------------------------


def test_valid_request(user_with_si):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/validate/",
        req(mid, ["band_structure", "dos"]),
        format="json",
    ).json()
    assert body["valid"] is True, body
    assert (
        body["request"]["parameters"]["encut"] == 520
        and body["request"]["parameters"]["relax_first"] is True
    )
    assert "properties" in fields(body, "warnings")  # not yet validated on the cluster


@pytest.mark.parametrize(
    "payload_changes,field",
    [
        ({"properties": ["nonsense"]}, "properties"),
        ({"method_id": "lda"}, "method_id"),
        ({"profile_id": "ultra"}, "profile_id"),
        ({"material_id": "mat-doesnotexist"}, "material_id"),
    ],
)
def test_invalid_selections(user_with_si, payload_changes, field):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/validate/", {**req(mid), **payload_changes}, format="json"
    ).json()
    assert body["valid"] is False and field in fields(body)


def test_unknown_program(user_with_si):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/validate/",
        {**req(mid), "program_id": "nonexistent"},
        format="json",
    ).json()
    assert body["valid"] is False and fields(body) == {"program_id"}


def test_hybrid_method_cannot_do_phonons(user_with_si):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/validate/",
        req(mid, ["phonons"], method="hse06"),
        format="json",
    ).json()
    assert body["valid"] is False and "method_id" in fields(body)


def test_other_users_material_rejected(user_with_si, auth_client):
    _, mid = user_with_si
    bob, _ = auth_client("bob")
    body = bob.post("/api/v1/calculations/validate/", req(mid), format="json").json()
    assert body["valid"] is False and "material_id" in fields(body)


def test_parameters_only_editable_with_custom_profile(user_with_si):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/validate/", req(mid, encut=650), format="json"
    ).json()
    assert body["valid"] is False and "parameters" in fields(body)
    # unchanged values are fine with any profile
    assert client.post(
        "/api/v1/calculations/validate/", req(mid, encut=520), format="json"
    ).json()["valid"]
    body = client.post(
        "/api/v1/calculations/validate/",
        req(mid, profile="custom", encut=650),
        format="json",
    ).json()
    assert body["valid"] is True and body["request"]["parameters"]["encut"] == 650.0


@pytest.mark.parametrize(
    "params,field",
    [
        ({"encut": 5000}, "parameters.encut"),
        ({"encut": "520; rm -rf /"}, "parameters.encut"),
        ({"ispin": 3}, "parameters.ispin"),
        ({"relax_first": "yes"}, "parameters.relax_first"),
        ({"band_line_density": 20.5}, "parameters.band_line_density"),
        ({"LWAVE": True}, "parameters.LWAVE"),
        # not applicable to band structure
        (
            {"phonon_min_length": 15},
            "parameters.phonon_min_length",
        ),
    ],
)
def test_custom_parameter_validation(user_with_si, params, field):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/validate/",
        req(mid, profile="custom", **params),
        format="json",
    ).json()
    assert body["valid"] is False and field in fields(body), body


def test_program_site_limit(user_with_si):
    client, mid = user_with_si
    collection(MODELING_PROGRAMS).update_one(
        {"program_id": "vasp"}, {"$set": {"resource_constraints.max_sites": 4}}
    )
    body = client.post("/api/v1/calculations/validate/", req(mid), format="json").json()
    assert body["valid"] is False and "material" in fields(body)


def test_warnings(auth_client, catalog):
    client, _ = auth_client()
    fe = upload(client, "POSCAR", st.poscar(st.iron())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/validate/",
        req(fe, ["relaxation"], profile="custom", ismear=-5, ispin=1),
        format="json",
    ).json()
    assert body["valid"] is True
    assert {"parameters.ismear", "parameters.ispin"} <= fields(body, "warnings")


def test_walltime_policy_limit(user_with_si, monkeypatch):
    client, mid = user_with_si
    monkeypatch.setitem(settings.CLUSTER_LIMITS, "MAX_WALLTIME_HOURS", 0.1)
    monkeypatch.setitem(settings.CLUSTER_LIMITS, "MAX_NODES", 1)
    body = client.post(
        "/api/v1/calculations/validate/", req(mid, ["phonons"]), format="json"
    ).json()
    assert body["valid"] is False and any(
        "limit" in e["message"] for e in body["errors"]
    )


def test_request_shape_validated(user_with_si):
    client, mid = user_with_si
    resp = client.post(
        "/api/v1/calculations/validate/", {**req(mid), "properties": []}, format="json"
    )
    assert resp.status_code == 400
    resp = client.post(
        "/api/v1/calculations/validate/",
        {**req(mid), "properties": ["dos", "dos"]},
        format="json",
    )
    assert resp.status_code == 400


# --- estimation -----------------------------------------------------------------------


def estimate(client, payload):
    body = client.post("/api/v1/calculations/estimate/", payload, format="json").json()
    assert body["valid"] is True, body
    return body["estimate"]


def test_shared_stages_counted_once(user_with_si):
    client, mid = user_with_si
    est = estimate(client, req(mid, ["band_structure", "dos"]))
    stages = {s["key"]: s for s in est["stages"]}
    assert list(stages) == ["relax", "static", "nscf_line", "nscf_uniform"]
    assert set(stages["static"]["properties"]) == {"band_structure", "dos"}
    assert stages["nscf_line"]["depends_on"] == ["static"] and stages["static"][
        "depends_on"
    ] == ["relax"]
    assert est["total_core_hours"] == pytest.approx(
        sum(s["core_hours"] for s in est["stages"]), rel=1e-3
    )
    assert est["credits"] > 0 and est["credits_enabled"] is False
    # runtime: relax -> static -> max(line, uniform)
    single_band = estimate(client, req(mid, ["band_structure"]))
    assert est["total_core_hours"] < 2 * single_band["total_core_hours"]


def test_relax_first_toggle(user_with_si):
    client, mid = user_with_si
    est = estimate(
        client, req(mid, ["band_structure"], profile="custom", relax_first=False)
    )
    assert [s["key"] for s in est["stages"]] == ["static", "nscf_line"]


def test_phonon_estimate(user_with_si):
    client, mid = user_with_si
    est = estimate(client, req(mid, ["phonons"]))
    stages = {s["key"]: s for s in est["stages"]}
    assert list(stages) == ["relax", "phonon_displacement", "phonon_analysis"]
    # Si: one inequivalent site, cubic
    assert stages["phonon_displacement"]["jobs"] == 1
    assert stages["phonon_analysis"]["cores"] == 1


def test_costs_scale_with_method_and_profile(user_with_si):
    client, mid = user_with_si
    pbe = estimate(client, req(mid, ["static"]))["total_core_hours"]
    hse = estimate(client, req(mid, ["static"], method="hse06"))["total_core_hours"]
    quick = estimate(client, req(mid, ["static"], profile="quick"))["total_core_hours"]
    accurate = estimate(client, req(mid, ["static"], profile="accurate"))[
        "total_core_hours"
    ]
    assert hse > 10 * pbe and quick < pbe < accurate


def test_invalid_request_has_no_estimate(user_with_si):
    client, mid = user_with_si
    body = client.post(
        "/api/v1/calculations/estimate/", req(mid, ["nonsense"]), format="json"
    ).json()
    assert body["valid"] is False and body["estimate"] is None


def test_estimate_requires_auth(api):
    assert (
        api.post("/api/v1/calculations/estimate/", {}, format="json").status_code == 401
    )
