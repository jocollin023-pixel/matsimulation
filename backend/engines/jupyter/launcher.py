"""Start an IPython kernel (ipykernel) for the Python Lab with resource limits.

This is the ``argv`` of the "pylab" kernelspec that
:class:`~backend.engines.jupyter.server.JupyterEngine` writes: ``python -I launcher.py
-f {connection_file}``. It imports nothing from the platform. Before handing over to
ipykernel it applies the limits passed in the kernelspec's environment (Linux and macOS;
Windows has no setrlimit): address space (``PYLAB_MEMORY_BYTES``) and file size
(``PYLAB_FILE_BYTES``).
"""

from __future__ import annotations

import os
import sys


def _limit_resources() -> None:
    try:
        import resource
    except ImportError:
        return
    for env, limit in (
        ("PYLAB_MEMORY_BYTES", "RLIMIT_AS"),
        ("PYLAB_FILE_BYTES", "RLIMIT_FSIZE"),
    ):
        value = int(os.environ.get(env) or 0)
        if value > 0:
            resource.setrlimit(getattr(resource, limit), (value, value))


if __name__ == "__main__":
    _limit_resources()
    sys.path = [p for p in sys.path if p != os.path.dirname(os.path.abspath(__file__))]
    from ipykernel.kernelapp import launch_new_instance

    launch_new_instance()
