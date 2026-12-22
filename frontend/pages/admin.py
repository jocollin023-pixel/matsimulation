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
    return html.Div(
        [
            page_header(
                "Statistics",
                icon="shield",
                eyebrow="Administration",
                lead="Who uses the platform, what runs on it, and how it is going.",
                actions=[
                    dbc.RadioItems(
                        id="admin-stats-days",
                        value=30,
                        inline=True,
                        className="msp-seg-radio",
                        input_class_name="btn-check",
                        label_class_name="btn btn-sm btn-outline-secondary",
                        label_checked_class_name="active",
                        options=[
                            {"label": label, "value": d} for d, label in STAT_PERIODS
                        ],
                    )
                ],
            ),
            dcc.Interval(id="admin-stats-refresh", interval=60_000, n_intervals=0),
            dcc.Loading(html.Div(id="admin-stats-body"), delay_show=400),
        ]
    )


def approvals_layout(**_):
    return _page(
        "approvals",
        html.Div(
            "Calculations submitted by users wait here until an administrator approves"
            " them. Approving submits them to the queue; rejecting needs a reason,"
            " which the user sees.",
            className="small text-muted mb-2",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dbc.Input(
                        id="admin-reject-reason",
                        placeholder="Reason (required to reject)",
                        maxLength=1000,
                    ),
                    md=8,
                ),
                dbc.Col(
                    _refresh("admin-approvals-refresh"), md=4, className="text-md-end"
                ),
            ],
            className="g-2 mb-2",
        ),
        html.Div(id="admin-approvals-alert"),
        dcc.Store(id="admin-approvals-version", data=0),
        dcc.Loading(html.Div(id="admin-approvals-body")),
    )


def users_layout(**_):
    return _page(
        "users",
        dbc.Row(
            [
                dbc.Col(
                    dbc.Input(
                        id="admin-user-search",
                        placeholder="Username, name, company or position",
                        debounce=True,
                    ),
                    md=5,
                ),
                dbc.Col(
                    dcc.Dropdown(
                        id="admin-user-role",
                        placeholder="Any role",
                        options=[{"label": r, "value": r} for r in ROLES],
                    ),
                    md=2,
                ),
                dbc.Col(
                    dcc.Dropdown(
                        id="admin-user-status",
                        placeholder="Any status",
                        options=[
                            {"label": s, "value": s} for s in ("active", "disabled")
                        ],
                    ),
                    md=2,
                ),
                dbc.Col(_refresh("admin-users-refresh"), md=3, className="text-md-end"),
            ],
            className="g-2 mb-2",
        ),
        html.Div(
            "Click a status to change access: disabling signs the user out everywhere.",
            className="small text-muted mb-2",
        ),
        html.Div(id="admin-users-alert"),
        dcc.Store(id="admin-users-version", data=0),
        dcc.Store(id="admin-status-pending"),
        dcc.ConfirmDialog(id="admin-status-confirm"),
        dcc.Loading(html.Div(id="admin-users-body")),
    )


ROLES = ("user", "expert", "admin")


def user_detail_layout(user_id: str | None = None, **_):
    return _page(
        "users",
        dcc.Store(id="admin-user-id", data=user_id),
        dcc.Store(id="admin-user-version", data=0),
        html.Div(id="admin-user-alert"),
        dcc.Loading(html.Div(id="admin-user-body")),
        dbc.Card(
            [
                dbc.CardHeader("Unix account on the cluster"),
                dbc.CardBody(
                    [
                        html.Div(
                            "The platform creates the user's personal Unix account in the"
                            " site directory (LDAP); it has the same UID/GID on every node"
                            " and is needed for JupyterLab on the cluster. Accounts are"
                            " never deleted; locking stops logins and new sessions.",
                            className="small text-muted mb-2",
                        ),
                        dcc.Store(id="admin-hpc-version", data=0),
                        html.Div(id="admin-hpc-alert"),
                        dcc.Loading(html.Div(id="admin-hpc-body")),
                    ]
                ),
            ],
            className="shadow-sm mb-3",
        ),
        dbc.Card(
            [
                dbc.CardHeader("Reset password"),
                dbc.CardBody(
                    [
                        html.Div(
                            "Sets a new password and signs the user out everywhere. Tell"
                            " the user the new password through a secure channel; they can"
                            " change it on their Account page.",
                            className="small text-muted mb-2",
                        ),
                        dbc.InputGroup(
                            [
                                dbc.Input(
                                    id="admin-new-password",
                                    type="password",
                                    placeholder="New password",
                                    autocomplete="new-password",
                                ),
                                dcc.ConfirmDialogProvider(
                                    dbc.Button("Reset password", color="danger"),
                                    id="admin-reset-password",
                                    message="Reset this user's password and sign them out?",
                                ),
                            ]
                        ),
                    ]
                ),
            ],
            className="shadow-sm mb-3",
        ),
    )


def catalog_layout(**_):
    return _page(
        "catalog",
        html.Div(
            "Workflow code, stages and parameter keys are defined in version-controlled"
            " adapters; here you change catalog data only. A property becomes visible"
            " to users in production when its validation status is 'validated'.",
            className="small text-muted mb-2",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dcc.Dropdown(
                        id="admin-program-select",
                        placeholder="Select a program",
                        clearable=False,
                    ),
                    md=4,
                ),
                dbc.Col(
                    _refresh("admin-catalog-refresh"), md=8, className="text-md-end"
                ),
            ],
            className="g-2 mb-2",
        ),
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


def calculations_layout(**_):
    today = date.today()
    return _page(
        "calculations",
        dbc.Row(
            [
                dbc.Col(
                    dbc.Input(
                        id="admin-calc-user", placeholder="Username", debounce=True
                    ),
                    md=2,
                ),
                dbc.Col(
                    dcc.Dropdown(id="admin-calc-program", placeholder="Program"), md=2
                ),
                dbc.Col(
                    dbc.Input(
                        id="admin-calc-property",
                        placeholder="Property id",
                        debounce=True,
                    ),
                    md=2,
                ),
                dbc.Col(
                    dcc.Dropdown(
                        id="admin-calc-status",
                        placeholder="Status",
                        options=[
                            {"label": s.replace("_", " "), "value": s} for s in STATUSES
                        ],
                    ),
                    md=2,
                ),
                dbc.Col(
                    dcc.DatePickerRange(
                        id="admin-calc-dates",
                        display_format="YYYY-MM-DD",
                        max_date_allowed=today + timedelta(days=1),
                        clearable=True,
                    ),
                    md=4,
                ),
            ],
            className="g-2 mb-2",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dbc.Input(
                        id="admin-calc-search",
                        placeholder="Calculation id or material",
                        debounce=True,
                    ),
                    md=5,
                ),
                dbc.Col(
                    [
                        _refresh("admin-calc-refresh"),
                        dbc.Button(
                            "Reconcile now",
                            id="admin-reconcile",
                            size="sm",
                            color="outline-primary",
                            n_clicks=0,
                            className="ms-2",
                        ),
                    ],
                    md=7,
                    className="text-md-end",
                ),
            ],
            className="g-2 mb-2",
        ),
        html.Div(id="admin-reconcile-alert"),
        dcc.Loading(html.Div(id="admin-calc-body")),
    )


def resources_layout(**_):
    return _page(
        "resources",
        html.Div(
            "Every finished job records its wall time, CPU time and peak memory"
            " (mpp_usage.json, written by the job). Estimates for new calculations are"
            " fitted to these records per program stage; stages without records use the"
            " catalog's default numbers.",
            className="small text-muted mb-2",
        ),
        dbc.Row(
            [
                dbc.Col(html.Div(id="admin-resources-alert"), md=8),
                dbc.Col(
                    [
                        dbc.Button(
                            "Collect finished jobs",
                            id="admin-resources-collect",
                            size="sm",
                            color="outline-primary",
                            n_clicks=0,
                            className="me-2",
                        ),
                        _refresh("admin-resources-refresh"),
                    ],
                    md=4,
                    className="text-md-end",
                ),
            ],
            className="g-2 mb-2",
        ),
        dcc.Loading(html.Div(id="admin-resources-body")),
    )


def policies_layout(**_):
    return _page(
        "policies",
        html.Div(
            "Application policies used for estimates, request checks and submission"
            " limits. SLURM partitions and the jobflow-remote workers still enforce the"
            " real limits.",
            className="small text-muted mb-2",
        ),
        html.Div(id="admin-policies-alert"),
        dcc.Loading(html.Div(id="admin-policies-body")),
        dbc.Button(
            "Save policies",
            id="admin-policies-save",
            color="primary",
            n_clicks=0,
            className="mt-2",
        ),
    )


def cluster_layout(**_):
    today = date.today()
    return _page(
        "cluster",
        html.Div(
            "Read-only: nothing here changes SLURM state.",
            className="small text-muted mb-2",
        ),
        dbc.Tabs(
            [
                dbc.Tab(label="Health", tab_id="health"),
                dbc.Tab(label="Nodes", tab_id="nodes"),
                dbc.Tab(label="Queue", tab_id="queue"),
                dbc.Tab(label="Platform usage", tab_id="usage"),
                dbc.Tab(label="Utilization", tab_id="utilization"),
            ],
            id="admin-cluster-tab",
            active_tab="health",
            className="mb-2",
        ),
        dbc.Row(
            [
                dbc.Col(
                    dcc.DatePickerRange(
                        id="admin-cluster-dates",
                        display_format="YYYY-MM-DD",
                        start_date=(today - timedelta(days=30)).isoformat(),
                        end_date=today.isoformat(),
                        max_date_allowed=today,
                    ),
                    md=6,
                ),
                dbc.Col(
                    _refresh("admin-cluster-refresh"), md=6, className="text-md-end"
                ),
            ],
            className="g-2 mb-2",
            id="admin-cluster-controls",
        ),
        dcc.Loading(html.Div(id="admin-cluster-body")),
    )


def audit_layout(**_):
    today = date.today()
    return _page(
        "audit",
        dbc.Row(
            [
                dbc.Col(
                    dcc.Dropdown(id="admin-audit-action", placeholder="Action"), md=3
                ),
                dbc.Col(
                    dbc.Input(
                        id="admin-audit-actor",
                        placeholder="Actor username",
                        debounce=True,
                    ),
                    md=2,
                ),
                dbc.Col(
                    dbc.Input(
                        id="admin-audit-target", placeholder="Target id", debounce=True
                    ),
                    md=2,
                ),
                dbc.Col(
                    dcc.DatePickerRange(
                        id="admin-audit-dates",
                        display_format="YYYY-MM-DD",
                        max_date_allowed=today + timedelta(days=1),
                        clearable=True,
                    ),
                    md=3,
                ),
                dbc.Col(_refresh("admin-audit-refresh"), md=2, className="text-md-end"),
            ],
            className="g-2 mb-2",
        ),
        dbc.Pagination(
            id="admin-audit-page",
            max_value=1,
            active_page=1,
            fully_expanded=False,
            className="mb-2",
        ),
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
