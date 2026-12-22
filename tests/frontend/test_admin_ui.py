"""Phase 6 frontend: admin pages are admin-only, and the admin callbacks render API
data."""

import json

import plotly

from frontend import session as auth_session
from frontend.callbacks import admin as cb
from frontend.layouts.shell import admin_nav, home_header, navbar, topbar
from frontend.pages import admin as pages
from frontend.services import FALLBACK_NAV

from .conftest import USER, token_pair

ADMIN_USER = {**USER, "role": "admin"}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder, ensure_ascii=False)


def test_admin_link_only_for_admins():
    assert "/admin" in _render(navbar(ADMIN_USER, FALLBACK_NAV))
    assert "/admin" not in _render(navbar({**USER, "role": "user"}, FALLBACK_NAV))


def test_administration_is_separate_from_the_workspace():
    side = navbar(ADMIN_USER, FALLBACK_NAV)
    workspace, admin = side.children[1], side.children[2]
    assert "/admin" not in _render(workspace)  # not in the workspace menu
    assert (
        "msp-nav-workspace" in workspace.className
        and "msp-nav-admin" in admin.className
    )
    menu = _render(admin_nav())
    for href in (
        "/admin",
        "/admin/approvals",
        "/admin/users",
        "/admin/audit",
        "/dashboard",
    ):
        assert f'"href": "{href}"' in menu, href
    assert navbar({**USER, "role": "user"}, FALLBACK_NAV).children[2] is None
    # landing header button
    assert '"href": "/admin"' in _render(home_header(ADMIN_USER))
    assert '"href": "/admin"' not in _render(home_header({**USER, "role": "expert"}))
    top = _render(topbar(ADMIN_USER))
    assert '"href": "/admin"' in top and "crumb-admin" in top
    # back to the workspace
    assert "msp-workspace-link" in top and '"href": "/dashboard"' in top
    assert "msp-workspace-link" not in _render(topbar({**USER, "role": "expert"}))


def test_admin_pages_blocked_for_regular_users(app):
    with app.server.test_request_context("/admin/users"):
        auth_session.login_session(token_pair(), {**USER, "role": "user"})
        for _, _, _, layout in pages.ADMIN_PAGES:
            assert "Administrator access is required" in _render(layout())
        assert "Administrator access is required" in _render(
            pages.user_detail_layout("u1")
        )


def test_admin_pages_render_for_admins(app):
    with app.server.test_request_context("/admin"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        for _, path, title, layout in pages.ADMIN_PAGES:
            out = _render(layout())
            assert "Administration" in out and "Administrator access" not in out, path
            assert f'"children": "{title}"' in out, path  # heading = sidebar name


def test_users_and_audit_callbacks(app, fake_api):
    users = {
        "results": [
            {
                "id": "u2",
                "username": "bob",
                "full_name": "Bob",
                "company": "Quantum",
                "position": "PhD",
                "role": "user",
                "status": "disabled",
                "calculations": 3,
                "last_login_at": None,
            }
        ],
        "count": 1,
    }
    audit = {
        "results": [
            {
                "at": "2026-11-22T10:00:00+00:00",
                "action": "user.disabled",
                "actor": "root",
                "target_type": "user",
                "target": "bob",
                "details": {"sessions_revoked": 2},
                "ip": "10.0.0.1",
            }
        ],
        "count": 1,
        "page": 1,
        "page_size": 50,
        "actions": ["user.disabled"],
    }
    fake_api(
        {
            ("GET", "/admin/users/"): (200, users),
            ("GET", "/admin/audit-logs/"): (200, audit),
        },
        cb,
    )
    with app.server.test_request_context("/admin/users"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        out = _render(cb.load_users("quantum", None, None, 0, 0))
        assert "/admin/users/u2" in out and "disabled" in out
        body, actions, pages_ = cb.audit("user.", None, None, None, None, 1, 0)
        assert "user.disabled" in _render(body) and actions == [
            {"label": "user.disabled", "value": "user.disabled"}
        ]
        assert pages_ == 1


def _ctx(trigger, value=1):
    return type("Ctx", (), {"triggered_id": trigger, "triggered": [{"value": value}]})()


def test_status_in_the_users_list_switches_access(app, fake_api, monkeypatch):
    users = {
        "results": [
            {
                "id": "u2",
                "username": "bob",
                "full_name": "Bob",
                "role": "user",
                "status": "active",
            },
            {
                "id": ADMIN_USER["id"],
                "username": "alice",
                "full_name": "Alice",
                "role": "admin",
                "status": "active",
            },
        ],
        "count": 2,
    }
    http = fake_api(
        {
            ("GET", "/admin/users/"): (200, users),
            ("PATCH", "/admin/users/u2/"): (
                200,
                {"user": {**users["results"][0], "status": "disabled"}},
            ),
        },
        cb,
    )
    with app.server.test_request_context("/admin/users"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        out = _render(cb.load_users("", None, None, 0, 0))
        assert (
            '"type": "admin-status-toggle", "user": "u2"' in out
            and "Click to disable access" in out
        )
        assert f'"user": "{ADMIN_USER["id"]}"' not in out  # own account: not a switch
        # disabling asks first, and only the confirmation changes anything
        monkeypatch.setattr(
            cb,
            "ctx",
            _ctx(
                {
                    "type": "admin-status-toggle",
                    "user": "u2",
                    "name": "bob",
                    "status": "active",
                }
            ),
        )
        pending, shown, message, _alert, _version = cb.toggle_status([1], 3)
        assert (
            pending == {"id": "u2", "name": "bob"}
            and shown is True
            and "signed out" in message
        )
        assert not any(c[0] == "PATCH" for c in http.calls)
        note, version, cleared = cb.confirm_disable(1, pending, 3)
        assert (
            http.calls[-1][2]["json"] == {"status": "disabled"}
            and version == 4
            and cleared is None
        )
        assert "disabled and signed out" in _render(note)
        assert cb.confirm_disable(None, pending, 4) == (
            cb.no_update,
            cb.no_update,
            cb.no_update,
        )
        # enabling applies at once
        monkeypatch.setattr(
            cb,
            "ctx",
            _ctx(
                {
                    "type": "admin-status-toggle",
                    "user": "u2",
                    "name": "bob",
                    "status": "disabled",
                }
            ),
        )
        pending, shown, _msg, note, version = cb.toggle_status([1], 4)
        assert (
            shown is False
            and version == 5
            and http.calls[-1][2]["json"] == {"status": "active"}
        )
        assert "can log in again" in _render(note)


def test_backend_403_is_shown(app, fake_api):
    fake_api(
        {
            ("GET", "/admin/users/"): (
                403,
                {
                    "error": {
                        "code": "permission_denied",
                        "message": "Administrator role required.",
                    }
                },
            )
        },
        cb,
    )
    with app.server.test_request_context("/admin/users"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        assert "Administrator role required" in _render(
            cb.load_users("", None, None, 0, 0)
        )


def test_catalog_editor_renders_program(app):
    data = {
        "programs": [
            {
                "program_id": "vasp",
                "name": "VASP",
                "enabled": True,
                "workflow_implementation": "vasp",
                "adapter_registered": True,
                "adapter_stages": {"static": "Static SCF"},
                "validation_status": "testing",
                "pricing": {"credits_per_core_hour": 1.0},
                "estimation_model": {
                    "reference_sites": 10,
                    "stage_core_hours": {"static": 1.0},
                },
                "parameter_schema": [
                    {
                        "key": "encut",
                        "type": "float",
                        "label": "Cutoff",
                        "default": 520,
                        "min": 300,
                        "max": 1000,
                    }
                ],
                "properties": [
                    {
                        "property_id": "static",
                        "name": "Static",
                        "stages": ["static"],
                        "relaxation": "optional",
                        "validation_status": "testing",
                    }
                ],
                "methods": [
                    {
                        "method_id": "pbe",
                        "name": "PBE",
                        "cost_factor": 1,
                        "program_settings": {"GGA": "PE"},
                    }
                ],
                "profiles": [
                    {
                        "profile_id": "standard",
                        "name": "Standard",
                        "defaults": {"encut": 520},
                    }
                ],
            }
        ],
        "options": {
            "validation_status": ["testing", "validated"],
            "relaxation": ["always", "optional"],
            "category": [],
        },
    }
    out = _render(cb.render_catalog(data, "vasp"))
    for text in (
        "Save program",
        "prop-save",
        "method-save",
        "profile-save",
        "schema-input",
        "stage-cost",
        '\\"GGA\\": \\"PE\\"',
    ):
        assert text in out, text


def test_number_parsing_for_saves():
    assert cb._number_or_none("2") == 2 and cb._number_or_none("2.5") == 2.5
    # backend reports the error
    assert cb._number_or_none("") is None and cb._number_or_none("abc") == "abc"


def test_user_detail_offers_three_roles_and_sets_one(app, fake_api, monkeypatch):
    user = {
        "id": "u9",
        "username": "bob",
        "full_name": "Bob",
        "role": "user",
        "status": "active",
    }
    detail = {
        "user": user,
        "materials": 0,
        "credits": {"reason": "n/a"},
        "calculations": {"total": 0, "by_status": {}, "recent": []},
        "sessions": [],
        "activity": [],
    }
    http = fake_api(
        {
            ("GET", "/admin/users/u9/"): (200, detail),
            ("PATCH", "/admin/users/u9/"): (200, {"user": {**user, "role": "expert"}}),
        },
        cb,
    )
    with app.server.test_request_context("/admin/users/u9"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        out = _render(cb.load_user("u9", 0))
        assert all(f"role-{r}" in out for r in ("user", "expert", "admin"))
        monkeypatch.setattr(
            cb,
            "ctx",
            type(
                "Ctx",
                (),
                {
                    "triggered_id": {
                        "type": "admin-user-action",
                        "action": "role-expert",
                    }
                },
            )(),
        )
        alert_, version = cb.user_action([0, 1, 0, 0], user, 0)
        assert "Saved" in _render(alert_) and version == 1
        assert http.calls[-1][0] == "PATCH" and http.calls[-1][2]["json"] == {
            "role": "expert"
        }


def test_approvals_list_and_decisions(app, fake_api, monkeypatch):
    row = {
        "calculation_id": "calc-p1",
        "owner": "ursula",
        "owner_full_name": "Ursula",
        "material": "Si",
        "program": "vasp",
        "properties": ["static"],
        "status": "pending_approval",
        "submitted_at": None,
        "estimate": {"total_core_hours": 12.0},
    }
    http = fake_api(
        {
            ("GET", "/admin/approvals/"): (
                200,
                {"results": [row], "count": 1, "page": 1, "page_size": 50},
            ),
            ("POST", "/admin/approvals/calc-p1/approve/"): (
                200,
                {"calculation": {"status": "queued"}},
            ),
            ("POST", "/admin/approvals/calc-p1/reject/"): (
                200,
                {"calculation": {"status": "rejected"}},
            ),
        },
        cb,
    )
    with app.server.test_request_context("/admin/approvals"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        out = _render(cb.load_approvals(0, 0))
        assert "calc-p1" in out and "ursula" in out and "Approve" in out

        monkeypatch.setattr(
            cb,
            "ctx",
            type(
                "Ctx",
                (),
                {
                    "triggered_id": {
                        "type": "admin-approval",
                        "action": "reject",
                        "id": "calc-p1",
                    }
                },
            )(),
        )
        alert_, version = cb.decide_approval([0, 1], "", 0)
        assert "Enter a reason" in _render(alert_) and version is cb.no_update
        alert_, version = cb.decide_approval([0, 1], "Too big", 0)
        assert "rejected" in _render(alert_) and version == 1
        assert http.calls[-1][2]["json"] == {"reason": "Too big"}

        monkeypatch.setattr(
            cb,
            "ctx",
            type(
                "Ctx",
                (),
                {
                    "triggered_id": {
                        "type": "admin-approval",
                        "action": "approve",
                        "id": "calc-p1",
                    }
                },
            )(),
        )
        alert_, version = cb.decide_approval([1, 0], None, 1)
        assert (
            "approved" in _render(alert_)
            and "queued" in _render(alert_)
            and version == 2
        )


def _ctx_for(action):
    return type(
        "Ctx", (), {"triggered_id": {"type": "admin-hpc-action", "action": action}}
    )()


def test_unix_account_card_create_preview_and_lock(app, fake_api, monkeypatch):
    none = {
        "configured": True,
        "account": None,
        "suggested_name": "bob",
        "active_tokens": 0,
    }
    plan = {
        "dry_run": True,
        "unix_username": "bob",
        "uid": 5001,
        "gid": 5001,
        "entries": [
            {"op": "add", "dn": "cn=bob,ou=groups,dc=x"},
            {"op": "add", "dn": "uid=bob,ou=people,dc=x"},
            {"op": "modify", "dn": "cn=mpp-lab,ou=groups,dc=x"},
        ],
    }
    account = {
        "unix_username": "bob",
        "uid": 5001,
        "gid": 5001,
        "home": "/home/bob",
        "state": "active",
        "created_at": None,
        "error": None,
    }
    http = fake_api(
        {
            ("GET", "/lab/admin/users/u9/hpc-account/"): (200, none),
            ("POST", "/lab/admin/users/u9/hpc-account/"): (
                201,
                {"dry_run": False, "account": account},
            ),
            ("POST", "/lab/admin/users/u9/hpc-account/lock/"): (
                200,
                {"account": {**account, "state": "locked"}},
            ),
        },
        cb,
    )
    with app.server.test_request_context("/admin/users/u9"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        out = _render(cb.hpc_account("u9", 0, 0))
        assert (
            "Create account" in out
            and "Preview" in out
            and '"placeholder": "bob"' in out
        )

        http.routes["POST", "/lab/admin/users/u9/hpc-account/"] = (200, plan)
        monkeypatch.setattr(cb, "ctx", _ctx_for("preview"))
        alert_, version = cb.hpc_action([1, 0], [None], "u9", 0)
        assert "UID/GID 5001" in _render(alert_) and "uid=bob,ou=people" in _render(
            alert_
        )
        assert http.calls[-1][2]["json"] == {"dry_run": True}

        http.routes["POST", "/lab/admin/users/u9/hpc-account/"] = (
            201,
            {"dry_run": False, "account": account},
        )
        monkeypatch.setattr(cb, "ctx", _ctx_for("create"))
        alert_, version = cb.hpc_action([0, 1], ["bsmith"], "u9", 0)
        assert "Created bob" in _render(alert_) and version == 1
        assert http.calls[-1][2]["json"] == {
            "dry_run": False,
            "unix_username": "bsmith",
        }

        http.routes["GET", "/lab/admin/users/u9/hpc-account/"] = (
            200,
            {**none, "account": account, "active_tokens": 2},
        )
        out = _render(cb.hpc_account("u9", 1, 0))
        assert "Lock account" in out and "5001 / 5001" in out
        monkeypatch.setattr(cb, "ctx", _ctx_for("lock"))
        alert_, _ = cb.hpc_action([1], [], "u9", 1)
        assert (
            "locked" in _render(alert_) and http.calls[-1][2]["json"]["locked"] is True
        )


def test_unix_account_card_when_ldap_is_not_configured(app, fake_api):
    fake_api(
        {
            ("GET", "/lab/admin/users/u9/hpc-account/"): (
                200,
                {"configured": False, "account": None, "suggested_name": "bob"},
            )
        },
        cb,
    )
    with app.server.test_request_context("/admin/users/u9"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        assert "not configured" in _render(cb.hpc_account("u9", 0, 0))


STATS = {
    "days": 30,
    "since": "2026-11-06T00:00:00+00:00",
    "until": "2026-12-06T00:00:00+00:00",
    "users": {
        "total": 12,
        "by_role": {"user": 8, "expert": 3, "admin": 1},
        "by_status": {"active": 11},
        "new": 2,
        "signed_in": 9,
        "submitting": 5,
    },
    "calculations": {
        "submitted": 40,
        "by_group": {"completed": 30, "failed": 4, "running": 3, "pending": 3},
        "by_status": {},
        "success_rate": 88.2,
        "credits": {"estimated": 120.0, "consumed": 96.5},
        "avg_runtime_minutes": 45.0,
        "by_program": [{"name": "vasp", "count": 32}, {"name": "qe", "count": 8}],
        "by_property": [
            {"name": "band_structure", "count": 20},
            {"name": "static", "count": 18},
        ],
        "daily": [
            {"date": f"2026-12-0{i}", "submitted": i, "completed": i - 1, "failed": 0}
            for i in range(1, 6)
        ],
        "top_users": [
            {
                "user_id": "u2",
                "username": "bob",
                "count": 22,
                "completed": 20,
                "credits": 50.0,
            }
        ],
    },
    "now": {"pending_approvals": 3, "running": 2, "queued": 1},
    "totals": {
        "calculations": 410,
        "materials": 120,
        "projects": 14,
        "batches": 6,
        "notebooks": 9,
        "workflows": 2,
        "messages": 31,
    },
}


def test_overview_is_platform_statistics(app, fake_api):
    from frontend.callbacks import admin_stats

    with app.server.test_request_context("/admin"):
        auth_session.login_session(token_pair(), ADMIN_USER)
        page = _render(pages.overview_layout())
        assert (
            '"children": "Statistics"' in page
            and "admin-stats-days" in page
            and "admin-stats-body" in page
        )
        assert "Statistics" in _render(admin_nav())
        http = fake_api({("GET", "/admin/stats/"): (200, STATS)}, admin_stats)
        out = _render(admin_stats.load_stats(90, 0))
        assert http.calls[-1][2]["params"] == {"days": 90}
        for text in (
            "Platform totals",
            "Most active users",
            "bob",
            "88%",
            "Quantum ESPRESSO",
            "band structure",
            "Awaiting approval",
            "45 min",
            "96.5",
            "8 · 3 · 1",
            "Submitted",
            "Completed",
            "Failed",
        ):
            assert text in out, text
        http.routes["GET", "/admin/stats/"] = (
            200,
            {
                **STATS,
                "calculations": {
                    **STATS["calculations"],
                    "submitted": 0,
                    "by_group": {},
                    "by_program": [],
                    "by_property": [],
                    "top_users": [],
                    "success_rate": None,
                    "avg_runtime_minutes": None,
                },
            },
        )
        assert "No calculations in the last 30 days" in _render(
            admin_stats.load_stats(30, 0)
        )
        http.routes["GET", "/admin/stats/"] = (
            403,
            {"error": {"code": "forbidden", "message": "Not allowed."}},
        )
        assert "Not allowed" in _render(admin_stats.load_stats(30, 0))
