import json

import plotly

from frontend import session as auth_session
from frontend.callbacks import calculation as calc_cb
from frontend.callbacks import cluster as cb
from frontend.pages import cluster

from .conftest import USER, token_pair
from .test_calculation_detail import CALC

SUMMARY = {"available": True, "nodes_total": 8, "node_states": {"idle": 3, "allocated": 4, "down": 1},
           "cpus": {"allocated": 128, "idle": 96, "other": 32, "total": 256},
           "partitions": [{"partition": "cpu", "default": True, "nodes": 8, "cpus_allocated": 128, "cpus_idle": 96,
                           "cpus_total": 256, "memory_mb": 512000, "free_memory_mb": 200000,
                           "state_counts": {"idle": 3}}],
           "queue": {"running": 5, "pending": 2, "by_state": {}, "pending_reasons": [["Resources", 2]],
                     "by_partition": {"cpu": {"RUNNING": 5, "PENDING": 2}}},
           "as_of": "2026-11-22T12:00:00+00:00", "cached": True}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


def test_cluster_view_renders_summary():
    out = _render(cluster.cluster_view(SUMMARY))
    assert "128 / 256 (50%)" in out and "Resources: 2" in out and "cpu (default)" in out and "(cached)" in out


def test_cluster_view_unavailable():
    out = _render(cluster.cluster_view({"available": False, "reason": "sinfo is not available on this host."}))
    assert "unavailable" in out and "sinfo" in out


def test_cluster_callback(app, fake_api):
    fake_api({("GET", "/cluster/summary/"): (200, SUMMARY)}, cb)
    with app.server.test_request_context("/cluster"):
        auth_session.login_session(token_pair(), USER)
        assert "Running jobs" in _render(cb.refresh_cluster(0))


def test_detail_includes_resource_usage(app, fake_api):
    usage = {"available": True, "jobs": [{"job_id": "4242", "name": "relax", "state": "COMPLETED",
                                          "elapsed_seconds": 3600, "allocated_cpus": 32, "nodes": 1,
                                          "cpu_efficiency": 0.94, "max_rss_bytes": 2 * 1024 ** 3}]}
    fake_api({("GET", "/calculations/calc-1/"): (200, {"calculation": CALC}),
              ("GET", "/calculations/calc-1/resource-usage/"): (200, usage)}, calc_cb)
    with app.server.test_request_context("/calculations/calc-1"):
        auth_session.login_session(token_pair(), USER)
        body, _ = calc_cb.refresh(0, 0, "calc-1")
    out = _render(body)
    assert "Resource usage" in out and "94%" in out and "2.00 GB" in out and "1:00:00" in out
