"""Administrator interface callbacks (webapp.md 5)."""

from __future__ import annotations

import json

import dash_bootstrap_components as dbc
from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.calculation_table import calculation_table
from frontend.components.common import alert, fmt_time, status_badge
from frontend.components.files import human_size
from frontend.pages.admin import ROLES

ROW = {"className": "small"}
ROLE_COLORS = {"admin": "dark", "expert": "info", "user": "secondary"}


def _call(fn):
    """Run an API call; returns (result, error component)."""
    try:
        return fn(session_client()), None
    except AuthExpired:
        return None, session_expired()
    except ApiError as exc:
        return None, alert(error_message(exc))


def _table(headers, rows, **kw):
    return dbc.Table(
        [html.Thead(html.Tr([html.Th(h) for h in headers])), html.Tbody(rows)],
        size="sm",
        hover=True,
        responsive=True,
        className="align-middle",
        **kw,
    )


def _num(value, digits=2):
    return (
        "—"
        if value is None
        else (f"{value:,.{digits}f}" if isinstance(value, float) else f"{value:,}")
    )


# --- users ----------------------------------------------------------------------------


def status_toggle(user: dict, me: str | None):
    """The account status as a button that switches access (a plain label on the
    admin's own row)."""
    active = user["status"] == "active"
    if user["id"] == me:
        return dbc.Badge(
            user["status"],
            color="success" if active else "danger",
            title="Your own account",
        )
    return html.Button(
        user["status"],
        type="button",
        n_clicks=0,
        id={
            "type": "admin-status-toggle",
            "user": user["id"],
            "name": user["username"],
            "status": user["status"],
        },
        title="Click to disable access" if active else "Click to enable access",
        className="msp-status-toggle " + ("is-active" if active else "is-disabled"),
    )


@callback(
    Output("admin-users-body", "children"),
    Input("admin-user-search", "value"),
    Input("admin-user-role", "value"),
    Input("admin-user-status", "value"),
    Input("admin-users-refresh", "n_clicks"),
    Input("admin-users-version", "data"),
)
def load_users(search, role, status, _n, _version):
    data, err = _call(
        lambda c: c.admin_users(search=search, role=role, status=status, page_size=100)
    )
    if err:
        return err
    me = (auth_session.current_user() or {}).get("id")
    rows = [
        html.Tr(
            [
                html.Td(dcc.Link(u["username"], href=f"/admin/users/{u['id']}")),
                html.Td(u["full_name"]),
                html.Td(u.get("company") or "—"),
                html.Td(u.get("position") or "—"),
                html.Td(
                    dbc.Badge(u["role"], color=ROLE_COLORS.get(u["role"], "secondary"))
                ),
                html.Td(status_toggle(u, me)),
                html.Td(u.get("calculations", 0), className="text-end"),
                html.Td(fmt_time(u.get("last_login_at")), **ROW),
            ]
        )
        for u in data["results"]
    ]
    return html.Div(
        [
            html.Div(f"{data['count']} users", className="small text-muted mb-1"),
            _table(
                [
                    "Username",
                    "Full name",
                    "Company",
                    "Position",
                    "Role",
                    "Status",
                    "Calculations",
                    "Last login",
                ],
                rows,
            ),
        ]
    )


@callback(
    Output("admin-user-body", "children"),
    Input("admin-user-id", "data"),
    Input("admin-user-version", "data"),
)
def load_user(user_id, _version):
    data, err = _call(lambda c: c.admin_user(user_id))
    if err:
        return err
    u = data["user"]
    me = (auth_session.current_user() or {}).get("id")
    controls = html.Div(
        [
            html.Div(
                [
                    html.Span("Role: ", className="small text-muted me-1"),
                    dbc.ButtonGroup(
                        [
                            dbc.Button(
                                role,
                                id={
                                    "type": "admin-user-action",
                                    "action": f"role-{role}",
                                },
                                size="sm",
                                n_clicks=0,
                                color="dark" if u["role"] == role else "outline-dark",
                                disabled=u["id"] == me or u["role"] == role,
                            )
                            for role in ROLES
                        ],
                        size="sm",
                    ),
                ],
                className="mb-2",
            ),
            dbc.Button(
                "Disable account" if u["status"] == "active" else "Enable account",
                id={"type": "admin-user-action", "action": "status"},
                size="sm",
                color=(
                    "outline-danger" if u["status"] == "active" else "outline-success"
                ),
                n_clicks=0,
                disabled=u["id"] == me,
            ),
            html.Div(
                (
                    "You cannot change your own role or status."
                    if u["id"] == me
                    else "Disabling signs the user out everywhere."
                ),
                className="small text-muted mt-1",
            ),
        ]
    )
    info = dbc.Card(
        [
            dbc.CardHeader(
                [
                    html.Span(u["username"], className="fw-semibold me-2"),
                    dbc.Badge(u["role"], color=ROLE_COLORS.get(u["role"], "secondary")),
                    dbc.Badge(
                        u["status"],
                        className="ms-1",
                        color="success" if u["status"] == "active" else "danger",
                    ),
                ]
            ),
            dbc.CardBody(
                dbc.Row(
                    [
                        dbc.Col(
                            dbc.Table(
                                html.Tbody(
                                    [
                                        html.Tr(
                                            [
                                                html.Th(
                                                    k, className="text-muted fw-normal"
                                                ),
                                                html.Td(v),
                                            ]
                                        )
                                        for k, v in [
                                            ("Full name", u["full_name"]),
                                            ("Company", u.get("company") or "—"),
                                            ("Position", u.get("position") or "—"),
                                            (
                                                "Registered",
                                                fmt_time(u.get("created_at")),
                                            ),
                                            (
                                                "Last login",
                                                fmt_time(u.get("last_login_at")),
                                            ),
                                            ("Materials", data.get("materials", 0)),
                                            ("Credits", data["credits"].get("reason")),
                                        ]
                                    ]
                                ),
                                size="sm",
                                borderless=True,
                            ),
                            md=7,
                        ),
                        dbc.Col(controls, md=5),
                    ]
                )
            ),
        ],
        className="shadow-sm mb-3",
    )
    calcs = data["calculations"]
    calc_card = dbc.Card(
        [
            dbc.CardHeader(
                f"Calculations ({calcs['total']}: "
                + ", ".join(
                    f"{k.replace('_', ' ')} {v}"
                    for k, v in sorted(calcs["by_status"].items())
                )
                + ")"
            ),
            dbc.CardBody(
                calculation_table(calcs["recent"]) if calcs["recent"] else "None."
            ),
        ],
        className="shadow-sm mb-3",
    )
    sessions = dbc.Card(
        [
            dbc.CardHeader(f"Active sessions ({len(data['sessions'])})"),
            dbc.CardBody(
                _table(
                    ["Signed in", "Last refresh", "Expires", "IP", "Browser"],
                    [
                        html.Tr(
                            [
                                html.Td(fmt_time(s["created_at"]), **ROW),
                                html.Td(fmt_time(s["last_refreshed_at"]), **ROW),
                                html.Td(fmt_time(s["expires_at"]), **ROW),
                                html.Td(s.get("ip") or "—", **ROW),
                                html.Td(html.Small((s.get("user_agent") or "")[:80])),
                            ]
                        )
                        for s in data["sessions"]
                    ],
                )
                if data["sessions"]
                else "None."
            ),
        ],
        className="shadow-sm mb-3",
    )
    activity = dbc.Card(
        [
            dbc.CardHeader("Account activity"),
            dbc.CardBody(
                _table(
                    ["Time", "Action", "Details"],
                    [
                        html.Tr(
                            [
                                html.Td(fmt_time(a["at"]), **ROW),
                                html.Td(html.Code(a["action"])),
                                html.Td(
                                    html.Small(json.dumps(a.get("details") or {})[:160])
                                ),
                            ]
                        )
                        for a in data["activity"]
                    ],
                )
                if data["activity"]
                else "None."
            ),
        ],
        className="shadow-sm mb-3",
    )
    return html.Div(
        [
            dcc.Store(id="admin-user-current", data=u),
            info,
            calc_card,
            sessions,
            activity,
        ]
    )


@callback(
    Output("admin-user-alert", "children"),
    Output("admin-user-version", "data"),
    Input({"type": "admin-user-action", "action": ALL}, "n_clicks"),
    State("admin-user-current", "data"),
    State("admin-user-version", "data"),
    prevent_initial_call=True,
)
def user_action(clicks, user, version):
    if not ctx.triggered_id or not any(clicks or []) or not user:
        return no_update, no_update
    action = ctx.triggered_id["action"]
    if action.startswith("role-"):
        change = {"role": action.removeprefix("role-")}
    else:
        change = {"status": "disabled" if user["status"] == "active" else "active"}
    result, err = _call(lambda c: c.admin_update_user(user["id"], **change))
    if err:
        return err, (version or 0) + 1
    warnings = (result or {}).get("warnings") or []
    return (
        alert("Saved. " + " ".join(warnings), "warning")
        if warnings
        else alert("Saved.", "success")
    ), (version or 0) + 1


# --- Unix account (LDAP) on the user page ---------------------------------------------

HPC_STATE_COLORS = {
    "active": "success",
    "locked": "danger",
    "failed": "warning",
    "pending": "secondary",
}


@callback(
    Output("admin-hpc-body", "children"),
    Input("admin-user-id", "data"),
    Input("admin-hpc-version", "data"),
    Input("admin-user-version", "data"),
)
def hpc_account(user_id, _v, _uv):
    if not user_id:
        return no_update
    data, err = _call(lambda c: c.admin_hpc_account(user_id))
    if err:
        return err
    account = data.get("account")
    if not data.get("configured"):
        note = html.Div(
            "LDAP is not configured on this platform (LAB_LDAP_* settings), so accounts"
            " cannot be created yet.",
            className="small text-muted",
        )
        if not account:
            return note
    if account and account["state"] in ("active", "locked"):
        locked = account["state"] == "locked"
        rows = [
            ("Unix name", html.Code(account["unix_username"])),
            ("UID / GID", f"{account['uid']} / {account['gid']}"),
            ("Home", html.Code(account.get("home") or "—")),
            ("Created", fmt_time(account.get("created_at"))),
            ("JupyterLab tokens", data.get("active_tokens", 0)),
        ]
        if locked and account.get("locked_reason"):
            rows.append(("Locked because", account["locked_reason"]))
        return html.Div(
            [
                dbc.Badge(
                    account["state"],
                    color=HPC_STATE_COLORS.get(account["state"], "secondary"),
                    className="mb-2",
                ),
                dbc.Table(
                    html.Tbody(
                        [
                            html.Tr(
                                [
                                    html.Th(k, className="text-muted fw-normal"),
                                    html.Td(v),
                                ]
                            )
                            for k, v in rows
                        ]
                    ),
                    size="sm",
                    borderless=True,
                ),
                dbc.Button(
                    "Unlock account" if locked else "Lock account",
                    size="sm",
                    color="success" if locked else "danger",
                    outline=True,
                    n_clicks=0,
                    id={
                        "type": "admin-hpc-action",
                        "action": "unlock" if locked else "lock",
                    },
                ),
            ]
        )
    failed = account and account["state"] in ("failed", "pending")
    return html.Div(
        [
            (
                dbc.Alert(
                    f"The last attempt failed: {account.get('error') or account['state']}."
                    f" Retry below; the same name and UID ({account['unix_username']},"
                    f" {account['uid']}) are kept.",
                    color="warning",
                    className="small py-2",
                )
                if failed
                else None
            ),
            dbc.InputGroup(
                [
                    dbc.InputGroupText("Unix name"),
                    dbc.Input(
                        id={"type": "admin-hpc-name", "i": 0},
                        value=None,
                        disabled=bool(failed),
                        placeholder=(account or {}).get("unix_username")
                        or data.get("suggested_name")
                        or "choose a name (a-z, 0-9, _ -)",
                    ),
                    dbc.Button(
                        "Preview",
                        color="secondary",
                        outline=True,
                        n_clicks=0,
                        id={"type": "admin-hpc-action", "action": "preview"},
                    ),
                    dbc.Button(
                        "Retry" if failed else "Create account",
                        color="primary",
                        n_clicks=0,
                        id={"type": "admin-hpc-action", "action": "create"},
                    ),
                ],
                size="sm",
            ),
            html.Div(
                "Leave the name empty to use the suggested one.",
                className="small text-muted mt-1",
            ),
        ]
    )


@callback(
    Output("admin-hpc-alert", "children"),
    Output("admin-hpc-version", "data"),
    Input({"type": "admin-hpc-action", "action": ALL}, "n_clicks"),
    State({"type": "admin-hpc-name", "i": ALL}, "value"),
    State("admin-user-id", "data"),
    State("admin-hpc-version", "data"),
    prevent_initial_call=True,
)
def hpc_action(clicks, names, user_id, version):
    if not ctx.triggered_id or not any(clicks or []) or not user_id:
        return no_update, no_update
    action = ctx.triggered_id["action"]
    name = ((names or [None])[0] or "").strip() or None
    bump = (version or 0) + 1
    if action == "preview":
        result, err = _call(
            lambda c: c.admin_create_hpc_account(user_id, name, dry_run=True)
        )
        if err:
            return err, no_update
        entries = html.Ul(
            [
                html.Li(
                    [html.Code(e["op"]), " ", html.Code(e["dn"])], className="small"
                )
                for e in result["entries"]
            ]
        )
        return (
            dbc.Alert(
                [
                    html.Div(
                        f"Would create {result['unix_username']} with UID/GID"
                        f" {result['uid']}:"
                    ),
                    entries,
                ],
                color="info",
                className="small py-2",
            ),
            no_update,
        )
    if action == "create":
        result, err = _call(lambda c: c.admin_create_hpc_account(user_id, name))
        if err:
            return err, bump
        acct = result["account"]
        return (
            alert(
                f"Created {acct['unix_username']} (UID {acct['uid']}). Ask the"
                f" administrators to create the home directory {acct['home']} with"
                " mpp-mkhome if it is not created automatically.",
                "success",
            ),
            bump,
        )
    result, err = _call(
        lambda c: c.admin_lock_hpc_account(
            user_id,
            action == "lock",
            "locked by an administrator" if action == "lock" else "",
        )
    )
    if err:
        return err, bump
    return (
        alert(
            (
                "Account locked; JupyterLab tokens revoked."
                if action == "lock"
                else "Account unlocked."
            ),
            "success",
        ),
        bump,
    )


@callback(
    Output("admin-user-alert", "children", allow_duplicate=True),
    Output("admin-new-password", "value"),
    Input("admin-reset-password", "submit_n_clicks"),
    State("admin-new-password", "value"),
    State("admin-user-id", "data"),
    prevent_initial_call=True,
)
def reset_password(clicks, password, user_id):
    if not clicks:
        return no_update, no_update
    if not password:
        return alert("Enter a new password first.", "warning"), no_update
    result, err = _call(lambda c: c.admin_reset_password(user_id, password))
    if err:
        return err, no_update
    return (
        alert(
            f"Password reset; {result['sessions_revoked']} session(s) signed out.",
            "success",
        ),
        "",
    )


# --- catalog --------------------------------------------------------------------------


@callback(
    Output("admin-catalog-data", "data"),
    Output("admin-program-select", "options"),
    Output("admin-program-select", "value"),
    Input("admin-catalog-refresh", "n_clicks"),
    State("admin-program-select", "value"),
)
def load_catalog(_n, selected):
    data, err = _call(lambda c: c.admin_catalog())
    if err:
        return {"error": True}, [], None
    options = [
        {
            "label": f"{p['name']}{'' if p.get('enabled', True) else ' (disabled)'}",
            "value": p["program_id"],
        }
        for p in data["programs"]
    ]
    values = [o["value"] for o in options]
    return (
        data,
        options,
        selected if selected in values else (values[0] if values else None),
    )


def _field(label, component, width=4):
    return dbc.Col(
        [dbc.Label(label, className="small mb-0"), component],
        md=width,
        className="mb-2",
    )


def _status_dropdown(id_, value, options):
    return dcc.Dropdown(
        id=id_,
        value=value,
        clearable=False,
        options=[{"label": o, "value": o} for o in options],
    )


def _schema_cell(key: str, attr: str, value, numeric: bool, enabled: bool):
    """One editable cell of the parameter-schema table (numbers for numeric
    parameters, except the label)."""
    return html.Td(
        dbc.Input(
            id={"type": "schema-input", "key": key, "attr": attr},
            value=value,
            size="sm",
            type="number" if numeric and attr != "label" else "text",
            step="any",
            disabled=not enabled,
        )
    )


@callback(
    Output("admin-catalog-body", "children"),
    Input("admin-catalog-data", "data"),
    Input("admin-program-select", "value"),
)
def render_catalog(data, program_id):
    if not data or data.get("error"):
        return alert("The catalog could not be loaded.") if data else None
    program = next((p for p in data["programs"] if p["program_id"] == program_id), None)
    if program is None:
        return html.Div("Select a program.", className="text-muted")
    opts = data["options"]
    f = lambda name: {"type": "prog-field", "field": name}  # noqa: E731
    model = program.get("estimation_model") or {}
    implementation = (
        f" · workflow implementation {program.get('workflow_implementation')}"
        f"{'' if program.get('adapter_registered') else ' (NOT REGISTERED)'}"
    )
    program_card = dbc.Card(
        [
            dbc.CardHeader(
                [
                    html.Span(f"{program['name']} ", className="fw-semibold"),
                    html.Code(program["program_id"]),
                    html.Small(implementation, className="text-muted"),
                ]
            ),
            dbc.CardBody(
                [
                    dbc.Row(
                        [
                            _field(
                                "Name",
                                dbc.Input(id=f("name"), value=program.get("name")),
                            ),
                            _field(
                                "Enabled",
                                dbc.Switch(
                                    id=f("enabled"), value=program.get("enabled", True)
                                ),
                                2,
                            ),
                            _field(
                                "Validation status",
                                _status_dropdown(
                                    f("validation_status"),
                                    program.get("validation_status"),
                                    opts["validation_status"],
                                ),
                                3,
                            ),
                            _field(
                                "Max. atoms",
                                dbc.Input(
                                    id=f("max_sites"),
                                    type="number",
                                    min=1,
                                    value=(
                                        program.get("resource_constraints") or {}
                                    ).get("max_sites"),
                                ),
                                3,
                            ),
                            _field(
                                "Description",
                                dbc.Textarea(
                                    id=f("description"),
                                    value=program.get("description"),
                                    rows=2,
                                ),
                                6,
                            ),
                            _field(
                                "Installed version information",
                                dbc.Textarea(
                                    id=f("version_info"),
                                    value=program.get("version_info"),
                                    rows=2,
                                ),
                                6,
                            ),
                            _field(
                                "Credits per core-hour",
                                dbc.Input(
                                    id=f("credits_per_core_hour"),
                                    type="number",
                                    min=0,
                                    step="any",
                                    value=(program.get("pricing") or {}).get(
                                        "credits_per_core_hour"
                                    ),
                                ),
                                3,
                            ),
                            _field(
                                "jobflow-remote exec_config",
                                dbc.Input(
                                    id=f("exec_config"),
                                    placeholder="none",
                                    value=(program.get("execution") or {}).get(
                                        "exec_config"
                                    )
                                    or "",
                                ),
                                3,
                            ),
                        ]
                    ),
                    dbc.Button(
                        "Save program",
                        id="prog-save",
                        size="sm",
                        color="primary",
                        n_clicks=0,
                    ),
                ]
            ),
        ],
        className="shadow-sm mb-3",
    )

    stage_costs = model.get("stage_core_hours") or {}
    coef_keys = [
        k
        for k, v in model.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    ]
    estimation_card = dbc.Card(
        [
            dbc.CardHeader("Estimation model (core-hours and scaling coefficients)"),
            dbc.CardBody(
                [
                    dbc.Row(
                        [
                            _field(
                                program.get("adapter_stages", {}).get(stage, stage),
                                dbc.Input(
                                    id={"type": "stage-cost", "stage": stage},
                                    type="number",
                                    min=0,
                                    step="any",
                                    value=hours,
                                ),
                                3,
                            )
                            for stage, hours in stage_costs.items()
                        ]
                    ),
                    dbc.Row(
                        [
                            _field(
                                key.replace("_", " "),
                                dbc.Input(
                                    id={"type": "model-coef", "key": key},
                                    type="number",
                                    step="any",
                                    value=model[key],
                                ),
                                3,
                            )
                            for key in coef_keys
                        ]
                    ),
                    dbc.Button(
                        "Save estimation model",
                        id="cost-save",
                        size="sm",
                        color="primary",
                        n_clicks=0,
                    ),
                ]
            ),
        ],
        className="shadow-sm mb-3",
    )

    schema_rows = []
    for s in program.get("parameter_schema") or []:
        numeric = s.get("type") in ("float", "int")
        cells = [_schema_cell(s["key"], "label", s.get("label"), numeric, True)]
        cells += [
            _schema_cell(s["key"], attr, s.get(attr), numeric, numeric)
            for attr in ("default", "recommended", "min", "max")
        ]
        schema_rows.append(
            html.Tr(
                [
                    html.Td(html.Code(s["key"])),
                    html.Td(s.get("type"), **ROW),
                    *cells,
                    html.Td(s.get("unit") or "", **ROW),
                ]
            )
        )
    schema_card = dbc.Card(
        [
            dbc.CardHeader("Parameter schema (keys and types are defined in code)"),
            dbc.CardBody(
                [
                    _table(
                        [
                            "Key",
                            "Type",
                            "Label",
                            "Default",
                            "Recommended",
                            "Min",
                            "Max",
                            "Unit",
                        ],
                        schema_rows,
                    ),
                    html.Div(
                        "Defaults of non-numeric parameters are changed in the profiles"
                        " below.",
                        className="small text-muted",
                    ),
                    dbc.Button(
                        "Save parameter schema",
                        id="schema-save",
                        size="sm",
                        color="primary",
                        n_clicks=0,
                    ),
                ]
            ),
        ],
        className="shadow-sm mb-3",
    )

    prop_rows = [
        html.Tr(
            [
                html.Td(
                    [
                        html.Div(p["name"]),
                        html.Code(p["property_id"], className="small"),
                    ]
                ),
                html.Td(
                    dbc.Switch(
                        id={
                            "type": "prop-field",
                            "id": p["property_id"],
                            "field": "enabled",
                        },
                        value=p.get("enabled", True),
                    )
                ),
                html.Td(
                    _status_dropdown(
                        {
                            "type": "prop-field",
                            "id": p["property_id"],
                            "field": "validation_status",
                        },
                        p.get("validation_status"),
                        opts["validation_status"],
                    ),
                    style={"minWidth": "9rem"},
                ),
                html.Td(
                    _status_dropdown(
                        {
                            "type": "prop-field",
                            "id": p["property_id"],
                            "field": "relaxation",
                        },
                        p.get("relaxation"),
                        opts["relaxation"],
                    ),
                    style={"minWidth": "8rem"},
                ),
                html.Td(
                    dcc.Dropdown(
                        id={
                            "type": "prop-field",
                            "id": p["property_id"],
                            "field": "stages",
                        },
                        multi=True,
                        value=p.get("stages"),
                        options=[
                            {"label": label, "value": key}
                            for key, label in program.get("adapter_stages", {}).items()
                        ],
                    ),
                    style={"minWidth": "16rem"},
                ),
                html.Td(
                    dbc.Input(
                        id={
                            "type": "prop-field",
                            "id": p["property_id"],
                            "field": "base_credits",
                        },
                        type="number",
                        min=0,
                        step="any",
                        size="sm",
                        value=(p.get("pricing") or {}).get("base_credits"),
                    ),
                    style={"maxWidth": "6rem"},
                ),
                html.Td(
                    dbc.Button(
                        "Save",
                        id={"type": "prop-save", "id": p["property_id"]},
                        size="sm",
                        n_clicks=0,
                    )
                ),
            ]
        )
        for p in program["properties"]
    ]
    props_card = dbc.Card(
        [
            dbc.CardHeader("Properties"),
            dbc.CardBody(
                _table(
                    [
                        "Property",
                        "Enabled",
                        "Validation",
                        "Relax first",
                        "Stages",
                        "Base credits",
                        "",
                    ],
                    prop_rows,
                )
            ),
        ],
        className="shadow-sm mb-3",
    )

    prop_options = [
        {"label": p["name"], "value": p["property_id"]} for p in program["properties"]
    ]
    method_rows = [
        html.Tr(
            [
                html.Td(
                    [
                        html.Div(m["name"]),
                        html.Small(m.get("category") or "", className="text-muted"),
                    ]
                ),
                html.Td(
                    dbc.Switch(
                        id={
                            "type": "method-field",
                            "id": m["method_id"],
                            "field": "enabled",
                        },
                        value=m.get("enabled", True),
                    )
                ),
                html.Td(
                    dbc.Input(
                        id={
                            "type": "method-field",
                            "id": m["method_id"],
                            "field": "cost_factor",
                        },
                        type="number",
                        min=0,
                        step="any",
                        size="sm",
                        value=m.get("cost_factor"),
                    ),
                    style={"maxWidth": "6rem"},
                ),
                html.Td(
                    dcc.Dropdown(
                        id={
                            "type": "method-field",
                            "id": m["method_id"],
                            "field": "supported_properties",
                        },
                        multi=True,
                        value=m.get("supported_properties"),
                        options=prop_options,
                        placeholder="All properties",
                    ),
                    style={"minWidth": "16rem"},
                ),
                html.Td(
                    html.Code(
                        json.dumps(m.get("program_settings") or {}), className="small"
                    )
                ),
                html.Td(
                    dbc.Button(
                        "Save",
                        id={"type": "method-save", "id": m["method_id"]},
                        size="sm",
                        n_clicks=0,
                    )
                ),
            ]
        )
        for m in program["methods"]
    ]
    methods_card = dbc.Card(
        [
            dbc.CardHeader("Methods"),
            dbc.CardBody(
                _table(
                    [
                        "Method",
                        "Enabled",
                        "Cost factor",
                        "Supported properties",
                        "Program settings (code)",
                        "",
                    ],
                    method_rows,
                )
            ),
        ],
        className="shadow-sm mb-3",
    )

    profile_rows = [
        html.Tr(
            [
                html.Td(
                    [
                        html.Div(pf["name"]),
                        html.Small(
                            "editable by users" if pf.get("editable") else "", **ROW
                        ),
                    ]
                ),
                html.Td(
                    dbc.Switch(
                        id={
                            "type": "profile-field",
                            "id": pf["profile_id"],
                            "field": "enabled",
                        },
                        value=pf.get("enabled", True),
                    )
                ),
                html.Td(
                    dbc.Textarea(
                        id={"type": "profile-defaults", "id": pf["profile_id"]},
                        value=json.dumps(pf.get("defaults") or {}, indent=1),
                        rows=3,
                        className="font-monospace small",
                    ),
                    style={"minWidth": "24rem"},
                ),
                html.Td(
                    dbc.Button(
                        "Save",
                        id={"type": "profile-save", "id": pf["profile_id"]},
                        size="sm",
                        n_clicks=0,
                    )
                ),
            ]
        )
        for pf in program["profiles"]
    ]
    profiles_card = dbc.Card(
        [
            dbc.CardHeader("Profiles (defaults as JSON; validated against the schema)"),
            dbc.CardBody(_table(["Profile", "Enabled", "Defaults", ""], profile_rows)),
        ],
        className="shadow-sm mb-3",
    )
    return html.Div(
        [
            program_card,
            props_card,
            methods_card,
            profiles_card,
            schema_card,
            estimation_card,
        ]
    )


def _number_or_none(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return int(number) if number.is_integer() else number


@callback(
    Output("admin-catalog-alert", "children"),
    Input("prog-save", "n_clicks"),
    State({"type": "prog-field", "field": ALL}, "value"),
    State({"type": "prog-field", "field": ALL}, "id"),
    State("admin-program-select", "value"),
    prevent_initial_call=True,
)
def save_program(n, values, ids, program_id):
    if not n:
        return no_update
    fields = {}
    for value, id_ in zip(values, ids):
        name = id_["field"]
        fields[name] = (
            _number_or_none(value)
            if name in ("max_sites", "credits_per_core_hour")
            else value
        )
    _, err = _call(lambda c: c.admin_update_program(program_id, fields))
    return err or alert("Program saved.", "success")


@callback(
    Output("admin-catalog-alert", "children", allow_duplicate=True),
    Input("cost-save", "n_clicks"),
    State({"type": "stage-cost", "stage": ALL}, "value"),
    State({"type": "stage-cost", "stage": ALL}, "id"),
    State({"type": "model-coef", "key": ALL}, "value"),
    State({"type": "model-coef", "key": ALL}, "id"),
    State("admin-program-select", "value"),
    prevent_initial_call=True,
)
def save_estimation(n, costs, cost_ids, coefs, coef_ids, program_id):
    if not n:
        return no_update
    model = {i["key"]: _number_or_none(v) for v, i in zip(coefs, coef_ids)}
    model["stage_core_hours"] = {
        i["stage"]: _number_or_none(v) for v, i in zip(costs, cost_ids)
    }
    _, err = _call(
        lambda c: c.admin_update_program(program_id, {"estimation_model": model})
    )
    return err or alert("Estimation model saved.", "success")


@callback(
    Output("admin-catalog-alert", "children", allow_duplicate=True),
    Input("schema-save", "n_clicks"),
    State({"type": "schema-input", "key": ALL, "attr": ALL}, "value"),
    State({"type": "schema-input", "key": ALL, "attr": ALL}, "id"),
    State({"type": "schema-input", "key": ALL, "attr": ALL}, "disabled"),
    State("admin-program-select", "value"),
    prevent_initial_call=True,
)
def save_schema(n, values, ids, disabled, program_id):
    if not n:
        return no_update
    updates: dict[str, dict] = {}
    for value, id_, off in zip(values, ids, disabled):
        if off:
            continue
        attr = id_["attr"]
        if attr != "label" and value in (None, ""):
            continue
        updates.setdefault(id_["key"], {"key": id_["key"]})[attr] = (
            value if attr == "label" else _number_or_none(value)
        )
    _, err = _call(
        lambda c: c.admin_update_program(
            program_id, {"parameter_schema": list(updates.values())}
        )
    )
    return err or alert("Parameter schema saved.", "success")


def _row_values(values, ids, row_id) -> dict:
    return {i["field"]: v for v, i in zip(values, ids) if i["id"] == row_id}


@callback(
    Output("admin-catalog-alert", "children", allow_duplicate=True),
    Input({"type": "prop-save", "id": ALL}, "n_clicks"),
    State({"type": "prop-field", "id": ALL, "field": ALL}, "value"),
    State({"type": "prop-field", "id": ALL, "field": ALL}, "id"),
    State("admin-program-select", "value"),
    prevent_initial_call=True,
)
def save_property(clicks, values, ids, program_id):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update
    pid = ctx.triggered_id["id"]
    fields = _row_values(values, ids, pid)
    fields["base_credits"] = _number_or_none(fields.get("base_credits"))
    _, err = _call(
        lambda c: c.admin_update_catalog_item(program_id, "properties", pid, fields)
    )
    return err or alert(f"Property {pid} saved.", "success")


@callback(
    Output("admin-catalog-alert", "children", allow_duplicate=True),
    Input({"type": "method-save", "id": ALL}, "n_clicks"),
    State({"type": "method-field", "id": ALL, "field": ALL}, "value"),
    State({"type": "method-field", "id": ALL, "field": ALL}, "id"),
    State("admin-program-select", "value"),
    prevent_initial_call=True,
)
def save_method(clicks, values, ids, program_id):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update
    mid = ctx.triggered_id["id"]
    fields = _row_values(values, ids, mid)
    fields["cost_factor"] = _number_or_none(fields.get("cost_factor"))
    fields["supported_properties"] = fields.get("supported_properties") or None
    _, err = _call(
        lambda c: c.admin_update_catalog_item(program_id, "methods", mid, fields)
    )
    return err or alert(f"Method {mid} saved.", "success")


@callback(
    Output("admin-catalog-alert", "children", allow_duplicate=True),
    Input({"type": "profile-save", "id": ALL}, "n_clicks"),
    State({"type": "profile-defaults", "id": ALL}, "value"),
    State({"type": "profile-defaults", "id": ALL}, "id"),
    State({"type": "profile-field", "id": ALL, "field": ALL}, "value"),
    State({"type": "profile-field", "id": ALL, "field": ALL}, "id"),
    State("admin-program-select", "value"),
    prevent_initial_call=True,
)
def save_profile(clicks, defaults, default_ids, values, ids, program_id):
    if not ctx.triggered_id or not any(clicks or []):
        return no_update
    pf = ctx.triggered_id["id"]
    raw = next((v for v, i in zip(defaults, default_ids) if i["id"] == pf), "{}")
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        return alert(f"Profile {pf}: defaults are not valid JSON ({exc.msg}).")
    fields = {**_row_values(values, ids, pf), "defaults": parsed}
    _, err = _call(
        lambda c: c.admin_update_catalog_item(program_id, "profiles", pf, fields)
    )
    return err or alert(f"Profile {pf} saved.", "success")


# --- workflows ------------------------------------------------------------------------


@callback(
    Output("admin-workflows-body", "children"),
    Input("admin-workflows-refresh", "n_clicks"),
)
def load_workflows(_n):
    data, err = _call(lambda c: c.admin_workflows())
    if err:
        return err
    cards = []
    for w in data["workflows"]:
        stages = _table(
            ["Stage", "Label", "Depends on", "Results"],
            [
                html.Tr(
                    [
                        html.Td(html.Code(s["key"])),
                        html.Td(s["label"]),
                        html.Td(", ".join(s["depends_on"]) or "—", **ROW),
                        html.Td(", ".join(s["results"]) or "—", **ROW),
                    ]
                )
                for s in w["stages"]
            ],
        )
        props = _table(
            ["Program", "Property", "Stages", "Relax first", "Status"],
            [
                html.Tr(
                    [
                        html.Td(p["program_id"]),
                        html.Td(p["name"]),
                        html.Td(" → ".join(p["stages"]), **ROW),
                        html.Td(p.get("relaxation")),
                        html.Td(
                            dbc.Badge(
                                p.get("validation_status") or "—",
                                color=(
                                    "success"
                                    if p.get("validation_status") == "validated"
                                    else "warning"
                                ),
                            )
                        ),
                    ]
                )
                for p in w["properties"]
            ],
        )
        execution = []
        for program_id, st in w["execution"].items():
            execution.append(
                html.Div(
                    [
                        html.Strong(program_id),
                        " · ",
                        ", ".join(
                            f"{k.replace('_', ' ')}: {v}"
                            for k, v in sorted(st["by_status"].items())
                        )
                        or "no runs yet",
                        (
                            html.Div(
                                "Failures: "
                                + ", ".join(
                                    f"{k.replace('_', ' ')} {v}"
                                    for k, v in st["outcomes"].items()
                                ),
                                className="small text-danger",
                            )
                            if st["outcomes"]
                            else None
                        ),
                        (
                            html.Div(
                                "Failed stages: "
                                + ", ".join(
                                    f"{k} {v}" for k, v in st["failed_stages"].items()
                                ),
                                className="small text-muted",
                            )
                            if st["failed_stages"]
                            else None
                        ),
                        (
                            html.Div(
                                "Workflow versions used: "
                                + ", ".join(st["versions_used"]),
                                className="small text-muted",
                            )
                            if st["versions_used"]
                            else None
                        ),
                    ],
                    className="mb-1",
                )
            )
        cards.append(
            dbc.Card(
                [
                    dbc.CardHeader(
                        [
                            html.Span(w["implementation"], className="fw-semibold"),
                            html.Small(
                                f" · version {w['workflow_version']} · {w['code_module']}",
                                className="text-muted",
                            ),
                        ]
                    ),
                    dbc.CardBody(
                        [
                            dbc.Row([dbc.Col(stages, lg=6), dbc.Col(props, lg=6)]),
                            html.H6("Execution history", className="mt-2"),
                            *execution,
                        ]
                    ),
                ],
                className="shadow-sm mb-3",
            )
        )
    return html.Div(
        [
            html.Div(
                "Workflow implementations live in version-controlled code; enable, disable"
                " or publish them through the catalog.",
                className="small text-muted mb-2",
            ),
            *cards,
        ]
    )


# --- calculations ---------------------------------------------------------------------


@callback(
    Output("admin-calc-body", "children"),
    Output("admin-calc-program", "options"),
    Input("admin-calc-user", "value"),
    Input("admin-calc-program", "value"),
    Input("admin-calc-property", "value"),
    Input("admin-calc-status", "value"),
    Input("admin-calc-dates", "start_date"),
    Input("admin-calc-dates", "end_date"),
    Input("admin-calc-search", "value"),
    Input("admin-calc-refresh", "n_clicks"),
)
def load_admin_calculations(user, program, prop, status, start, end, search, _n):
    data, err = _call(
        lambda c: c.admin_calculations(
            user=user,
            program=program,
            property=prop,
            status=status,
            **{"from": (start or "")[:10], "to": (end or "")[:10]},
            search=search,
            page_size=100,
        )
    )
    catalog, _ = _call(lambda c: c.programs())
    options = [{"label": p["name"], "value": p["program_id"]} for p in (catalog or [])]
    if err:
        return err, options
    rows = [
        html.Tr(
            [
                html.Td(
                    dcc.Link(
                        html.Code(r["calculation_id"]),
                        href=f"/calculations/{r['calculation_id']}",
                    )
                ),
                html.Td(r.get("owner")),
                html.Td(f"{(r.get('material') or {}).get('formula') or ''}", **ROW),
                html.Td((r.get("program") or "").upper()),
                html.Td(", ".join(r.get("properties") or []), **ROW),
                html.Td(status_badge(r["status"])),
                html.Td(
                    html.Small(
                        (r.get("outcome") or "").replace("_", " ")
                        + (f" ({r['failed_stage']})" if r.get("failed_stage") else "")
                    )
                ),
                html.Td(", ".join(r.get("slurm_job_ids") or [])[:40], **ROW),
                html.Td(fmt_time(r.get("submitted_at")), **ROW),
            ]
        )
        for r in data["results"]
    ]
    return (
        html.Div(
            [
                html.Div(
                    f"{data['count']} calculations (newest first, up to 100 shown)",
                    className="small text-muted mb-1",
                ),
                _table(
                    [
                        "Calculation",
                        "User",
                        "Material",
                        "Program",
                        "Properties",
                        "Status",
                        "Outcome",
                        "SLURM jobs",
                        "Submitted",
                    ],
                    rows,
                ),
            ]
        ),
        options,
    )


@callback(
    Output("admin-reconcile-alert", "children"),
    Input("admin-reconcile", "n_clicks"),
    prevent_initial_call=True,
)
def reconcile(n):
    if not n:
        return no_update
    result, err = _call(lambda c: c.admin_reconcile())
    return err or alert(f"Reconciled: {json.dumps(result)}", "info")


# --- resources (measured job usage and the estimation models) -------------------------


def _model_text(model: dict | None, error) -> str:
    if not model:
        return "—"
    c = model["coef"]
    text = (
        f"atoms^{c['log_sites']:.2g} · k^{c['log_kpoints']:.2g} ·"
        f" ±{100 * (2.718 ** model['sigma'] - 1):.0f}%"
    )
    return text + (f" · LOO {100 * error:.0f}%" if error is not None else "")


def _mem(mb):
    if mb is None:
        return "—"
    return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"


@callback(
    Output("admin-resources-body", "children"),
    Output("admin-resources-alert", "children"),
    Input("admin-resources-refresh", "n_clicks"),
    Input("admin-resources-collect", "n_clicks"),
)
def resources(_refresh, collect):
    message = None
    if ctx.triggered_id == "admin-resources-collect" and collect:
        result, err = _call(lambda c: c.admin_collect_resources())
        message = err or alert(
            f"Checked {result['checked']} calculations, recorded {result['recorded']}"
            " new jobs.",
            "success",
        )
    data, err = _call(lambda c: c.admin_resources())
    if err:
        return err, message
    models = _table(
        [
            "Program",
            "Stage",
            "Jobs (completed)",
            "Core-hours used",
            "Max memory",
            "Core-hours model",
            "Memory model",
            "Last job",
        ],
        [
            html.Tr(
                [
                    html.Td(m["program_id"]),
                    html.Td(m["stage"] or "—"),
                    html.Td(f"{m['jobs']} ({m['completed']})"),
                    html.Td(_num(m["core_hours"], 3)),
                    html.Td(_mem(m.get("max_memory_mb"))),
                    html.Td(
                        _model_text(
                            m.get("core_hours_model"), m.get("core_hours_error")
                        )
                    ),
                    html.Td(_model_text(m.get("memory_model"), m.get("memory_error"))),
                    html.Td(fmt_time(m.get("last"))),
                ],
                **ROW,
            )
            for m in data["models"]
        ],
    )
    records = _table(
        [
            "Finished",
            "Calculation",
            "Program / stage",
            "State",
            "Atoms",
            "k-points",
            "Cores",
            "Wall time",
            "Core-hours",
            "CPU eff.",
            "Peak memory",
            "Source",
            "Run",
        ],
        [
            html.Tr(
                [
                    html.Td(fmt_time(r.get("finished_at"))),
                    html.Td(
                        html.A(
                            r["calculation_id"],
                            href=f"/calculations/{r['calculation_id']}",
                        )
                    ),
                    html.Td(f"{r.get('program_id')} / {r.get('stage') or '—'}"),
                    html.Td(r.get("state")),
                    html.Td((r.get("features") or {}).get("sites", "—")),
                    html.Td((r.get("features") or {}).get("kpoints", "—")),
                    html.Td((r.get("measured") or {}).get("cores", "—")),
                    html.Td(
                        f"{(r['measured'].get('elapsed_s') or 0) / 60:.1f} min"
                        if r.get("measured")
                        else "—"
                    ),
                    html.Td(_num(r.get("core_hours"), 4)),
                    html.Td(
                        f"{100 * r['cpu_efficiency']:.0f}%"
                        if r.get("cpu_efficiency")
                        else "—"
                    ),
                    html.Td(_mem((r.get("measured") or {}).get("peak_memory_mb"))),
                    html.Td((r.get("measured") or {}).get("source")),
                    html.Td(
                        [
                            (
                                dbc.Badge("test", color="warning", className="me-1")
                                if r.get("test")
                                else None
                            ),
                            (
                                dbc.Badge("helper", color="light", text_color="dark")
                                if r.get("role") == "helper"
                                else None
                            ),
                        ]
                    ),
                ],
                **ROW,
            )
            for r in data["records"]
        ],
    )
    return (
        html.Div(
            [
                html.H6("Estimation models (one per program stage)", className="mt-1"),
                html.Div(
                    "Core-hours and peak memory per job are fitted as power laws of atoms,"
                    " k-points, cutoff, spin and the number of calculations in the stage. ±"
                    " is the spread of the measurements around the fit; LOO is the"
                    " leave-one-out median error (3 or more jobs).",
                    className="small text-muted mb-2",
                ),
                (
                    models
                    if data["models"]
                    else html.Div(
                        "No finished compute job recorded yet.",
                        className="text-muted mb-3",
                    )
                ),
                html.H6(f"Recorded jobs ({data['total']})", className="mt-3"),
                (
                    records
                    if data["records"]
                    else html.Div("Nothing recorded yet.", className="text-muted")
                ),
            ]
        ),
        message,
    )


# --- policies -------------------------------------------------------------------------


@callback(
    Output("admin-policies-body", "children"),
    Output("admin-policies-alert", "children"),
    Input("admin-policies-save", "n_clicks"),
    State({"type": "policy", "key": ALL}, "value"),
    State({"type": "policy", "key": ALL}, "id"),
)
def policies(n, values, ids):
    message = None
    if n and ids:
        changes = {i["key"]: _number_or_none(v) for v, i in zip(values, ids)}
        _, err = _call(lambda c: c.admin_update_policies(changes))
        if err:
            return no_update, err
        message = alert("Policies saved.", "success")
    data, err = _call(lambda c: c.admin_policies())
    if err:
        return err, message
    rows = [
        dbc.Row(
            [
                dbc.Col(
                    [
                        html.Div(f["label"], className="fw-semibold small"),
                        html.Div(f["description"], className="small text-muted"),
                    ],
                    md=7,
                ),
                dbc.Col(
                    dbc.InputGroup(
                        [
                            dbc.Input(
                                id={"type": "policy", "key": f["key"]},
                                type="number",
                                min=f["min"],
                                max=f["max"],
                                step=1 if f["type"] == "int" else "any",
                                value=data["values"].get(f["key"]),
                            ),
                            dbc.InputGroupText(f["unit"] or "#"),
                        ],
                        size="sm",
                    ),
                    md=3,
                ),
                dbc.Col(
                    html.Small(
                        f"default {data['defaults'].get(f['key'])}",
                        className="text-muted",
                    ),
                    md=2,
                ),
            ],
            className="mb-2 align-items-center",
        )
        for f in data["fields"]
    ]
    footer = html.Div(
        (
            f"Last changed {fmt_time(data.get('updated_at'))}"
            if data.get("updated_at")
            else "Using the server defaults."
        ),
        className="small text-muted",
    )
    return dbc.Card(dbc.CardBody([*rows, footer]), className="shadow-sm"), message


# --- cluster --------------------------------------------------------------------------


@callback(
    Output("admin-cluster-body", "children"),
    Input("admin-cluster-tab", "active_tab"),
    Input("admin-cluster-refresh", "n_clicks"),
    Input("admin-cluster-dates", "start_date"),
    Input("admin-cluster-dates", "end_date"),
)
def cluster(tab, _n, start, end):
    dates = {"from": (start or "")[:10], "to": (end or "")[:10]}
    if tab == "usage":
        data, err = _call(lambda c: c.admin_usage(**dates))
        return err or usage_view(data)
    section = tab if tab in ("health", "nodes", "queue", "utilization") else "health"
    data, err = _call(
        lambda c: c.admin_cluster(
            section, **(dates if section == "utilization" else {})
        )
    )
    if err:
        return err
    if section != "health" and not data.get("available", True):
        return dbc.Alert(
            f"Cluster data unavailable: {data.get('reason')}", color="secondary"
        )
    return {
        "health": health_view,
        "nodes": nodes_view,
        "queue": queue_view,
        "utilization": utilization_view,
    }[section](data)


def health_view(h: dict):
    if not h.get("enabled"):
        return dbc.Alert(h.get("reason"), color="secondary")
    items = [
        (
            "SLURM version",
            h.get("slurm_version") or f"unknown ({h.get('version_error')})",
        ),
        (
            "Accounting (sacct)",
            (
                "available"
                if h.get("accounting_available")
                else f"not available ({h.get('accounting_error')})"
            ),
        ),
        ("Last query error", h.get("last_error") or "none"),
        ("Cache TTL", f"{h.get('cache_ttl_seconds')} s"),
        ("SLURM binaries", h.get("bin_dir")),
    ]
    cache = _table(
        ["Query", "Available", "As of", "Expired", "Error"],
        [
            html.Tr(
                [
                    html.Td(html.Code(c["key"])),
                    html.Td(str(c.get("available"))),
                    html.Td(fmt_time(c.get("as_of")), **ROW),
                    html.Td(str(c.get("expired"))),
                    html.Td(c.get("error") or "", **ROW),
                ]
            )
            for c in h.get("cache") or []
        ],
    )
    return html.Div(
        [
            dbc.Table(
                html.Tbody(
                    [
                        html.Tr(
                            [html.Th(k, className="fw-normal text-muted"), html.Td(v)]
                        )
                        for k, v in items
                    ]
                ),
                size="sm",
                className="mb-3",
            ),
            html.H6("Cached queries"),
            cache,
        ]
    )


def nodes_view(data: dict):
    rows = [
        html.Tr(
            [
                html.Td(n.get("node")),
                html.Td(n.get("state")),
                html.Td(
                    ", ".join(n.get("partitions") or [])
                    if isinstance(n.get("partitions"), list)
                    else n.get("partition")
                ),
                html.Td(f"{n.get('cpus_allocated')}/{n.get('cpus_total')}"),
                html.Td(_num(n.get("memory_mb"), 0)),
                html.Td(_num(n.get("free_memory_mb"), 0)),
                html.Td(n.get("cpu_load")),
            ]
        )
        for n in data.get("nodes") or []
    ]
    return _table(
        [
            "Node",
            "State",
            "Partitions",
            "CPUs alloc/total",
            "Memory (MB)",
            "Free (MB)",
            "Load",
        ],
        rows,
    )


def queue_view(data: dict):
    rows = [
        html.Tr(
            [
                html.Td(j["job_id"]),
                html.Td(j.get("user")),
                html.Td(j.get("name"), **ROW),
                html.Td(j.get("state")),
                html.Td(j.get("partition")),
                html.Td(j.get("nodes")),
                html.Td(j.get("cpus")),
                html.Td(j.get("memory")),
                html.Td(f"{j.get('time_used')} / {j.get('time_limit')}", **ROW),
                html.Td(j.get("reason") or "", **ROW),
                html.Td(
                    dcc.Link(
                        html.Code(j["calculation_id"]),
                        href=f"/calculations/{j['calculation_id']}",
                    )
                    if j.get("calculation_id")
                    else ""
                ),
            ],
            className="table-info" if j.get("platform") else None,
        )
        for j in data.get("jobs") or []
    ]
    return html.Div(
        [
            html.Div(
                f"{len(rows)} jobs, {data.get('platform_jobs', 0)} from this platform"
                " (highlighted).",
                className="small text-muted mb-1",
            ),
            _table(
                [
                    "Job",
                    "User",
                    "Name",
                    "State",
                    "Partition",
                    "Nodes",
                    "CPUs",
                    "Memory",
                    "Time",
                    "Reason",
                    "Calculation",
                ],
                rows,
            ),
        ]
    )


def utilization_view(data: dict):
    rows = [
        html.Tr(
            [
                html.Td(c.get("cluster")),
                html.Td(_num(c.get("allocated"), 0)),
                html.Td(_num(c.get("idle"), 0)),
                html.Td(_num(c.get("down"), 0)),
                html.Td(_num(c.get("reported"), 0)),
                html.Td(
                    f"{c['utilization'] * 100:.1f} %"
                    if c.get("utilization") is not None
                    else "—"
                ),
            ]
        )
        for c in data.get("clusters") or []
    ]
    return html.Div(
        [
            html.Div(
                f"sreport cluster utilization, {data.get('start')} – {data.get('end')}"
                " (CPU-hours)",
                className="small text-muted mb-1",
            ),
            _table(
                ["Cluster", "Allocated", "Idle", "Down", "Reported", "Utilization"],
                rows,
            ),
        ]
    )


def usage_view(data: dict):
    totals = data.get("totals") or {}

    def group_table(title, groups):
        return html.Div(
            [
                html.H6(title, className="mt-3"),
                _table(
                    [
                        "",
                        "Jobs",
                        "CPU-hours",
                        "Node-hours",
                        "Used CPU-hours",
                        "CPU efficiency",
                        "Memory (GB·h)",
                    ],
                    [
                        html.Tr(
                            [
                                html.Td(g["key"]),
                                html.Td(_num(g.get("jobs"), 0)),
                                html.Td(_num(g.get("cpu_hours"))),
                                html.Td(_num(g.get("node_hours"))),
                                html.Td(_num(g.get("used_cpu_hours"))),
                                html.Td(
                                    f"{g['cpu_efficiency'] * 100:.0f} %"
                                    if g.get("cpu_efficiency") is not None
                                    else "—"
                                ),
                                html.Td(_num(g.get("memory_gb_hours"))),
                            ]
                        )
                        for g in groups
                    ],
                ),
            ]
        )

    low = _table(
        [
            "Job",
            "Calculation",
            "User",
            "Program",
            "CPUs",
            "CPU-hours",
            "Efficiency",
            "Max. memory",
        ],
        [
            html.Tr(
                [
                    html.Td(j["job_id"]),
                    html.Td(
                        dcc.Link(
                            html.Code(j["calculation_id"]),
                            href=f"/calculations/{j['calculation_id']}",
                        )
                    ),
                    html.Td(j.get("user")),
                    html.Td(j.get("program")),
                    html.Td(j.get("allocated_cpus")),
                    html.Td(_num(j.get("cpu_hours"))),
                    html.Td(f"{j['cpu_efficiency'] * 100:.0f} %"),
                    html.Td(human_size(j.get("max_rss_bytes"))),
                ]
            )
            for j in data.get("low_efficiency_jobs") or []
        ],
    )
    problems = [
        dbc.Alert(p, color="warning", className="py-2")
        for p in data.get("problems") or []
    ]
    return html.Div(
        [
            *problems,
            html.Div(
                f"{data.get('from')} – {data.get('to')}: {data.get('calculations', 0)}"
                f" calculations, {data.get('jobs_found', 0)} of"
                f" {data.get('jobs_expected', 0)} jobs found in accounting."
                f" {_num(totals.get('cpu_hours'))} CPU-hours,"
                f" {_num(totals.get('node_hours'))} node-hours.",
                className="mb-2",
            ),
            group_table("By user", data.get("by_user") or []),
            group_table("By program", data.get("by_program") or []),
            group_table(
                "By property (shared stages split)", data.get("by_property") or []
            ),
            html.H6("Least efficient jobs (≥ 1 CPU-hour)", className="mt-3"),
            html.Div(
                "Requested versus used CPU time; use it to tune resource estimates.",
                className="small text-muted",
            ),
            low,
        ]
    )


@callback(
    Output("admin-cluster-controls", "style"), Input("admin-cluster-tab", "active_tab")
)
def cluster_controls(tab):
    return (
        {}
        if tab in ("usage", "utilization")
        else {"visibility": "hidden", "height": 0, "overflow": "hidden"}
    )


# --- audit log ------------------------------------------------------------------------


@callback(
    Output("admin-audit-body", "children"),
    Output("admin-audit-action", "options"),
    Output("admin-audit-page", "max_value"),
    Input("admin-audit-action", "value"),
    Input("admin-audit-actor", "value"),
    Input("admin-audit-target", "value"),
    Input("admin-audit-dates", "start_date"),
    Input("admin-audit-dates", "end_date"),
    Input("admin-audit-page", "active_page"),
    Input("admin-audit-refresh", "n_clicks"),
)
def audit(action, actor, target, start, end, page, _n):
    data, err = _call(
        lambda c: c.admin_audit_logs(
            action=action,
            actor=actor,
            target=target,
            page=page or 1,
            page_size=50,
            **{"from": (start or "")[:10], "to": (end or "")[:10]},
        )
    )
    if err:
        return err, no_update, no_update
    rows = [
        html.Tr(
            [
                html.Td(fmt_time(r["at"]), **ROW),
                html.Td(html.Code(r["action"])),
                html.Td(r.get("actor")),
                html.Td(
                    html.Small(f"{r.get('target_type') or ''} {r.get('target') or ''}")
                ),
                html.Td(html.Small(json.dumps(r.get("details") or {})[:200])),
                html.Td(r.get("ip") or "", **ROW),
            ]
        )
        for r in data["results"]
    ]
    pages = max(1, -(-data["count"] // data["page_size"]))
    return (
        html.Div(
            [
                html.Div(f"{data['count']} entries", className="small text-muted mb-1"),
                _table(["Time", "Action", "Actor", "Target", "Details", "IP"], rows),
            ]
        ),
        [{"label": a, "value": a} for a in data.get("actions") or []],
        pages,
    )


# --- approvals (next.md B2) -----------------------------------------------------------


@callback(
    Output("admin-approvals-body", "children"),
    Input("admin-approvals-refresh", "n_clicks"),
    Input("admin-approvals-version", "data"),
)
def load_approvals(_n, _version):
    data, err = _call(lambda c: c.admin_approvals())
    if err:
        return err
    batches = data.get("batches") or []
    if not data["results"] and not batches:
        return html.Div("Nothing is waiting for approval.", className="text-muted")
    batch_rows = [
        html.Tr(
            [
                html.Td(
                    [
                        dbc.Badge("batch", color="info", className="me-1"),
                        html.Code(b["batch_id"]),
                        html.Div(b.get("name") or "", className="small text-muted"),
                    ]
                ),
                html.Td(b.get("owner") or "—"),
                html.Td(f"{b['count']} structures"),
                html.Td((b.get("program") or "").upper()),
                html.Td(
                    ", ".join(p.replace("_", " ") for p in b.get("properties", []))
                ),
                html.Td(
                    _num((b.get("estimate") or {}).get("total_core_hours"), 1),
                    className="text-end",
                ),
                html.Td(fmt_time(b.get("submitted_at")), **ROW),
                html.Td(
                    [
                        dbc.Button(
                            "Approve batch",
                            id={
                                "type": "admin-approval",
                                "action": "approve-batch",
                                "id": b["batch_id"],
                            },
                            size="sm",
                            color="success",
                            n_clicks=0,
                            className="me-1",
                        ),
                        dbc.Button(
                            "Reject batch",
                            id={
                                "type": "admin-approval",
                                "action": "reject-batch",
                                "id": b["batch_id"],
                            },
                            size="sm",
                            color="outline-danger",
                            n_clicks=0,
                        ),
                    ],
                    className="text-nowrap",
                ),
            ]
        )
        for b in batches
    ]
    rows = [
        html.Tr(
            [
                html.Td(
                    dcc.Link(
                        html.Code(r["calculation_id"]),
                        href=f"/calculations/{r['calculation_id']}",
                    )
                ),
                html.Td(
                    [
                        r.get("owner") or "—",
                        html.Div(
                            r.get("owner_full_name") or "", className="small text-muted"
                        ),
                    ]
                ),
                html.Td(f"{r.get('material')}"),
                html.Td((r.get("program") or "").upper()),
                html.Td(
                    ", ".join(p.replace("_", " ") for p in r.get("properties", []))
                ),
                html.Td(
                    _num((r.get("estimate") or {}).get("total_core_hours"), 1),
                    className="text-end",
                ),
                html.Td(fmt_time(r.get("submitted_at")), **ROW),
                html.Td(
                    [
                        dbc.Button(
                            "Approve",
                            id={
                                "type": "admin-approval",
                                "action": "approve",
                                "id": r["calculation_id"],
                            },
                            size="sm",
                            color="success",
                            n_clicks=0,
                            className="me-1",
                        ),
                        dbc.Button(
                            "Reject",
                            id={
                                "type": "admin-approval",
                                "action": "reject",
                                "id": r["calculation_id"],
                            },
                            size="sm",
                            color="outline-danger",
                            n_clicks=0,
                        ),
                    ],
                    className="text-nowrap",
                ),
            ]
        )
        for r in data["results"]
    ] + batch_rows
    return html.Div(
        [
            html.Div(f"{data['count']} waiting", className="small text-muted mb-1"),
            _table(
                [
                    "Calculation",
                    "User",
                    "Material",
                    "Program",
                    "Properties",
                    "Core-h (est.)",
                    "Submitted",
                    "",
                ],
                rows,
            ),
        ]
    )


@callback(
    Output("admin-approvals-alert", "children"),
    Output("admin-approvals-version", "data"),
    Input({"type": "admin-approval", "action": ALL, "id": ALL}, "n_clicks"),
    State("admin-reject-reason", "value"),
    State("admin-approvals-version", "data"),
    prevent_initial_call=True,
)
def decide_approval(clicks, reason, version):
    trigger = ctx.triggered_id
    if not isinstance(trigger, dict) or not any(clicks or []):
        return no_update, no_update
    calc_id = trigger["id"]
    action = trigger["action"]
    if action.startswith("reject") and not (reason or "").strip():
        return (
            alert("Enter a reason first; the user will see it.", "warning"),
            no_update,
        )
    if action == "approve-batch":
        result, err = _call(lambda c: c.admin_approve_batch(calc_id))
        message = (
            f"Batch {calc_id} approved ({len((result or {}).get('statuses', {}))}"
            " calculations)."
        )
    elif action == "reject-batch":
        result, err = _call(lambda c: c.admin_reject_batch(calc_id, reason.strip()))
        message = f"Batch {calc_id} rejected."
    elif action == "reject":
        calc, err = _call(lambda c: c.admin_reject(calc_id, reason.strip()))
        message = f"{calc_id} rejected."
    else:
        calc, err = _call(lambda c: c.admin_approve(calc_id))
        message = (
            f"{calc_id} approved. Status:"
            f" {(calc or {}).get('status', '').replace('_', ' ')}."
        )
    return (err or alert(message, "success")), (version or 0) + 1


@callback(
    Output("admin-status-pending", "data"),
    Output("admin-status-confirm", "displayed"),
    Output("admin-status-confirm", "message"),
    Output("admin-users-alert", "children"),
    Output("admin-users-version", "data", allow_duplicate=True),
    Input(
        {"type": "admin-status-toggle", "user": ALL, "name": ALL, "status": ALL},
        "n_clicks",
    ),
    State("admin-users-version", "data"),
    prevent_initial_call=True,
)
def toggle_status(_clicks, version):
    """Enabling applies at once; disabling (which signs the user out everywhere) asks
    first."""
    trigger = ctx.triggered_id
    if (
        not isinstance(trigger, dict)
        or not ctx.triggered
        or not ctx.triggered[0]["value"]
    ):
        return no_update, no_update, no_update, no_update, no_update
    if trigger["status"] == "active":
        return (
            {"id": trigger["user"], "name": trigger["name"]},
            True,
            (
                f"Disable {trigger['name']}? They are signed out everywhere and cannot"
                " log in until you enable the account again."
            ),
            no_update,
            no_update,
        )
    _, err = _call(lambda c: c.admin_update_user(trigger["user"], status="active"))
    return (
        None,
        False,
        no_update,
        err or alert(f"{trigger['name']} can log in again.", "success"),
        (version or 0) + 1,
    )


@callback(
    Output("admin-users-alert", "children", allow_duplicate=True),
    Output("admin-users-version", "data", allow_duplicate=True),
    Output("admin-status-pending", "data", allow_duplicate=True),
    Input("admin-status-confirm", "submit_n_clicks"),
    State("admin-status-pending", "data"),
    State("admin-users-version", "data"),
    prevent_initial_call=True,
)
def confirm_disable(confirmed, pending, version):
    if not confirmed or not pending:
        return no_update, no_update, no_update
    _, err = _call(lambda c: c.admin_update_user(pending["id"], status="disabled"))
    return (
        err or alert(f"{pending['name']} is disabled and signed out.", "warning"),
        (version or 0) + 1,
        None,
    )
