"""Django settings (webapp.md 2.2, 9, 10).

* No SQL database: ``DATABASES = {}``; all persistence is PyMongo.
* No django.contrib.auth/admin/sessions/contenttypes apps (they need the ORM).
* Token-authenticated JSON API only; no cookies, so no CSRF/session middleware.
* All configuration comes from environment variables (optionally a ``.env`` file).
"""

from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from backend.common.env import REQUIRED, env_bool, env_int, env_list, env_str

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env", override=False)

APP_ENV = env_str("APP_ENV", "development")
if APP_ENV not in {"development", "testing", "production"}:
    raise ImproperlyConfigured(
        "APP_ENV must be one of: development, testing, production."
    )
IS_PRODUCTION = APP_ENV == "production"
IS_TESTING = APP_ENV == "testing"

DEBUG = env_bool("DJANGO_DEBUG", APP_ENV == "development")
if IS_PRODUCTION and DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG must be false in production.")

SECRET_KEY = env_str(
    "DJANGO_SECRET_KEY",
    REQUIRED if IS_PRODUCTION else "insecure-development-key-do-not-use-in-production",
)
ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS",
    [] if IS_PRODUCTION else ["localhost", "127.0.0.1", "testserver"],
)

INSTALLED_APPS = [
    # first: `manage.py runserver` then serves HTTP and the Python Lab's WebSockets
    # (ASGI)
    "daphne",
    "channels",
    "rest_framework",
    "backend.apps.authentication",
    "backend.apps.users",
    "backend.apps.materials",
    "backend.apps.modeling_programs",
    "backend.apps.calculations",
    "backend.apps.cluster",
    "backend.apps.notifications",
    "backend.apps.dashboard",
    "backend.apps.administration",
    "backend.apps.messaging",
    "backend.apps.workflows_custom",
    "backend.apps.labhub",  # management command migrate_pylab
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "backend.config.urls"
WSGI_APPLICATION = "backend.config.wsgi.application"
ASGI_APPLICATION = "backend.config.asgi.application"

# MongoDB is the only database (webapp.md 2.2). Never add an SQL database here.
DATABASES: dict = {}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# --- MongoDB -----------------------------------------------------------------
MONGODB = {
    "URI": env_str(
        "MONGODB_URI", REQUIRED if IS_PRODUCTION else "mongodb://localhost:27017"
    ),
    "APP_DB": env_str("MONGODB_APP_DB", "materials_platform"),
    "COLLECTION_PREFIX": env_str("MONGODB_COLLECTION_PREFIX", "app_"),
    "SERVER_SELECTION_TIMEOUT_MS": env_int("MONGODB_SERVER_SELECTION_TIMEOUT_MS", 5000),
    "TLS_CA_FILE": env_str("MONGODB_TLS_CA_FILE", "") or None,
}

# --- Authentication (webapp.md 2.2, 4.1) -------------------------------------
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "backend.common.password_validation.AttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("username", "full_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": env_int("PASSWORD_MIN_LENGTH", 10)},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

APP_AUTH = {
    "REGISTRATION_OPEN": env_bool("REGISTRATION_OPEN", True),
}

# JWT authentication (webapp.md 2.2). Short-lived access tokens plus rotating
# refresh tokens, both bound to a server-side session that can be revoked.
JWT = {
    "SIGNING_KEY": env_str(
        "JWT_SIGNING_KEY",
        (
            REQUIRED
            if IS_PRODUCTION
            else "insecure-development-jwt-signing-key-change-me-0123456789"
        ),
    ),
    "ALGORITHM": "HS256",
    "ISSUER": env_str("JWT_ISSUER", "materials-platform"),
    "AUDIENCE": env_str("JWT_AUDIENCE", "materials-platform-api"),
    "ACCESS_TTL_MINUTES": env_int("JWT_ACCESS_TTL_MINUTES", 15),
    # Absolute session lifetime: refreshing never extends it beyond this.
    "REFRESH_TTL_HOURS": env_int("JWT_REFRESH_TTL_HOURS", 12),
    "LEEWAY_SECONDS": env_int("JWT_LEEWAY_SECONDS", 30),
    # Parallel requests may refresh with the same token; accept the just-replaced one
    # this long.
    "REFRESH_REUSE_GRACE_SECONDS": env_int("JWT_REFRESH_REUSE_GRACE_SECONDS", 30),
}
if len(JWT["SIGNING_KEY"].encode()) < 32:
    raise ImproperlyConfigured("JWT_SIGNING_KEY must be at least 32 bytes for HS256.")
if IS_PRODUCTION and JWT["SIGNING_KEY"] == SECRET_KEY:
    raise ImproperlyConfigured("JWT_SIGNING_KEY must differ from DJANGO_SECRET_KEY.")

# --- Materials (webapp.md 4.3 step 1) ------------------------------------------
MATERIALS = {
    "MAX_UPLOAD_BYTES": env_int("MATERIALS_MAX_UPLOAD_BYTES", 2 * 1024 * 1024),
    "MAX_SITES": env_int("MATERIALS_MAX_SITES", 500),
    "MIN_INTERATOMIC_DISTANCE": float(
        env_str("MATERIALS_MIN_INTERATOMIC_DISTANCE", "0.5")
    ),
    "SYMPREC": float(env_str("MATERIALS_SYMPREC", "0.1")),
}

# --- External materials database (next.md C4, docs/project overview/integration-contracts.md) ---
MATERIALS_DB = {
    "URL": env_str("MATERIALS_DB_URL", ""),  # empty: import by ID is switched off
    "API_KEY": env_str("MATERIALS_DB_API_KEY", ""),
    "TIMEOUT_SECONDS": float(env_str("MATERIALS_DB_TIMEOUT", "10")),
    "VERIFY_TLS": env_bool("MATERIALS_DB_VERIFY_TLS", True),
    "MAX_IMPORT": env_int("MATERIALS_DB_MAX_IMPORT", 100),
}

# --- Catalog (webapp.md 5.2, 5.3) ------------------------------------------------
CATALOG = {
    # Users see only "validated" properties. In development, unvalidated ones are
    # shown too (flagged) so the submission UI can be built before Phase 3.
    "INCLUDE_UNVALIDATED": env_bool("CATALOG_INCLUDE_UNVALIDATED", not IS_PRODUCTION),
}

# --- Resource policy for estimation (webapp.md 5.6) ------------------------------
# Application policy only; SLURM enforces the real limits. Cluster monitoring
# (webapp.md 2.5) will later report the actual node sizes.
CLUSTER_LIMITS = {
    # 8 nodes x 16 cores x 32 GB
    "CORES_PER_NODE": env_int("CLUSTER_CORES_PER_NODE", 16),
    "MAX_NODES": env_int("CLUSTER_MAX_NODES", 8),
    "MAX_CONCURRENT_JOBS": env_int("CLUSTER_MAX_CONCURRENT_JOBS", 8),
    "MAX_WALLTIME_HOURS": float(env_str("CLUSTER_MAX_WALLTIME_HOURS", "48")),
    "SINGLE_NODE_WALLTIME_HOURS": float(
        env_str("CLUSTER_SINGLE_NODE_WALLTIME_HOURS", "12")
    ),
}

# --- Workflow execution via jobflow-remote (webapp.md 2.3, 3.3) ----------------
# The project file is generated and maintained on the HPC head node (`jf project
# generate`). jobflow-remote reads JFREMOTE_* variables when it is imported, so they are
# set here, before any import of jobflow_remote.
JOBFLOW_REMOTE = {
    "PROJECT": env_str("JOBFLOW_REMOTE_PROJECT", ""),
    "PROJECTS_FOLDER": env_str("JOBFLOW_REMOTE_PROJECTS_FOLDER", ""),
    "WORKER_SINGLE_NODE": env_str("JOBFLOW_REMOTE_WORKER_SINGLE", "vasp_single"),
    "WORKER_MULTI_NODE": env_str("JOBFLOW_REMOTE_WORKER_MULTI", "vasp_multi"),
    "STATUS_SYNC_MIN_INTERVAL_SECONDS": env_int("STATUS_SYNC_MIN_INTERVAL_SECONDS", 30),
    "SUBMISSION_STALE_SECONDS": env_int("SUBMISSION_STALE_SECONDS", 120),
    "RECONCILE_BATCH_SIZE": env_int("RECONCILE_BATCH_SIZE", 50),
    # Development only: allow submitting properties that are not validated on the
    # cluster yet.
    "ALLOW_UNVALIDATED_SUBMISSION": env_bool(
        "ALLOW_UNVALIDATED_SUBMISSION", not IS_PRODUCTION
    ),
}
# --- Results and job files (webapp.md 4.4, 4.5) -----------------------------------
RESULTS = {
    # Job files are read only below these directories. Empty: the work_dir of every
    # worker in the jobflow-remote project. Run directories elsewhere are never listed.
    "FILE_ROOTS": env_list("RESULTS_FILE_ROOTS", []),
    # Never listed or downloadable (licensed or sensitive). Shell-style patterns,
    # case-insensitive.
    "FILE_DENY_PATTERNS": env_list(
        "RESULTS_FILE_DENY_PATTERNS",
        ["POTCAR*", "*.pem", "*.key", ".ssh*", "*credentials*"],
    ),
    "MAX_FILES_PER_JOB": env_int("RESULTS_MAX_FILES_PER_JOB", 500),
    "MAX_LIST_DEPTH": env_int("RESULTS_MAX_LIST_DEPTH", 3),
    "MAX_DOWNLOAD_BYTES": env_int("RESULTS_MAX_DOWNLOAD_BYTES", 2 * 1024**3),
}

if IS_PRODUCTION and JOBFLOW_REMOTE["ALLOW_UNVALIDATED_SUBMISSION"]:
    raise ImproperlyConfigured(
        "ALLOW_UNVALIDATED_SUBMISSION must be false in production."
    )
if JOBFLOW_REMOTE["PROJECTS_FOLDER"]:
    os.environ.setdefault("JFREMOTE_PROJECTS_FOLDER", JOBFLOW_REMOTE["PROJECTS_FOLDER"])
if JOBFLOW_REMOTE["PROJECT"]:
    os.environ.setdefault("JFREMOTE_PROJECT", JOBFLOW_REMOTE["PROJECT"])

# --- Read-only cluster monitoring (webapp.md 2.5) ---------------------------------
SLURM_MONITORING = {
    "ENABLED": env_bool("SLURM_MONITORING_ENABLED", True),
    "BIN_DIR": env_str("SLURM_BIN_DIR", "/usr/bin"),
    "TIMEOUT_SECONDS": env_int("SLURM_COMMAND_TIMEOUT_SECONDS", 10),
    "CACHE_TTL_SECONDS": env_int("SLURM_CACHE_TTL_SECONDS", 30),
}

# --- Feature flags ------------------------------------------------------------
FEATURES = {
    # Phase 5 (credits) is not implemented yet.
    "CREDITS_ENABLED": env_bool("FEATURE_CREDITS_ENABLED", False),
}

# --- Pluggable services (backend/services, docs/project overview/adding-a-service.md) ---
# Each entry is a dotted path to a ServiceDescriptor. Order = navigation order on ties.
PLATFORM_SERVICES = [
    "backend.apps.calculations.service.SERVICE",
    "backend.apps.cluster.service.SERVICE",
    "backend.apps.messaging.service.SERVICE",
    "backend.apps.workflows_custom.service.SERVICE",
    "backend.apps.tools.service.SERVICE",
    "backend.apps.pylab.service.SERVICE",
    "backend.apps.labhub.service.SERVICE",
]

# --- Python Lab (backend/apps/pylab; engine: backend/engines/jupyter) --------------
# Notebooks are .ipynb files of a Jupyter Server on this host, run by IPython kernels.
# PYLAB_ROOT holds the projects (notebooks + data), the server's private configuration
# and its registry; it must be shared by all backend processes (one machine). Without
# PYLAB_JUPYTER_URL the backend starts and manages the server itself; with it, it uses a
# server started elsewhere (same root, token required).
PYLAB = {
    "ROOT": env_str("PYLAB_ROOT", str(ROOT_DIR / "var" / "pylab")),
    "JUPYTER_URL": env_str("PYLAB_JUPYTER_URL", ""),
    "JUPYTER_TOKEN": env_str("PYLAB_JUPYTER_TOKEN", ""),
    "MEMORY_MB": int(env_str("PYLAB_MEMORY_MB", "4096")),
    "FILE_MB": int(env_str("PYLAB_FILE_MB", "512")),
    "IDLE_MINUTES": int(env_str("PYLAB_IDLE_MINUTES", "30")),
    "CPUS": int(env_str("PYLAB_CPUS", "2")),
    "MAX_UPLOAD_MB": int(env_str("PYLAB_MAX_UPLOAD_MB", "20")),
    "MAX_PROJECT_MB": int(env_str("PYLAB_MAX_PROJECT_MB", "500")),
    # Package Manager: one environment per project under <ROOT>/envs, packages only from
    # MPP_INDEX_URL. BASE_PYTHON: the interpreter the environments are made from
    # (default: the backend's own Python 3.12).
    "BASE_PYTHON": env_str("PYLAB_BASE_PYTHON", ""),
    "MAX_ENV_MB": int(env_str("PYLAB_MAX_ENV_MB", "3072")),
    "PACKAGE_TIMEOUT_SECONDS": int(env_str("PYLAB_PACKAGE_TIMEOUT_SECONDS", "1200")),
}
# --- JupyterLab on the cluster (backend/apps/labhub, jupyter/hub; docs/project overview/lab-operations.md) ---
# The hub (JupyterHub + BatchSpawner) signs its calls to the platform with
# LAB_HUB_SECRET (HMAC-SHA256, at least
# 32 characters; LAB_HUB_SECRET_PREVIOUS is still accepted during a rotation). Without
# LAB_HUB_URL and the secret
# the lab is "not configured" and every lab endpoint says so.
LAB = {
    "HUB_URL": env_str("LAB_HUB_URL", "").rstrip("/"),
    "HUB_SECRET": env_str("LAB_HUB_SECRET", ""),
    "HUB_SECRET_PREVIOUS": env_str("LAB_HUB_SECRET_PREVIOUS", ""),
    "SIGNATURE_MAX_SKEW_SECONDS": env_int("LAB_SIGNATURE_MAX_SKEW_SECONDS", 60),
    "TICKET_TTL_SECONDS": env_int("LAB_TICKET_TTL_SECONDS", 60),
    "TOKEN_TTL_HOURS": env_int("LAB_TOKEN_TTL_HOURS", 12),
    # Disabling a platform user also locks their Unix account (no SSH login, no new
    # jobs).
    "LOCK_ON_DISABLE": env_bool("LAB_LOCK_ON_DISABLE", True),
    # The private PyPI's simple index (the existing http.server + mpp_simple_index.py),
    # e.g. http://pypi-host:8080/simple/. JupyterLab sessions install packages only from
    # it.
    "INDEX_URL": env_str("MPP_INDEX_URL", ""),
}
# Unix accounts are created by the platform in the site's LDAP directory (OpenLDAP /
# 389-DS), bound as the one service account the administrators created. UIDs/GIDs come
# from LAB_LDAP_UID_MIN..MAX, a range reserved for platform-created accounts
# (docs/project overview/deployment-variables.md, LD1-LD7).
LAB_LDAP = {
    "URI": env_str("LAB_LDAP_URI", ""),
    "BIND_DN": env_str("LAB_LDAP_BIND_DN", ""),
    "BIND_PASSWORD": env_str("LAB_LDAP_BIND_PASSWORD", ""),
    "USERS_DN": env_str("LAB_LDAP_USERS_DN", ""),
    "GROUPS_DN": env_str("LAB_LDAP_GROUPS_DN", ""),
    "LAB_GROUP": env_str("LAB_LDAP_LAB_GROUP", "mpp-lab"),
    "UID_MIN": env_int("LAB_LDAP_UID_MIN", 0),
    "UID_MAX": env_int("LAB_LDAP_UID_MAX", 0),
    "HOME_TEMPLATE": env_str("LAB_LDAP_HOME_TEMPLATE", "/home/{username}"),
    "LOGIN_SHELL": env_str("LAB_LDAP_LOGIN_SHELL", "/bin/bash"),
    "LOCKED_SHELL": env_str("LAB_LDAP_LOCKED_SHELL", "/usr/sbin/nologin"),
    "LOCK_STYLE": env_str("LAB_LDAP_LOCK_STYLE", "shadow"),
    "CA_FILE": env_str("LAB_LDAP_CA_FILE", ""),
    "START_TLS": env_bool("LAB_LDAP_START_TLS", True),
    "TIMEOUT_SECONDS": env_int("LAB_LDAP_TIMEOUT_SECONDS", 10),
    "RESERVED_NAMES": env_list("LAB_LDAP_RESERVED_NAMES", []),
}

# The "hello" example service (an echo engine); tests and docs only.
ENABLE_EXAMPLE_SERVICES = env_bool("ENABLE_EXAMPLE_SERVICES", IS_TESTING)

# --- Django REST Framework ----------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    # No django.contrib.auth: unauthenticated requests carry user=None.
    "UNAUTHENTICATED_USER": None,
    "UNAUTHENTICATED_TOKEN": None,
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "backend.apps.authentication.authentication.JWTAuthentication",
        # Scoped service tokens of the users' JupyterLab servers; allowed only on an
        # allow-list of paths.
        "backend.apps.labhub.tokens.MppTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["backend.common.permissions.IsAuthenticatedUser"],
    "DEFAULT_THROTTLE_CLASSES": [
        "backend.common.throttling.UserRateThrottle",
        "backend.common.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "user": env_str("THROTTLE_USER", "600/min"),
        "anon": env_str("THROTTLE_ANON", "120/min"),
        "auth_login": env_str("THROTTLE_AUTH_LOGIN", "20/min"),
        "auth_login_username": env_str("THROTTLE_AUTH_LOGIN_USERNAME", "10/hour"),
        "auth_register": env_str("THROTTLE_AUTH_REGISTER", "10/hour"),
        "auth_refresh": env_str("THROTTLE_AUTH_REFRESH", "60/min"),
        "calc_submit": env_str("THROTTLE_CALC_SUBMIT", "30/hour"),
        "message_send": env_str("THROTTLE_MESSAGE_SEND", "30/min"),
    },
    # Number of trusted reverse proxies in front of the API (used for client IPs).
    "NUM_PROXIES": env_int("API_NUM_PROXIES", 1 if IS_PRODUCTION else 0),
    "EXCEPTION_HANDLER": "backend.common.exceptions.api_exception_handler",
}

# --- Security (webapp.md 9) -----------------------------------------------------
_behind_tls_proxy = env_bool("BEHIND_TLS_PROXY", IS_PRODUCTION)
if _behind_tls_proxy:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", IS_PRODUCTION)
SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/$"]
SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 31536000 if IS_PRODUCTION else 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = IS_PRODUCTION
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
# Must exceed MATERIALS_MAX_UPLOAD_BYTES plus JSON overhead.
DATA_UPLOAD_MAX_MEMORY_SIZE = env_int("API_MAX_REQUEST_BYTES", 4 * 1024 * 1024)

# --- Logging ---------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"}
    },
    "root": {"handlers": ["console"], "level": env_str("LOG_LEVEL", "INFO")},
}
