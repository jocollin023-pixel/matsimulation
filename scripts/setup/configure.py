#!/usr/bin/env python3
"""Render every configuration file of the platform from ONE site file (site/site.conf).

    python3 scripts/setup/configure.py                  # render site/generated/, update
                                                        .env
    python3 scripts/setup/configure.py --check          # only show what would change
    python3 scripts/setup/configure.py --site other.conf

Standard library only, so it runs before any virtual environment exists. Re-run it after
every change to site.conf; it is idempotent. docs/programs-and-data.md describes the
files.

Reads:   site/site.conf (template: deploy/site.conf.example), .env (secrets, MongoDB
         password)
Writes:  <MPP_ETC> (default site/generated/):
           mpp-env.sh            sourced by every job (worker pre_run) and the Runner
           programs/<id>.sh      sourced by the jobs of each program (the standard
                                 exec_config)
           jfremote/mp_prod.yaml the jobflow-remote project (from
           deploy/jfremote/mp_prod.yaml), mode 600
           runner.env            the Runner's environment (project, SBATCH_*, worker
                                 environment)
           atomate2.yaml         copy of deploy/atomate2.yaml
           pmgrc.yaml            pymatgen data directories (PMG_CONFIG_FILE)
           systemd/*.service     the four user units (from deploy/systemd/)
           nginx-mpplatform.conf the nginx site (HTTPS proxy), installed by the setup
           scripts
         .env: only the keys listed in ENV_KEYS (backup .env.bak-<time> first); secrets
         are kept,
               and created when missing.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import urllib.parse
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]
DEPLOY = APP_DIR / "deploy"

PROGRAMS = ("vasp", "qe", "cp2k", "abinit", "aims", "lammps", "forcefields")

DEFAULTS = {
    "MPP_MODE": "single",
    "MPP_USER": os.environ.get("SUDO_USER") or os.environ.get("USER") or "mpplatform",
    "MPP_APP": str(APP_DIR),
    "MPP_ROOT": "/opt/mpplatform",
    "MPP_DATA": "${MPP_APP}/data",
    "MPP_WORKER_ENV": "${MPP_ROOT}/worker-env",
    "MPP_JOBS": "${MPP_ROOT}/jobs",
    "MPP_VAR": "${MPP_ROOT}/var",
    "MPP_ETC": "${MPP_APP}/site/generated",
    "PUBLIC_HOST": "",
    "SLURM_PARTITION": "batch",
    "SLURM_ACCOUNT": "",
    "SLURM_QOS": "",
    "CORES_PER_NODE": "16",
    "MAX_NODES": "1",
    "MAX_WALLTIME_HOURS": "48",
    "SINGLE_NODE_WALLTIME_HOURS": "24",
    "MAX_JOBS_SINGLE": "8",
    "MAX_JOBS_MULTI": "2",
    "MPI_LAUNCHER": "mpirun",
    "CP2K_EXE": "cp2k.psmp",
    "LAMMPS_EXE": "lmp",
    "AIMS_EXE": "aims.x",
    "FORCEFIELD_THREADS": "2",
    "MONGO_HOST": "127.0.0.1",
    "MONGO_PORT": "27017",
    "MONGO_USER": "mpplatform",
    "MONGO_AUTH_SOURCE": "admin",
    "MONGO_APP_DB": "materials_platform",
    "MONGO_QUEUE_DB": "jobflow_remote",
}
for _p in ("VASP", "QE", "CP2K", "ABINIT", "LAMMPS", "AIMS"):
    for _s in ("BIN", "MODULES", "SETUP"):
        DEFAULTS.setdefault(f"{_p}_{_s}", "")

INT_KEYS = (
    "CORES_PER_NODE",
    "MAX_NODES",
    "MAX_WALLTIME_HOURS",
    "SINGLE_NODE_WALLTIME_HOURS",
    "MAX_JOBS_SINGLE",
    "MAX_JOBS_MULTI",
    "MONGO_PORT",
    "FORCEFIELD_THREADS",
)

# Executables that must exist in <ID>_BIN for a program to be usable (checked, not
# required).
EXECUTABLES = {
    "vasp": ["vasp_std", "vasp_gam", "vasp_ncl"],
    "qe": ["pw.x", "projwfc.x", "pp.x", "ph.x", "dynmat.x", "epsilon.x"],
    "cp2k": ["${CP2K_EXE}"],
    "abinit": ["abinit", "mrgddb", "anaddb"],
    "lammps": ["${LAMMPS_EXE}"],
    "aims": ["${AIMS_EXE}"],
}


# -----------------------------------------------------------------------------------
# site.conf
def _expand(value: str, known: dict) -> str:
    def sub(m):
        name = m.group(1) or m.group(2)
        return known.get(name, os.environ.get(name, ""))

    value = re.sub(r"\$\{(\w+)\}|\$(\w+)", sub, value)
    return os.path.expanduser(value) if value.startswith("~") else value


def read_site(path: Path) -> dict:
    """KEY=value lines (shell syntax subset): comments, quotes and ${KEY} expansion."""
    raw: dict[str, str] = {}
    if path.exists():
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^(?:export\s+)?([A-Z][A-Z0-9_]*)=(.*)$", line)
            if not m:
                raise SystemExit(f"{path}:{lineno}: not KEY=value: {line}")
            key, rest = m.groups()
            try:
                words = shlex.split(rest, comments=True)
            except ValueError as exc:
                raise SystemExit(f"{path}:{lineno}: {exc}") from None
            raw[key] = " ".join(words)
    values: dict[str, str] = {}
    for key in list(DEFAULTS) + [k for k in raw if k not in DEFAULTS]:
        values[key] = _expand(raw.get(key, DEFAULTS.get(key, "")), values)
    return values


def validate(site: dict) -> list[str]:
    errors = []
    if site["MPP_MODE"] not in ("single", "cluster"):
        errors.append("MPP_MODE must be single or cluster")
    for key in INT_KEYS:
        if not site[key].isdigit() or int(site[key]) < 1:
            errors.append(f"{key} must be a positive integer (is {site[key]!r})")
    for key in (
        "MPP_APP",
        "MPP_ROOT",
        "MPP_DATA",
        "MPP_WORKER_ENV",
        "MPP_JOBS",
        "MPP_VAR",
        "MPP_ETC",
    ):
        if not site[key].startswith("/"):
            errors.append(f"{key} must be an absolute path (is {site[key]!r})")
    if site["MPI_LAUNCHER"] and shutil.which(site["MPI_LAUNCHER"].split()[0]) is None:
        # warning-level
        errors.append(f"MPI_LAUNCHER {site['MPI_LAUNCHER']!r} is not on PATH here")
    return errors


# -----------------------------------------------------------------------------------
# .env
def read_env(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


def env_dict(lines: list[str]) -> dict:
    out = {}
    for line in lines:
        m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line)
        if m:
            out[m.group(1)] = re.sub(r"\s+#.*$", "", m.group(2)).strip()
    return out


def mongo_password(env: dict) -> str | None:
    if os.environ.get("MPP_MONGO_PASSWORD"):
        return os.environ["MPP_MONGO_PASSWORD"]
    uri = env.get("MONGODB_URI", "")
    if not uri:
        return None
    parts = urllib.parse.urlsplit(uri)
    return urllib.parse.unquote(parts.password) if parts.password else None


def public_host(site: dict) -> str:
    if site["PUBLIC_HOST"]:
        return site["PUBLIC_HOST"]
    try:
        out = subprocess.run(
            ["hostname", "-I"], capture_output=True, text=True, timeout=5
        ).stdout.split()
        if out:
            return out[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return socket.gethostname()


def env_updates(site: dict, env: dict, password: str | None) -> dict:
    host = public_host(site)
    hosts = [host, socket.gethostname().lower(), "127.0.0.1", "localhost"]
    squeue = shutil.which("squeue")
    updates = {
        "APP_ENV": "production",
        "DJANGO_DEBUG": "false",
        "FRONTEND_DEBUG": "false",
        "DJANGO_ALLOWED_HOSTS": ",".join(dict.fromkeys(h for h in hosts if h)),
        "FRONTEND_ALLOWED_ORIGINS": f"https://{host}",
        "BACKEND_API_URL": "http://127.0.0.1:8000/api/v1",
        "SECURE_SSL_REDIRECT": "false",
        "MONGODB_APP_DB": site["MONGO_APP_DB"],
        "JOBFLOW_REMOTE_PROJECT": "mp_prod",
        "JOBFLOW_REMOTE_PROJECTS_FOLDER": f"{site['MPP_ETC']}/jfremote",
        "JOBFLOW_REMOTE_WORKER_SINGLE": "vasp_single",
        "JOBFLOW_REMOTE_WORKER_MULTI": "vasp_multi",
        "CLUSTER_CORES_PER_NODE": site["CORES_PER_NODE"],
        "CLUSTER_MAX_NODES": site["MAX_NODES"],
        "CLUSTER_MAX_CONCURRENT_JOBS": str(
            int(site["MAX_JOBS_SINGLE"]) + int(site["MAX_JOBS_MULTI"])
        ),
        "CLUSTER_MAX_WALLTIME_HOURS": site["MAX_WALLTIME_HOURS"],
        "CLUSTER_SINGLE_NODE_WALLTIME_HOURS": site["SINGLE_NODE_WALLTIME_HOURS"],
        "SLURM_MONITORING_ENABLED": "true",
        "SLURM_BIN_DIR": str(Path(squeue).parent) if squeue else "/usr/bin",
        "PYLAB_ROOT": f"{site['MPP_VAR']}/pylab",
        "FRONTEND_PYLAB_WS_URL": "same-origin",
        "RESULTS_FILE_ROOTS": site["MPP_JOBS"],
        "PMG_CONFIG_FILE": f"{site['MPP_ETC']}/pmgrc.yaml",
    }
    if password is not None:
        user = urllib.parse.quote(site["MONGO_USER"], safe="")
        pw = urllib.parse.quote(password, safe="")
        updates["MONGODB_URI"] = (
            f"mongodb://{user}:{pw}@{site['MONGO_HOST']}:{site['MONGO_PORT']}/"
            f"?authSource={site['MONGO_AUTH_SOURCE']}"
        )
    # Secrets: keep existing values, create missing ones (three different values, >= 32
    # bytes).
    for key in ("DJANGO_SECRET_KEY", "JWT_SIGNING_KEY", "FRONTEND_SECRET_KEY"):
        if len(env.get(key, "")) < 32:
            updates[key] = secrets.token_urlsafe(50)
    return updates


def apply_env(lines: list[str], updates: dict) -> list[str]:
    out, seen = [], set()
    for line in lines:
        m = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
        key = m.group(1) if m else None
        if key == "PP_ENV":  # a known typo of APP_ENV
            continue
        if key in updates:
            if key in seen:
                continue
            out.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            out.append(line)
    missing = [k for k in updates if k not in seen]
    if missing:
        out += [
            "",
            "# Written by scripts/setup/configure.py (values from site/site.conf)",
        ]
        out += [f"{k}={updates[k]}" for k in missing]
    return out


# -----------------------------------------------------------------------------------
# rendering
def render(text: str, values: dict) -> str:
    """Replace @KEY@ placeholders; unknown placeholders are an error."""

    def sub(m):
        key = m.group(1)
        if key not in values:
            raise KeyError(f"no value for @{key}@")
        return str(values[key])

    return re.sub(r"@([A-Z][A-Z0-9_]*)@", sub, text)


def _q(value: str) -> str:
    return shlex.quote(value)


HEADER = (
    "# Generated by scripts/setup/configure.py from site/site.conf -- do not edit;"
    " re-run configure.py.\n"
)


def mpp_env(site: dict) -> str:
    return (
        HEADER
        + f"""# Sourced first by every platform job (the workers' pre_run) and by the Runner's environment.
export MPP_APP={_q(site['MPP_APP'])}
export MPP_ROOT={_q(site['MPP_ROOT'])}
export MPP_DATA={_q(site['MPP_DATA'])}
export MPP_ETC={_q(site['MPP_ETC'])}
export MPP_JOBS={_q(site['MPP_JOBS'])}
export MPP_WORKER_ENV={_q(site['MPP_WORKER_ENV'])}
# How parallel programs are started inside a job (site.conf MPI_LAUNCHER).
export MPP_MPI={_q(site['MPI_LAUNCHER'])}

if [ ! -f "$MPP_WORKER_ENV/bin/activate" ]; then
    echo "mpp: worker environment $MPP_WORKER_ENV is missing (scripts/setup/*.sh)" >&2
    return 3 2>/dev/null || exit 3
fi
source "$MPP_WORKER_ENV/bin/activate"

# The platform's own job functions (QE, VASP/LAMMPS property engines) are imported from the checkout.
export PYTHONPATH="$MPP_APP${{PYTHONPATH:+:$PYTHONPATH}}"

# Settings and data (scripts/setup/prepare_data.py fills $MPP_DATA)
export ATOMATE2_CONFIG_FILE="$MPP_ETC/atomate2.yaml"
export PMG_CONFIG_FILE="$MPP_ETC/pmgrc.yaml"
export ABIPY_PSREPOS_ROOT="$MPP_DATA/abinit/pseudos"
export QE_PSEUDO_DIR="$MPP_DATA/qe"
export LAMMPS_POTENTIALS="$MPP_DATA/lammps/potentials"
export AIMS_SPECIES_DIR="$MPP_DATA/aims/species_defaults"
# pymatgen reads CP2K_DATA_DIR before PMG_CP2K_DATA_DIR; the converted data must win.
unset CP2K_DATA_DIR
export OMP_NUM_THREADS=1
"""
    )


def program_env(site: dict, pid: str) -> str:
    names = {
        "vasp": "VASP",
        "qe": "Quantum ESPRESSO",
        "cp2k": "CP2K",
        "abinit": "ABINIT",
        "aims": "FHI-aims",
        "lammps": "LAMMPS",
        "forcefields": "ML force fields",
    }
    head = HEADER + (
        f'# {names[pid]}: sourced by its jobs (exec_config "{pid}" in the'
        " jobflow-remote project).\n"
    )
    if pid == "forcefields":
        return head + f"export OMP_NUM_THREADS={int(site['FORCEFIELD_THREADS'])}\n"
    key = {
        "vasp": "VASP",
        "qe": "QE",
        "cp2k": "CP2K",
        "abinit": "ABINIT",
        "aims": "AIMS",
        "lammps": "LAMMPS",
    }[pid]
    bindir = site[f"{key}_BIN"]
    if not bindir:
        return head + (
            f'echo "mpp: {names[pid]} is not installed on this site ({key}_BIN is empty'
            ' in site/site.conf)" >&2\nreturn 3 2>/dev/null || exit 3\n'
        )
    lines = [head]
    if site[f"{key}_SETUP"]:
        lines.append(f"source {_q(site[f'{key}_SETUP'])}\n")
    if site[f"{key}_MODULES"]:
        lines.append(f"module load {site[f'{key}_MODULES']}\n")
    lines.append(f'export PATH={_q(bindir)}:"$PATH"\n')
    if pid == "vasp":
        lines.append(
            'export ATOMATE2_VASP_CMD="$MPP_MPI vasp_std"\n'
            'export ATOMATE2_VASP_GAMMA_CMD="$MPP_MPI vasp_gam"\n'
            'export ATOMATE2_VASP_NCL_CMD="$MPP_MPI vasp_ncl"\n'
        )
    elif pid == "qe":
        lines.append(
            f'export QE_BIN_DIR={_q(bindir)}\nexport QE_MPI_COMMAND="$MPP_MPI"\n'
        )
    elif pid == "cp2k":
        lines.append(f'export ATOMATE2_CP2K_CMD="$MPP_MPI {site["CP2K_EXE"]}"\n')
    elif pid == "abinit":
        lines.append(
            'export ATOMATE2_ABINIT_CMD="abinit"\n'
            'export ATOMATE2_ABINIT_MPIRUN_CMD="$MPP_MPI"\n'
        )
    elif pid == "aims":
        lines.append(
            f'export ATOMATE2_AIMS_CMD="$MPP_MPI {site["AIMS_EXE"]} > aims.out"\n'
        )
    elif pid == "lammps":
        lines.append(
            f'export ATOMATE2_LAMMPS_CMD="{site["LAMMPS_EXE"]}"\n'
            'export ATOMATE2_LAMMPS_MPICMD="$MPP_MPI"\n'
        )
    return "".join(lines)


def runner_env(site: dict) -> str:
    lines = [
        HEADER,
        (
            "# The jobflow-remote Runner's environment (mpplatform-runner.service"
            " sources it).\n"
        ),
        f"source {_q(site['MPP_ETC'] + '/mpp-env.sh')}\n",
        "export JFREMOTE_PROJECT=mp_prod\n",
        f"export JFREMOTE_PROJECTS_FOLDER={_q(site['MPP_ETC'] + '/jfremote')}\n",
        f"export SBATCH_PARTITION={_q(site['SLURM_PARTITION'])}\n",
    ]
    if site["SLURM_ACCOUNT"]:
        lines.append(f"export SBATCH_ACCOUNT={_q(site['SLURM_ACCOUNT'])}\n")
    if site["SLURM_QOS"]:
        lines.append(f"export SBATCH_QOS={_q(site['SLURM_QOS'])}\n")
    return "".join(lines)


def pmgrc(site: dict) -> str:
    d = site["MPP_DATA"]
    return HEADER + (
        "# pymatgen data directories (PMG_CONFIG_FILE). Filled by"
        " scripts/setup/prepare_data.py.\nPMG_VASP_PSP_DIR:"
        f" {d}/vasp/potcars\nPMG_CP2K_DATA_DIR: {d}/cp2k/pmg\nAIMS_SPECIES_DIR:"
        f" {d}/aims/species_defaults\n"
    )


NGINX = """# Generated by scripts/setup/configure.py -- the platform's nginx site (HTTPS reverse proxy).
# Installed by the setup scripts as /etc/nginx/sites-available/mpplatform.
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 80 default_server;
    server_name _;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl default_server;
    http2 on;
    server_name _;

    ssl_certificate     @SSL_CERT@;
    ssl_certificate_key @SSL_KEY@;
    ssl_protocols TLSv1.2 TLSv1.3;
    add_header Strict-Transport-Security "max-age=31536000" always;

    client_max_body_size 32m;
    proxy_read_timeout 180s;

    # Dash sends large JSON callback responses and JavaScript bundles: compress them.
    gzip on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_proxied any;
    gzip_vary on;
    gzip_types application/json application/javascript text/javascript text/css text/plain image/svg+xml;

    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    # Dash component bundles and assets carry a version/fingerprint in their URL: browsers may keep them.
    location ~ ^/(_dash-component-suites|assets)/ {
        proxy_pass http://127.0.0.1:8050;
        proxy_hide_header Cache-Control;
        add_header Cache-Control "public, max-age=604800" always;
        add_header Strict-Transport-Security "max-age=31536000" always;   # add_header here drops the server's
    }

    location / {
        proxy_pass http://127.0.0.1:8050;
    }

    location /ws/ {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_read_timeout 1h;
    }
}
"""


def nginx_conf(site: dict) -> str:
    text = NGINX
    # Ubuntu 22.04/24.04 nginx: "http2 on" is not known yet
    if _nginx_version() < (
        1,
        25,
        1,
    ):
        text = text.replace(
            "listen 443 ssl default_server;\n    http2 on;",
            "listen 443 ssl http2 default_server;",
        )
    return render(
        text,
        {
            "SSL_CERT": site.get("SSL_CERT") or "/etc/ssl/certs/mpplatform.pem",
            "SSL_KEY": site.get("SSL_KEY") or "/etc/ssl/private/mpplatform.key",
        },
    )


def _nginx_version() -> tuple:
    try:
        out = subprocess.run(
            ["nginx", "-v"], capture_output=True, text=True, timeout=5
        ).stderr
        m = re.search(r"nginx/(\d+)\.(\d+)\.(\d+)", out)
        return tuple(int(x) for x in m.groups()) if m else (1, 24, 0)
    except (OSError, subprocess.SubprocessError):
        return (1, 24, 0)


def project_yaml(site: dict, password: str) -> str:
    text = (DEPLOY / "jfremote" / "mp_prod.yaml").read_text()
    values = dict(site)
    values["MONGO_PASSWORD"] = password.replace("\\", "\\\\").replace('"', '\\"')
    return render(text, values)


def outputs(site: dict, password: str | None) -> dict[Path, tuple[str, int]]:
    etc = Path(site["MPP_ETC"])
    files: dict[Path, tuple[str, int]] = {
        etc / "mpp-env.sh": (mpp_env(site), 0o644),
        etc / "runner.env": (runner_env(site), 0o644),
        etc / "pmgrc.yaml": (pmgrc(site), 0o644),
        etc / "atomate2.yaml": ((DEPLOY / "atomate2.yaml").read_text(), 0o644),
        etc / "nginx-mpplatform.conf": (nginx_conf(site), 0o644),
    }
    for pid in PROGRAMS:
        files[etc / "programs" / f"{pid}.sh"] = (program_env(site, pid), 0o644)
    for unit in ("backend", "frontend", "ws", "runner"):
        src = DEPLOY / "systemd" / f"mpplatform-{unit}.service"
        files[etc / "systemd" / src.name] = (render(src.read_text(), site), 0o644)
    if password is not None:
        files[etc / "jfremote" / "mp_prod.yaml"] = (project_yaml(site, password), 0o600)
    return files


def program_report(site: dict) -> list[tuple[str, str, str]]:
    rows = []
    for pid, exes in EXECUTABLES.items():
        key = {
            "vasp": "VASP",
            "qe": "QE",
            "cp2k": "CP2K",
            "abinit": "ABINIT",
            "aims": "AIMS",
            "lammps": "LAMMPS",
        }[pid]
        bindir = site[f"{key}_BIN"]
        if not bindir:
            rows.append((pid, "off", f"{key}_BIN empty"))
            continue
        missing = [
            e
            for e in (_expand(x, site) for x in exes)
            if not os.access(Path(bindir) / e, os.X_OK)
        ]
        rows.append(
            (
                pid,
                "MISSING" if missing else "ok",
                f"{bindir}" + (f" (no {', '.join(missing)})" if missing else ""),
            )
        )
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--site",
        default=str(APP_DIR / "site" / "site.conf"),
        help="site file (default: site/site.conf)",
    )
    ap.add_argument(
        "--env", default=None, help=".env to update (default: <MPP_APP>/.env)"
    )
    ap.add_argument(
        "--check", action="store_true", help="show what would change, write nothing"
    )
    ap.add_argument("--no-env", action="store_true", help="do not touch .env")
    args = ap.parse_args(argv)

    site_path = Path(args.site)
    if not site_path.exists():
        print(
            f"{site_path} does not exist. Start from deploy/site.conf.example, or run a"
            " setup script (scripts/setup/setup_single_node.sh, setup_cluster.sh),"
            " which writes it.",
            file=sys.stderr,
        )
        return 2
    site = read_site(site_path)
    problems = validate(site)
    fatal = [p for p in problems if not p.startswith("MPI_LAUNCHER")]
    for p in problems:
        print(("ERROR: " if p in fatal else "WARNING: ") + p, file=sys.stderr)
    if fatal:
        return 2

    env_path = Path(args.env) if args.env else Path(site["MPP_APP"]) / ".env"
    if not env_path.exists() and (Path(site["MPP_APP"]) / ".env.example").exists():
        env_lines = read_env(Path(site["MPP_APP"]) / ".env.example")
    else:
        env_lines = read_env(env_path)
    env = env_dict(env_lines)
    password = mongo_password(env)
    if password is None:
        print(
            "WARNING: no MongoDB password (MONGODB_URI in .env or MPP_MONGO_PASSWORD):"
            " the jobflow-remote project file is not written.",
            file=sys.stderr,
        )

    files = outputs(site, password)
    changed = []
    for path, (text, mode) in files.items():
        old = path.read_text() if path.exists() else None
        if old != text:
            changed.append(path)
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(text)
            tmp.chmod(mode)
            tmp.replace(path)

    new_env = (
        apply_env(env_lines, env_updates(site, env, password))
        if not args.no_env
        else env_lines
    )
    env_changed = not args.no_env and new_env != read_env(env_path)
    if env_changed and not args.check:
        if env_path.exists():
            stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(env_path, env_path.with_name(f".env.bak-{stamp}"))
            env_path.with_name(f".env.bak-{stamp}").chmod(0o600)
        env_path.write_text("\n".join(new_env).rstrip("\n") + "\n")
        env_path.chmod(0o600)

    if not args.check:
        for d in (
            f"{site['MPP_JOBS']}/single",
            f"{site['MPP_JOBS']}/multi",
            f"{site['MPP_VAR']}/pylab",
            f"{site['MPP_VAR']}/jfremote/mp_prod",
            site["MPP_DATA"],
        ):
            Path(d).mkdir(parents=True, exist_ok=True)

    verb = "would change" if args.check else "written"
    print(f"site: {site_path}  mode: {site['MPP_MODE']}  generated: {site['MPP_ETC']}")
    for path in files:
        mark = "*" if path in changed else " "
        print(
            f"  {mark}"
            f" {path.relative_to(site['MPP_ETC']) if str(path).startswith(site['MPP_ETC']) else path}"
        )
    print(f"  {'*' if env_changed else ' '} {env_path}")
    print(f"(* = {verb})")
    print("programs:")
    for pid, state, detail in program_report(site):
        print(f"  {pid:<8} {state:<8} {detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
