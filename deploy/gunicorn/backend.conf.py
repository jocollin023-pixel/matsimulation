"""gunicorn settings for the Django REST backend: gunicorn -c
deploy/gunicorn/backend.conf.py backend.config.wsgi"""

import os
import sys

sys.path.append(os.path.dirname(__file__))

from mpp_gunicorn_common import *  # noqa: E402,F401,F403
from mpp_gunicorn_common import _int_env, auto_workers  # noqa: E402

bind = os.environ.get("MPP_BACKEND_BIND", "127.0.0.1:8000")
workers = _int_env("MPP_BACKEND_WORKERS", auto_workers(per_worker_gb=0.3, cap=3))
threads = _int_env("MPP_BACKEND_THREADS", 4)
# No preload: each worker opens its own MongoDB and jobflow-remote connections after the
# fork.
preload_app = False
