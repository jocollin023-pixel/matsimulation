"""Project Python environments for the JupyterLab Package Manager (runs as the user; no privileges).

Each project may have one environment, ``<project>/envs/default`` (a venv from the common base Python), with:

* a Jupyter kernel ``mpp-<project>`` registered in the user's kernel directory, so notebooks can use it;
* ``requirements.in`` (the packages the user chose) and ``requirements.lock`` (every installed package pinned with
  the sha256 of each file on the private index), so the environment can be rebuilt exactly (``sync``).

pip always runs from an argument list (never a shell), against the private index only: ``--index-url`` is the
private index, user/site pip configuration is ignored (``PIP_CONFIG_FILE`` = devnull) and ``PIP_INDEX_URL`` /
``PIP_EXTRA_INDEX_URL`` / ``PIP_FIND_LINKS`` are removed, so a package missing from the private index can never be
fetched from public PyPI by name (dependency confusion). Names and versions must exist in the index feed.
Each environment also gets ``pip.conf`` (``pip.ini`` on Windows) naming the private index, so ``pip install``
or ``%pip install`` with the environment's kernel uses the same index.

Operations run in the background (one at a time per environment: an ``mkdir`` lock, which works on NFS), log to
``envs/.mpp/ops/<id>.log`` and are polled by the UI.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .package_index import PackageIndex, normalize, pip_config_text, pip_settings

ENV_NAME = "default"
OPS = ("create", "install", "remove", "sync", "check", "delete")
STALE_LOCK_SECONDS = 2 * 3600


class EnvError(RuntimeError):
    """A user-facing problem with an environment operation."""


class EnvBusy(EnvError):
    pass


def _bin(env: Path, name: str) -> Path:
    return env / ("Scripts" if os.name == "nt" else "bin") / (name + (".exe" if os.name == "nt" else ""))


class ProjectEnv:
    def __init__(self, project: Path, index: PackageIndex, *, base_python: str = sys.executable,
                 max_env_mb: int = 4096, timeout: int = 1200, kernel_dir: Optional[Path] = None,
                 audit: Optional[Callable[[str, dict], None]] = None):
        self.project = project
        self.env = project / "envs" / ENV_NAME
        self.index = index
        self.base_python = base_python
        self.max_env_mb = max_env_mb
        self.timeout = timeout
        self.kernel_dir = kernel_dir                  # None: ipykernel's default (~/.local/share/jupyter/kernels)
        self.audit = audit or (lambda action, details: None)
        self.state = project / "envs" / ".mpp"        # operation logs survive deleting the environment
        self.kernel_name = "mpp-" + project.name

    # --- status ---------------------------------------------------------------------------------------
    @property
    def python(self) -> Path:
        return _bin(self.env, "python")

    def exists(self) -> bool:
        return self.python.is_file()

    def status(self) -> Dict:
        out = {"exists": self.exists(), "kernel": self.kernel_name, "busy": self._lock_info(),
               "requirements": self._read_lines(self.project / "requirements.in"),
               "size_mb": round(_size(self.env) / 1024 / 1024, 1) if self.env.exists() else 0,
               "max_env_mb": self.max_env_mb}
        if out["exists"]:
            out["python"] = self._python_version()
        return out

    def installed(self) -> List[Dict]:
        if not self.exists():
            return []
        res = self._pip(["list", "--format=json", "--disable-pip-version-check"], timeout=120)
        if res.returncode != 0:
            raise EnvError(f"pip list failed: {res.stderr.strip()[-300:]}")
        return json.loads(res.stdout or "[]")

    def _python_version(self) -> str:
        res = subprocess.run([str(self.python), "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                             capture_output=True, text=True, timeout=60)
        return res.stdout.strip()

    # --- operations ----------------------------------------------------------------------------------------
    def start(self, op: str, packages: Optional[List[Dict]] = None) -> str:
        """Validate, take the lock and run ``op`` in a background thread; returns the operation id."""
        if op not in OPS:
            raise EnvError(f"Unknown operation {op!r}.")
        if op != "create" and not self.exists():
            raise EnvError("Create the project environment first.")
        if op == "create" and self.exists():
            raise EnvError("The environment already exists.")
        reqs = self._validate(op, packages or [])
        if op == "install":
            self._check_space()
        op_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self._acquire(op_id, op)
        self._write_op(op_id, {"id": op_id, "op": op, "packages": reqs, "state": "running",
                               "started": time.time()})
        thread = threading.Thread(target=self._run, args=(op_id, op, reqs), daemon=True)
        thread.start()
        return op_id

    def run_sync(self, op: str, packages: Optional[List[Dict]] = None) -> Dict:
        """Run an operation in the calling thread (tests and scripts)."""
        op_id = self.start(op, packages)
        while self.op_status(op_id)["state"] == "running":
            time.sleep(0.2)
        return self.op_status(op_id)

    def op_status(self, op_id: str) -> Dict:
        if not op_id.replace("-", "").isalnum():
            raise EnvError("Unknown operation.")
        path = self.state / "ops" / f"{op_id}.json"
        if not path.is_file():
            raise EnvError("Unknown operation.")
        data = json.loads(path.read_text(encoding="utf-8"))
        log = self.state / "ops" / f"{op_id}.log"
        data["log"] = log.read_text(encoding="utf-8", errors="replace")[-20000:] if log.is_file() else ""
        return data

    def _validate(self, op: str, packages: List[Dict]) -> List[str]:
        if op in ("install", "remove") and not packages:
            raise EnvError("Choose at least one package.")
        reqs = []
        for item in packages[:50]:
            name, version = str(item.get("name") or ""), str(item.get("version") or "")
            if op == "install":                       # only names and versions present on the index
                try:
                    reqs.append(self.index.check_requirement(name, version))
                except (KeyError, ValueError):
                    raise EnvError(f"{name} {version} is not on the package index.") from None
            elif op == "remove":                      # any installed distribution, by plain name
                if not name or not all(c.isalnum() or c in "._-" for c in name):
                    raise EnvError(f"Invalid package name {name!r}.")
                reqs.append(name)
        return reqs

    def _check_space(self) -> None:
        size_mb = _size(self.env) / 1024 / 1024
        if size_mb > self.max_env_mb:
            raise EnvError(f"The environment uses {size_mb:.0f} MB, above the limit of {self.max_env_mb} MB.")
        free_mb = shutil.disk_usage(self.project).free / 1024 / 1024
        if free_mb < 500:
            raise EnvError(f"Only {free_mb:.0f} MB free in your storage.")

    def _run(self, op_id: str, op: str, reqs: List[str]) -> None:
        log_path = self.state / "ops" / f"{op_id}.log"
        state = "done"
        message = ""
        try:
            with open(log_path, "a", encoding="utf-8") as log:
                if op == "create":
                    self._step(log, [self.base_python, "-m", "venv", str(self.env)], use_pip_env=False)
                    self._write_pip_config()
                    self._step(log, self._pip_args(["install", "ipykernel"]))
                    self._register_kernel(log)
                elif op == "install":
                    self._step(log, self._pip_args(["install", *reqs]))
                    self._remember(add=reqs)
                elif op == "remove":
                    self._step(log, self._pip_args(["uninstall", "-y", *reqs]))
                    self._remember(remove=reqs)
                elif op == "sync":
                    lock = self.project / "requirements.lock"
                    if not lock.is_file():
                        raise EnvError("No requirements.lock yet.")
                    self._step(log, self._pip_args(["install", "--require-hashes", "--no-deps", "-r", str(lock)]))
                elif op == "check":
                    self._step(log, self._pip_args(["check"]))
                elif op == "delete":
                    self._unregister_kernel(log)
                    shutil.rmtree(self.env)
                    log.write("environment deleted\n")
                if op in ("create", "install", "remove", "sync"):
                    self._write_pip_config()             # also for environments made before this file existed
                    self._write_lock()
                    check = self._pip(["check", "--disable-pip-version-check"], timeout=300)
                    log.write(check.stdout + check.stderr)
                    if check.returncode != 0:
                        message = "pip check reports problems: see the log"
        except EnvError as exc:
            state, message = "failed", str(exc)
        except subprocess.TimeoutExpired:
            state, message = "failed", f"Stopped after {self.timeout} s."
        except Exception as exc:  # noqa: BLE001 - reported to the user, never crashes the server
            state, message = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            data = json.loads((self.state / "ops" / f"{op_id}.json").read_text(encoding="utf-8"))
            data.update({"state": state, "message": message, "finished": time.time()})
            self._write_op(op_id, data)
            self._release()
            self.audit(f"package.{op}", {"project": self.project.name, "packages": reqs, "state": state})

    def _pip_args(self, args: List[str]) -> List[str]:
        out = [str(self.python), "-m", "pip", *args[:1], "--disable-pip-version-check", "--no-input"]
        if args[0] in ("install", "download"):
            for key, value in pip_settings(self.index.index_url).items():
                out += ["--" + key, value]
        return out + args[1:]

    @property
    def pip_config(self) -> Path:
        """pip's site configuration file of the environment: plain ``pip install`` in it uses the private index."""
        return self.env / ("pip.ini" if os.name == "nt" else "pip.conf")

    def _write_pip_config(self) -> None:
        text = pip_config_text(self.index.index_url)
        if not self.pip_config.is_file() or self.pip_config.read_text(encoding="utf-8") != text:
            self.pip_config.write_text(text, encoding="utf-8")

    def _pip_env(self) -> Dict[str, str]:
        env = {k: v for k, v in os.environ.items()
               if k not in ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_FIND_LINKS", "PIP_NO_INDEX",
                            "MPP_PLATFORM_TOKEN", "PYTHONPATH")}
        env.update({"PIP_CONFIG_FILE": os.devnull, "PIP_REQUIRE_VIRTUALENV": "1", "PYTHONNOUSERSITE": "1"})
        return env

    def _step(self, log, argv: List[str], use_pip_env: bool = True) -> None:
        log.write(f"$ {' '.join(argv)}\n")
        log.flush()
        res = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, timeout=self.timeout,
                             env=self._pip_env() if use_pip_env else {**os.environ, "PYTHONNOUSERSITE": "1"},
                             cwd=str(self.project))
        if res.returncode != 0:
            raise EnvError(f"`{' '.join(argv[2:4])}` failed (exit {res.returncode}); see the log.")

    def _pip(self, args: List[str], timeout: int = 600) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.python), "-m", "pip", *args], capture_output=True, text=True,
                              timeout=timeout, env=self._pip_env())

    def _register_kernel(self, log) -> None:
        argv = [str(self.python), "-m", "ipykernel", "install", "--name", self.kernel_name,
                "--display-name", f"Python 3 ({self.project.name})"]
        argv += ["--prefix", str(self.kernel_dir)] if self.kernel_dir else ["--user"]
        self._step(log, argv)

    def _unregister_kernel(self, log) -> None:
        base = (self.kernel_dir / "share" / "jupyter" / "kernels") if self.kernel_dir else \
            Path.home() / ".local" / "share" / "jupyter" / "kernels"
        target = base / self.kernel_name
        if target.is_dir():
            shutil.rmtree(target)
            log.write(f"removed kernel {self.kernel_name}\n")

    # --- requirements and lock ------------------------------------------------------------------------------------
    def _read_lines(self, path: Path) -> List[str]:
        if not path.is_file():
            return []
        return [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]

    def _remember(self, add: List[str] = (), remove: List[str] = ()) -> None:
        path = self.project / "requirements.in"
        current = {normalize(l.split("==")[0]): l for l in self._read_lines(path)}
        for req in add:
            current[normalize(req.split("==")[0])] = req
        for name in remove:
            current.pop(normalize(name), None)
        path.write_text("# Packages chosen in the Package Manager\n" + "\n".join(sorted(current.values())) + "\n",
                        encoding="utf-8")

    def _write_lock(self) -> None:
        lines = ["# Exact environment (sha256 of every file on the private index). Rebuild with Package Manager > Sync."]
        for pkg in sorted(self.installed(), key=lambda p: normalize(p["name"])):
            hashes = self.index.hashes(pkg["name"], pkg["version"])
            pin = f"{pkg['name']}=={pkg['version']}"
            lines.append(pin + "".join(f" --hash=sha256:{h}" for h in hashes) if hashes else
                         f"{pin}  # not on the private index")
        (self.project / "requirements.lock").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # --- lock and bookkeeping ----------------------------------------------------------------------------------
    def _lock_dir(self) -> Path:
        return self.project / "envs" / f".{ENV_NAME}.lock"

    def _lock_info(self) -> Optional[Dict]:
        info = self._lock_dir() / "owner.json"
        try:
            return json.loads(info.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _acquire(self, op_id: str, op: str) -> None:
        lock = self._lock_dir()
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            lock.mkdir()
        except FileExistsError:
            info = self._lock_info() or {}
            if time.time() - float(info.get("started", 0)) < STALE_LOCK_SECONDS:
                raise EnvBusy(f"Another operation ({info.get('op', '?')}) is running in this environment.") from None
            shutil.rmtree(lock, ignore_errors=True)       # stale: the server that held it is gone
            lock.mkdir()
        (lock / "owner.json").write_text(json.dumps({"op_id": op_id, "op": op, "started": time.time(),
                                                     "host": os.uname().nodename if hasattr(os, "uname") else "",
                                                     "pid": os.getpid()}), encoding="utf-8")
        (self.state / "ops").mkdir(parents=True, exist_ok=True)

    def _release(self) -> None:
        shutil.rmtree(self._lock_dir(), ignore_errors=True)

    def _write_op(self, op_id: str, data: Dict) -> None:
        ops = self.state / "ops"
        ops.mkdir(parents=True, exist_ok=True)
        tmp = ops / f"{op_id}.json.tmp"
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, ops / f"{op_id}.json")


def _size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total
