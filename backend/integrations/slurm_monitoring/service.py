"""Cached cluster monitoring (webapp.md 2.5).

Results are cached in MongoDB with a short TTL, so many page views cause at most
one SLURM query per TTL. The cache is filled only on demand; there is no
background sampler. Failures degrade to ``{"available": False, "reason": ...}``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

from pymongo.collection import Collection

from backend.integrations.slurm_monitoring import commands, parsers
from backend.integrations.slurm_monitoring.commands import SlurmConfig, SlurmUnavailable

Runner = Callable[..., str]


class ClusterMonitor:
    def __init__(
        self,
        config: SlurmConfig,
        cache: Collection,
        cache_ttl_seconds: int,
        *,
        enabled: bool,
        now: Callable,
        runners: dict[str, Runner] | None = None,
    ):
        self.config = config
        self.cache = cache
        self.ttl = cache_ttl_seconds
        self.enabled = enabled
        self.now = now
        self.run = {
            "sinfo": commands.sinfo_nodes,
            "squeue": commands.squeue_all,
            "sacct": commands.sacct_jobs,
            "squeue_jobs": commands.squeue_jobs,
            "version": commands.slurm_version,
            "sacct_probe": commands.sacct_probe,
            "sreport": commands.sreport_utilization,
            **(runners or {}),
        }

    def _cached(self, key: str, compute: Callable[[], dict]) -> dict:
        if not self.enabled:
            return {
                "available": False,
                "reason": "Cluster monitoring is disabled on this server.",
            }
        doc = self.cache.find_one({"key": key})
        now = self.now()
        if doc and doc["expires_at"].replace(tzinfo=now.tzinfo) > now:
            return {**doc["value"], "cached": True}
        try:
            value = {"available": True, **compute(), "as_of": now.isoformat()}
        except SlurmUnavailable as exc:
            value = {"available": False, "reason": str(exc), "as_of": now.isoformat()}
        self.cache.update_one(
            {"key": key},
            {"$set": {"value": value, "expires_at": now + timedelta(seconds=self.ttl)}},
            upsert=True,
        )
        return {**value, "cached": False}

    def nodes(self) -> list[dict]:
        return parsers.parse_sinfo_nodes(self.run["sinfo"](self.config))

    def summary(self) -> dict:
        """Aggregated view for every user: node states, CPUs, memory per partition,
        queue counts."""

        def compute():
            return {
                **parsers.summarize_nodes(self.nodes()),
                "queue": parsers.parse_squeue(self.run["squeue"](self.config)),
            }

        return self._cached("summary", compute)

    def node_details(self) -> dict:
        """Administrators only: per-node rows."""
        return self._cached("nodes", lambda: {"nodes": self.nodes()})

    def job_usage(self, job_ids: list[str]) -> dict:
        ids = sorted({j for j in job_ids if commands.JOB_ID.match(j)})
        if not ids:
            return {"available": True, "jobs": []}
        return self._cached(
            "sacct:" + ",".join(ids),
            lambda: {"jobs": parsers.parse_sacct(self.run["sacct"](self.config, ids))},
        )

    # --- administrators only (webapp.md 5.7) ------------------------------------------
    def queue_jobs(self) -> dict:
        return self._cached(
            "queue_jobs",
            lambda: {
                "jobs": parsers.parse_squeue_jobs(self.run["squeue_jobs"](self.config))
            },
        )

    def utilization(self, start: str, end: str) -> dict:
        return self._cached(
            f"sreport:{start}:{end}",
            lambda: {
                "start": start,
                "end": end,
                "clusters": parsers.parse_sreport_utilization(
                    self.run["sreport"](self.config, start, end)
                ),
            },
        )

    def health(self) -> dict:
        """Monitoring integration health: SLURM version, accounting, last error and
        cache age."""
        if not self.enabled:
            return {
                "enabled": False,
                "reason": "Cluster monitoring is disabled on this server.",
            }
        out: dict = {"enabled": True, "bin_dir": self.config.bin_dir}
        try:
            out["slurm_version"] = parsers.parse_version(
                self.run["version"](self.config)
            )
        except SlurmUnavailable as exc:
            out["slurm_version"], out["version_error"] = None, str(exc)
        try:
            self.run["sacct_probe"](self.config)
            out["accounting_available"] = True
        except SlurmUnavailable as exc:
            out["accounting_available"], out["accounting_error"] = False, str(exc)
        now = self.now()
        cache = []
        for doc in self.cache.find(
            {},
            {
                "_id": 0,
                "key": 1,
                "value.available": 1,
                "value.reason": 1,
                "value.as_of": 1,
                "expires_at": 1,
            },
        ).limit(50):
            value = doc.get("value") or {}
            cache.append(
                {
                    "key": doc["key"][:60],
                    "available": value.get("available"),
                    "error": value.get("reason"),
                    "as_of": value.get("as_of"),
                    "expired": doc["expires_at"].replace(tzinfo=now.tzinfo) <= now,
                }
            )
        out["cache"] = sorted(cache, key=lambda c: c.get("as_of") or "", reverse=True)
        errors = [c for c in out["cache"] if c.get("available") is False]
        out["last_error"] = errors[0]["error"] if errors else None
        out["cache_ttl_seconds"] = self.ttl
        return out
