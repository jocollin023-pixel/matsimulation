"""Cached cluster monitoring (webapp.md 2.5).

Results are cached in MongoDB with a short TTL, so many page views cause at most
one SLURM query per TTL. The cache is filled only on demand; there is no
background sampler. Failures degrade to ``{"available": False, "reason": ...}``.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Callable

from pymongo.collection import Collection

from integrations.slurm_monitoring import commands, parsers
from integrations.slurm_monitoring.commands import SlurmConfig, SlurmUnavailable

Runner = Callable[..., str]


class ClusterMonitor:
    def __init__(self, config: SlurmConfig, cache: Collection, cache_ttl_seconds: int, *, enabled: bool,
                 now: Callable, runners: dict[str, Runner] | None = None):
        self.config = config
        self.cache = cache
        self.ttl = cache_ttl_seconds
        self.enabled = enabled
        self.now = now
        self.run = runners or {"sinfo": commands.sinfo_nodes, "squeue": commands.squeue_all,
                               "sacct": commands.sacct_jobs}

    def _cached(self, key: str, compute: Callable[[], dict]) -> dict:
        if not self.enabled:
            return {"available": False, "reason": "Cluster monitoring is disabled on this server."}
        doc = self.cache.find_one({"key": key})
        now = self.now()
        if doc and doc["expires_at"].replace(tzinfo=now.tzinfo) > now:
            return {**doc["value"], "cached": True}
        try:
            value = {"available": True, **compute(), "as_of": now.isoformat()}
        except SlurmUnavailable as exc:
            value = {"available": False, "reason": str(exc), "as_of": now.isoformat()}
        self.cache.update_one({"key": key}, {"$set": {"value": value, "expires_at": now + timedelta(seconds=self.ttl)}},
                              upsert=True)
        return {**value, "cached": False}

    def nodes(self) -> list[dict]:
        return parsers.parse_sinfo_nodes(self.run["sinfo"](self.config))

    def summary(self) -> dict:
        """Aggregated view for every user: node states, CPUs, memory per partition, queue counts."""
        def compute():
            return {**parsers.summarize_nodes(self.nodes()), "queue": parsers.parse_squeue(self.run["squeue"](self.config))}
        return self._cached("summary", compute)

    def node_details(self) -> dict:
        """Administrators only: per-node rows."""
        return self._cached("nodes", lambda: {"nodes": self.nodes()})

    def job_usage(self, job_ids: list[str]) -> dict:
        ids = sorted({j for j in job_ids if commands.JOB_ID.match(j)})
        if not ids:
            return {"available": True, "jobs": []}
        return self._cached("sacct:" + ",".join(ids),
                            lambda: {"jobs": parsers.parse_sacct(self.run["sacct"](self.config, ids))})
