"""Descriptor of the JupyterLab-on-the-cluster service (JupyterHub + BatchSpawner,
docs/project overview/lab-operations.md).

It has no navigation entry of its own: the "Python Lab" entry (/lab) becomes the JupyterLab launcher once the hub
is configured, and the old in-platform Python Lab stays until its notebooks are migrated.
"""

from backend.services.base import Mount, ServiceDescriptor
from shared.enums import UserRole

SERVICE = ServiceDescriptor(
    id="labhub",
    name="JupyterLab",
    description="JupyterLab sessions on the cluster, with your own Unix account.",
    required_role=UserRole.USER,       # status/ is useful to everyone; launching needs expert or admin
    mounts=(Mount("lab/", "backend.apps.labhub.urls"),),
)
