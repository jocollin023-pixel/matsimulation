"""The cluster status service (read-only SLURM monitoring)."""

from backend.services.base import Mount, NavEntry, ServiceDescriptor

SERVICE = ServiceDescriptor(
    id="cluster",
    name="Cluster",
    description="Read-only view of the cluster's nodes and queue.",
    mounts=(Mount("cluster/", "backend.apps.cluster.urls"),),
    nav=(NavEntry("Cluster", "/cluster", order=80),),
)
