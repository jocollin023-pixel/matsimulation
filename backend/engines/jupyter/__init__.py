"""Python Lab notebook engine: a Jupyter Server with IPython kernels on the backend
host.

See ``server.py`` (server management, contents/sessions/kernels API, isolation) and
``launcher.py`` (the kernelspec's launcher, which applies resource limits before
starting ipykernel).
"""

from backend.engines.jupyter.server import (
    ENGINE_ID,
    JupyterEngine,
    JupyterError,
    KernelLimits,
)

__all__ = ["ENGINE_ID", "JupyterEngine", "JupyterError", "KernelLimits"]
