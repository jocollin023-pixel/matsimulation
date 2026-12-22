"""Descriptor of the Python Lab service (design: Python Lab.png).

Notebooks run in IPython kernels of a Jupyter Server on the backend host (engine
``jupyter``), so the service is limited to experts and administrators; every endpoint
and the WebSocket check the role too.
"""

from django.conf import settings

from backend.engines.jupyter import ENGINE_ID, JupyterEngine, KernelLimits
from backend.services.base import Mount, NavEntry, ServiceDescriptor
from shared.enums import UserRole


def _engine() -> JupyterEngine:
    cfg = settings.PYLAB
    return JupyterEngine(
        cfg["ROOT"],
        KernelLimits(
            memory_mb=cfg["MEMORY_MB"],
            file_mb=cfg["FILE_MB"],
            idle_seconds=cfg["IDLE_MINUTES"] * 60,
            cpus=cfg["CPUS"],
        ),
        url=cfg["JUPYTER_URL"] or None,
        token=cfg["JUPYTER_TOKEN"] or None,
    )


SERVICE = ServiceDescriptor(
    id="pylab",
    name="Python Lab",
    description="Jupyter notebooks connected to your calculations and data.",
    required_role=UserRole.EXPERT,
    mounts=(Mount("pylab/", "backend.apps.pylab.urls"),),
    nav=(NavEntry("Python Lab", "/lab", min_role=UserRole.EXPERT, order=50),),
    engines={ENGINE_ID: _engine},
)
