"""Python Lab notebook engine: a Jupyter Server on the backend host (no Django imports).

The Jupyter Server owns the notebook files (contents API, ``.ipynb`` under
``<root>/projects``) and the IPython kernels (one session, so one kernel, per notebook;
kernelspec ``pylab``). The backend talks to it over its REST API and relays each
kernel's WebSocket channels to the browser (backend/apps/pylab/consumers.py). It is
bound to 127.0.0.1 and protected by a token.

Two ways to run it:

* **managed** (default): the first request starts ``jupyter server`` as a detached
  process and records its url, token, pid and start time in
  ``<root>/jupyter/server.json``; every backend worker finds it there. A lock file makes
  sure only one worker starts it.
* **external**: ``url`` and ``token`` point at a Jupyter Server started elsewhere (e.g.
  a systemd unit using the same configuration; see docs).

Isolation is limited and deliberate (the Python Lab is for experts and administrators):
the server and its kernels get a stripped environment (no database URIs or secrets of
the backend), a private Jupyter configuration under ``<root>/jupyter`` (not
``~/.jupyter``), terminals disabled, and the kernels start through ``launcher.py``,
which limits memory and file sizes on Linux. Kernels still run as the backend's
operating-system user, so this is not a security sandbox.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from urllib.parse import quote

import requests

ENGINE_ID = "jupyter"
KERNEL_NAME = "pylab"
LAUNCHER = Path(__file__).with_name("launcher.py")
PACKAGES = (
    "ipykernel",
    "jupyter_server",
    "numpy",
    "pandas",
    "matplotlib",
    "scipy",
    "pymatgen",
    "ase",
)
# Environment passed to the server and its kernels; everything else (secrets included)
# is dropped.
PASS_ENV = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "TZ",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
)


KERNEL_NAME_RE = re.compile(r"^pylab-[a-z0-9]{6,40}$")  # project environment kernels


def stripped_environ() -> dict:
    """The environment the server, its kernels and the Package Manager's pip start
    from (no backend secrets)."""
    return {k: os.environ[k] for k in PASS_ENV if k in os.environ}


class JupyterError(RuntimeError):
    """The Jupyter Server could not be started or answered with an error."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class KernelLimits:
    memory_mb: int = 4096
    file_mb: int = 512
    idle_seconds: float = 1800.0
    cpus: int = 2


class JupyterEngine:
    engine_id = ENGINE_ID

    def __init__(
        self,
        root: Path | str,
        limits: KernelLimits | None = None,
        *,
        url: str | None = None,
        token: str | None = None,
        python: str | None = None,
    ):
        self.root = Path(root)
        self.limits = limits or KernelLimits()
        self.python = python or sys.executable
        self.external = (url.rstrip("/"), token or "") if url else None
        self.notebook_root = self.root / "projects"
        # private Jupyter config/data/runtime + server.json
        self.home = self.root / "jupyter"

    # --- engine contract --------------------------------------------------------------
    def health(self) -> dict:
        try:
            self._api("GET", "/api/status")
            return {"available": True}
        except Exception as exc:  # noqa: BLE001 - health never raises
            return {"available": False, "reason": str(exc)[:200]}

    def environment(self) -> dict:
        versions = {}
        for name in PACKAGES:
            with contextlib.suppress(metadata.PackageNotFoundError):
                versions[name] = metadata.version(name)
        return {
            "python": ".".join(map(str, sys.version_info[:3])),
            "kernel": f"IPython {_ipython_version()}",
            "packages": versions,
            "memory_mb": self.limits.memory_mb,
            "cpus": self.limits.cpus,
            "idle_minutes": round(self.limits.idle_seconds / 60),
            "memory_limit_enforced": hasattr(os, "getuid"),
        }

    # --- notebooks (contents API; paths are relative to <root>/projects) --------------
    def get_notebook(self, path: str) -> dict:
        return self._api(
            "GET",
            f"/api/contents/{_q(path)}",
            params={"type": "notebook", "content": 1},
        )["content"]

    def save_notebook(self, path: str, notebook: dict) -> dict:
        model = self._api(
            "PUT",
            f"/api/contents/{_q(path)}",
            json={"type": "notebook", "format": "json", "content": notebook},
        )
        return {"path": model["path"], "last_modified": model.get("last_modified")}

    def exists(self, path: str) -> bool:
        try:
            self._api("GET", f"/api/contents/{_q(path)}", params={"content": 0})
            return True
        except JupyterError as exc:
            if exc.status == 404:
                return False
            raise

    def ensure_directory(self, path: str) -> None:
        (self.notebook_root / path).mkdir(parents=True, exist_ok=True)

    def rename(self, old: str, new: str) -> None:
        self._api("PATCH", f"/api/contents/{_q(old)}", json={"path": new})

    def delete(self, path: str) -> None:
        with contextlib.suppress(JupyterError):
            self._api("DELETE", f"/api/contents/{_q(path)}")

    # --- sessions and kernels ---------------------------------------------------------
    def session_for(self, path: str, kernel_name: str = KERNEL_NAME) -> dict:
        """The notebook's session (and kernel), started when missing. A session with
        another kernel (the project's environment was created or deleted meanwhile)
        is replaced."""
        for session in self._api("GET", "/api/sessions"):
            if session.get("path") == path and session.get("kernel"):
                if session["kernel"].get("name") == kernel_name:
                    return session
                self._api("DELETE", f"/api/sessions/{session['id']}")
        return self._api(
            "POST",
            "/api/sessions",
            json={
                "path": path,
                "type": "notebook",
                "name": path,
                "kernel": {"name": kernel_name},
            },
        )

    def stop_sessions_under(self, folder: str) -> int:
        """Stop every session of the notebooks in a project folder (relative to
        <root>/projects)."""
        prefix = folder.rstrip("/") + "/"
        stopped = 0
        with contextlib.suppress(JupyterError, requests.RequestException):
            for session in self._api("GET", "/api/sessions"):
                if str(session.get("path", "")).startswith(prefix):
                    self._api("DELETE", f"/api/sessions/{session['id']}")
                    stopped += 1
        return stopped

    # --- kernelspecs of project environments (backend/apps/pylab/packages.py) ---------
    def write_kernelspec(self, name: str, python: str, display_name: str) -> None:
        """A kernel running ``python`` (a project's venv) through launcher.py, with
        the same limits."""
        if not KERNEL_NAME_RE.match(name):
            raise ValueError(f"Invalid kernel name {name!r}.")
        self._write_spec(name, python, display_name, block_pip=False)

    def remove_kernelspec(self, name: str) -> None:
        if not KERNEL_NAME_RE.match(name):
            raise ValueError(f"Invalid kernel name {name!r}.")
        shutil.rmtree(self.home / "share" / "kernels" / name, ignore_errors=True)

    def has_kernelspec(self, name: str) -> bool:
        return (
            bool(KERNEL_NAME_RE.match(name))
            and (self.home / "share" / "kernels" / name / "kernel.json").is_file()
        )

    def stop_session(self, path: str) -> bool:
        stopped = False
        with contextlib.suppress(JupyterError):
            for session in self._api("GET", "/api/sessions"):
                if session.get("path") == path:
                    self._api("DELETE", f"/api/sessions/{session['id']}")
                    stopped = True
        return stopped

    def kernel_state(self, path: str) -> str:
        with contextlib.suppress(JupyterError, requests.RequestException):
            for session in self._api("GET", "/api/sessions"):
                if session.get("path") == path and session.get("kernel"):
                    return session["kernel"].get("execution_state") or "idle"
        return "stopped"

    def interrupt(self, kernel_id: str) -> None:
        self._api("POST", f"/api/kernels/{kernel_id}/interrupt")

    def restart(self, kernel_id: str) -> None:
        self._api("POST", f"/api/kernels/{kernel_id}/restart", timeout=60)

    def channels(self, kernel_id: str, session_id: str) -> tuple[str, dict]:
        """WebSocket url and headers of a kernel's channels (shell, iopub, stdin,
        control)."""
        url, token = self._server()
        ws = url.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
        return (
            f"{ws}/api/kernels/{kernel_id}/channels?session_id={quote(session_id)}",
            {"Authorization": f"token {token}"},
        )

    # --- the server -------------------------------------------------------------------
    def _api(self, method: str, path: str, *, timeout: float = 30, **kwargs):
        url, token = self._server()
        try:
            resp = requests.request(
                method,
                url + path,
                headers={"Authorization": f"token {token}"},
                timeout=timeout,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise JupyterError(
                f"The notebook server is not reachable ({exc.__class__.__name__})."
            ) from exc
        if resp.status_code >= 400:
            try:
                message = resp.json().get("message") or resp.reason
            except ValueError:
                message = resp.reason
            raise JupyterError(f"Notebook server: {message}", resp.status_code)
        return resp.json() if resp.content else None

    def _server(self) -> tuple[str, str]:
        if self.external:
            return self.external
        info = self._read()
        if info:
            return info["url"], info["token"]
        return self._start_locked()

    def _info_path(self) -> Path:
        return self.home / "server.json"

    def _read(self) -> dict | None:
        try:
            info = json.loads(self._info_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not _alive(info):
            with contextlib.suppress(OSError):
                self._info_path().unlink()
            return None
        return info

    def _start_locked(self) -> tuple[str, str]:
        self.home.mkdir(parents=True, exist_ok=True)
        lock = self.home / "server.lock"
        deadline = time.monotonic() + 90
        while True:  # one starter across all backend workers
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                if time.time() - _mtime(lock) > 90:  # stale lock of a crashed starter
                    with contextlib.suppress(OSError):
                        lock.unlink()
                    continue
                if time.monotonic() > deadline:
                    raise JupyterError(
                        "The notebook server is starting; try again in a moment."
                    ) from None
                time.sleep(0.2)
                info = self._read()
                if info:
                    return info["url"], info["token"]
        try:
            info = self._read() or self._start()
            return info["url"], info["token"]
        finally:
            with contextlib.suppress(OSError):
                lock.unlink()

    def _write_kernelspec(self) -> Path:
        # The default kernel runs on the backend's own Python: pip must not install into
        # it (%pip install would change the platform's environment). Packages go into a
        # project environment (Package Manager).
        self._write_spec(
            KERNEL_NAME, self.python, "Python 3 (Python Lab)", block_pip=True
        )
        return self.home / "share"

    def _write_spec(
        self, name: str, python: str, display_name: str, *, block_pip: bool
    ) -> None:
        spec = self.home / "share" / "kernels" / name
        spec.mkdir(parents=True, exist_ok=True)
        env = {
            "PYLAB_MEMORY_BYTES": str(self.limits.memory_mb * 1024 * 1024),
            "PYLAB_FILE_BYTES": str(self.limits.file_mb * 1024 * 1024),
            "OMP_NUM_THREADS": str(self.limits.cpus),
            "OPENBLAS_NUM_THREADS": str(self.limits.cpus),
            "MKL_NUM_THREADS": str(self.limits.cpus),
        }
        if block_pip:
            env.update({"PIP_NO_INDEX": "1", "PIP_FIND_LINKS": ""})
        tmp = spec / "kernel.json.tmp"
        tmp.write_text(
            json.dumps(
                {
                    "argv": [python, "-I", str(LAUNCHER), "-f", "{connection_file}"],
                    "display_name": display_name,
                    "language": "python",
                    "env": env,
                    "metadata": {"debugger": False},
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        os.replace(tmp, spec / "kernel.json")

    def _start(self) -> dict:
        self.notebook_root.mkdir(parents=True, exist_ok=True)
        share = self._write_kernelspec()
        token = secrets.token_hex(24)
        port = _free_port()
        env = stripped_environ()
        env.update(
            {
                "JUPYTER_CONFIG_DIR": str(self.home / "config"),
                "JUPYTER_DATA_DIR": str(self.home / "data"),
                "JUPYTER_RUNTIME_DIR": str(self.home / "runtime"),
                "JUPYTER_PATH": str(share),
                "JUPYTER_PLATFORM_DIRS": "1",
                "IPYTHONDIR": str(self.home / "ipython"),
                "MPLCONFIGDIR": str(self.home / "mplconfig"),
                "PYTHONIOENCODING": "utf-8",
                "PYTHONDONTWRITEBYTECODE": "1",
                "HOME": str(self.notebook_root),
                "USERPROFILE": str(self.notebook_root),
            }
        )
        idle = int(self.limits.idle_seconds)
        args = [
            self.python,
            "-m",
            "jupyter_server",
            "--no-browser",
            "--ServerApp.ip=127.0.0.1",
            f"--ServerApp.port={port}",
            "--ServerApp.port_retries=0",
            f"--ServerApp.root_dir={self.notebook_root}",
            f"--IdentityProvider.token={token}",
            "--ServerApp.terminals_enabled=False",
            "--ServerApp.allow_remote_access=False",
            "--ServerApp.disable_check_xsrf=True",
            "--ContentsManager.allow_hidden=False",
            f"--MappingKernelManager.default_kernel_name={KERNEL_NAME}",
            "--KernelSpecManager.ensure_native_kernel=False",
            f"--MappingKernelManager.cull_idle_timeout={idle}",
            "--MappingKernelManager.cull_interval=60",
            "--MappingKernelManager.cull_connected=True",
            "--ServerApp.log_level=WARN",
        ]
        if os.name != "nt":  # kernels talk to the server over Unix sockets, not TCP
            args.append("--KernelManager.transport=ipc")
        log = open(self.home / "server.log", "ab")  # noqa: SIM115 - handed to the child
        kwargs: dict = {
            "cwd": str(self.notebook_root),
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": log,
            "stderr": log,
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
            )
        else:
            kwargs["start_new_session"] = (
                True  # survives a restart of the backend workers
            )
        try:
            proc = subprocess.Popen(args, **kwargs)
        finally:
            log.close()
        info = {
            "url": f"http://127.0.0.1:{port}",
            "token": token,
            "pid": proc.pid,
            "created": _create_time(proc.pid),
        }
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise JupyterError(
                    "The notebook server exited while starting (code"
                    f" {proc.returncode}); see {self.home / 'server.log'}."
                )
            with contextlib.suppress(requests.RequestException):
                if requests.get(
                    info["url"] + "/api/status",
                    headers={"Authorization": f"token {token}"},
                    timeout=2,
                ).ok:
                    tmp = self._info_path().with_suffix(".tmp")
                    tmp.write_text(json.dumps(info), encoding="utf-8")
                    with contextlib.suppress(OSError):
                        os.chmod(tmp, 0o600)
                    os.replace(tmp, self._info_path())
                    return info
            time.sleep(0.25)
        with contextlib.suppress(OSError):
            proc.kill()
        raise JupyterError("The notebook server did not start in time.")

    def stop_server(self) -> None:
        """Stop a managed server (tests and maintenance)."""
        info = self._read()
        if info and _alive(info):
            with contextlib.suppress(OSError):
                os.kill(info["pid"], signal.SIGTERM)
        with contextlib.suppress(OSError):
            self._info_path().unlink()


def _q(path: str) -> str:
    return quote(path.strip("/"), safe="/")


def _ipython_version() -> str:
    with contextlib.suppress(metadata.PackageNotFoundError):
        return metadata.version("ipython")
    return "?"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _create_time(pid: int) -> float | None:
    try:
        import psutil

        return psutil.Process(pid).create_time()
    except Exception:  # noqa: BLE001
        return None


def _alive(info: dict) -> bool:
    """Is the recorded process still the one we started (pid and start time, so a
    reused pid is not)?"""
    pid = info.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        import psutil

        proc = psutil.Process(pid)
        if proc.status() == psutil.STATUS_ZOMBIE:
            return False
        created = info.get("created")
        return created is None or abs(proc.create_time() - float(created)) < 1.0
    except ImportError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    except Exception:  # noqa: BLE001
        return False


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()
