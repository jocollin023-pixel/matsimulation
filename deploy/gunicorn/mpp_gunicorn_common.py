"""Shared gunicorn settings for the platform's web services (imported by backend.conf.py and frontend.conf.py).

Worker counts are sized from the machine: the web server shares the head node with MongoDB, the
jobflow-remote Runner and, on a single-node install, the calculations themselves. Override them with
MPP_BACKEND_WORKERS / MPP_FRONTEND_WORKERS (and *_THREADS) in .env or site/site.conf.
"""

from __future__ import annotations

import os


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


def memory_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
    except (ValueError, OSError, AttributeError):
        return 8.0


def auto_workers(per_worker_gb: float, cap: int) -> int:
    """Processes the node can afford: at most one per CPU, at most ``cap``, and no more than a quarter of
    the memory at ``per_worker_gb`` each, but always two (one can restart while the other serves)."""
    cpus = os.cpu_count() or 2
    by_memory = int(memory_gb() * 0.25 / per_worker_gb)
    return max(2, min(cpus, cap, by_memory))


# Threads: requests mostly wait on MongoDB, the backend API or jobflow-remote, so a few threads per
# process serve concurrent users with far less memory than more processes.
worker_class = "gthread"
# Recycle workers now and then: pymatgen/Crystal Toolkit objects make long-lived processes grow.
max_requests = 2000
max_requests_jitter = 200
timeout = 180                 # result normalization and exports can take a while
graceful_timeout = 30
keepalive = 5
# The services listen on 127.0.0.1 behind nginx, which sets X-Forwarded-*.
forwarded_allow_ips = "127.0.0.1"
accesslog = "-"               # to the journal (journalctl --user -u mpplatform-backend)
errorlog = "-"
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms'
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
