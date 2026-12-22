"""Logical names of application collections (webapp.md 7).

The physical name is ``<prefix><logical name>``, for example ``app_users``.
Never add atomate2/jobflow/jobflow-remote collections here: the application
only references those records and never creates or indexes them.
"""

USERS = "users"
AUTH_SESSIONS = "auth_sessions"
CALCULATIONS = "calculations"
MATERIALS = "materials"
MODELING_PROGRAMS = "modeling_programs"
PROPERTIES = "properties"
METHODS = "methods"
PROFILES = "profiles"
NOTIFICATIONS = "notifications"
AUDIT_LOGS = "audit_logs"
IDEMPOTENCY_KEYS = "idempotency_keys"
RATE_LIMITS = "rate_limits"
CLUSTER_CACHE = "cluster_cache"
RESULTS = "results"
SETTINGS = "settings"
CONVERSATIONS = "conversations"
MESSAGES = "messages"
BATCHES = "batches"
PROJECTS = "projects"
CUSTOM_WORKFLOWS = "custom_workflows"
PYLAB_NOTEBOOKS = "pylab_notebooks"
# measured resources of every finished job (backend/apps/calculations/resource_usage.py)
RESOURCE_USAGE = "resource_usage"
# JupyterLab on the cluster (backend/apps/labhub)
LAB_HPC_ACCOUNTS = "lab_hpc_accounts"
LAB_TICKETS = "lab_tickets"
LAB_TOKENS = "lab_tokens"
LAB_NONCES = "lab_nonces"

ALL = (
    USERS,
    AUTH_SESSIONS,
    CALCULATIONS,
    MATERIALS,
    MODELING_PROGRAMS,
    PROPERTIES,
    METHODS,
    PROFILES,
    NOTIFICATIONS,
    AUDIT_LOGS,
    IDEMPOTENCY_KEYS,
    RATE_LIMITS,
    CLUSTER_CACHE,
    RESULTS,
    SETTINGS,
    CONVERSATIONS,
    MESSAGES,
    BATCHES,
    PROJECTS,
    CUSTOM_WORKFLOWS,
    PYLAB_NOTEBOOKS,
    RESOURCE_USAGE,
    LAB_HPC_ACCOUNTS,
    LAB_TICKETS,
    LAB_TOKENS,
    LAB_NONCES,
)
