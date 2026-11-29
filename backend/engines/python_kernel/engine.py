"""Python Lab kernels on the backend host (no Django imports).

Each notebook gets one kernel process (``kernel.py``) that keeps its variables between cells.
The backend runs several gunicorn workers, so kernels are not children held in one worker's
memory: every kernel listens on 127.0.0.1 and is recorded in ``<root>/kernels/<key>.json``
(port, pid, token), and any worker can reach it.

Isolation is limited and deliberate (the Python Lab is for experts and administrators):

* the kernel gets a stripped environment (no database URIs, secrets or tokens of the backend)
  and starts with ``python -I`` (no PYTHONPATH, no user site, script directory only);
* its working directory is the notebook's project folder;
* each cell has a time limit; on timeout the kernel is killed and the next cell starts a new one;
* on Linux the kernel's address space and file sizes are limited (``setrlimit``);
* it exits on its own after ``idle_seconds`` without requests.

It still runs as the backend's operating-system user, so it is not a security sandbox.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

ENGINE_ID = "python_kernel"
KERNEL_SCRIPT = Path(__file__).with_name("kernel.py")
KEY = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PACKAGES = ("numpy", "pandas", "matplotlib", "scipy", "pymatgen", "ase")
# Environment variables passed to kernels; everything else (secrets included) is dropped.
PASS_ENV = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL",
            "TZ", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


class KernelError(RuntimeError):
    """The kernel could not be started or reached."""


@dataclass(frozen=True)
class KernelLimits:
    cell_timeout_seconds: float = 45.0
    memory_mb: int = 4096
    file_mb: int = 512
    idle_seconds: float = 1800.0
    cpus: int = 2


class PythonKernelEngine:
    engine_id = ENGINE_ID

    def __init__(self, root: Path | str, limits: KernelLimits | None = None, python: str | None = None):
        self.root = Path(root)
        self.limits = limits or KernelLimits()
        self.python = python or sys.executable
        self.kernels = self.root / "kernels"

    # --- engine contract ------------------------------------------------------------
    def health(self) -> dict:
        try:
            self.kernels.mkdir(parents=True, exist_ok=True)
            return {"available": True, "python": self.python_version()}
        except Exception as exc:  # noqa: BLE001 - health never raises
            return {"available": False, "reason": str(exc)[:200]}

    def python_version(self) -> str:
        return ".".join(map(str, sys.version_info[:3])) if self.python == sys.executable else "?"

    def environment(self) -> dict:
        """What the kernels run with (the backend's interpreter and packages)."""
        versions = {}
        for name in PACKAGES:
            with contextlib.suppress(metadata.PackageNotFoundError):
                versions[name] = metadata.version(name)
        return {"python": self.python_version(), "packages": versions,
                "memory_mb": self.limits.memory_mb, "cpus": self.limits.cpus,
                "cell_timeout_seconds": self.limits.cell_timeout_seconds,
                "idle_minutes": round(self.limits.idle_seconds / 60),
                "memory_limit_enforced": hasattr(os, "getuid")}

    # --- kernels ----------------------------------------------------------------------
    def execute(self, key: str, cwd: Path | str, code: str) -> dict:
        """Run ``code`` in the kernel of ``key`` (started in ``cwd`` when needed)."""
        info = self._ensure(key, Path(cwd))
        try:
            reply = self._request(info, {"op": "execute", "code": code}, timeout=self.limits.cell_timeout_seconds)
        except socket.timeout:
            self.stop(key, force=True)
            limit = f"{self.limits.cell_timeout_seconds:g}"
            return {"status": "timeout", "execution_count": None, "restarted": True, "outputs": [{
                "type": "error", "ename": "TimeoutError",
                "evalue": f"The cell ran longer than {limit} s, so the kernel was stopped. Variables were lost; "
                          "run the notebook again from the top.", "traceback": ""}]}
        except (OSError, ValueError) as exc:          # the kernel died (e.g. out of memory)
            self.stop(key, force=True)
            return {"status": "error", "execution_count": None, "restarted": True, "outputs": [{
                "type": "error", "ename": "KernelDied",
                "evalue": f"The kernel stopped unexpectedly ({exc.__class__.__name__}); it restarts with the "
                          "next cell. Variables were lost.", "traceback": ""}]}
        return reply

    def status(self, key: str) -> dict:
        info = self._read(key)
        if info is None:
            return {"state": "stopped"}
        try:
            return {"state": "ready", **self._request(info, {"op": "info"}, timeout=5)}
        except (OSError, ValueError):
            return {"state": "busy"} if _alive(info["pid"]) else {"state": "stopped"}

    def stop(self, key: str, *, force: bool = False) -> bool:
        info = self._read(key)
        if info is None:
            return False
        if not force:
            with contextlib.suppress(OSError, ValueError):
                self._request(info, {"op": "shutdown"}, timeout=3)
        if _alive(info["pid"]):
            with contextlib.suppress(OSError):
                os.kill(info["pid"], signal.SIGTERM)
        for path in (self._info_path(key), self._token_path(key)):
            with contextlib.suppress(OSError):
                path.unlink()
        return True

    # --- internals ----------------------------------------------------------------------
    def _info_path(self, key: str) -> Path:
        if not KEY.match(key):
            raise KernelError("Invalid kernel key.")
        return self.kernels / f"{key}.json"

    def _token_path(self, key: str) -> Path:
        return self.kernels / f"{key}.token"

    def _read(self, key: str) -> dict | None:
        try:
            info = json.loads(self._info_path(key).read_text(encoding="utf-8"))
            info["token"] = self._token_path(key).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            return None
        if not _alive(info.get("pid")):
            self.stop(key, force=True)
            return None
        return info

    def _ensure(self, key: str, cwd: Path) -> dict:
        info = self._read(key)
        if info is not None:
            return info
        lock = self.kernels / f"{key}.lock"
        self.kernels.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + 20
        while True:                                   # one starter per key across all workers
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                break
            except FileExistsError:
                if time.time() - _mtime(lock) > 30:   # stale lock of a crashed starter
                    with contextlib.suppress(OSError):
                        lock.unlink()
                    continue
                if time.monotonic() > deadline:
                    raise KernelError("Another request is starting this kernel; try again.") from None
                time.sleep(0.1)
                info = self._read(key)
                if info is not None:
                    return info
        try:
            info = self._read(key)
            return info if info is not None else self._start(key, cwd)
        finally:
            with contextlib.suppress(OSError):
                lock.unlink()

    def _start(self, key: str, cwd: Path) -> dict:
        cwd.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(24)
        token_path = self._token_path(key)
        token_path.write_text(token, encoding="utf-8")
        with contextlib.suppress(OSError):
            os.chmod(token_path, 0o600)
        env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
        env.update({"PYLAB_KERNEL_TOKEN": token, "PYLAB_IDLE_SECONDS": str(self.limits.idle_seconds),
                    "PYLAB_MEMORY_BYTES": str(self.limits.memory_mb * 1024 * 1024),
                    "PYLAB_FILE_BYTES": str(self.limits.file_mb * 1024 * 1024),
                    "MPLBACKEND": "Agg", "MPLCONFIGDIR": str(self.root / "mplconfig"),
                    "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1",
                    "HOME": str(cwd), "USERPROFILE": str(cwd),
                    "OMP_NUM_THREADS": str(self.limits.cpus), "OPENBLAS_NUM_THREADS": str(self.limits.cpus),
                    "MKL_NUM_THREADS": str(self.limits.cpus)})
        info_path = self._info_path(key)
        with contextlib.suppress(OSError):
            info_path.unlink()
        log = open(self.kernels / f"{key}.log", "ab")  # noqa: SIM115 - handed to the child
        kwargs: dict = {"cwd": str(cwd), "env": env, "stdin": subprocess.DEVNULL, "stdout": log, "stderr": log}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        else:
            kwargs["start_new_session"] = True        # survives a gunicorn worker restart
        try:
            proc = subprocess.Popen([self.python, "-I", str(KERNEL_SCRIPT), str(info_path)], **kwargs)
        finally:
            log.close()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise KernelError(f"The kernel exited while starting (code {proc.returncode}); see {key}.log.")
            info = self._read(key)
            if info is not None:
                return info
            time.sleep(0.05)
        with contextlib.suppress(OSError):
            proc.kill()
        raise KernelError("The kernel did not start in time.")

    @staticmethod
    def _request(info: dict, payload: dict, *, timeout: float) -> dict:
        with socket.create_connection(("127.0.0.1", int(info["port"])), timeout=5) as conn:
            conn.settimeout(timeout)
            conn.sendall(json.dumps({**payload, "token": info["token"]}).encode() + b"\n")
            raw = b""
            while not raw.endswith(b"\n"):
                chunk = conn.recv(1 << 20)
                if not chunk:
                    break
                raw += chunk
        reply = json.loads(raw)
        if reply.get("error"):
            raise ValueError(reply["error"])
        return reply


def _alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except ImportError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    except Exception:  # noqa: BLE001 - process vanished between the calls
        return False


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()
