"""Start JupyterLab with the MPP extension on this machine, using the private PyPI named
in .env.

    .venv-lab\\Scripts\\python scripts\\dev\\start_jupyterlab.py            # Windows
    .venv-lab/bin/python scripts/dev/start_jupyterlab.py                 # Linux
    ... start_jupyterlab.py --port 8889 --projects D:/mpp/projects       # other port /
    projects folder

MPP_INDEX_URL comes from the environment or, if not set there, from .env (for example
the local test server http://127.0.0.1:8765/simple/, served with ``python -m http.server
8765 --bind 127.0.0.1 --directory requirements/virtual-pypi``). The Package Manager,
terminals and ``%pip`` then install only from it. The server configuration is
jupyter/config/jupyter_server_config.py, the same file the cluster sessions use.
Anything after ``--`` is passed to ``jupyter lab``.

The top-bar logo links back to the platform: MPP_PLATFORM_WEB_URL (environment or .env),
else the local Dash frontend at FRONTEND_HOST:FRONTEND_PORT from .env (on the cluster
the hub sets it).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_dotenv(path: Path) -> dict:
    """KEY=VALUE lines of a .env file (comments and blank lines skipped; surrounding
    quotes removed)."""
    values = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


def index_reachable(index_url: str) -> str:
    """'' when the index's packages.json answers, else the problem."""
    try:
        with urllib.request.urlopen(
            index_url.rstrip("/") + "/packages.json", timeout=5
        ) as resp:
            return "" if resp.status == 200 else f"HTTP {resp.status}"
    except Exception as exc:  # noqa: BLE001 - reported, JupyterLab still starts
        return str(getattr(exc, "reason", exc))


def platform_web_url(dotenv: dict, environ=os.environ) -> str:
    """Where the top-bar logo leads: MPP_PLATFORM_WEB_URL, else the local platform
    frontend from .env."""
    explicit = environ.get("MPP_PLATFORM_WEB_URL") or dotenv.get(
        "MPP_PLATFORM_WEB_URL", ""
    )
    if explicit:
        return explicit.rstrip("/")
    host = environ.get("FRONTEND_HOST") or dotenv.get("FRONTEND_HOST") or "127.0.0.1"
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    port = environ.get("FRONTEND_PORT") or dotenv.get("FRONTEND_PORT") or "8050"
    return f"http://{host}:{port}"


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra = argv[argv.index("--") + 1 :] if "--" in argv else []
    argv = argv[: argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=8888)
    ap.add_argument(
        "--projects",
        default=None,
        help="projects folder (default: MPP_PROJECTS_ROOT or ~/mpp/projects)",
    )
    args = ap.parse_args(argv)

    dotenv = read_dotenv(ROOT / ".env")
    index_url = os.environ.get("MPP_INDEX_URL") or dotenv.get("MPP_INDEX_URL", "")
    if not index_url:
        print(
            "MPP_INDEX_URL is not set in .env or the environment: the Package Manager"
            " will not be able to install.",
            file=sys.stderr,
        )
    else:
        problem = index_reachable(index_url)
        state = f"not reachable: {problem}" if problem else "reachable"
        print(f"Private PyPI: {index_url}  ({state})", flush=True)

    projects = Path(
        os.path.expanduser(
            args.projects
            or os.environ.get("MPP_PROJECTS_ROOT")
            or dotenv.get("MPP_PROJECTS_ROOT")
            or "~/mpp/projects"
        )
    ).resolve()
    projects.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "MPP_INDEX_URL": index_url,
        "MPP_PLATFORM_WEB_URL": platform_web_url(dotenv),
    }
    # project environments are made from this Python
    env.setdefault("MPP_BASE_PYTHON", sys.executable)
    command = [
        sys.executable,
        "-m",
        "jupyterlab",
        "--no-browser",
        f"--port={args.port}",
        "--ServerApp.ip=127.0.0.1",
        f"--config={ROOT / 'jupyter' / 'config' / 'jupyter_server_config.py'}",
        f"--ServerApp.root_dir={projects}",
        f"--MppLab.projects_root={projects}",
        f"--MppLab.index_url={index_url}",
        f"--MppLab.base_python={env['MPP_BASE_PYTHON']}",
        *extra,
    ]
    print(f"Projects: {projects}", flush=True)
    print(f"Platform (logo link): {env['MPP_PLATFORM_WEB_URL']}", flush=True)
    return subprocess.call(command, env=env)


if __name__ == "__main__":
    sys.exit(main())
