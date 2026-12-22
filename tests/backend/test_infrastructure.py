"""Index setup safety, health endpoint, configuration rules, ORM absence."""

import os
import subprocess
import sys
from io import StringIO

import pytest
from django.conf import settings
from django.core.management import call_command

from backend.common.db import app_db
from backend.integrations.mongodb.indexes import (
    INDEX_SPECS,
    ensure_indexes,
    inspect_database,
)

from .conftest import ROOT


def test_ensure_indexes_is_idempotent_and_leaves_foreign_collections_alone():
    db = app_db()
    db["jobflow_jobs"].insert_one({"uuid": "x"})
    before = db["jobflow_jobs"].index_information()
    ensure_indexes(db, "app_")
    ensure_indexes(db, "app_")
    assert db["jobflow_jobs"].index_information() == before
    assert db["jobflow_jobs"].count_documents({}) == 1
    assert "uniq_username" in db["app_users"].index_information()


def test_index_setup_requires_prefix():
    with pytest.raises(ValueError):
        ensure_indexes(app_db(), "")


def test_inspect_database_classifies_collections():
    db = app_db()
    db["outputs"].insert_one({"a": 1})
    report = inspect_database(db, "app_")
    assert "outputs" in report.other_collections
    assert set(report.application_collections) == {"app_" + n for n in INDEX_SPECS}


def test_setup_indexes_command_dry_run():
    out = StringIO()
    call_command("setup_indexes", "--dry-run", stdout=out)
    assert "Dry run" in out.getvalue()


def test_health(api):
    resp = api.get("/api/v1/health/")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "mongodb": "ok"}


def test_no_sql_database_and_no_orm_apps():
    assert settings.DATABASES == {} or set(
        settings.DATABASES["default"].get("ENGINE", "dummy").split(".")
    ) & {"dummy"}
    for app in (
        "django.contrib.auth",
        "django.contrib.admin",
        "django.contrib.sessions",
        "django.contrib.contenttypes",
    ):
        assert app not in settings.INSTALLED_APPS


def _import_settings(env: dict) -> subprocess.CompletedProcess:
    clean = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("DJANGO_", "MONGODB_", "JWT_", "APP_ENV"))
    }
    clean.update(env)
    # Block .env loading so a developer's local .env cannot influence the result.
    code = (
        "import sys, dotenv; dotenv.load_dotenv = lambda *a, **k: False;"
        f" sys.path.insert(0, r'{ROOT}'); import backend.config.settings"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        env=clean,
        capture_output=True,
        text=True,
        cwd=ROOT / "tests",
    )


PROD = {
    "APP_ENV": "production",
    "DJANGO_SECRET_KEY": "x" * 50,
    "MONGODB_URI": "mongodb://db:27017",
    "JWT_SIGNING_KEY": "j" * 50,
}


def test_production_requires_secrets():
    result = _import_settings({"APP_ENV": "production"})
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


@pytest.mark.parametrize("missing", ["MONGODB_URI", "JWT_SIGNING_KEY"])
def test_production_requires_each_secret(missing):
    result = _import_settings({k: v for k, v in PROD.items() if k != missing})
    assert result.returncode != 0
    assert missing in result.stderr


def test_production_forbids_debug():
    result = _import_settings({**PROD, "DJANGO_DEBUG": "true"})
    assert result.returncode != 0
    assert "DJANGO_DEBUG" in result.stderr


@pytest.mark.parametrize(
    "bad_key,message", [("short", "at least 32 bytes"), ("x" * 50, "must differ")]
)
def test_production_rejects_weak_jwt_keys(bad_key, message):
    result = _import_settings({**PROD, "JWT_SIGNING_KEY": bad_key})
    assert result.returncode != 0
    assert message in result.stderr


def test_production_settings_load_with_required_values():
    result = _import_settings(PROD)
    assert result.returncode == 0, result.stderr
