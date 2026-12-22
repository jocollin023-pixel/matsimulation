"""Administrator interface (webapp.md 5). Part of the Dash frontend; it only talks to
the admin REST API, which enforces the administrator role again on every request.
Data is loaded by the callbacks in ``frontend.callbacks.admin`` when a page opens."""

from __future__ import annotations

from datetime import date, timedelta

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

SECTIONS = [
    ("approvals", "Approvals", "/admin/approvals"),
    ("users", "Users", "/admin/users"),
    ("catalog", "Catalog", "/admin/catalog"),
    ("workflows", "Workflows", "/admin/workflows"),
    ("calculations", "Calculations", "/admin/calculations"),
    ("resources", "Resources", "/admin/resources"),
    ("policies", "Policies", "/admin/policies"),
    ("cluster", "Cluster", "/admin/cluster"),
    ("audit", "Audit log", "/admin/audit"),
]
# the icons of the administration sidebar (layouts/shell.py ADMIN_ICONS), by section
SECTION_ICONS = {
    "approvals": "bolt",
    "users": "user",
    "catalog": "layers",
    "workflows": "flow",
    "calculations": "chart",
    "resources": "gauge",
    "policies": "tools",
    "cluster": "server",
    "audit": "chat",
}
LEADS = {
    "approvals": "Calculations waiting for an administrator's decision.",
    "users": "Accounts, roles and access.",
    "catalog": "Modeling programs, methods and properties offered to users.",
    "workflows": "Custom workflows available on the platform.",
    "calculations": "Every calculation on the platform.",
    "resources": "What finished jobs actually used, and the estimates fitted to it.",
    "policies": "Limits and rules that apply to submissions.",
    "cluster": "Nodes, partitions and jobs on the HPC cluster.",
    "audit": "Who did what, and when.",
}
STATUSES = [
    "pending_approval",
    "rejected",
    "queued",
    "submitted",
    "running",
    "completed",
    "partially_completed",
    "failed",
    "cancelled",
    "recovery_required",
    "pending",
    "submitting",
    "cancelling",
]


def is_admin() -> bool:
    user = auth_session.current_user() or {}
    return user.get("role") == "admin"


def _guard():
    if not auth_session.is_logged_in():
        return login_required_notice()
    if not is_admin():
        return dbc.Alert(
            "Administrator access is required for this page.", color="warning"
        )
    return None


def admin_nav(active: str) -> html.Div:
    return html.Div(
        [
            page_header(
                {key: label for key, label, _ in SECTIONS}.get(
                    active, "Administration"
                ),
                eyebrow="Administration",
                lead=LEADS.get(active),
                icon=SECTION_ICONS.get(active, "shield"),
            ),
            dbc.Nav(
                [
                    dbc.NavItem(dbc.NavLink(label, href=href, active=key == active))
                    for key, label, href in SECTIONS
                ],
                pills=True,
                className="mb-3 flex-wrap",
            ),
        ]
    )


def _page(active: str, *children):
    blocked = _guard()
    return blocked if blocked else html.Div([admin_nav(active), *children])


def _refresh(id_: str, label: str = "Refresh") -> dbc.Button:
    return dbc.Button(label, id=id_, size="sm", color="outline-secondary", n_clicks=0)


# --- pages ----------------------------------------------------------------------------

STAT_PERIODS = [(7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "12 months")]


def overview_layout(**_):
    """Administration overview: platform statistics (callbacks/admin_stats.py)."""
    blocked = _guard()
    if blocked:
        return blocked

    period_options = [{"label": label, "value": days} for days, label in STAT_PERIODS]
    period_selector = dbc.RadioItems(
        id="admin-stats-days",
        value=30,
        inline=True,
        className="msp-seg-radio",
        input_class_name="btn-check",
        label_class_name="btn btn-sm btn-outline-secondary",
        label_checked_class_name="active",
        options=period_options,
    )
    header = page_header(
        "Statistics",
        icon="shield",
        eyebrow="Administration",
        lead="Who uses the platform, what runs on it, and how it is going.",
        actions=[period_selector],
    )
    return html.Div(
        [
            header,
            dcc.Interval(id="admin-stats-refresh", interval=60_000, n_intervals=0),
            dcc.Loading(html.Div(id="admin-stats-body"), delay_show=400),
        ]
    )


def _hint(text: str) -> html.Div:
    return html.Div(text, className="small text-muted mb-2")


def approvals_layout(**_):
    reject_reason = dbc.Input(
        id="admin-reject-reason",
        placeholder="Reason (required to reject)",
        maxLength=1000,
    )
    controls = dbc.Row(
        [
            dbc.Col(reject_reason, md=8),
            dbc.Col(_refresh("admin-approvals-refresh"), md=4, className="text-md-end"),
        ],
        className="g-2 mb-2",
    )
    return _page(
        "approvals",
        _hint(
            "Calculations submitted by users wait here until an administrator approves"
            " them. Approving submits them to the queue; rejecting needs a reason,"
            " which the user sees."
        ),
        controls,
        html.Div(id="admin-approvals-alert"),
        dcc.Store(id="admin-approvals-version", data=0),
        dcc.Loading(html.Div(id="admin-approvals-body")),
    )


def _user_filters() -> dbc.Row:
    search = dbc.Input(
        id="admin-user-search",
        placeholder="Username, name, company or position",
        debounce=True,
    )
    role_filter = dcc.Dropdown(
        id="admin-user-role",
        placeholder="Any role",
        options=[{"label": role, "value": role} for role in ROLES],
    )
    status_filter = dcc.Dropdown(
        id="admin-user-status",
        placeholder="Any status",
        options=[
            {"label": status, "value": status} for status in ("active", "disabled")
        ],
    )
    return dbc.Row(
        [
            dbc.Col(search, md=5),
            dbc.Col(role_filter, md=2),
            dbc.Col(status_filter, md=2),
            dbc.Col(_refresh("admin-users-refresh"), md=3, className="text-md-end"),
        ],
        className="g-2 mb-2",
    )


def users_layout(**_):
    return _page(
        "users",
        _user_filters(),
        _hint(
            "Click a status to change access: disabling signs the user out everywhere."
        ),
        html.Div(id="admin-users-alert"),
        dcc.Store(id="admin-users-version", data=0),
        dcc.Store(id="admin-status-pending"),
        dcc.ConfirmDialog(id="admin-status-confirm"),
        dcc.Loading(html.Div(id="admin-users-body")),
    )


ROLES = ("user", "expert", "admin")


def _unix_account_card() -> dbc.Card:
    body = dbc.CardBody(
        [
            _hint(
                "The platform creates the user's personal Unix account in the site"
                " directory (LDAP); it has the same UID/GID on every node and is"
                " needed for JupyterLab on the cluster. Accounts are never deleted;"
                " locking stops logins and new sessions."
            ),
            dcc.Store(id="admin-hpc-version", data=0),
            html.Div(id="admin-hpc-alert"),
            dcc.Loading(html.Div(id="admin-hpc-body")),
        ]
    )
    return dbc.Card(
        [dbc.CardHeader("Unix account on the cluster"), body],
        className="shadow-sm mb-3",
    )


def _reset_password_card() -> dbc.Card:
    new_password = dbc.Input(
        id="admin-new-password",
        type="password",
        placeholder="New password",
        autocomplete="new-password",
    )
    reset_button = dcc.ConfirmDialogProvider(
        dbc.Button("Reset password", color="danger"),
        id="admin-reset-password",
        message="Reset this user's password and sign them out?",
    )
    body = dbc.CardBody(
        [
            _hint(
                "Sets a new password and signs the user out everywhere. Tell the user"
                " the new password through a secure channel; they can change it on"
                " their Account page."
            ),
            dbc.InputGroup([new_password, reset_button]),
        ]
    )
    return dbc.Card(
        [dbc.CardHeader("Reset password"), body],
        className="shadow-sm mb-3",
    )


def user_detail_layout(user_id: str | None = None, **_):
    return _page(
        "users",
        dcc.Store(id="admin-user-id", data=user_id),
        dcc.Store(id="admin-user-version", data=0),
        html.Div(id="admin-user-alert"),
        dcc.Loading(html.Div(id="admin-user-body")),
        _unix_account_card(),
        _reset_password_card(),
    )


def catalog_layout(**_):
    program_select = dcc.Dropdown(
        id="admin-program-select",
        placeholder="Select a program",
        clearable=False,
    )
    controls = dbc.Row(
        [
            dbc.Col(program_select, md=4),
            dbc.Col(_refresh("admin-catalog-refresh"), md=8, className="text-md-end"),
        ],
        className="g-2 mb-2",
    )
    return _page(
        "catalog",
        _hint(
            "Workflow code, stages and parameter keys are defined in version-controlled"
            " adapters; here you change catalog data only. A property becomes visible"
            " to users in production when its validation status is 'validated'."
        ),
        controls,
        html.Div(id="admin-catalog-alert"),
        dcc.Store(id="admin-catalog-data"),
        dcc.Loading(html.Div(id="admin-catalog-body")),
    )


def workflows_layout(**_):
    return _page(
        "workflows",
        html.Div(_refresh("admin-workflows-refresh"), className="text-end mb-2"),
        dcc.Loading(html.Div(id="admin-workflows-body")),
    )


def _calculation_filters() -> dbc.Row:
    today = date.today()
    status_options = [
        {"label": status.replace("_", " "), "value": status} for status in STATUSES
    ]
    user_filter = dbc.Input(id="admin-calc-user", placeholder="Username", debounce=True)
    program_filter = dcc.Dropdown(id="admin-calc-program", placeholder="Program")
    property_filter = dbc.Input(
        id="admin-calc-property",
        placeholder="Property id",
        debounce=True,
    )
    status_filter = dcc.Dropdown(
        id="admin-calc-status",
        placeholder="Status",
        options=status_options,
    )
    date_filter = dcc.DatePickerRange(
        id="admin-calc-dates",
        display_format="YYYY-MM-DD",
        max_date_allowed=today + timedelta(days=1),
        clearable=True,
    )
    return dbc.Row(
        [
            dbc.Col(user_filter, md=2),
            dbc.Col(program_filter, md=2),
            dbc.Col(property_filter, md=2),
            dbc.Col(status_filter, md=2),
            dbc.Col(date_filter, md=4),
        ],
        className="g-2 mb-2",
    )


def calculations_layout(**_):
    search = dbc.Input(
        id="admin-calc-search",
        placeholder="Calculation id or material",
        debounce=True,
    )
    reconcile_button = dbc.Button(
        "Reconcile now",
        id="admin-reconcile",
        size="sm",
        color="outline-primary",
        n_clicks=0,
        className="ms-2",
    )
    search_row = dbc.Row(
        [
            dbc.Col(search, md=5),
            dbc.Col(
                [_refresh("admin-calc-refresh"), reconcile_button],
                md=7,
                className="text-md-end",
            ),
        ],
        className="g-2 mb-2",
    )
    return _page(
        "calculations",
        _calculation_filters(),
        search_row,
        html.Div(id="admin-reconcile-alert"),
        dcc.Loading(html.Div(id="admin-calc-body")),
    )


def resources_layout(**_):
    collect_button = dbc.Button(
        "Collect finished jobs",
        id="admin-resources-collect",
        size="sm",
        color="outline-primary",
        n_clicks=0,
        className="me-2",
    )
    controls = dbc.Row(
        [
            dbc.Col(html.Div(id="admin-resources-alert"), md=8),
            dbc.Col(
                [collect_button, _refresh("admin-resources-refresh")],
                md=4,
                className="text-md-end",
            ),
        ],
        className="g-2 mb-2",
    )
    return _page(
        "resources",
        _hint(
            "Every finished job records its wall time, CPU time and peak memory"
            " (mpp_usage.json, written by the job). Estimates for new calculations are"
            " fitted to these records per program stage; stages without records use"
            " the catalog's default numbers."
        ),
        controls,
        dcc.Loading(html.Div(id="admin-resources-body")),
    )


def policies_layout(**_):
    save_button = dbc.Button(
        "Save policies",
        id="admin-policies-save",
        color="primary",
        n_clicks=0,
        className="mt-2",
    )
    return _page(
        "policies",
        _hint(
            "Application policies used for estimates, request checks and submission"
            " limits. SLURM partitions and the jobflow-remote workers still enforce"
            " the real limits."
        ),
        html.Div(id="admin-policies-alert"),
        dcc.Loading(html.Div(id="admin-policies-body")),
        save_button,
    )


CLUSTER_TABS = [
    ("Health", "health"),
    ("Nodes", "nodes"),
    ("Queue", "queue"),
    ("Platform usage", "usage"),
    ("Utilization", "utilization"),
]


def cluster_layout(**_):
    today = date.today()
    tabs = dbc.Tabs(
        [dbc.Tab(label=label, tab_id=tab_id) for label, tab_id in CLUSTER_TABS],
        id="admin-cluster-tab",
        active_tab="health",
        className="mb-2",
    )
    date_range = dcc.DatePickerRange(
        id="admin-cluster-dates",
        display_format="YYYY-MM-DD",
        start_date=(today - timedelta(days=30)).isoformat(),
        end_date=today.isoformat(),
        max_date_allowed=today,
    )
    controls = dbc.Row(
        [
            dbc.Col(date_range, md=6),
            dbc.Col(_refresh("admin-cluster-refresh"), md=6, className="text-md-end"),
        ],
        className="g-2 mb-2",
        id="admin-cluster-controls",
    )
    return _page(
        "cluster",
        _hint("Read-only: nothing here changes SLURM state."),
        tabs,
        controls,
        dcc.Loading(html.Div(id="admin-cluster-body")),
    )


def _audit_filters() -> dbc.Row:
    today = date.today()
    action_filter = dcc.Dropdown(id="admin-audit-action", placeholder="Action")
    actor_filter = dbc.Input(
        id="admin-audit-actor",
        placeholder="Actor username",
        debounce=True,
    )
    target_filter = dbc.Input(
        id="admin-audit-target",
        placeholder="Target id",
        debounce=True,
    )
    date_filter = dcc.DatePickerRange(
        id="admin-audit-dates",
        display_format="YYYY-MM-DD",
        max_date_allowed=today + timedelta(days=1),
        clearable=True,
    )
    return dbc.Row(
        [
            dbc.Col(action_filter, md=3),
            dbc.Col(actor_filter, md=2),
            dbc.Col(target_filter, md=2),
            dbc.Col(date_filter, md=3),
            dbc.Col(_refresh("admin-audit-refresh"), md=2, className="text-md-end"),
        ],
        className="g-2 mb-2",
    )


def audit_layout(**_):
    pagination = dbc.Pagination(
        id="admin-audit-page",
        max_value=1,
        active_page=1,
        fully_expanded=False,
        className="mb-2",
    )
    return _page(
        "audit",
        _audit_filters(),
        pagination,
        dcc.Loading(html.Div(id="admin-audit-body")),
    )


ADMIN_PAGES = [
    ("admin", "/admin", "Statistics", overview_layout),
    ("admin_approvals", "/admin/approvals", "Approvals", approvals_layout),
    ("admin_users", "/admin/users", "Users", users_layout),
    ("admin_catalog", "/admin/catalog", "Catalog", catalog_layout),
    ("admin_workflows", "/admin/workflows", "Workflows", workflows_layout),
    ("admin_calculations", "/admin/calculations", "Calculations", calculations_layout),
    ("admin_resources", "/admin/resources", "Resources", resources_layout),
    ("admin_policies", "/admin/policies", "Policies", policies_layout),
    ("admin_cluster", "/admin/cluster", "Cluster", cluster_layout),
    ("admin_audit", "/admin/audit", "Audit log", audit_layout),
]
