"""Check that the HPC head node is ready to run the Materials Modeling Platform.

Run it from the project root as the platform's service account, with the backend
environment:

    .venv-backend/bin/python scripts/deploy/check_head_node.py
    .venv-backend/bin/python scripts/deploy/check_head_node.py --partition materials
    --account mpplatform
    .venv-backend/bin/python scripts/deploy/check_head_node.py --worker-python
    /opt/mpplatform/worker-env/bin/python

It reads `.env`, the jobflow-remote project file, MongoDB and SLURM and reports PASS /
WARN / FAIL / SKIP for each item, with a hint on how to fix it. The guide is
docs/hpc-connection.md; the values to collect are listed in docs/project
overview/deployment-variables.md.

The script changes nothing:
* MongoDB is only read (no index creation, no seeding).
* SLURM is only queried. `sbatch --test-only` validates a job request without submitting
  it.
* In each worker's work_dir a temporary empty file is created and removed again, to
  check write access.

Backend NOT on the head node (e.g. Windows, docs/windows-backend.md): add
--remote-cluster. The script then checks this machine's side only: .env, MongoDB through
the tunnel, the backend's copy of the project file, the SSH connection used for
cancelling, and the Runner's heartbeat in the queue database. Check the head node itself
with scripts/deploy/check_cluster_side.py.

.venv-backend\\Scripts\\python.exe scripts\\deploy\\check_head_node.py
--remote-cluster

Exit code: 0 when nothing failed (warnings allowed), 1 otherwise.
"""

from __future__ import annotations

import argparse
import getpass
import importlib.metadata
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
from datetime import UTC
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# Packages whose versions must match between the backend and the worker environment:
# the backend serializes atomate2 flows that the workers deserialize and run.
SHARED_PACKAGES = [
    "atomate2",
    "jobflow",
    "jobflow-remote",
    "pymatgen",
    "phonopy",
    "custodian",
    "maggma",
    "monty",
]
BACKEND_PACKAGES = [
    "django",
    "djangorestframework",
    "pymongo",
    "argon2-cffi",
    "python-dotenv",
    "PyJWT",
    *SHARED_PACKAGES,
]
FORCEFIELD_MODULES = {"MACE-MP-0": "mace", "CHGNet": "chgnet", "M3GNet": "matgl"}
PROGRAM_COMMANDS = {
    "vasp": "ATOMATE2_VASP_CMD",
    "cp2k": "ATOMATE2_CP2K_CMD",
    "aims": "ATOMATE2_AIMS_CMD",
    "abinit": "ATOMATE2_ABINIT_CMD",
    "lammps": "ATOMATE2_LAMMPS_CMD",
}

# --- reporting ------------------------------------------------------------------------

COLORS = {
    "PASS": "\033[32m",
    "WARN": "\033[33m",
    "FAIL": "\033[31m",
    "SKIP": "\033[90m",
}
RESET = "\033[0m"


class Report:
    def __init__(self, color: bool):
        self.color = color
        self.counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}

    def section(self, title: str) -> None:
        print(f"\n== {title} " + "=" * max(0, 74 - len(title)))

    def add(self, status: str, item: str, detail: str = "", hint: str = "") -> None:
        self.counts[status] += 1
        tag = f"[{status}]"
        if self.color:
            tag = f"{COLORS[status]}{tag}{RESET}"
        print(f"{tag} {item}" + (f": {detail}" if detail else ""))
        if hint and status in ("WARN", "FAIL"):
            print(f"       -> {hint}")

    # same signature as warn/fail: `(r.ok if x else r.fail)(...)`
    def ok(self, item, detail="", hint=""):
        self.add("PASS", item, detail)

    def warn(self, item, detail="", hint=""):
        self.add("WARN", item, detail, hint)

    def fail(self, item, detail="", hint=""):
        self.add("FAIL", item, detail, hint)

    def skip(self, item, detail=""):
        self.add("SKIP", item, detail)


def unquoted_exports(export: dict | None) -> list[str]:
    """Names of exec_config exports the SLURM script would break on.

    jobflow-remote writes each one as ``export NAME=value`` without quoting, so the
    value must be a single shell word: a command with a space or a redirect needs its
    own quotes inside the YAML string ("'srun vasp_std'"), otherwise bash fails on that
    line and the variable is not set.
    """
    import shlex

    bad = []
    for name, value in (export or {}).items():
        try:
            lexer = shlex.shlex(str(value), posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            words = list(lexer)
        except ValueError:  # unbalanced quotes
            words = [None, None]
        if len(words) > 1:
            bad.append(name)
    return bad


def effective_export(project, ec) -> tuple[dict, str | None]:
    """The environment an exec_config gives a job: its ``export`` block plus whatever
    its ``pre_run`` sets after a worker's ``pre_run`` (the order of the SLURM
    script). The standard project file (deploy/jfremote/mp_prod.yaml) sets everything
    in ``pre_run`` by sourcing the generated site/generated/programs/<id>.sh. Returns
    (variables, error message or None)."""
    env = {k: str(v) for k, v in (getattr(ec, "export", None) or {}).items()}
    worker = (
        next(iter(project.workers.values()), None)
        if project and project.workers
        else None
    )
    script = "\n".join(
        s for s in (getattr(worker, "pre_run", None), getattr(ec, "pre_run", None)) if s
    )
    if not script:
        return env, None
    try:
        # A clean baseline, so the result does not depend on the shell this check runs
        # in.
        base = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(Path.home()),
            "USER": os.environ.get("USER", ""),
            "LANG": "C.UTF-8",
        }
        out = subprocess.run(
            ["bash", "-c", script + "\nenv -0"],
            capture_output=True,
            timeout=60,
            check=False,
            env=base,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return env, str(exc)
    if out.returncode != 0:
        return (
            env,
            (
                out.stderr.decode(errors="replace").strip().splitlines()
                or [f"exit {out.returncode}"]
            )[-1],
        )
    after = dict(
        i.split("=", 1)
        for i in out.stdout.decode(errors="replace").split("\0")
        if "=" in i
    )
    env.update(
        {
            k: v
            for k, v in after.items()
            if base.get(k) != v and k not in ("_", "SHLVL", "PWD", "OLDPWD")
        }
    )
    return env, None


def _short(exc: BaseException, limit: int = 300) -> str:
    text = f"{type(exc).__name__}: {exc}".replace("\n", " ")
    return text[:limit]


def _mode_too_open(path: Path) -> bool:
    if os.name != "posix":
        return False
    return bool(path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO))


def _version(dist: str) -> str | None:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


# --- checks ---------------------------------------------------------------------------


def check_host(r: Report, remote: bool = False) -> None:
    r.section("Host")
    if sys.platform.startswith("linux") or remote:
        r.ok(
            "Operating system",
            sys.platform + (" (backend off the head node)" if remote else ""),
        )
    else:
        r.warn(
            "Operating system",
            sys.platform,
            "Production runs on the Linux head node; results here are indicative.",
        )
    if sys.version_info[:2] == (3, 12):
        r.ok("Python", sys.version.split()[0])
    else:
        r.warn(
            "Python",
            sys.version.split()[0],
            "The lock files were made for Python 3.12.",
        )
    user = getpass.getuser()
    if os.name == "posix" and os.geteuid() == 0:
        r.fail(
            "Service account",
            "running as root",
            "Run the platform and this check as the unprivileged service account.",
        )
    else:
        r.ok("Service account", user)
    venv = os.environ.get("VIRTUAL_ENV") or sys.prefix
    if Path(sys.prefix).resolve() != Path(sys.base_prefix).resolve():
        r.ok("Backend environment", venv)
    else:
        r.warn(
            "Backend environment",
            "not a virtual environment",
            "Use .venv-backend/bin/python (pip install -r requirements/backend.lock).",
        )


def check_env_file(r: Report) -> None:
    r.section(".env file")
    env_file = ROOT / ".env"
    if not env_file.is_file():
        r.fail(
            ".env",
            "missing",
            "Copy .env.example to .env and fill it in (docs/project"
            " overview/deployment-variables.md).",
        )
        return
    r.ok(".env", str(env_file))
    if _mode_too_open(env_file):
        r.fail(
            ".env permissions",
            oct(env_file.stat().st_mode & 0o777),
            "chmod 600 .env (it contains secrets).",
        )
    elif os.name == "posix":
        r.ok(".env permissions", oct(env_file.stat().st_mode & 0o777))


def check_packages(r: Report) -> dict[str, str | None]:
    r.section("Backend packages")
    versions = {}
    for dist in BACKEND_PACKAGES:
        v = _version(dist)
        versions[dist] = v
        if v:
            r.ok(dist, v)
        else:
            r.fail(dist, "not installed", "pip install -r requirements/backend.lock")
    if _version("gunicorn"):
        r.ok("gunicorn", _version("gunicorn"))
    elif sys.platform.startswith("linux"):
        r.fail(
            "gunicorn",
            "not installed",
            'pip install "gunicorn>=23" (not in the Windows-generated lock).',
        )
    else:
        r.skip("gunicorn", "only needed on Linux")
    return versions


def load_backend_settings(r: Report):
    r.section("Backend settings")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    try:
        import django

        django.setup()
        from django.conf import settings
    # ImproperlyConfigured names the missing/invalid variable
    except Exception as exc:  # noqa: BLE001
        r.fail(
            "Load settings",
            _short(exc),
            "Fix the variable named in the message in .env.",
        )
        return None
    s = settings
    if s.APP_ENV == "production":
        r.ok("APP_ENV", "production")
    else:
        r.fail("APP_ENV", s.APP_ENV, "Set APP_ENV=production on the head node.")
    (r.fail if s.DEBUG else r.ok)("DJANGO_DEBUG", str(s.DEBUG), "Must be false.")
    if s.ALLOWED_HOSTS:
        r.ok("DJANGO_ALLOWED_HOSTS", ",".join(s.ALLOWED_HOSTS))
    else:
        r.fail(
            "DJANGO_ALLOWED_HOSTS",
            "empty",
            "Set the host name(s) the reverse proxy forwards, e.g."
            " materials.example.org.",
        )
    for name, value in (
        ("DJANGO_SECRET_KEY", s.SECRET_KEY),
        ("JWT_SIGNING_KEY", s.JWT["SIGNING_KEY"]),
    ):
        if "insecure" in value or len(value) < 40:
            r.fail(
                name,
                "weak or development value",
                'python -c "import secrets; print(secrets.token_urlsafe(50))"',
            )
        else:
            r.ok(name, f"set ({len(value)} characters)")
    if s.JOBFLOW_REMOTE["ALLOW_UNVALIDATED_SUBMISSION"]:
        r.fail("ALLOW_UNVALIDATED_SUBMISSION", "true", "Must be false in production.")
    else:
        r.ok("ALLOW_UNVALIDATED_SUBMISSION", "false")
    if s.CATALOG["INCLUDE_UNVALIDATED"]:
        r.warn(
            "CATALOG_INCLUDE_UNVALIDATED",
            "true",
            "Users would see properties not validated on this cluster.",
        )
    else:
        r.ok("CATALOG_INCLUDE_UNVALIDATED", "false")
    return s


def check_frontend_settings(r: Report, backend_settings) -> None:
    r.section("Frontend settings (if the frontend runs on this host)")
    try:
        from frontend.config import load_settings

        f = load_settings()
    except Exception as exc:  # noqa: BLE001
        r.fail(
            "Load frontend settings",
            _short(exc),
            "Fix the variable named in the message in .env.",
        )
        return
    if "insecure" in f.secret_key or len(f.secret_key) < 40:
        r.fail(
            "FRONTEND_SECRET_KEY",
            "weak or development value",
            "Generate a separate random value.",
        )
    else:
        r.ok("FRONTEND_SECRET_KEY", f"set ({len(f.secret_key)} characters)")
    if backend_settings is not None and f.secret_key in (
        backend_settings.SECRET_KEY,
        backend_settings.JWT["SIGNING_KEY"],
    ):
        r.fail(
            "FRONTEND_SECRET_KEY",
            "same as a backend key",
            "Use three different secrets.",
        )
    r.ok("BACKEND_API_URL", f.backend_api_url)
    if f.is_production and not f.allowed_origins:
        r.warn(
            "FRONTEND_ALLOWED_ORIGINS",
            "empty",
            "Set the public URL, e.g. https://materials.example.org.",
        )
    elif f.allowed_origins:
        r.ok("FRONTEND_ALLOWED_ORIGINS", ",".join(f.allowed_origins))
    if (
        backend_settings is not None
        and f.session_lifetime_hours != backend_settings.JWT["REFRESH_TTL_HOURS"]
    ):
        r.warn(
            "SESSION_LIFETIME_HOURS",
            f"{f.session_lifetime_hours} h vs JWT_REFRESH_TTL_HOURS "
            f"{backend_settings.JWT['REFRESH_TTL_HOURS']} h",
            "Use the same value for both.",
        )


def check_mongodb(r: Report, s) -> dict | None:
    r.section("MongoDB (platform data)")
    from backend.integrations.mongodb import collections as names
    from backend.integrations.mongodb.client import MongoSettings, get_client
    from backend.integrations.mongodb.indexes import inspect_database

    m = s.MONGODB
    try:
        client = get_client(
            MongoSettings(
                uri=m["URI"],
                app_db=m["APP_DB"],
                collection_prefix=m["COLLECTION_PREFIX"],
                server_selection_timeout_ms=m["SERVER_SELECTION_TIMEOUT_MS"],
                tls_ca_file=m["TLS_CA_FILE"],
            )
        )
        info = client.server_info()
    except Exception as exc:  # noqa: BLE001
        r.fail(
            "Connect",
            _short(exc),
            "Check MONGODB_URI (host, user, password, authSource) and"
            " MONGODB_TLS_CA_FILE.",
        )
        return None
    r.ok("Connect", f"MongoDB {info.get('version')}")
    if (
        "@" not in m["URI"]
        and "localhost" not in m["URI"]
        and "127.0.0.1" not in m["URI"]
    ):
        r.warn(
            "Authentication",
            "no credentials in MONGODB_URI",
            "Use a MongoDB user with a password.",
        )
    db = client[m["APP_DB"]]
    if db.name.endswith("_dev"):
        r.fail("Database name", db.name, "A production database must not end in _dev.")
    try:
        inspection = inspect_database(db, m["COLLECTION_PREFIX"])
    except Exception as exc:  # noqa: BLE001
        r.fail(
            "Read database",
            _short(exc),
            "The MongoDB user needs read/write access to MONGODB_APP_DB.",
        )
        return None
    if inspection.planned_new_collections:
        r.fail(
            "Indexes",
            f"{len(inspection.planned_new_collections)} collections not set up",
            "python backend/manage.py setup_indexes",
        )
    else:
        r.ok("Indexes", f"{len(inspection.application_collections)} collections")
    p = m["COLLECTION_PREFIX"]
    programs = list(db[p + names.MODELING_PROGRAMS].find({}, {"_id": 0}))
    properties = list(
        db[p + names.PROPERTIES].find(
            {}, {"_id": 0, "program_id": 1, "validation_status": 1, "enabled": 1}
        )
    )
    if programs:
        enabled = [x["program_id"] for x in programs if x.get("enabled")]
        r.ok(
            "Catalog",
            f"{len(programs)} programs ({', '.join(enabled) or 'none'} enabled)",
        )
    else:
        r.fail("Catalog", "empty", "python backend/manage.py seed_catalog")
    validated = [
        x
        for x in properties
        if x.get("validation_status") == "validated" and x.get("enabled")
    ]
    if programs and not validated:
        r.warn(
            "Validated properties",
            "none",
            "Users see nothing until properties are marked 'validated' "
            "(after the tests in docs/hpc-connection.md 10).",
        )
    elif validated:
        r.ok("Validated properties", str(len(validated)))
    admins = db[p + names.USERS].count_documents({"role": "admin", "status": "active"})
    if admins:
        r.ok("Administrator accounts", str(admins))
    else:
        r.fail(
            "Administrator accounts",
            "none",
            "python backend/manage.py create_admin --username admin",
        )
    return {"programs": programs}


def load_project(r: Report, s):
    r.section("jobflow-remote project")
    cfg = s.JOBFLOW_REMOTE
    if not cfg["PROJECT"]:
        r.fail(
            "JOBFLOW_REMOTE_PROJECT",
            "not set",
            "Set it to the project name, e.g. mp_prod.",
        )
        return None
    r.ok("JOBFLOW_REMOTE_PROJECT", cfg["PROJECT"])
    try:
        from jobflow_remote.config.manager import ConfigManager

        cm = ConfigManager()
        data = cm.get_project_data(cfg["PROJECT"])
    except Exception as exc:  # noqa: BLE001
        folder = os.environ.get("JFREMOTE_PROJECTS_FOLDER", "~/.jfremote")
        r.fail(
            "Project file",
            _short(exc),
            f"Create {folder}/{cfg['PROJECT']}.yaml (jf project generate), "
            "then run `jf project check --errors`.",
        )
        return None
    path = Path(data.filepath)
    r.ok("Project file", str(path))
    if _mode_too_open(path):
        r.fail(
            "Project file permissions",
            oct(path.stat().st_mode & 0o777),
            f"chmod 600 {path} (database passwords).",
        )
    return data.project


def check_workers(r: Report, s, project) -> list[str]:
    cfg = s.JOBFLOW_REMOTE
    roots = []
    for kind, name in (
        ("single-node", cfg["WORKER_SINGLE_NODE"]),
        ("multi-node", cfg["WORKER_MULTI_NODE"]),
    ):
        worker = project.workers.get(name)
        if worker is None:
            r.fail(
                f"Worker {name} ({kind})",
                "not in the project",
                "Add it under workers:, or set"
                f" JOBFLOW_REMOTE_WORKER_{'SINGLE' if kind[0] == 's' else 'MULTI'}.",
            )
            continue
        sched = (
            worker.scheduler_type
            if isinstance(worker.scheduler_type, str)
            else "custom"
        )
        if sched != "slurm":
            r.fail(
                f"Worker {name}",
                f"scheduler_type={sched}",
                "Use scheduler_type: slurm.",
            )
        else:
            r.ok(f"Worker {name}", f"{kind}, type={worker.type}, scheduler_type=slurm")
        if worker.type != "local":
            r.warn(
                f"Worker {name}",
                f"type={worker.type}",
                "The backend reads job files directly; a remote worker needs its"
                " work_dir mounted on this host.",
            )
        work_dir = Path(str(worker.work_dir))
        roots.append(str(work_dir))
        if not work_dir.is_dir():
            r.fail(
                f"Worker {name} work_dir",
                f"{work_dir} does not exist",
                f"mkdir -p {work_dir}",
            )
        else:
            try:
                with tempfile.NamedTemporaryFile(dir=work_dir, prefix=".mp-check-"):
                    pass
                r.ok(f"Worker {name} work_dir", f"{work_dir} (writable)")
            except OSError as exc:
                r.fail(
                    f"Worker {name} work_dir",
                    f"not writable: {_short(exc)}",
                    "The service account must own the work_dir.",
                )
        if str(work_dir).startswith("/tmp"):
            r.warn(
                f"Worker {name} work_dir",
                "under /tmp",
                "Use a directory on the shared file system.",
            )
        if not (worker.pre_run or "").strip():
            r.warn(
                f"Worker {name} pre_run",
                "empty",
                "Activate the worker environment, e.g. `source"
                " /opt/mpplatform/worker-env/bin/activate`.",
            )
        if worker.resources:
            r.warn(
                f"Worker {name} resources",
                json.dumps(worker.resources),
                "Ignored for platform jobs (they set their own resources). Use"
                " SBATCH_PARTITION/SBATCH_ACCOUNT.",
            )
    return roots


def check_remote_workers(r: Report, s, project) -> None:
    """--remote-cluster: the backend's copy of the project, with SSH workers used
    only for cancelling."""
    cfg = s.JOBFLOW_REMOTE
    tested: dict[tuple, bool] = {}
    for kind, name in (
        ("single-node", cfg["WORKER_SINGLE_NODE"]),
        ("multi-node", cfg["WORKER_MULTI_NODE"]),
    ):
        worker = project.workers.get(name)
        if worker is None:
            r.fail(
                f"Worker {name} ({kind})",
                "not in the project",
                "Use the same worker names as the head node's project file.",
            )
            continue
        sched = (
            worker.scheduler_type
            if isinstance(worker.scheduler_type, str)
            else "custom"
        )
        if sched != "slurm":
            r.fail(
                f"Worker {name}",
                f"scheduler_type={sched}",
                "Use scheduler_type: slurm.",
            )
        if worker.type != "remote":
            r.fail(
                f"Worker {name}",
                f"type={worker.type}",
                "Use type: remote with host/user/key_filename, otherwise cancelling"
                " cannot stop SLURM jobs (deploy/jfremote/mp_prod.windows.yaml).",
            )
            continue
        r.ok(
            f"Worker {name}",
            f"{kind}, remote {worker.user}@{worker.host}, scheduler_type=slurm",
        )
        keys = (
            worker.key_filename
            if isinstance(worker.key_filename, list)
            else [worker.key_filename]
        )
        for key in [k for k in keys if k]:
            (r.ok if Path(key).expanduser().is_file() else r.fail)(
                f"Worker {name} SSH key",
                key,
                "Create the key (ssh-keygen) and add the public key on the head node.",
            )
        target = (worker.host, worker.user, worker.port)
        if target not in tested:
            tested[target] = _ssh_test(r, worker)


def _ssh_test(r: Report, worker) -> bool:
    """Log in once with the worker's settings and look for the SLURM commands
    (read-only)."""
    label = f"SSH {worker.user}@{worker.host}"
    host = None
    try:
        host = worker.get_host()
        host.connect()
        out, _err, code = host.execute("command -v scancel squeue sbatch")
    except Exception as exc:  # noqa: BLE001
        r.fail(
            label,
            _short(exc, 200),
            "Log in once by hand: ssh -i <key> <user>@<host>. The key must have no "
            "passphrase, and the cluster must allow key login without a second factor.",
        )
        return False
    finally:
        try:
            if host is not None:
                host.close()
        except Exception:  # noqa: BLE001
            pass
    r.ok(label, "connected")
    found = [line.strip() for line in str(out).splitlines() if line.strip()]
    if code == 0 and len(found) == 3:
        r.ok("SLURM commands on the head node", ", ".join(found))
    else:
        r.fail(
            "SLURM commands on the head node",
            "scancel/squeue/sbatch not found in the login shell",
            "Load SLURM in the service account's ~/.bashrc (jobflow-remote uses a login"
            " shell).",
        )
    return True


def check_runner_heartbeat(r: Report, project) -> None:
    """--remote-cluster: the Runner runs on the head node; read its registration from
    the queue database."""
    from datetime import datetime

    try:
        from jobflow_remote.jobs.jobcontroller import JobController

        info = JobController.from_project(project).get_running_runner()
    except Exception as exc:  # noqa: BLE001
        r.fail("Runner", f"cannot read the queue database ({_short(exc, 120)})")
        return
    if not isinstance(info, dict):
        r.fail(
            "Runner",
            "no Runner is registered for this project",
            "On the head node, as the service account: jf runner start"
            " (docs/windows-backend.md).",
        )
        return
    where = f"{info.get('user')}@{info.get('hostname')}"
    last = info.get("last_pinged")
    if isinstance(last, datetime):
        last = last if last.tzinfo else last.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - last).total_seconds()
        limit = (
            2 * float((info.get("runner_options") or {}).get("delay_ping_db") or 3600)
            + 300
        )
        if age > limit:
            r.warn(
                "Runner",
                f"{where}, last heartbeat {int(age // 60)} min ago",
                "It may have stopped: on the head node run `jf runner status`.",
            )
            return
        r.ok("Runner", f"{where}, last heartbeat {int(age // 60)} min ago")
    else:
        r.ok("Runner", f"registered on {where}")


def check_queue_and_store(r: Report, project) -> None:
    try:
        from jobflow_remote.jobs.jobcontroller import JobController

        jc = JobController.from_project(project)
        db_name = jc.db.name
        collections = jc.db.list_collection_names()
    except Exception as exc:  # noqa: BLE001
        r.fail(
            "Queue database",
            _short(exc),
            "Check queue.store in the project file (host, user, password).",
        )
        return
    if db_name.endswith("_dev"):
        r.fail(
            "Queue database", f"{db_name} ends in _dev", "Use a production database."
        )
    elif (
        "jf_auxiliary" not in collections
        and project.queue.auxiliary_collection not in collections
    ):
        r.fail(
            "Queue database",
            f"{db_name} not initialized",
            "jf admin reset   (first time only, on an empty database)",
        )
    else:
        r.ok("Queue database", db_name)
    try:
        store = project.get_jobstore()
        store.connect()
        store.close()
        r.ok("Jobstore", "connected")
    except Exception as exc:  # noqa: BLE001
        r.fail(
            "Jobstore",
            _short(exc),
            "Check jobstore: in the project file. The backend reads results from it.",
        )


def check_runner(r: Report, project) -> None:
    try:
        from jobflow_remote.jobs.daemon import DaemonManager

        status = DaemonManager.from_project(project).check_status()
    except Exception as exc:  # noqa: BLE001
        r.warn(
            "Runner",
            f"status unknown ({_short(exc, 120)})",
            "Run `jf runner status` as the service account.",
        )
        return
    if status.name == "RUNNING":
        r.ok("Runner", "running")
    else:
        r.fail(
            "Runner",
            status.name.lower(),
            "jf runner start   (calculations stay queued without it)",
        )


def check_slurm(
    r: Report, s, partition: str | None, account: str | None, worker_python: str | None
) -> dict:
    r.section("SLURM")
    found = {}
    cfg = s.SLURM_MONITORING
    if not cfg["ENABLED"]:
        r.warn("SLURM monitoring", "disabled", "Set SLURM_MONITORING_ENABLED=true.")
    bin_dir = Path(cfg["BIN_DIR"])
    for cmd in ("squeue", "sinfo", "sacct", "sreport"):
        if (bin_dir / cmd).is_file():
            r.ok(f"{cmd}", str(bin_dir / cmd))
        else:
            where = shutil.which(cmd)
            r.fail(
                cmd,
                f"not in SLURM_BIN_DIR={bin_dir}",
                (
                    f"Set SLURM_BIN_DIR={Path(where).parent}"
                    if where
                    else "Install the SLURM client on this host."
                ),
            )
    sbatch = shutil.which("sbatch")
    if sbatch:
        r.ok("sbatch on PATH (used by the Runner)", sbatch)
    else:
        r.fail(
            "sbatch on PATH",
            "not found",
            "The Runner calls sbatch; add the SLURM bin directory to its PATH.",
        )
    if not (bin_dir / "sinfo").is_file():
        return found

    def run(args):
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=cfg["TIMEOUT_SECONDS"] + 20,
            check=False,
        )

    try:
        out = run([str(bin_dir / "sinfo"), "--version"])
        r.ok("SLURM version", out.stdout.strip())
    except Exception as exc:  # noqa: BLE001
        r.fail("sinfo", _short(exc))
        return found
    partition = partition or os.environ.get("SBATCH_PARTITION")
    account = account or os.environ.get("SBATCH_ACCOUNT")
    if os.environ.get("SBATCH_PARTITION"):
        r.ok("SBATCH_PARTITION", os.environ["SBATCH_PARTITION"])
    else:
        r.warn(
            "SBATCH_PARTITION",
            "not set in this shell",
            "Set it in the Runner's environment (~/.bashrc), unless the cluster's"
            " default partition is right.",
        )
    if os.environ.get("SBATCH_ACCOUNT"):
        r.ok("SBATCH_ACCOUNT", os.environ["SBATCH_ACCOUNT"])
    else:
        r.warn(
            "SBATCH_ACCOUNT",
            "not set in this shell",
            "Set it in the Runner's environment if your site requires accounts.",
        )
    args = [str(bin_dir / "sinfo"), "-h", "-o", "%P|%c|%l|%D|%a"] + (
        ["-p", partition] if partition else []
    )
    rows = [
        line.split("|")
        for line in run(args).stdout.splitlines()
        if line.count("|") == 4
    ]
    if partition and not rows:
        r.fail(
            "Partition",
            f"{partition} not found",
            "Check the partition name with `sinfo -s`.",
        )
        return found
    if not partition:
        default = [row for row in rows if row[0].endswith("*")]
        rows = default or rows[:1]
        if rows:
            r.warn(
                "Partition",
                f"none given; using the default {rows[0][0].rstrip('*')}",
                "Pass --partition to check the one the platform will use.",
            )
    if not rows:
        return found
    name = rows[0][0].rstrip("*")
    cpus = min(int(re.sub(r"\D", "", row[1]) or 0) for row in rows)
    time_limit = _slurm_hours(rows[0][2])
    nodes = sum(int(re.sub(r"\D", "", row[3]) or 0) for row in rows)
    found.update(partition=name, cpus=cpus, hours=time_limit, nodes=nodes)
    state = rows[0][4]
    (r.ok if state == "up" else r.fail)(
        "Partition",
        f"{name}: {nodes} nodes, {cpus} CPUs/node, time limit {rows[0][2]}, {state}",
        "The partition is not up.",
    )
    _compare_limits(r, s, found)
    if sbatch and (bin_dir / "sinfo").is_file():
        _sbatch_test(r, s, sbatch, name, account, found)
    try:
        run(
            [str(bin_dir / "sacct"), "-n", "-X", "-S", "now-1hours", "-o", "JobID"]
        ).check_returncode()
        r.ok("Accounting (sacct)", "available")
    except Exception:  # noqa: BLE001
        r.warn(
            "Accounting (sacct)",
            "not available",
            "Resource usage and utilization pages need slurmdbd accounting.",
        )
    return found


def _slurm_hours(text: str) -> float | None:
    text = text.strip()
    if text in ("infinite", "UNLIMITED", "n/a", ""):
        return None
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        days = int(d)
    parts = [int(x) for x in text.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    h, m, sec = parts
    return days * 24 + h + m / 60 + sec / 3600


def _effective_limits(s) -> dict:
    try:
        from backend.apps.administration import policies

        p = policies.current()
        return {
            "cores": int(p.get("cores_per_node", s.CLUSTER_LIMITS["CORES_PER_NODE"])),
            "nodes": int(p.get("max_nodes", s.CLUSTER_LIMITS["MAX_NODES"])),
            "hours": float(
                p.get("max_walltime_hours", s.CLUSTER_LIMITS["MAX_WALLTIME_HOURS"])
            ),
        }
    except Exception:  # noqa: BLE001 - fall back to .env values
        return {
            "cores": s.CLUSTER_LIMITS["CORES_PER_NODE"],
            "nodes": s.CLUSTER_LIMITS["MAX_NODES"],
            "hours": s.CLUSTER_LIMITS["MAX_WALLTIME_HOURS"],
        }


def _compare_limits(r: Report, s, found: dict) -> None:
    lim = _effective_limits(s)
    if found["cpus"] and lim["cores"] > found["cpus"]:
        r.fail(
            "CLUSTER_CORES_PER_NODE",
            f"{lim['cores']} > {found['cpus']} CPUs per node",
            f"Set CLUSTER_CORES_PER_NODE={found['cpus']} (it becomes"
            " --ntasks-per-node).",
        )
    elif found["cpus"] and lim["cores"] < found["cpus"]:
        r.warn(
            "CLUSTER_CORES_PER_NODE",
            f"{lim['cores']} < {found['cpus']} CPUs per node",
            "Jobs will not use whole nodes; fine only if intended (e.g."
            " hyper-threads).",
        )
    else:
        r.ok("CLUSTER_CORES_PER_NODE", str(lim["cores"]))
    if found["hours"] is not None and lim["hours"] > found["hours"]:
        r.fail(
            "Max. walltime",
            f"{lim['hours']:g} h > partition limit {found['hours']:g} h",
            "Lower CLUSTER_MAX_WALLTIME_HOURS (or on Admin > Policies).",
        )
    else:
        r.ok("Max. walltime", f"{lim['hours']:g} h")
    if found["nodes"] and lim["nodes"] > found["nodes"]:
        r.fail(
            "Max. nodes",
            f"{lim['nodes']} > {found['nodes']} nodes in the partition",
            "Lower CLUSTER_MAX_NODES.",
        )
    else:
        r.ok("Max. nodes", str(lim["nodes"]))


def _sbatch_test(
    r: Report, s, sbatch: str, partition: str, account: str | None, found: dict
) -> None:
    lim = _effective_limits(s)
    hours = min(lim["hours"], found["hours"] or lim["hours"])
    args = [
        sbatch,
        "--test-only",
        "-p",
        partition,
        "-N",
        "1",
        f"--ntasks-per-node={lim['cores']}",
        f"--time={int(hours * 60)}",
        "--wrap",
        "true",
    ]
    if account:
        args[2:2] = ["-A", account]
    try:
        out = subprocess.run(
            args, capture_output=True, text=True, timeout=30, check=False
        )
    except Exception as exc:  # noqa: BLE001
        r.warn("sbatch --test-only", _short(exc))
        return
    msg = (out.stderr or out.stdout).strip().splitlines()
    if out.returncode == 0:
        r.ok(
            "sbatch --test-only (1 node, max walltime)", msg[-1] if msg else "accepted"
        )
    else:
        r.fail(
            "sbatch --test-only",
            msg[-1] if msg else f"exit {out.returncode}",
            "SLURM rejects the platform's largest single-node job; check partition,"
            " account, QoS and limits.",
        )


def check_programs(
    r: Report,
    project,
    catalog: dict | None,
    worker_python: str | None,
    remote: bool = False,
) -> None:
    r.section("Programs")
    if catalog is None:
        r.skip("Programs", "catalog not readable")
        return
    exec_configs = set((project.exec_config or {}).keys()) if project else set()
    for ec_name, ec in sorted((project.exec_config or {}).items()) if project else []:
        bad = unquoted_exports(ec.export)
        if bad:
            r.fail(
                f"exec_config {ec_name} quoting",
                f"not a single shell word: {', '.join(bad)}",
                "jobflow-remote writes `export NAME=value` unquoted; quote inside the"
                " YAML: \"'srun vasp_std'\".",
            )
    try:
        from pymatgen.core import SETTINGS as PMG
    except Exception:  # noqa: BLE001
        PMG = {}
    for prog in catalog["programs"]:
        pid = prog["program_id"]
        if not prog.get("enabled"):
            r.skip(pid, "disabled in the catalog")
            continue
        # Same rule as the backend (submission_service.program_exec_config): the admin's
        # name, else the id.
        named = (prog.get("execution") or {}).get("exec_config")
        name = named or pid
        ec, exp = None, {}
        if project and name not in exec_configs:
            r.fail(
                f"{pid} exec_config",
                f"'{name}' is not in the project file",
                "Render the standard project file: python3 scripts/setup/configure.py",
            )
        else:
            r.ok(f"{pid} exec_config", name if named else f"{name} (program id)")
            ec = project.exec_config[name] if project and not remote else None
            if ec is not None:
                exp, err = effective_export(project, ec)
                if err:
                    r.fail(
                        f"{pid} environment",
                        err,
                        "site/site.conf: set the program's <ID>_BIN, then run"
                        " scripts/setup/configure.py (or disable the program in Admin >"
                        " Catalog).",
                    )
                    continue
            cmd_var = PROGRAM_COMMANDS.get(pid)
            if ec is not None and cmd_var and cmd_var not in exp:
                r.warn(
                    f"{pid} command",
                    f"{cmd_var} not set for exec_config '{name}'",
                    "atomate2 would use its default command (no srun/mpirun).",
                )
            elif ec is not None and cmd_var:
                r.ok(f"{pid} command", exp[cmd_var])
                if pid == "aims" and "aims.out" not in exp[cmd_var]:
                    r.fail(
                        "aims command",
                        f"{cmd_var} does not write aims.out",
                        "atomate2 parses aims.out: AIMS_EXE ... > aims.out"
                        " (configure.py writes it).",
                    )
        if remote:
            # modules, commands and data directories live in the head node's copy
            continue
        if pid == "vasp":
            _data_dir(
                r,
                "VASP POTCARs (PMG_VASP_PSP_DIR)",
                PMG.get("PMG_VASP_PSP_DIR"),
                "pmg config -p <POTCAR source> <dir>; pmg config --add PMG_VASP_PSP_DIR"
                " <dir>",
            )
            psp = PMG.get("PMG_VASP_PSP_DIR")
            if psp and Path(psp).expanduser().is_dir():
                pbe54 = Path(psp).expanduser() / "POT_GGA_PAW_PBE_54"
                (r.ok if pbe54.is_dir() else r.fail)(
                    "VASP PBE_54 POTCARs",
                    str(pbe54) if pbe54.is_dir() else f"{pbe54} missing",
                    "atomate2's VASP input sets use the PBE_54 set: convert"
                    " potpaw_PBE.54 with pmg config -p.",
                )
        elif pid == "cp2k":
            _data_dir(
                r,
                "CP2K data (PMG_CP2K_DATA_DIR)",
                PMG.get("PMG_CP2K_DATA_DIR"),
                "pmg config --cp2k <cp2k data> <dir>; pmg config --add"
                " PMG_CP2K_DATA_DIR <dir>",
            )
        elif pid == "aims":
            _data_dir(
                r,
                "FHI-aims species (AIMS_SPECIES_DIR)",
                PMG.get("AIMS_SPECIES_DIR"),
                "pmg config --add AIMS_SPECIES_DIR <species_defaults dir>",
            )
        elif pid == "abinit":
            root = exp.get("ABIPY_PSREPOS_ROOT") or str(
                Path.home() / ".abinit" / "pseudos"
            )
            tables = ("ONCVPSP-PBE-SR-PDv0.4", "ONCVPSP-PBEsol-SR-PDv0.4")
            missing = [x for x in tables if not (Path(root) / x).is_dir()]
            (r.fail if missing else r.ok)(
                "ABINIT pseudopotentials",
                f"{root}" + (f": no {', '.join(missing)}" if missing else ""),
                "python3 scripts/setup/prepare_data.py --abinit",
            )
        elif pid == "lammps":
            potentials = exp.get("LAMMPS_POTENTIALS") if ec is not None else None
            (r.ok if potentials else r.fail)(
                "LAMMPS potentials (LAMMPS_POTENTIALS)",
                potentials or "not exported",
                "Put the LAMMPS potentials/ directory in data/lammps/potentials and"
                " rerun configure.py; check_cluster_side.py checks the files on the"
                " cluster.",
            )
        elif pid == "forcefields":
            for model, module in FORCEFIELD_MODULES.items():
                if worker_python:
                    ok = _worker_has_module(worker_python, module)
                    dist = "mace-torch" if module == "mace" else module
                    (r.ok if ok else r.warn)(
                        f"{model} ({module}) in worker env",
                        "installed" if ok else "missing",
                        f"pip install {dist} in the worker env.",
                    )
                else:
                    r.skip(f"{model} ({module})", "worker environment unknown")


def check_atomate2_settings(r: Report) -> None:
    """The atomate2 settings file the jobs read (deploy/atomate2.yaml)."""
    r.section("atomate2 settings")
    path = Path(
        os.environ.get("ATOMATE2_CONFIG_FILE") or "~/.atomate2.yaml"
    ).expanduser()
    hint = (
        "cp deploy/atomate2.yaml ~/.atomate2.yaml (or set ATOMATE2_CONFIG_FILE in the"
        " workers' pre_run)."
    )
    if not path.is_file():
        r.warn("Settings file", f"{path} not found; atomate2 defaults are used", hint)
        return
    # Importing atomate2 loads this file (ATOMATE2_CONFIG_FILE or ~/.atomate2.yaml). A
    # bad value or an unknown key makes the import fail, which would make every job fail
    # in the same way.
    try:
        from monty.serialization import loadfn

        values = loadfn(path) or {}
        if not isinstance(values, dict):
            raise ValueError("not a mapping of settings")
        from atomate2.settings import Atomate2Settings

        Atomate2Settings()
    except Exception as exc:  # noqa: BLE001
        if hasattr(exc, "errors"):  # pydantic ValidationError
            detail = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()
            )
        else:
            detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        r.fail(
            "Settings file",
            f"{path}: {detail}",
            "Fix the value, or remove the key (misspelled or not in this atomate2"
            " version).",
        )
        return
    r.ok("Settings file", str(path))
    cmds = sorted(k for k in values if k.endswith("_CMD"))
    if cmds:
        r.warn(
            "Commands in settings file",
            ", ".join(cmds),
            "Set program commands in the project file's exec_config; they override this"
            " file anyway.",
        )


def _data_dir(r: Report, label: str, value: str | None, hint: str) -> None:
    if not value:
        r.fail(label, "not set", hint)
    elif not Path(value).expanduser().is_dir():
        r.fail(label, f"{value} does not exist", hint)
    else:
        r.ok(label, value)


def _worker_has_module(python: str, module: str) -> bool:
    code = (
        f"import importlib.util,sys; sys.exit(0 if importlib.util.find_spec({module!r})"
        " else 1)"
    )
    try:
        return (
            subprocess.run(
                [python, "-c", code], capture_output=True, timeout=120, check=False
            ).returncode
            == 0
        )
    except Exception:  # noqa: BLE001
        return False


def find_worker_python(project, s, given: str | None) -> str | None:
    if given:
        return str(Path(given).expanduser().absolute())
    if project is None:
        return None
    worker = project.workers.get(s.JOBFLOW_REMOTE["WORKER_SINGLE_NODE"])
    m = re.search(
        r"source\s+(\S+)/bin/activate", (worker.pre_run or "") if worker else ""
    )
    if m:
        candidate = Path(m.group(1)) / "bin" / "python"
        return str(candidate) if candidate.exists() else None
    return None


def check_worker_env(r: Report, python: str | None, backend_versions: dict) -> None:
    r.section("Worker environment")
    if not python:
        r.skip("Worker environment", "not found in pre_run; pass --worker-python")
        return
    if not Path(python).exists():
        r.fail(
            "Worker python",
            f"{python} does not exist",
            "Create the worker environment (docs/hpc-connection.md 4).",
        )
        return
    code = (
        "import importlib.metadata as m, json, shutil, sys\nout = {}\nfor d in"
        f" {SHARED_PACKAGES!r}:\n    try: out[d] = m.version(d)\n    except"
        " m.PackageNotFoundError: out[d] = None\nout['jf'] = shutil.which('jf',"
        " path=__import__('os').path.dirname(sys.executable))\nprint(json.dumps(out))"
    )
    try:
        out = subprocess.run(
            [python, "-c", code],
            capture_output=True,
            text=True,
            timeout=180,
            check=True,
        )
        versions = json.loads(out.stdout)
    except Exception as exc:  # noqa: BLE001
        r.fail("Worker python", _short(exc))
        return
    r.ok("Worker python", python)
    (r.ok if versions.pop("jf") else r.fail)(
        "jf command in worker env", "", "pip install jobflow-remote in the worker env."
    )
    for dist, v in versions.items():
        want = backend_versions.get(dist) or _version(dist)
        if v is None:
            r.fail(
                dist,
                "not installed in the worker env",
                "pip install -r requirements/backend.lock in the worker env.",
            )
        elif want and v != want:
            r.fail(
                dist,
                f"worker {v} != backend {want}",
                "Install the same versions in both environments.",
            )
        else:
            r.ok(dist, v)


def check_result_files(r: Report, s, worker_roots: list[str]) -> None:
    r.section("Job files (Files / Results tabs)")
    roots = s.RESULTS["FILE_ROOTS"] or worker_roots
    if not roots:
        r.skip("File roots", "no workers found")
        return
    for root in roots:
        p = Path(root)
        if p.is_dir() and os.access(p, os.R_OK | os.X_OK):
            r.ok("Readable", root)
        else:
            r.fail(
                "Readable",
                f"{root} not readable",
                "The backend must run as (or read files of) the Runner's account.",
            )
    deny = [d.lower() for d in s.RESULTS["FILE_DENY_PATTERNS"]]
    (r.ok if "potcar*" in deny else r.fail)(
        "POTCAR files blocked", "", "Keep POTCAR* in RESULTS_FILE_DENY_PATTERNS."
    )


def check_services(
    r: Report, start_hint: str = "start gunicorn (docs/hpc-connection.md 8)"
) -> None:
    r.section("Running services (optional)")
    try:
        from frontend.config import load_settings

        api = load_settings().backend_api_url
    except Exception:  # noqa: BLE001
        api = "http://127.0.0.1:8000/api/v1"
    try:
        # configured URL
        with urllib.request.urlopen(f"{api}/health/", timeout=10) as resp:  # noqa: S310
            body = json.loads(resp.read().decode())
        (r.ok if body.get("status") == "ok" else r.fail)(
            "Backend API", f"{api}/health/ -> {body}"
        )
    except Exception as exc:  # noqa: BLE001
        r.warn(
            "Backend API",
            f"{api} not reachable ({_short(exc, 100)})",
            f"Fine before the first start; afterwards {start_hint}.",
        )


# --- main -----------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--partition",
        help="SLURM partition the platform uses (default: $SBATCH_PARTITION)",
    )
    parser.add_argument("--account", help="SLURM account (default: $SBATCH_ACCOUNT)")
    parser.add_argument(
        "--worker-python",
        help="python of the worker environment (default: from the worker's pre_run)",
    )
    parser.add_argument(
        "--remote-cluster",
        action="store_true",
        help=(
            "the backend does not run on the head node (e.g. Windows): check this side"
            " only"
        ),
    )
    parser.add_argument("--no-color", action="store_true")
    args = parser.parse_args()
    r = Report(color=not args.no_color and sys.stdout.isatty())

    print(f"Materials Modeling Platform: head node check ({ROOT})")
    remote = args.remote_cluster
    if remote:
        print(
            "Mode: backend off the head node (--remote-cluster). Check the head node"
            " with scripts/deploy/check_cluster_side.py."
        )
    check_host(r, remote)
    check_env_file(r)
    versions = check_packages(r)
    s = load_backend_settings(r)
    check_frontend_settings(r, s)
    if s is None:
        print("\nBackend settings could not be loaded; the remaining checks need them.")
    else:
        catalog = check_mongodb(r, s)
        project = load_project(r, s)
        roots = []
        if remote:
            if project is not None:
                check_remote_workers(r, s, project)
                check_queue_and_store(r, project)
                check_runner_heartbeat(r, project)
            check_programs(r, project, catalog, None, remote=True)
            r.section("Head node items")
            if s.SLURM_MONITORING["ENABLED"]:
                r.warn(
                    "SLURM_MONITORING_ENABLED",
                    "true",
                    "No SLURM on this machine: set it to false (cluster pages then say"
                    " so).",
                )
            for item in (
                "SLURM partition and limits",
                "Program data (POTCARs ...)",
                "atomate2 settings",
                "Worker environment",
                "Job files",
            ):
                r.skip(
                    item,
                    "checked on the head node: scripts/deploy/check_cluster_side.py",
                )
            check_services(r, "start waitress (docs/windows-backend.md)")
            return _summary(r, "docs/windows-backend.md")
        if project is not None:
            roots = check_workers(r, s, project)
            check_queue_and_store(r, project)
            check_runner(r, project)
        worker_python = find_worker_python(project, s, args.worker_python)
        check_slurm(r, s, args.partition, args.account, worker_python)
        check_programs(r, project, catalog, worker_python)
        check_atomate2_settings(r)
        check_worker_env(r, worker_python, versions)
        check_result_files(r, s, roots)
        check_services(r)
    return _summary(r, "docs/hpc-connection.md section 10")


def _summary(r: Report, next_doc: str) -> int:
    c = r.counts
    print(
        f"\nSummary: {c['PASS']} passed, {c['WARN']} warnings, {c['FAIL']} failed,"
        f" {c['SKIP']} skipped"
    )
    if c["FAIL"]:
        print("Fix the FAIL items (hints above), then run this check again.")
    else:
        print(f"No failures. Next: the connection tests in {next_doc}.")
    return 1 if c["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
