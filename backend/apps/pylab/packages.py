"""Package Manager of the Python Lab: one Python environment per project, packages only
from the private PyPI.

The notebook kernels of the Python Lab otherwise run on the backend's own Python, which
must never change. A project gets its own environment instead:

* a venv in ``<PYLAB_ROOT>/envs/<owner>/<project>/default``, outside the project folder
  (so the Files card, the project size limit and the export do not see it), made from
  ``PYLAB["BASE_PYTHON"]`` (default: the backend's Python);
* ``requirements.in`` and ``requirements.lock`` (exact pins with sha256) in the project
  folder, next to its data;
* a kernelspec ``pylab-<hash>`` that starts the venv's Python through the same
  launcher.py, with the same memory, file-size and thread limits as the default kernel.
  Notebooks of the project switch to it (and back when the environment is deleted); open
  notebooks reconnect by themselves.

The environment code is the JupyterLab Package Manager's
(jupyter/lab-extension/mpp_jupyterlab/envs.py): pip runs from an argument list, only
against ``MPP_INDEX_URL`` (``--index-url``, configuration files ignored), names and
versions must be on the index, hashed lock, ``pip check``, size quota, one operation at
a time, progress. pip starts from the same stripped environment as the kernels, without
the backend's secrets. Every operation is recorded in the audit log
(``pylab.package.<op>``).
"""

from __future__ import annotations

import hashlib
import sys
import threading
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from rest_framework.exceptions import APIException, ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.pylab import notebook_service as svc
from backend.engines.jupyter.server import KERNEL_NAME, stripped_environ


class IndexUnavailable(APIException):
    status_code = 503
    default_code = "index_unavailable"
    default_detail = "The private package index is not available."


class EnvironmentBusy(APIException):
    status_code = 409
    default_code = "busy"
    default_detail = "Another operation is running on this environment."


def _lab_extension():
    """mpp_jupyterlab's environment and index modules (installed, or from the
    checkout's jupyter/lab-extension)."""
    path = str(Path(settings.ROOT_DIR) / "jupyter" / "lab-extension")
    if path not in sys.path:
        sys.path.append(path)  # after site-packages: an installed copy wins
    from mpp_jupyterlab import envs, package_index

    return envs, package_index


def _cfg() -> dict:
    return settings.PYLAB


def index_url() -> str:
    return (settings.LAB.get("INDEX_URL") or "").strip()


_indexes: dict = {}
_indexes_lock = threading.Lock()


def _index():
    url = index_url()
    if not url:
        raise IndexUnavailable(
            "No private package index is configured (MPP_INDEX_URL in .env)."
        )
    _, package_index = _lab_extension()
    with _indexes_lock:
        if url not in _indexes:
            _indexes[url] = package_index.PackageIndex(url)
        return _indexes[url]


def kernel_name(project_rel: str) -> str:
    return "pylab-" + hashlib.sha256(project_rel.encode()).hexdigest()[:16]


@lru_cache(maxsize=1)
def _env_class():
    envs, _ = _lab_extension()

    class PylabProjectEnv(envs.ProjectEnv):
        """ProjectEnv whose kernel is a Python Lab kernelspec (launcher.py and its
        limits)."""

        engine = None
        project_rel = ""
        display_name = ""

        def _register_kernel(self, log) -> None:
            self.engine.write_kernelspec(
                self.kernel_name, str(self.python), self.display_name
            )
            log.write(f"registered kernel {self.kernel_name} ({self.display_name})\n")

        def _unregister_kernel(self, log) -> None:
            self.engine.remove_kernelspec(self.kernel_name)
            log.write(f"removed kernel {self.kernel_name}\n")

        def _run(self, op_id: str, op: str, reqs) -> None:
            # Notebooks of the project change kernel when the environment appears or
            # goes away; they reconnect by themselves. Before a delete the kernels must
            # be gone: their Python runs from the venv (and Windows does not delete
            # files that are in use).
            if op == "delete":
                self.engine.stop_sessions_under(self.project_rel)
            super()._run(op_id, op, reqs)
            if op == "create":
                self.engine.stop_sessions_under(self.project_rel)

    return PylabProjectEnv


def _environment_for(doc: dict, actor_id: str | None = None):
    _, package_index = _lab_extension()
    owner, project = doc["owner_id"], doc["project"]
    rel = svc.project_rel(owner, project)
    root = Path(_cfg()["ROOT"])
    environ = stripped_environ()
    environ.update(
        {
            "HOME": str(root / "envs" / ".home"),
            "PIP_CACHE_DIR": str(root / "envs" / ".pip-cache"),
            "PYTHONIOENCODING": "utf-8",
        }
    )

    def audit(action: str, details: dict) -> None:
        AuditLog().record(
            f"pylab.{action}",
            actor_id=actor_id,
            target_type="pylab_project",
            target_id=rel,
            details={**details, "project": project},
        )

    index = (
        _index()
        if index_url()
        else package_index.PackageIndex("http://127.0.0.1/simple/")
    )
    env = _env_class()(
        svc.project_dir(owner, project),
        index,
        base_python=_cfg()["BASE_PYTHON"] or sys.executable,
        max_env_mb=_cfg()["MAX_ENV_MB"],
        timeout=_cfg()["PACKAGE_TIMEOUT_SECONDS"],
        audit=audit,
        env_dir=root / "envs" / rel,
        environ=environ,
    )
    env.engine = svc._engine()
    env.project_rel = rel
    env.kernel_name = kernel_name(rel)
    env.display_name = f"Python 3 ({project})"
    return env


def kernel_for(doc: dict) -> str:
    """The kernel a notebook runs on: its project's environment when there is one,
    else the default kernel."""
    env = _environment_for(doc)
    if not env.exists():
        return KERNEL_NAME
    # e.g. the Jupyter folder was reset
    if not env.engine.has_kernelspec(env.kernel_name):
        env.engine.write_kernelspec(env.kernel_name, str(env.python), env.display_name)
    return env.kernel_name


def _guard(fn, *args):
    envs, package_index = _lab_extension()
    try:
        return fn(*args)
    except envs.EnvBusy as exc:
        raise EnvironmentBusy(str(exc)) from None
    except envs.EnvError as exc:
        raise ValidationError({"detail": [str(exc)]}) from None
    except package_index.IndexError_ as exc:
        raise IndexUnavailable(str(exc)) from None
    except KeyError:
        raise ValidationError(
            {"detail": ["Not on the private package index."]}
        ) from None


# --- API ------------------------------------------------------------------------------


def status(user, notebook_id: str) -> dict:
    doc = svc.get_owned(user, notebook_id)
    env = _environment_for(doc, user.id)
    state = env.status()
    installed = _guard(env.installed) if state["exists"] and not state["busy"] else []
    return {
        "project": doc["project"],
        "index_configured": bool(index_url()),
        "index_url": index_url(),
        "environment": {**state, "kernel_active": state["exists"]},
        "installed": installed,
    }


def start(user, notebook_id: str, data: dict) -> dict:
    doc = svc.get_owned(user, notebook_id)
    op = str(data.get("op") or "")
    if op not in ("create", "install", "remove", "sync", "check", "delete"):
        raise ValidationError({"op": ["Unknown operation."]})
    if op in ("create", "install", "sync") and not index_url():
        _index()  # raises: not configured
    packages = data.get("packages") or []
    if not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages):
        raise ValidationError({"packages": ["Expected a list of {name, version}."]})
    env = _environment_for(doc, user.id)
    return {"op_id": _guard(env.start, op, packages[:50])}


def operation(user, notebook_id: str, op_id: str) -> dict:
    doc = svc.get_owned(user, notebook_id)
    return _guard(_environment_for(doc, user.id).op_status, op_id)


def search(query: str, offset: int, limit: int) -> dict:
    return _guard(
        _index().browse, (query or "")[:100], max(0, offset), min(max(limit, 1), 100)
    )


def versions(name: str) -> dict:
    from packaging.tags import sys_tags

    index = _index()
    python = ".".join(map(str, sys.version_info[:3]))
    found = _guard(index.versions, name, python, sys_tags())
    project = _guard(index.project, name)
    return {
        "name": project["name"],
        "summary": project.get("summary"),
        "versions": found,
    }
