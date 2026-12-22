"""Audit trail of Package Manager and project actions.

Always written locally (``~/.mpp/audit.log``, JSON lines, private to the user). Also
sent to the platform's audit log (``POST /api/v1/lab/audit/``) when JupyterLab is
connected to it; events that could not be sent are kept in ``~/.mpp/audit-spool.jsonl``
and retried with the next event.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

ALLOWED_ACTIONS = (
    "package.create",
    "package.install",
    "package.remove",
    "package.sync",
    "package.check",
    "package.delete",
    "project.create",
    "results.import",
    "calculation.submit",
)


class AuditLog:
    def __init__(self, home: Path | None = None):
        self.dir = (home or Path.home()) / ".mpp"
        self.pending: list = []

    def record(self, action: str, details: dict) -> dict:
        event = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "action": action,
            "user": os.environ.get("USER", ""),
            "details": details,
        }
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.dir / "audit.log", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")
        if action in ALLOWED_ACTIONS:
            self.pending.append(event)
        return event

    async def flush(self, client) -> None:
        """Send pending (and previously spooled) events to the platform; spool what
        fails."""
        spool = self.dir / "audit-spool.jsonl"
        events = []
        if spool.is_file():
            events = [
                json.loads(l)
                for l in spool.read_text(encoding="utf-8").splitlines()
                if l.strip()
            ]
        events += self.pending
        self.pending = []
        if not events:
            return
        failed = []
        for event in events:
            try:
                await client.json(
                    "POST",
                    "lab/audit/",
                    body=json.dumps(
                        {"action": event["action"], "details": event["details"]}
                    ).encode(),
                    headers={"Content-Type": "application/json"},
                )
            except Exception:  # noqa: BLE001 - kept for the next attempt
                failed.append(event)
        if failed:
            spool.write_text(
                "\n".join(json.dumps(e) for e in failed[-1000:]) + "\n",
                encoding="utf-8",
            )
        elif spool.exists():
            spool.unlink()
