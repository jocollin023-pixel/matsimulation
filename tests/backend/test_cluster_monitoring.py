"""Read-only SLURM monitoring: parsers, command safety, caching, endpoints, privacy."""

import pytest

from backend.apps.cluster import monitor as monitor_module
from backend.integrations.mongodb.collections import CALCULATIONS
from backend.integrations.slurm_monitoring import commands, parsers
from backend.integrations.slurm_monitoring.commands import SlurmConfig, SlurmUnavailable
from shared.enums import UserRole

SINFO = """n1|cpu*|idle|0/32/0/32|64000|60000|0.01
n2|cpu*|mixed|16/16/0/32|64000|30000|15.50
n3|cpu*|allocated|32/0/0/32|64000|5000|32.00
n3|long|allocated|32/0/0/32|64000|5000|32.00
n4|cpu*|drained*|0/0/32/32|64000|N/A|N/A
n5|cpu*|down~|0/0/32/32|64000|N/A|N/A
"""
SQUEUE = """RUNNING|cpu|None
RUNNING|cpu|None
PENDING|cpu|Resources
PENDING|long|Priority
PENDING|cpu|Resources
"""
SACCT = """4242|relax|COMPLETED|01:00:00|1-06:00:00|32|1||0:0
4242.batch|batch|COMPLETED|01:00:00|00:01.500|32|1|10240K|0:0
4242.0|vasp_std|COMPLETED|00:59:00|1-05:59:58|32|1|2.5G|0:0
4243|static|TIMEOUT|04:00:00|02:00:00|64|2||0:15
"""


# --- parsers -------------------------------------------------------------------------


def test_sinfo_summary_counts_each_node_once():
    summary = parsers.summarize_nodes(parsers.parse_sinfo_nodes(SINFO))
    assert summary["nodes_total"] == 5
    assert summary["node_states"] == {
        "idle": 1,
        "mixed": 1,
        "allocated": 1,
        "drained": 1,
        "down": 1,
    }
    assert summary["cpus"] == {"allocated": 48, "idle": 48, "other": 64, "total": 160}
    # down and drained nodes report no load or free memory and are left out
    assert summary["cpu_load"] == {"load": 47.51, "cpus": 96, "percent": 49.5}
    assert summary["memory"] == {
        "total_mb": 192000,
        "used_mb": 97000,
        "percent": 50.5,
        "nodes": 3,
    }
    parts = {p["partition"]: p for p in summary["partitions"]}
    assert (
        parts["cpu"]["default"]
        and parts["cpu"]["nodes"] == 5
        and parts["long"]["nodes"] == 1
    )


def test_squeue_is_aggregated_without_user_data():
    q = parsers.parse_squeue(SQUEUE)
    assert q["running"] == 2 and q["pending"] == 3
    assert q["pending_reasons"][0] == ("Resources", 2) and q["by_partition"][
        "long"
    ] == {"PENDING": 1}


@pytest.mark.parametrize(
    "text,seconds",
    [
        ("01:00:00", 3600),
        ("1-06:00:00", 108000),
        ("00:01.500", 1.5),
        ("59:58", 3598),
        ("garbage", None),
    ],
)
def test_duration_parsing(text, seconds):
    assert parsers.duration_seconds(text) == seconds


def test_sacct_aggregates_steps():
    jobs = {j["job_id"]: j for j in parsers.parse_sacct(SACCT)}
    a = jobs["4242"]
    assert (
        a["state"] == "COMPLETED"
        and a["allocated_cpus"] == 32
        and a["max_rss_bytes"] == int(2.5 * 1024**3)
    )
    assert a["cpu_efficiency"] == pytest.approx(108000 / (3600 * 32), rel=1e-3)
    assert jobs["4243"]["state"] == "TIMEOUT" and jobs["4243"]["nodes"] == 2


# --- command safety -------------------------------------------------------------------


def test_commands_never_use_shell_and_validate_ids(monkeypatch, tmp_path):
    seen = {}
    exe = tmp_path / "sacct"
    exe.write_text("")

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return type("R", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(commands.subprocess, "run", fake_run)
    commands.sacct_jobs(
        SlurmConfig(bin_dir=str(tmp_path)), ["4242", "1;rm -rf /", "$(id)", "77_3"]
    )
    assert (
        seen["shell"] is False and seen["argv"][0] == str(exe) and seen["timeout"] == 10
    )
    assert seen["argv"][seen["argv"].index("--jobs") + 1] == "4242,77_3"
    assert "PATH" in seen["env"] and len(seen["env"]) <= 4


def test_missing_binaries_are_reported_not_raised(tmp_path):
    with pytest.raises(SlurmUnavailable):
        commands.sinfo_nodes(SlurmConfig(bin_dir=str(tmp_path)))


# --- service + API --------------------------------------------------------------------


@pytest.fixture
def fake_slurm():
    calls = {"sinfo": 0, "squeue": 0, "sacct": []}

    def sinfo(cfg):
        calls["sinfo"] += 1
        return SINFO

    def squeue(cfg):
        calls["squeue"] += 1
        return SQUEUE

    def sacct(cfg, ids):
        calls["sacct"].append(ids)
        return SACCT

    monitor_module.override_runners({"sinfo": sinfo, "squeue": squeue, "sacct": sacct})
    yield calls
    monitor_module.override_runners(None)


def test_summary_endpoint_is_cached(auth_client, fake_slurm):
    client, _ = auth_client()
    first = client.get("/api/v1/cluster/summary/").json()
    second = client.get("/api/v1/cluster/summary/").json()
    assert (
        first["available"]
        and first["nodes_total"] == 5
        and first["queue"]["pending"] == 3
    )
    assert (
        first["cached"] is False
        and second["cached"] is True
        and fake_slurm["sinfo"] == 1
    )


def test_summary_degrades_when_slurm_missing(auth_client, monkeypatch):
    from django.conf import settings

    monkeypatch.setitem(settings.SLURM_MONITORING, "BIN_DIR", "/nonexistent")
    client, _ = auth_client()
    body = client.get("/api/v1/cluster/summary/").json()
    assert body["available"] is False and "not available" in body["reason"]


def test_node_details_are_admin_only(auth_client, fake_slurm):
    user, _ = auth_client()
    assert user.get("/api/v1/admin/cluster/nodes/").status_code == 403
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    nodes = admin.get("/api/v1/admin/cluster/nodes/").json()["nodes"]
    assert {n["node"] for n in nodes} == {"n1", "n2", "n3", "n4", "n5"}


def test_calculation_resource_usage(auth_client, col, fake_slurm):
    alice, user = auth_client()
    col(CALCULATIONS).insert_one(
        {
            "calculation_id": "calc-1",
            "owner_id": user.id,
            "status": "completed",
            "slurm_job_ids": ["4242", "4243"],
        }
    )
    body = alice.get("/api/v1/calculations/calc-1/resource-usage/").json()
    assert {j["job_id"] for j in body["jobs"]} == {"4242", "4243"} and fake_slurm[
        "sacct"
    ] == [["4242", "4243"]]
    assert body["measured"] == []
    col("resource_usage").insert_one(
        {
            "key": "j:1@x",
            "calculation_id": "calc-1",
            "stage": "static",
            "role": "compute",
            "state": "COMPLETED",
            "test": True,
            "core_hours": 0.5,
            "measured": {
                "elapsed_s": 900,
                "cpu_s": 7000,
                "peak_memory_mb": 800,
                "cores": 8,
                "nodes": 1,
                "source": "cgroup2",
            },
        }
    )
    measured = alice.get("/api/v1/calculations/calc-1/resource-usage/").json()[
        "measured"
    ]
    assert (
        measured[0]["stage"] == "static"
        and measured[0]["measured"]["peak_memory_mb"] == 800
    )
    bob, _ = auth_client("bob")
    assert bob.get("/api/v1/calculations/calc-1/resource-usage/").status_code == 404
