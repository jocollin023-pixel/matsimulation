"""Project Python environments for the Python Lab's Package Manager
(backend/apps/pylab/packages.py; no privileges needed).

Each project may have one environment, ``<project>/envs/default`` (a venv from the
common base Python), with:

* a Jupyter kernel ``mpp-<project>`` registered in the user's kernel directory, so
  notebooks can use it;
* ``requirements.in`` (the packages the user chose) and ``requirements.lock`` (every
  installed package pinned with the sha256 of each file on the private index), so the
  environment can be rebuilt exactly (``sync``).

pip always runs from an argument list (never a shell), against the private index only:
``--index-url`` is the private index, user/site pip configuration is ignored
(``PIP_CONFIG_FILE`` = devnull) and ``PIP_INDEX_URL`` / ``PIP_EXTRA_INDEX_URL`` /
``PIP_FIND_LINKS`` are removed, so a package missing from the private index can never be
fetched from public PyPI by name (dependency confusion). Names and versions must exist
in the index feed. Each environment also gets ``pip.conf`` (``pip.ini`` on Windows)
naming the private index, so ``pip install`` or ``%pip install`` with the environment's
kernel uses the same index.

Operations run in the background (one at a time per environment: an ``mkdir`` lock,
which works on NFS), log to ``envs/.mpp/ops/<id>.log`` and are polled by the UI.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from backend.engines.jupyter.package_index import (
    PackageIndex,
    normalize,
    pip_config_text,
    pip_settings,
)

ENV_NAME = "default"
OPS = ("create", "install", "remove", "sync", "check", "delete")
STALE_LOCK_SECONDS = 2 * 3600


PROGRESS_LINE = re.compile(r"^Progress (\d+) of (\d+)\s*$")  # pip --progress-bar raw
LOCK_MARK = "--- writing requirements.lock"
CHECK_MARK = "--- pip check"


def _mb(n: int) -> str:
    return f"{n / 1e6:.1f} MB"


def _pip_fraction(lines: list[str], live: dict | None) -> tuple:
    """(fraction 0..1, phase text) of the latest ``pip install`` in a log."""
    start = max(
        (
            i
            for i, line in enumerate(lines)
            if line.startswith("$ ") and " pip install" in line
        ),
        default=-1,
    )
    lines = [line.strip() for line in lines[start + 1 :]]
    collected = [
        line[len("Collecting ") :] for line in lines if line.startswith("Collecting ")
    ]
    fetched = [
        line
        for line in lines
        if line.startswith(
            ("Downloading ", "Using cached ", "File was already downloaded")
        )
    ]
    if any(line.startswith("Successfully installed") for line in lines):
        return 1.0, "Installed"
    installing = next(
        (
            line
            for line in reversed(lines)
            if line.startswith("Installing collected packages:")
        ),
        None,
    )
    if installing:
        count = len(installing.split(":", 1)[1].split(","))
        return 0.9, f"Installing {count} package{'s' if count != 1 else ''}"
    if not collected:
        return 0.02, "Looking up packages on the private index"
    current = 0.0
    detail = ""
    if fetched and live and live.get("total"):
        current = min(live["done"] / live["total"], 1.0)
        detail = f", {_mb(live['done'])} of {_mb(live['total'])}"
    done_files = max(len(fetched) - 1, 0) + current if fetched else 0.0
    fraction = 0.05 + 0.8 * min(done_files / len(collected), 1.0)
    if fetched:
        name = fetched[-1].split(" ", 1)[1].split(" (")[0].rsplit("/", 1)[-1]
        return (
            fraction,
            (
                f"Downloading {name} (file {len(fetched)} of {len(collected)} so"
                f" far{detail})"
            ),
        )
    return fraction, f"Resolving dependencies ({len(collected)} found so far)"


def estimate_progress(op: str, log: str, state: str, live: dict | None = None) -> dict:
    """Percent (0-100) and phase of an operation, read from its log and pip's raw
    download progress."""
    if state == "done":
        return {"percent": 100, "phase": "Finished"}
    if state == "failed":
        return {"percent": 100, "phase": "Failed"}
    lines = log.splitlines()
    if CHECK_MARK in log:
        return {"percent": 96, "phase": "Checking dependencies (pip check)"}
    if LOCK_MARK in log:
        return {"percent": 92, "phase": "Writing requirements.lock"}
    if op == "delete":
        return {"percent": 50, "phase": "Deleting the environment"}
    if op == "check":
        return {"percent": 50, "phase": "Running pip check"}
    if op == "remove":
        if any(line.strip().startswith("Successfully uninstalled") for line in lines):
            return {"percent": 85, "phase": "Uninstalled"}
        return {"percent": 30, "phase": "Uninstalling"}
    if op == "create":
        if any(" -m ipykernel install" in line for line in lines):
            return {"percent": 88, "phase": "Registering the Jupyter kernel"}
        if not any(line.startswith("$ ") and " pip install" in line for line in lines):
            return {"percent": 5, "phase": "Creating the virtual environment"}
        fraction, phase = _pip_fraction(lines, live)
        return {"percent": int(15 + 70 * fraction), "phase": phase + " (ipykernel)"}
    fraction, phase = _pip_fraction(lines, live)  # install, sync
    return {"percent": int(2 + 86 * fraction), "phase": phase}


class EnvError(RuntimeError):
    """A user-facing problem with an environment operation."""


class EnvBusy(EnvError):
    pass


def _bin(env: Path, name: str) -> Path:
    return (
        env
        / ("Scripts" if os.name == "nt" else "bin")
        / (name + (".exe" if os.name == "nt" else ""))
    )


class ProjectEnv:
    def __init__(
        self,
        project: Path,
        index: PackageIndex,
        *,
        base_python: str = sys.executable,
        max_env_mb: int = 4096,
        timeout: int = 1200,
        kernel_dir: Path | None = None,
        audit: Callable[[str, dict], None] | None = None,
        env_dir: Path | None = None,
        environ: dict[str, str] | None = None,
    ):
        """``env_dir``: where the venv, its operation logs and lock live (default
        ``<project>/envs``; the platform's Python Lab keeps them outside the project
        folder). ``environ``: the environment pip and venv start from (default: this
        process's; the platform passes a stripped one without its secrets).
        """
        self.project = project
        self.envs_dir = env_dir or project / "envs"
        self.environ = environ
        self.env = self.envs_dir / ENV_NAME
        self.index = index
        self.base_python = base_python
        self.max_env_mb = max_env_mb
        self.timeout = timeout
        self.kernel_dir = (
            kernel_dir  # None: ipykernel's default (~/.local/share/jupyter/kernels)
        )
        self.audit = audit or (lambda action, details: None)
        # operation logs survive deleting the environment
        self.state = self.envs_dir / ".mpp"
        self.kernel_name = "mpp-" + project.name

    # --- status -----------------------------------------------------------------------
    @property
    def python(self) -> Path:
        return _bin(self.env, "python")

    def exists(self) -> bool:
        return self.python.is_file()

    def status(self) -> dict:
        out = {
            "exists": self.exists(),
            "kernel": self.kernel_name,
            "busy": self._lock_info(),
            "requirements": self._read_lines(self.project / "requirements.in"),
            "size_mb": (
                round(_size(self.env) / 1024 / 1024, 1) if self.env.exists() else 0
            ),
            "max_env_mb": self.max_env_mb,
        }
        if out["exists"]:
            out["python"] = self._python_version()
        return out

    def installed(self) -> list[dict]:
        if not self.exists():
            return []
        res = self._pip(
            ["list", "--format=json", "--disable-pip-version-check"], timeout=120
        )
        if res.returncode != 0:
            raise EnvError(f"pip list failed: {res.stderr.strip()[-300:]}")
        return json.loads(res.stdout or "[]")

    def _python_version(self) -> str:
        res = subprocess.run(
            [
                str(self.python),
                "-c",
                "import sys; print('%d.%d.%d' % sys.version_info[:3])",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return res.stdout.strip()

    # --- operations -------------------------------------------------------------------
    def start(self, op: str, packages: list[dict] | None = None) -> str:
        """Validate, take the lock and run ``op`` in a background thread; returns the
        operation id."""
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
        self._write_op(
            op_id,
            {
                "id": op_id,
                "op": op,
                "packages": reqs,
                "state": "running",
                "started": time.time(),
            },
        )
        thread = threading.Thread(target=self._run, args=(op_id, op, reqs), daemon=True)
        thread.start()
        return op_id

    def run_sync(self, op: str, packages: list[dict] | None = None) -> dict:
        """Run an operation in the calling thread (tests and scripts)."""
        op_id = self.start(op, packages)
        while self.op_status(op_id)["state"] == "running":
            time.sleep(0.2)
        return self.op_status(op_id)

    def op_status(self, op_id: str) -> dict:
        if not op_id.replace("-", "").isalnum():
            raise EnvError("Unknown operation.")
        path = self.state / "ops" / f"{op_id}.json"
        if not path.is_file():
            raise EnvError("Unknown operation.")
        data = json.loads(path.read_text(encoding="utf-8"))
        log = self.state / "ops" / f"{op_id}.log"
        text = (
            log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        )
        live = None
        live_path = self.state / "ops" / f"{op_id}.progress"
        if data.get("state") == "running" and live_path.is_file():
            try:
                live = json.loads(live_path.read_text(encoding="utf-8"))
            except ValueError:  # being rewritten right now
                live = None
        data["progress"] = estimate_progress(
            data.get("op", ""), text, data.get("state", ""), live
        )
        data["log"] = text[-20000:]
        return data

    def _validate(self, op: str, packages: list[dict]) -> list[str]:
        if op in ("install", "remove") and not packages:
            raise EnvError("Choose at least one package.")
        reqs = []
        for item in packages[:50]:
            name, version = str(item.get("name") or ""), str(item.get("version") or "")
            if op == "install":  # only names and versions present on the index
                try:
                    reqs.append(self.index.check_requirement(name, version))
                except (KeyError, ValueError):
                    raise EnvError(
                        f"{name} {version} is not on the package index."
                    ) from None
            elif op == "remove":  # any installed distribution, by plain name
                if not name or not all(c.isalnum() or c in "._-" for c in name):
                    raise EnvError(f"Invalid package name {name!r}.")
                reqs.append(name)
        return reqs

    def _check_space(self) -> None:
        size_mb = _size(self.env) / 1024 / 1024
        if size_mb > self.max_env_mb:
            raise EnvError(
                f"The environment uses {size_mb:.0f} MB, above the limit of"
                f" {self.max_env_mb} MB."
            )
        free_mb = shutil.disk_usage(self.project).free / 1024 / 1024
        if free_mb < 500:
            raise EnvError(f"Only {free_mb:.0f} MB free in your storage.")

    def _run(self, op_id: str, op: str, reqs: list[str]) -> None:
        log_path = self.state / "ops" / f"{op_id}.log"
        self._live_path = self.state / "ops" / f"{op_id}.progress"
        state = "done"
        message = ""
        try:
            with open(log_path, "a", encoding="utf-8") as log:
                if op == "create":
                    self._step(
                        log,
                        [self.base_python, "-m", "venv", str(self.env)],
                        use_pip_env=False,
                    )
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
                    self._step(
                        log,
                        self._pip_args(
                            [
                                "install",
                                "--require-hashes",
                                "--no-deps",
                                "-r",
                                str(lock),
                            ]
                        ),
                    )
                elif op == "check":
                    self._step(log, self._pip_args(["check"]))
                elif op == "delete":
                    self._unregister_kernel(log)
                    shutil.rmtree(self.env)
                    log.write("environment deleted\n")
                if op in ("create", "install", "remove", "sync"):
                    # also for environments made before this file existed
                    self._write_pip_config()
                    log.write(LOCK_MARK + "\n")
                    log.flush()
                    self._write_lock()
                    log.write(CHECK_MARK + "\n")
                    log.flush()
                    check = self._pip(
                        ["check", "--disable-pip-version-check"], timeout=300
                    )
                    log.write(check.stdout + check.stderr)
                    if check.returncode != 0:
                        message = "pip check reports problems: see the log"
        except EnvError as exc:
            state, message = "failed", str(exc)
        except subprocess.TimeoutExpired:
            state, message = "failed", f"Stopped after {self.timeout} s."
        # reported to the user, never crashes the server
        except Exception as exc:  # noqa: BLE001
            state, message = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            with contextlib.suppress(OSError):
                self._live_path.unlink()
            data = json.loads(
                (self.state / "ops" / f"{op_id}.json").read_text(encoding="utf-8")
            )
            data.update({"state": state, "message": message, "finished": time.time()})
            self._write_op(op_id, data)
            self._release()
            self.audit(
                f"package.{op}",
                {"project": self.project.name, "packages": reqs, "state": state},
            )

    def _pip_args(self, args: list[str]) -> list[str]:
        out = [
            str(self.python),
            "-m",
            "pip",
            *args[:1],
            "--disable-pip-version-check",
            "--no-input",
        ]
        if args[0] in ("install", "download"):
            for key, value in pip_settings(self.index.index_url).items():
                out += ["--" + key, value]
            if self._pip_has_raw_progress():
                # "Progress <done> of <total>" lines for the UI
                out += [
                    "--progress-bar",
                    "raw",
                ]
        return out + args[1:]

    def _pip_has_raw_progress(self) -> bool:
        """pip >= 24.1 prints raw download progress (older pips reject
        ``--progress-bar raw``)."""
        if getattr(self, "_raw_progress", None) is None:
            try:
                res = subprocess.run(
                    [str(self.python), "-m", "pip", "--version"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=self._pip_env(),
                )
                major, minor = (int(x) for x in res.stdout.split()[1].split(".")[:2])
                self._raw_progress = (major, minor) >= (24, 1)
            except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
                self._raw_progress = False
        return self._raw_progress

    @property
    def pip_config(self) -> Path:
        """pip's site configuration file of the environment: plain ``pip install`` in
        it uses the private index."""
        return self.env / ("pip.ini" if os.name == "nt" else "pip.conf")

    def _write_pip_config(self) -> None:
        text = pip_config_text(self.index.index_url)
        if (
            not self.pip_config.is_file()
            or self.pip_config.read_text(encoding="utf-8") != text
        ):
            self.pip_config.write_text(text, encoding="utf-8")

    def _pip_env(self) -> dict[str, str]:
        base = self.environ if self.environ is not None else os.environ
        env = {
            k: v
            for k, v in base.items()
            if k
            not in (
                "PIP_INDEX_URL",
                "PIP_EXTRA_INDEX_URL",
                "PIP_FIND_LINKS",
                "PIP_NO_INDEX",
                "MPP_PLATFORM_TOKEN",
                "PYTHONPATH",
            )
        }
        env.update(
            {
                "PIP_CONFIG_FILE": os.devnull,
                "PIP_REQUIRE_VIRTUALENV": "1",
                "PYTHONNOUSERSITE": "1",
            }
        )
        return env

    def _step(self, log, argv: list[str], use_pip_env: bool = True) -> None:
        """Run one command; its output goes to the log, except pip's raw download
        progress, which goes to ``ops/<id>.progress`` for the progress bar."""
        log.write(f"$ {' '.join(argv)}\n")
        log.flush()
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=(
                self._pip_env()
                if use_pip_env
                else {
                    **(self.environ if self.environ is not None else os.environ),
                    "PYTHONNOUSERSITE": "1",
                }
            ),
            cwd=str(self.project),
        )
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            proc.kill()

        timer = threading.Timer(self.timeout, stop)
        timer.daemon = True
        timer.start()
        live_path = getattr(self, "_live_path", None)
        last_write = 0.0
        try:
            for line in proc.stdout:
                match = PROGRESS_LINE.match(line)
                if not match:
                    log.write(line)
                    log.flush()
                    continue
                done, total = int(match.group(1)), int(match.group(2))
                now = time.monotonic()
                if live_path is not None and (now - last_write > 0.3 or done >= total):
                    tmp = live_path.with_suffix(".tmp")
                    tmp.write_text(
                        json.dumps({"done": done, "total": total}), encoding="utf-8"
                    )
                    os.replace(tmp, live_path)
                    last_write = now
            returncode = proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
        if timed_out.is_set():
            raise subprocess.TimeoutExpired(argv, self.timeout)
        if returncode != 0:
            raise EnvError(
                f"`{' '.join(argv[2:4])}` failed (exit {returncode}); see the log."
            )

    def _pip(self, args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(self.python), "-m", "pip", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=self._pip_env(),
        )

    def _register_kernel(self, log) -> None:
        argv = [
            str(self.python),
            "-m",
            "ipykernel",
            "install",
            "--name",
            self.kernel_name,
            "--display-name",
            f"Python 3 ({self.project.name})",
        ]
        argv += ["--prefix", str(self.kernel_dir)] if self.kernel_dir else ["--user"]
        self._step(log, argv)

    def _unregister_kernel(self, log) -> None:
        base = (
            (self.kernel_dir / "share" / "jupyter" / "kernels")
            if self.kernel_dir
            else Path.home() / ".local" / "share" / "jupyter" / "kernels"
        )
        target = base / self.kernel_name
        if target.is_dir():
            shutil.rmtree(target)
            log.write(f"removed kernel {self.kernel_name}\n")

    # --- requirements and lock --------------------------------------------------------
    def _read_lines(self, path: Path) -> list[str]:
        if not path.is_file():
            return []
        return [
            l.strip()
            for l in path.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")
        ]

    def _remember(self, add: list[str] = (), remove: list[str] = ()) -> None:
        path = self.project / "requirements.in"
        current = {normalize(l.split("==")[0]): l for l in self._read_lines(path)}
        for req in add:
            current[normalize(req.split("==")[0])] = req
        for name in remove:
            current.pop(normalize(name), None)
        path.write_text(
            "# Packages chosen in the Package Manager\n"
            + "\n".join(sorted(current.values()))
            + "\n",
            encoding="utf-8",
        )

    def _write_lock(self) -> None:
        lines = [
            "# Exact environment (sha256 of every file on the private index). "
            "Rebuild with Package Manager > Sync."
        ]
        for pkg in sorted(self.installed(), key=lambda p: normalize(p["name"])):
            hashes = self.index.hashes(pkg["name"], pkg["version"])
            pin = f"{pkg['name']}=={pkg['version']}"
            lines.append(
                pin + "".join(f" --hash=sha256:{h}" for h in hashes)
                if hashes
                else f"{pin}  # not on the private index"
            )
        (self.project / "requirements.lock").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )

    # --- lock and bookkeeping ---------------------------------------------------------
    def _lock_dir(self) -> Path:
        return self.envs_dir / f".{ENV_NAME}.lock"

    def _lock_info(self) -> dict | None:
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
                raise EnvBusy(
                    f"Another operation ({info.get('op', '?')}) is running in this"
                    " environment."
                ) from None
            # stale: the server that held it is gone
            shutil.rmtree(lock, ignore_errors=True)
            lock.mkdir()
        (lock / "owner.json").write_text(
            json.dumps(
                {
                    "op_id": op_id,
                    "op": op,
                    "started": time.time(),
                    "host": os.uname().nodename if hasattr(os, "uname") else "",
                    "pid": os.getpid(),
                }
            ),
            encoding="utf-8",
        )
        (self.state / "ops").mkdir(parents=True, exist_ok=True)

    def _release(self) -> None:
        shutil.rmtree(self._lock_dir(), ignore_errors=True)

    def _write_op(self, op_id: str, data: dict) -> None:
        ops = self.state / "ops"
        ops.mkdir(parents=True, exist_ok=True)
        tmp = ops / f"{op_id}.json.tmp"
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, ops / f"{op_id}.json")


def _size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, f)).st_size
    return total
