"""Descriptor of the Python Lab service (design: Python Lab.png).

Notebook cells run on the backend host in per-notebook kernels (engine ``python_kernel``), so the
service is limited to experts and administrators; every endpoint checks the role as well.
"""

from django.conf import settings

from backend.engines.python_kernel import ENGINE_ID, KernelLimits, PythonKernelEngine
from backend.services.base import Mount, NavEntry, ServiceDescriptor
from shared.enums import UserRole


def _engine() -> PythonKernelEngine:
    cfg = settings.PYLAB
    return PythonKernelEngine(cfg["ROOT"], KernelLimits(
        cell_timeout_seconds=cfg["CELL_TIMEOUT_SECONDS"], memory_mb=cfg["MEMORY_MB"], file_mb=cfg["FILE_MB"],
        idle_seconds=cfg["IDLE_MINUTES"] * 60, cpus=cfg["CPUS"]))


SERVICE = ServiceDescriptor(
    id="pylab",
    name="Python Lab",
    description="Notebooks connected to your calculations and data.",
    required_role=UserRole.EXPERT,
    mounts=(Mount("pylab/", "backend.apps.pylab.urls"),),
    nav=(NavEntry("Python Lab", "/lab", min_role=UserRole.EXPERT, order=50),),
    engines={ENGINE_ID: _engine},
)
