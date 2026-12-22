"""Builds the read-only SLURM ``ClusterMonitor`` from settings (webapp.md 2.5, 5.7).

The monitor runs fixed squeue/sinfo/sacct/sreport commands and caches their parsed
output in ``app_cluster_cache`` for ``SLURM_CACHE_TTL_SECONDS``.
"""

from django.conf import settings

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import CLUSTER_CACHE
from backend.integrations.slurm_monitoring.commands import SlurmConfig
from backend.integrations.slurm_monitoring.service import ClusterMonitor

_runners_override = None


def get_monitor() -> ClusterMonitor:
    cfg = settings.SLURM_MONITORING
    return ClusterMonitor(
        SlurmConfig(bin_dir=cfg["BIN_DIR"], timeout_seconds=cfg["TIMEOUT_SECONDS"]),
        collection(CLUSTER_CACHE),
        cfg["CACHE_TTL_SECONDS"],
        enabled=cfg["ENABLED"],
        now=utc_now,
        runners=_runners_override,
    )


def override_runners(runners) -> None:
    """Tests only: replace the SLURM command functions with fakes."""
    global _runners_override
    _runners_override = runners
