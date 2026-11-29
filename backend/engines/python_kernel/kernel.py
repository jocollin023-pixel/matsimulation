"""One Python Lab kernel: a long-lived process that runs notebook cells in a persistent namespace.

Started by :class:`~backend.engines.python_kernel.engine.PythonKernelEngine` as
``python -I kernel.py <info-file>`` with a stripped environment. It deliberately imports nothing
from the platform (stdlib only, plus pandas/matplotlib when the user has them), so cells cannot
reach the backend's settings or database connections through it.

Protocol: the kernel listens on 127.0.0.1 (random port, written to the info file with its pid).
Each request is one connection carrying one JSON line ``{"token", "op", ...}`` and gets one JSON
line back. Operations: ``execute`` ({code} -> {status, execution_count, outputs}), ``info``,
``shutdown``. The kernel exits after ``PYLAB_IDLE_SECONDS`` without requests.

Outputs (a list, in order): ``{"type": "stream", "name": "stdout"|"stderr", "text"}``,
``{"type": "text", "text"}`` (value of the last expression), ``{"type": "table", "columns",
"index", "rows", "shape"}`` (pandas), ``{"type": "image", "format": "png", "data": base64}``
(matplotlib figures) and ``{"type": "error", "ename", "evalue", "traceback"}``.
"""

from __future__ import annotations

import ast
import base64
import contextlib
import io
import json
import os
import socket
import sys
import time
import traceback

MAX_TEXT = 100_000
MAX_TABLE_ROWS = 50
MAX_FIGURES = 8
MAX_IMAGE_BYTES = 1_500_000


def _limit_resources() -> None:
    """Memory and file-size limits (Linux/macOS; Windows has no setrlimit)."""
    try:
        import resource
    except ImportError:
        return
    mem = int(os.environ.get("PYLAB_MEMORY_BYTES") or 0)
    if mem > 0:
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    fsize = int(os.environ.get("PYLAB_FILE_BYTES") or 0)
    if fsize > 0:
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + f"\n... ({len(text) - MAX_TEXT} more characters)"


class Kernel:
    def __init__(self):
        self.count = 0
        self.outputs: list[dict] = []
        self.namespace: dict = {"__name__": "__main__", "display": self.display}
        self.plt = None
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            plt.show = lambda *a, **k: None        # figures are collected after each cell
            self.plt = plt
        except Exception:  # noqa: BLE001 - matplotlib is optional
            pass

    # --- rich display -----------------------------------------------------------------
    def display(self, *objects) -> None:
        for obj in objects:
            self.outputs.append(self._render(obj))

    def _render(self, obj) -> dict:
        try:
            import pandas as pd
            if isinstance(obj, pd.Series):
                obj = obj.to_frame()
            if isinstance(obj, pd.DataFrame):
                head = obj.head(MAX_TABLE_ROWS)
                rows = [[None if _isnan(v) else (v.item() if hasattr(v, "item") else v) for v in row]
                        for row in head.itertuples(index=False, name=None)]
                return {"type": "table", "columns": [str(c) for c in obj.columns],
                        "index": [str(i) for i in head.index], "rows": json.loads(json.dumps(rows, default=str)),
                        "shape": [int(obj.shape[0]), int(obj.shape[1])]}
        except Exception:  # noqa: BLE001 - pandas is optional
            pass
        return {"type": "text", "text": _clip(repr(obj))}

    def _figures(self) -> None:
        if self.plt is None:
            return
        for num in self.plt.get_fignums()[:MAX_FIGURES]:
            buf = io.BytesIO()
            try:
                self.plt.figure(num).savefig(buf, format="png", dpi=110, bbox_inches="tight")
            except Exception as exc:  # noqa: BLE001
                self.outputs.append({"type": "stream", "name": "stderr", "text": f"Could not draw a figure: {exc}\n"})
                continue
            data = buf.getvalue()
            if len(data) > MAX_IMAGE_BYTES:
                self.outputs.append({"type": "stream", "name": "stderr",
                                     "text": "A figure was too large to show (use a smaller size or dpi).\n"})
            else:
                self.outputs.append({"type": "image", "format": "png", "data": base64.b64encode(data).decode()})
        self.plt.close("all")

    # --- execution --------------------------------------------------------------------
    def execute(self, code: str) -> dict:
        self.count += 1
        self.outputs = []
        out, err = io.StringIO(), io.StringIO()
        status = "ok"
        try:
            tree = ast.parse(code, filename=f"<cell {self.count}>", mode="exec")
            last = None
            if tree.body and isinstance(tree.body[-1], ast.Expr):
                last = ast.Expression(tree.body.pop().value)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                exec(compile(tree, f"<cell {self.count}>", "exec"), self.namespace)
                if last is not None:
                    value = eval(compile(last, f"<cell {self.count}>", "eval"), self.namespace)
                    if value is not None:
                        self._flush(out, err)
                        self.outputs.append(self._render(value))
        except BaseException as exc:  # noqa: BLE001 - every user error is reported, SystemExit included
            status = "error"
            if isinstance(exc, SyntaxError):
                tb = traceback.format_exception_only(type(exc), exc)
            else:                                   # drop the kernel's own frame (the exec call)
                tb = traceback.format_exception(type(exc), exc, exc.__traceback__.tb_next)
            self._flush(out, err)
            self.outputs.append({"type": "error", "ename": type(exc).__name__, "evalue": _clip(str(exc)),
                                 "traceback": _clip("".join(tb))})
        self._flush(out, err)
        self._figures()
        return {"status": status, "execution_count": self.count, "outputs": self._merge(self.outputs)}

    def _flush(self, out: io.StringIO, err: io.StringIO) -> None:
        for name, buf in (("stdout", out), ("stderr", err)):
            text = buf.getvalue()
            if text:
                self.outputs.append({"type": "stream", "name": name, "text": _clip(text)})
                buf.seek(0)
                buf.truncate()

    @staticmethod
    def _merge(outputs: list[dict]) -> list[dict]:
        merged: list[dict] = []
        for o in outputs:
            if merged and o["type"] == "stream" and merged[-1].get("type") == "stream" \
                    and merged[-1]["name"] == o["name"]:
                merged[-1] = {**merged[-1], "text": _clip(merged[-1]["text"] + o["text"])}
            else:
                merged.append(o)
        return merged

    def info(self) -> dict:
        rss = None
        try:
            import psutil
            rss = psutil.Process().memory_info().rss
        except Exception:  # noqa: BLE001
            try:
                import resource
                rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
            except Exception:  # noqa: BLE001
                pass
        return {"execution_count": self.count, "memory_bytes": rss, "pid": os.getpid(),
                "python": sys.version.split()[0]}


def _isnan(v) -> bool:
    try:
        return v != v  # noqa: PLR0124 - NaN check without numpy
    except Exception:  # noqa: BLE001
        return False


def serve(info_path: str) -> None:
    token = os.environ.pop("PYLAB_KERNEL_TOKEN", "")
    idle = float(os.environ.get("PYLAB_IDLE_SECONDS") or 1800)
    _limit_resources()
    kernel = Kernel()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    server.settimeout(5.0)
    tmp = info_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"port": server.getsockname()[1], "pid": os.getpid()}, fh)
    os.replace(tmp, info_path)
    last = time.monotonic()
    try:
        while time.monotonic() - last < idle:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            last = time.monotonic()
            with conn:
                conn.settimeout(30)
                try:
                    raw = b""
                    while not raw.endswith(b"\n"):
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        raw += chunk
                    request = json.loads(raw or b"{}")
                except Exception:  # noqa: BLE001 - malformed request
                    continue
                if not token or request.get("token") != token:
                    conn.sendall(b'{"error": "forbidden"}\n')
                    continue
                op = request.get("op")
                if op == "execute":
                    reply = kernel.execute(str(request.get("code") or ""))
                elif op == "info":
                    reply = kernel.info()
                elif op == "shutdown":
                    conn.sendall(b'{"status": "bye"}\n')
                    break
                else:
                    reply = {"error": f"unknown op {op!r}"}
                conn.sendall(json.dumps(reply, default=str).encode() + b"\n")
            last = time.monotonic()
    finally:
        server.close()
        with contextlib.suppress(OSError):
            os.remove(info_path)


if __name__ == "__main__":
    serve(sys.argv[1])
