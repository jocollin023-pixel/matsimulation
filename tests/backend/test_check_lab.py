"""scripts/deploy/check_lab.py: read-only checks of the lab configuration."""

import importlib.util
from pathlib import Path

from django.test import override_settings

ROOT = Path(__file__).resolve().parents[2]


def load():
    spec = importlib.util.spec_from_file_location(
        "check_lab", ROOT / "scripts" / "deploy" / "check_lab.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_not_configured_is_only_warnings(capsys):
    assert load().main([]) == 0
    out = capsys.readouterr().out
    assert (
        "LAB_HUB_URL: not set" in out
        and "indexes present" in out
        and "[FAIL]" not in out
    )


def test_bad_settings_fail_without_printing_secrets(capsys, settings=None):
    from django.conf import settings as s

    lab = {
        **s.LAB,
        "HUB_URL": "http://lab.example.org",
        "HUB_SECRET": "short-secret-value",
    }
    ldap = {
        **s.LAB_LDAP,
        "URI": "ldap://ldap",
        "BIND_DN": "cn=x",
        "BIND_PASSWORD": "pw-not-shown-123",
        "USERS_DN": "ou=p",
        "GROUPS_DN": "ou=g",
        "START_TLS": False,
        "UID_MIN": 10,
        "UID_MAX": 5,
    }
    with override_settings(LAB=lab, LAB_LDAP=ldap):
        assert load().main([]) == 1
    out = capsys.readouterr().out
    assert (
        "Use https://" in out
        and "too short" in out
        and "UID range" in out
        and "LDAP transport" in out
    )
    assert "short-secret-value" not in out and "pw-not-shown-123" not in out
