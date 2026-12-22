"""Check JupyterLab on the cluster from the platform host (read-only).

    python scripts/deploy/check_lab.py                      # settings, MongoDB indexes,
    tokens
    python scripts/deploy/check_lab.py --ldap               # + bind to LDAP and look up
    the lab group (read-only)
    python scripts/deploy/check_lab.py --hub                # + the hub's API and login
    redirect over HTTPS
    python scripts/deploy/check_lab.py --index-url http://pypi-host:8080/simple/   # +
    the private index

Run it with the backend's environment (.env), as the service account. It writes nothing
anywhere and never prints secrets (only their length). Exit code: 0 when nothing failed
(warnings allowed), 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
COUNTS = {"PASS": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}


def say(status: str, item: str, detail: str = "", hint: str = "") -> None:
    COUNTS[status] += 1
    print(f"[{status}] {item}" + (f": {detail}" if detail else ""))
    if hint and status in ("WARN", "FAIL"):
        print(f"       -> {hint}")


def section(title: str) -> None:
    print(f"\n== {title} " + "=" * max(0, 74 - len(title)))


def short(exc: BaseException, limit: int = 200) -> str:
    return f"{type(exc).__name__}: {exc}".replace("\n", " ")[:limit]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url: str, timeout: float = 10.0, follow: bool = True):
    handlers = [] if follow else [NoRedirect()]
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        url, headers={"User-Agent": "mpp-check-lab", "Accept": "application/json"}
    )
    try:
        resp = opener.open(req, timeout=timeout)
        return resp.status, dict(resp.headers), resp.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read(64 * 1024) if exc.fp else b""


# --------------------------------------------------------------------------------------------- checks
def check_settings(s) -> None:
    section("Platform settings (LAB_*, LAB_LDAP_*)")
    lab, ldap = s.LAB, s.LAB_LDAP
    if not lab["HUB_URL"]:
        say(
            "WARN",
            "LAB_HUB_URL",
            "not set: the lab is switched off",
            "Set it once the hub is installed.",
        )
    elif lab["HUB_URL"].startswith("https://"):
        say("PASS", "LAB_HUB_URL", lab["HUB_URL"])
    else:
        say(
            "FAIL",
            "LAB_HUB_URL",
            lab["HUB_URL"],
            "Use https:// (the lab origin with its own certificate).",
        )
    secret = lab["HUB_SECRET"]
    if not secret:
        say(
            "WARN" if not lab["HUB_URL"] else "FAIL",
            "LAB_HUB_SECRET",
            "not set",
            'python -c "import secrets; print(secrets.token_urlsafe(48))"',
        )
    elif len(secret) < 32:
        say(
            "FAIL",
            "LAB_HUB_SECRET",
            f"too short ({len(secret)} characters)",
            "Use at least 32 random characters.",
        )
    else:
        say("PASS", "LAB_HUB_SECRET", f"set ({len(secret)} characters)")
    if lab["HUB_SECRET_PREVIOUS"]:
        say(
            "WARN",
            "LAB_HUB_SECRET_PREVIOUS",
            "set: a rotation is in progress",
            "Clear it once the hub uses the new secret.",
        )
    if lab["TOKEN_TTL_HOURS"] > 24:
        say(
            "WARN",
            "LAB_TOKEN_TTL_HOURS",
            str(lab["TOKEN_TTL_HOURS"]),
            "Tokens are renewed at spawn; 12 h is enough.",
        )
    if lab["TICKET_TTL_SECONDS"] > 120:
        say(
            "WARN",
            "LAB_TICKET_TTL_SECONDS",
            str(lab["TICKET_TTL_SECONDS"]),
            "Hand-off tickets should be short-lived.",
        )

    missing = [
        k
        for k in ("URI", "BIND_DN", "BIND_PASSWORD", "USERS_DN", "GROUPS_DN")
        if not ldap[k]
    ]
    if missing:
        say(
            "WARN",
            "LAB_LDAP_*",
            "not configured (" + ", ".join(missing) + ")",
            "Unix accounts cannot be created until LDAP is configured.",
        )
        return
    say(
        "PASS" if ldap["URI"].startswith("ldaps://") or ldap["START_TLS"] else "FAIL",
        "LDAP transport",
        ldap["URI"]
        + (
            " + STARTTLS"
            if ldap["URI"].startswith("ldap://") and ldap["START_TLS"]
            else ""
        ),
        "Use ldaps:// or LAB_LDAP_START_TLS=true.",
    )
    say(
        "PASS",
        "LAB_LDAP_BIND_PASSWORD",
        f"set ({len(ldap['BIND_PASSWORD'])} characters)",
    )
    low, high = ldap["UID_MIN"], ldap["UID_MAX"]
    if low >= 1000 and high > low:
        say("PASS", "UID range", f"{low}-{high} ({high - low + 1} numbers)")
    else:
        say(
            "FAIL",
            "UID range",
            f"{low}-{high}",
            "Set LAB_LDAP_UID_MIN/MAX to a range reserved for platform accounts.",
        )
    if ldap["LOCK_STYLE"] not in ("shadow", "nsaccountlock", "shell"):
        say(
            "FAIL",
            "LAB_LDAP_LOCK_STYLE",
            ldap["LOCK_STYLE"],
            "shadow | nsaccountlock | shell",
        )
    if ldap["CA_FILE"] and not Path(ldap["CA_FILE"]).is_file():
        say("FAIL", "LAB_LDAP_CA_FILE", f"{ldap['CA_FILE']} not found")
    if "{username}" not in ldap["HOME_TEMPLATE"]:
        say(
            "FAIL",
            "LAB_LDAP_HOME_TEMPLATE",
            ldap["HOME_TEMPLATE"],
            "Must contain {username}.",
        )


def check_database() -> None:
    section("MongoDB (lab collections)")
    from backend.common.db import collection
    from backend.common.timeutils import utc_now
    from backend.integrations.mongodb import collections as c
    from backend.integrations.mongodb.indexes import INDEX_SPECS

    for name in (c.LAB_HPC_ACCOUNTS, c.LAB_TICKETS, c.LAB_TOKENS, c.LAB_NONCES):
        try:
            have = {i["name"] for i in collection(name).list_indexes()}
        # MongoDB unreachable: one message is enough
        except Exception as exc:  # noqa: BLE001
            say(
                "FAIL",
                "MongoDB",
                short(exc),
                "Check MONGODB_URI and that MongoDB is running.",
            )
            return
        want = {m.document["name"] for m in INDEX_SPECS[name]}
        if want <= have:
            say("PASS", name, "indexes present")
        else:
            say(
                "FAIL",
                name,
                "missing indexes: " + ", ".join(sorted(want - have)),
                "python backend/manage.py setup_indexes",
            )
    accounts = collection(c.LAB_HPC_ACCOUNTS)
    states = {
        s: accounts.count_documents({"state": s})
        for s in ("active", "locked", "failed", "pending")
    }
    say(
        "PASS" if not states["failed"] and not states["pending"] else "WARN",
        "Unix accounts",
        ", ".join(f"{k} {v}" for k, v in states.items()),
        "Retry failed or pending accounts on Admin > Users.",
    )
    tokens = collection(c.LAB_TOKENS).count_documents(
        {"revoked_at": None, "expires_at": {"$gt": utc_now()}}
    )
    say("PASS", "Active JupyterLab tokens", str(tokens))


def check_ldap(s) -> None:
    section("LDAP (read-only)")
    from backend.apps.labhub import config
    from backend.integrations.ldap import DirectoryError

    if not config.accounts_configured():
        say("SKIP", "LDAP", "not configured")
        return
    directory = config.directory()
    try:
        directory.name_in_use("root")
        say("PASS", "Bind as the service account", s.LAB_LDAP["BIND_DN"])
    except DirectoryError as exc:
        say(
            "FAIL",
            "Bind as the service account",
            str(exc),
            "Check LAB_LDAP_URI, the CA file and the bind DN.",
        )
        return
    lab_group = s.LAB_LDAP["LAB_GROUP"]
    if directory.name_in_use(lab_group):
        say("PASS", "Lab group", lab_group)
    else:
        say(
            "FAIL",
            "Lab group",
            f"{lab_group} not found under {s.LAB_LDAP['GROUPS_DN']}",
            "Create the posixGroup (docs/project overview/lab-operations.md,"
            " section 1).",
        )
    low = s.LAB_LDAP["UID_MIN"]
    if directory.number_in_use(low) and not _platform_owns(low):
        say(
            "WARN",
            "UID range",
            f"{low} is already used in LDAP by an account the platform did not create",
            "Make sure the range is reserved; the platform skips used numbers but the"
            " range should be free.",
        )


def _platform_owns(uid: int) -> bool:
    from backend.common.db import collection
    from backend.integrations.mongodb.collections import LAB_HPC_ACCOUNTS

    return collection(LAB_HPC_ACCOUNTS).find_one({"uid": uid}) is not None


def check_hub(s) -> None:
    section("Hub (over HTTPS)")
    url = s.LAB["HUB_URL"]
    if not url:
        say("SKIP", "Hub", "LAB_HUB_URL not set")
        return
    try:
        status, headers, body = fetch(f"{url}/hub/api/")
        version = json.loads(body or b"{}").get("version") if status == 200 else None
        say(
            "PASS" if version else "FAIL",
            "Hub API",
            f"HTTP {status}" + (f", JupyterHub {version}" if version else ""),
            "Is mpp-jupyterhub running and nginx proxying to it?",
        )
        hsts = {k.lower(): v for k, v in headers.items()}.get(
            "strict-transport-security"
        )
        say(
            "PASS" if hsts else "WARN",
            "HSTS on the lab origin",
            hsts or "missing",
            "Add the Strict-Transport-Security header"
            " (hpc/admin/nginx-jupyterhub.conf).",
        )
    except (OSError, ssl.SSLError, ValueError) as exc:
        say(
            "FAIL",
            "Hub API",
            short(exc),
            "Check DNS, the certificate (JH3) and the firewall.",
        )
        return
    try:
        status, headers, _ = fetch(f"{url}/hub/mpp-login", follow=False)
        location = {k.lower(): v for k, v in headers.items()}.get("location", "")
        if status in (301, 302, 303) and location.startswith("http"):
            say("PASS", "/hub/mpp-login", f"sends people to {location}")
        else:
            say(
                "WARN",
                "/hub/mpp-login",
                f"HTTP {status} {location}",
                "Check c.MppAuthenticator.platform_lab_url and the authenticator"
                " class.",
            )
    except (OSError, ValueError) as exc:
        say("WARN", "/hub/mpp-login", short(exc))


def check_index(index_url: str) -> None:
    section("Private package index")
    feed = index_url.rstrip("/") + "/packages.json"
    try:
        status, _headers, body = fetch(feed, timeout=15)
    except (OSError, ValueError) as exc:
        say(
            "FAIL",
            "packages.json",
            short(exc),
            "Is the PyPI host reachable from here (PY6)?",
        )
        return
    if status != 200:
        say(
            "FAIL",
            "packages.json",
            f"HTTP {status}",
            "Run jupyter/pypi_index/mpp_simple_index.py on the PyPI host.",
        )
        return
    try:
        data = json.loads(body)
    except ValueError:
        say("FAIL", "packages.json", "not JSON")
        return
    projects = data.get("projects") or data.get("packages") or []
    generated = data.get("generated") or data.get("generated_at") or ""
    say(
        "PASS",
        "packages.json",
        f"{len(projects)} projects" + (f", generated {generated}" if generated else ""),
    )
    names = {
        str(p.get("normalized") or p.get("name", ""))
        .lower()
        .replace("_", "-")
        .replace(".", "-")
        for p in projects
        if isinstance(p, dict)
    }
    for name in (
        "jupyterlab",
        "ipykernel",
        "mpp-jupyterlab",
        "mpp-jupyterhub",
        "batchspawner",
    ):
        say(
            "PASS" if name in names else "WARN",
            f"index has {name}",
            "" if name in names else "missing",
            "Publish it with scripts/deploy/publish_to_private_pypi.py --apply"
            " (approval).",
        )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--ldap",
        action="store_true",
        help="bind to LDAP and look up the lab group (read-only)",
    )
    ap.add_argument(
        "--hub", action="store_true", help="call the hub's public API over HTTPS"
    )
    ap.add_argument(
        "--index-url",
        help=(
            "private index to check, e.g. http://pypi-host:8080/simple/ "
            "(default: MPP_INDEX_URL from .env)"
        ),
    )
    args = ap.parse_args(argv)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    try:
        import django

        django.setup()
        from django.conf import settings
    except Exception as exc:  # noqa: BLE001
        say(
            "FAIL",
            "Load settings",
            short(exc),
            "Fix the variable named in the message in .env.",
        )
        return 1
    started = time.time()
    check_settings(settings)
    try:
        check_database()
    except Exception as exc:  # noqa: BLE001 - MongoDB down after the index check
        say("FAIL", "MongoDB", short(exc))
    if args.ldap:
        check_ldap(settings)
    if args.hub:
        check_hub(settings)
    index_url = args.index_url or settings.LAB.get("INDEX_URL", "")
    if index_url:
        check_index(index_url)
    else:
        say(
            "SKIP",
            "Private PyPI",
            "MPP_INDEX_URL is not set",
            "Set it in .env or pass --index-url.",
        )
    print(
        f"\n{COUNTS['PASS']} passed, {COUNTS['WARN']} warnings, {COUNTS['FAIL']}"
        f" failed, {COUNTS['SKIP']} skipped ({time.time() - started:.1f} s)"
    )
    return 1 if COUNTS["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
