"""Measured-resource estimation: probe, fitting, recording and use in estimates."""

from __future__ import annotations

import json
import math
from datetime import timedelta

import pytest

from backend.common.timeutils import utc_now
from backend.engines.workflow import estimation, usage_probe

# --- probe ----------------------------------------------------------------------------


def test_probe_finds_the_job_cgroup_v2_and_v1(tmp_path):
    v2 = usage_probe.job_cgroup(
        "42",
        "0::/system.slice/node_slurmstepd.scope/job_42/step_batch/user/task_0\n",
        root=tmp_path,
    )
    assert v2 == {
        "kind": "cgroup2",
        "memory": tmp_path / "system.slice/node_slurmstepd.scope/job_42",
        "cpu": tmp_path / "system.slice/node_slurmstepd.scope/job_42",
    }
    v1 = usage_probe.job_cgroup(
        "42",
        "5:memory:/slurm/uid_1/job_42/step_0\n3:cpu,cpuacct:/slurm/uid_1/job_42/step_0\n",
        root=tmp_path,
    )
    assert (
        v1["kind"] == "cgroup1"
        and v1["memory"].name == "job_42"
        and "cpu,cpuacct" in str(v1["cpu"])
    )
    assert (
        usage_probe.job_cgroup("42", "0::/user.slice/user-1000.slice\n", root=tmp_path)
        is None
    )
    # not job_42
    assert (
        usage_probe.job_cgroup("42", "0::/x/job_420/step_batch\n", root=tmp_path)
        is None
    )


def test_probe_reads_cpu_and_peak_memory(tmp_path, monkeypatch):
    job = tmp_path / "system.slice/job_7"
    job.mkdir(parents=True)
    (job / "cpu.stat").write_text("usage_usec 7200000000\nuser_usec 1\n")
    (job / "memory.peak").write_text(str(512 * 2**20))
    monkeypatch.setattr(usage_probe, "CGROUP_ROOT", tmp_path)
    monkeypatch.setattr(
        usage_probe,
        "job_cgroup",
        lambda job_id: {"kind": "cgroup2", "memory": job, "cpu": job},
    )
    monkeypatch.setenv("SLURM_JOB_ID", "7")
    monkeypatch.setenv("SLURM_JOB_NUM_NODES", "1")
    monkeypatch.setenv("SLURM_CPUS_ON_NODE", "8")
    monkeypatch.setenv("MPP_JOB_START", "1000")
    record = usage_probe.measure(now=1900.0)
    assert (
        record["elapsed_s"] == 900.0
        and record["cpu_s"] == 7200.0
        and record["peak_memory_mb"] == 512.0
    )
    assert record["cpus_per_node"] == 8 and record["source"] == "cgroup2"


# --- fitting --------------------------------------------------------------------------


def _rows(n: int, exponent: float = 2.5, noise: float = 0.0):
    import random

    rnd = random.Random(1)
    rows = []
    for i in range(n):
        f = {
            "sites": 2 + 3 * i,
            "kpoints": 10 + 7 * (i % 4),
            "cutoff": 30 + 5 * (i % 3),
            "spin": i % 2 == 0,
            "calcs": 1,
        }
        value = (
            0.01
            * f["sites"] ** exponent
            * f["kpoints"]
            * (1.5 if f["spin"] else 1)
            * math.exp(rnd.gauss(0, noise))
        )
        rows.append((f, value))
    return rows


def test_fit_learns_the_size_exponent_from_data():
    model = estimation.fit(_rows(30, exponent=2.5), "core_hours")
    assert model.samples == 30
    assert model.coef[0] == pytest.approx(2.5, abs=0.15)  # log_sites
    assert model.coef[1] == pytest.approx(1.0, abs=0.15)  # log_kpoints
    f, value = _rows(31, exponent=2.5)[-1]
    assert model.predict(f)[0] == pytest.approx(value, rel=0.25)


def test_one_measurement_anchors_the_prior_exponents():
    ((f, value),) = _rows(1)
    model = estimation.fit([(f, value)], "core_hours")
    assert model.predict(f)[0] == pytest.approx(value)
    bigger = {**f, "sites": f["sites"] * 2}
    assert model.predict(bigger)[0] == pytest.approx(
        value * 2 ** estimation.PRIOR["core_hours"]["log_sites"]
    )
    median, high = model.predict(f)
    assert high > median


def test_fit_without_data_and_loo_error():
    assert estimation.fit([], "core_hours") is None
    assert estimation.fit([({"sites": 2}, 0)], "core_hours") is None
    assert estimation.model_error(_rows(2), "core_hours") is None
    assert estimation.model_error(_rows(20, noise=0.1), "core_hours") < 0.3


def test_stage_features_use_the_programs_parameter_names():
    from backend.engines.workflow.adapters.base import (
        CalculationRequest,
        StructureFacts,
    )

    facts = StructureFacts(
        n_sites=2,
        elements=("Si",),
        abc=(3.8, 3.8, 3.8),
        angles=(60, 60, 60),
        reciprocal_abc=(1.9, 1.9, 1.9),
        volume=40.0,
        spacegroup_number=227,
        n_inequivalent_sites=1,
    )

    def req(params):
        return CalculationRequest(
            program={},
            properties=[],
            method={},
            profile={},
            parameters=params,
            structure=facts,
        )

    qe = estimation.stage_features(
        None, "static", req({"ecutwfc": 40, "kspacing": 0.3, "spin_polarized": True})
    )
    assert qe == {
        "sites": 2,
        "elements": 1,
        "kpoints": 7**3,
        "cutoff": 40.0,
        "spin": True,
        "calcs": 1.0,
    }
    abinit = estimation.stage_features(
        None, "static", req({"ecut": 20, "kppa": 1000, "spin_mode": "unpolarized"})
    )
    assert (
        abinit["kpoints"] == 500 and abinit["cutoff"] == 20 and abinit["spin"] is False
    )
    cp2k = estimation.stage_features(
        None, "static", req({"cutoff": 400, "kpoint_density": 100})
    )
    assert cp2k["cutoff"] == 400 and cp2k["kpoints"] >= 1


# --- recording and use in estimates ---------------------------------------------------


def _doc(tmp_path, *, is_test=True):
    return {
        "calculation_id": "calc-1",
        "owner_id": "u1",
        "program_id": "qe",
        "method_id": "pbe",
        "profile_id": "quick",
        "is_test": is_test,
        "workflow": {"compute_jobs": ["job-a"], "dynamic_filters": []},
        "estimate": {
            "stages": [
                {
                    "key": "static",
                    "properties": ["static"],
                    "nodes": 1,
                    "cores": 4,
                    "walltime_hours_per_job": 1.0,
                    "core_hours_per_job": 0.5,
                    "basis": "default",
                    "features": {
                        "sites": 2,
                        "kpoints": 64,
                        "cutoff": 40,
                        "spin": False,
                        "calcs": 1,
                    },
                }
            ]
        },
    }


def test_record_from_the_usage_file(tmp_path):
    from backend.apps.calculations import resource_usage

    run = tmp_path / "run"
    run.mkdir()
    (run / "mpp_usage.json").write_text(
        json.dumps(
            {
                "elapsed_s": 1800,
                "cpu_s": 6000,
                "peak_memory_mb": 900,
                "nodes": 1,
                "cpus_per_node": 4,
                "source": "cgroup2",
                "slurm_job_id": "55",
            }
        )
    )
    usage = resource_usage.read_usage_file(str(run), [tmp_path])
    record = resource_usage.build_record(
        _doc(tmp_path),
        {
            "uuid": "job-a",
            "index": 1,
            "name": "static",
            "state": "COMPLETED",
            "stage": "static",
        },
        usage,
    )
    assert record["core_hours"] == pytest.approx(2.0)  # 0.5 h × 4 cores
    assert record["cpu_efficiency"] == pytest.approx(6000 / 7200, abs=1e-3)
    assert (
        record["measured"]["peak_memory_mb"] == 900
        and record["role"] == "compute"
        and record["test"] is True
    )
    assert record["features"]["kpoints"] == 64 and record["slurm_job_id"] == "55"
    # outside the roots
    assert resource_usage.read_usage_file(str(run), [tmp_path / "elsewhere"]) is None


def test_record_without_usage_file_uses_job_times(tmp_path):
    from backend.apps.calculations import resource_usage

    start = utc_now()
    record = resource_usage.build_record(
        _doc(tmp_path),
        {
            "uuid": "helper",
            "index": 1,
            "name": "parse",
            "state": "COMPLETED",
            "stage": "static",
            "start_time": start,
            "end_time": start + timedelta(minutes=30),
        },
        None,
    )
    assert (
        record["core_hours"] == pytest.approx(2.0)
        and record["measured"]["source"] == "jobflow"
    )
    assert record["role"] == "helper" and record["measured"]["peak_memory_mb"] is None


def test_collect_then_predict_drives_the_estimate(tmp_path, catalog):
    from backend.apps.calculations import resource_usage
    from backend.apps.modeling_programs.service import CatalogService
    from backend.engines.workflow.adapters.base import (
        CalculationRequest,
        ClusterLimits,
        StructureFacts,
    )
    from backend.engines.workflow.adapters.registry import get_adapter

    repo = CatalogService().repo
    facts = StructureFacts(
        n_sites=2,
        elements=("Si",),
        abc=(3.8, 3.8, 3.8),
        angles=(60, 60, 60),
        reciprocal_abc=(1.9, 1.9, 1.9),
        volume=40.0,
        spacegroup_number=227,
        n_inequivalent_sites=1,
    )
    adapter = get_adapter("qe")
    request = CalculationRequest(
        program=repo.program("qe"),
        properties=[p for p in repo.properties("qe") if p["property_id"] == "static"],
        method={"method_id": "pbe"},
        profile={},
        parameters={"ecutwfc": 40, "kspacing": 0.3, "relax_first": False},
        structure=facts,
    )
    limits = ClusterLimits(
        cores_per_node=4,
        max_nodes=1,
        max_concurrent_jobs=4,
        max_walltime_hours=24,
        single_node_walltime_hours=24,
    )
    estimation.set_predictor(None)
    default = next(
        s for s in adapter.estimate(request, limits).stages if s.key == "static"
    )
    assert default.basis == "default" and default.samples == 0

    resource_usage.install()
    resource_usage.invalidate()
    start = utc_now()
    doc = _doc(tmp_path)
    doc["estimate"]["stages"][0]["features"] = estimation.stage_features(
        adapter, "static", request
    )
    # three measured static jobs: 30 min on 4 cores = 2 core-hours each
    for i in range(3):
        resource_usage.collect(
            {**doc, "calculation_id": f"c{i}", "workflow": {"compute_jobs": [f"j{i}"]}},
            {
                "static": [
                    {
                        "uuid": f"j{i}",
                        "index": 1,
                        "name": "static",
                        "state": "COMPLETED",
                        "start_time": start,
                        "end_time": start + timedelta(minutes=30),
                    }
                ]
            },
        )
    end = start + timedelta(minutes=30)
    recorded = [resource_usage.record_key({"uuid": "j0", "index": 1, "end_time": end})]
    assert (
        resource_usage.collect(
            {**doc, "usage_recorded": recorded, "workflow": {"compute_jobs": ["j0"]}},
            {
                "static": [
                    {"uuid": "j0", "index": 1, "state": "COMPLETED", "end_time": end}
                ]
            },
        )
        == []
    )
    try:
        stage = next(
            s for s in adapter.estimate(request, limits).stages if s.key == "static"
        )
        assert stage.basis.startswith("measured") and stage.samples == 3
        # same features: the measured value
        assert stage.core_hours_per_job == pytest.approx(2.0, rel=0.01)
        summary = resource_usage.summary()
        assert summary["total"] == 3 and summary["models"][0]["stage"] == "static"
    finally:
        estimation.set_predictor(None)


def test_estimate_falls_back_to_catalog_defaults_without_measurements():
    estimation.set_predictor(lambda *a: None)
    try:
        assert estimation.predict("qe", "static", None, {"sites": 1}) is None
    finally:
        estimation.set_predictor(None)
    # a broken predictor never breaks estimates
    estimation.set_predictor(lambda *a: 1 / 0)
    try:
        assert estimation.predict("qe", "static", None, {"sites": 1}) is None
    finally:
        estimation.set_predictor(None)


def test_a_rerun_of_the_same_job_is_a_new_record():
    from datetime import timedelta

    from backend.apps.calculations import resource_usage

    first = utc_now()
    key = resource_usage.record_key
    assert key({"uuid": "j", "index": 1, "end_time": first}) != key(
        {"uuid": "j", "index": 1, "end_time": first + timedelta(minutes=5)}
    )
    assert key({"uuid": "j", "index": 1}) == "j:1@-"


def test_retry_doubles_the_time_limit_of_jobs_that_ran_out_of_time(
    setup, gateway, tmp_path, monkeypatch
):
    """A job killed at its Slurm time limit (elapsed ≈ limit in mpp_usage.json) gets
    twice the limit on retry; a job that failed early keeps its limit."""
    from django.conf import settings

    from .helpers import req, submitted

    client, _, mid = setup
    monkeypatch.setitem(settings.RESULTS, "FILE_ROOTS", [])
    gateway.roots = [str(tmp_path)]
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    flow = gateway.only_flow()
    (uuid, index), limit = next(iter(gateway.time_limits.items()))
    run = tmp_path / "run"
    run.mkdir()
    (run / "mpp_usage.json").write_text(
        json.dumps(
            {
                "elapsed_s": limit - 2,
                "cpu_s": 10,
                "peak_memory_mb": 100,
                "nodes": 1,
                "cpus_per_node": 4,
            }
        )
    )
    gateway.set_output(flow, lambda j: j.uuid == uuid, {}, run_dir=run)
    gateway.set_jobs(flow, lambda j: True, "FAILED", error="killed")
    gateway.set_flow(flow, "FAILED")
    cid = calc["calculation_id"]
    assert (
        client.get(f"/api/v1/calculations/{cid}/").json()["calculation"]["outcome"]
        == "walltime_exceeded"
    )
    assert (
        client.post(f"/api/v1/calculations/{cid}/retry/", format="json").status_code
        == 200
    )
    cap = int(settings.CLUSTER_LIMITS["MAX_WALLTIME_HOURS"] * 3600)
    assert gateway.time_limits[uuid, index] == min(cap, 2 * limit)


def test_custodian_output_validation_is_not_an_input_error():
    from backend.engines.workflow.status import classify_failure
    from shared.enums import ScientificOutcome

    msg = "custodian.custodian.ValidationError: Validation failed: Cp2kOutputValidator"
    assert classify_failure([msg]) == ScientificOutcome.EXECUTION_ERROR
    assert (
        classify_failure(["pydantic ValidationError: invalid input"])
        == ScientificOutcome.INPUT_ERROR
    )
