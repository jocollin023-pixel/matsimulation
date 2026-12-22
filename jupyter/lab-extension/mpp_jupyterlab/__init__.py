"""mpp-jupyterlab: the materials platform's JupyterLab 4 extension (frontend plugins +
this server extension).

JupyterLab itself is unchanged; the extension adds branding (MPP Light/Dark themes,
logo), a scientific sidebar, a project launcher, the Package Manager, Materials Studio,
HPC Monitor, Simulation Center and Results Explorer. The server extension
(``/mpp/api/...``) runs as the user inside their single-user server.

Configuration (``jupyter_server_config.py``, or the environment variables in brackets)::

    c.MppLab.projects_root = "~/mpp/projects"           # [MPP_PROJECTS_ROOT]
    c.MppLab.index_url = "http://pypi-host:8080/simple/"  # [MPP_INDEX_URL] private PyPI
                                                          (PEP 503 index)
    c.MppLab.shared_envs_root = "/shared/sw/envs"         # [MPP_SHARED_ENVS]
                                                          admin-managed shared
                                                          environments
    c.MppLab.base_python = "/usr/bin/python3.12"          # [MPP_BASE_PYTHON] same path
                                                          on every node
    c.MppLab.max_env_mb = 4096
    c.MppLab.slurm_bin = "/usr/bin"
    # platform: MPP_PLATFORM_API_URL + MPP_PLATFORM_TOKEN (set by the hub; the token is
    removed from the env)
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from traitlets import Integer, Unicode
from traitlets.config import Configurable

from .audit import AuditLog
from .package_index import PIP_SOURCE_VARS, PackageIndex, pip_environment
from .platform_client import PlatformClient, take_token

__version__ = "0.1.0"


def _jupyter_labextension_paths():
    return [{"src": "labextension", "dest": "mpp-jupyterlab"}]


def _jupyter_server_extension_points():
    return [{"module": "mpp_jupyterlab"}]


class MppLab(Configurable):
    projects_root = Unicode(
        os.environ.get("MPP_PROJECTS_ROOT", "~/mpp/projects"),
        config=True,
        help="Folder of the user's projects (on shared storage)",
    )
    index_url = Unicode(
        os.environ.get("MPP_INDEX_URL", ""),
        config=True,
        help="Private PyPI simple index URL",
    )
    shared_envs_root = Unicode(
        os.environ.get("MPP_SHARED_ENVS", ""),
        config=True,
        help="Folder of admin-managed shared environments",
    )
    base_python = Unicode(
        os.environ.get("MPP_BASE_PYTHON", sys.executable),
        config=True,
        help="Interpreter for new project environments (same path on every node)",
    )
    max_env_mb = Integer(
        4096, config=True, help="Largest project environment allowed (MB)"
    )
    op_timeout = Integer(1200, config=True, help="Longest package operation (s)")
    slurm_bin = Unicode("/usr/bin", config=True, help="Directory of the Slurm commands")
    platform_web_url = Unicode(
        os.environ.get("MPP_PLATFORM_WEB_URL", ""),
        config=True,
        help="The platform's web address, for links back from JupyterLab",
    )


class MppState:
    """Everything the handlers share (one per server)."""

    def __init__(self, cfg: MppLab, server_root: Path):
        self.projects_root = Path(os.path.expanduser(cfg.projects_root)).resolve()
        self.projects_root.mkdir(parents=True, exist_ok=True)
        # where projects are in JupyterLab's file browser; None when outside its root
        try:
            rel = self.projects_root.relative_to(server_root.resolve()).as_posix()
            self.projects_dir_rel = "" if rel == "." else rel
        except ValueError:
            self.projects_dir_rel = None
        self.index = PackageIndex(cfg.index_url or "http://127.0.0.1/simple/")
        self.index_configured = bool(cfg.index_url)
        self.shared_envs_root = (
            Path(cfg.shared_envs_root) if cfg.shared_envs_root else None
        )
        self.base_python = cfg.base_python
        self.max_env_mb = cfg.max_env_mb
        self.op_timeout = cfg.op_timeout
        self.slurm_bin = cfg.slurm_bin
        self.platform_web_url = cfg.platform_web_url
        api_url, token = take_token()
        self.platform = PlatformClient(api_url, token)
        self.audit = AuditLog()
        self._tasks: set[asyncio.Task] = set()  # pending audit flushes

    def audit_event(self, action: str, details: dict) -> None:
        self.audit.record(action, details)
        if self.platform.configured:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    task = loop.create_task(self.audit.flush(self.platform))
                    self._tasks.add(task)  # keep a reference until it is done
                    task.add_done_callback(self._tasks.discard)
            # called from a worker thread: sent with the next event
            except RuntimeError:
                pass


def use_private_index(index_url: str, environ=os.environ) -> None:
    """Point pip at the private index for every process the server starts (terminals,
    kernels)."""
    wanted = pip_environment(index_url, {})
    for key in PIP_SOURCE_VARS:
        environ.pop(key, None)
    environ.update(wanted)


def _load_jupyter_server_extension(server_app):
    from .handlers import setup_handlers

    cfg = MppLab(config=server_app.config)
    state = MppState(cfg, Path(server_app.root_dir))
    if (
        cfg.index_url
        # terminals and kernels inherit this: plain `pip install` / `%pip install` use it
    ):
        use_private_index(cfg.index_url)
    setup_handlers(server_app.web_app, state)
    server_app.log.info(
        "mpp-jupyterlab: projects in %s, index %s, platform %s",
        state.projects_root,
        cfg.index_url or "(not configured)",
        "connected" if state.platform.configured else "off",
    )


load_jupyter_server_extension = _load_jupyter_server_extension
