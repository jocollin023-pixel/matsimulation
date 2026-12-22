"""gunicorn settings for the Dash frontend: gunicorn -c
deploy/gunicorn/frontend.conf.py frontend.wsgi:application"""

import os
import sys

sys.path.append(os.path.dirname(__file__))

from mpp_gunicorn_common import *  # noqa: E402,F401,F403
from mpp_gunicorn_common import _int_env, auto_workers  # noqa: E402

bind = os.environ.get("MPP_FRONTEND_BIND", "127.0.0.1:8050")
workers = _int_env("MPP_FRONTEND_WORKERS", auto_workers(per_worker_gb=0.5, cap=3))
threads = _int_env("MPP_FRONTEND_THREADS", 8)
# Load Dash, Crystal Toolkit and pymatgen once in the master and fork: the workers share
# those pages (copy-on-write) instead of each importing them, and a restart serves
# sooner. The frontend opens no connections at import time (it talks to the backend per
# request), so preloading is safe.
preload_app = True
