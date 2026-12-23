"""Every modeling program in the default catalog: catalog integrity, request validation
and estimation through the API, and construction of the real atomate2 flows (no
execution).
"""

import warnings

import pytest

from backend.engines.workflow.adapters.abinit import catalog as abinit_catalog
from backend.engines.workflow.adapters.aims import catalog as aims_catalog
from backend.engines.workflow.adapters.base import (
    CalculationRequest,
    ClusterLimits,
    StructureFacts,
)
from backend.engines.workflow.adapters.cp2k import catalog as cp2k_catalog
from backend.engines.workflow.adapters.forcefields import catalog as forcefields_catalog
from backend.engines.workflow.adapters.lammps import catalog as lammps_catalog
from backend.engines.workflow.adapters.registry import ADAPTERS
from backend.engines.workflow.adapters.staged import (
    kpoints_from_density,
    kpoints_from_reciprocal_density,
)
from backend.engines.workflow.adapters.vasp import catalog as vasp_catalog
from backend.engines.workflow.parameters import validate_schema

from . import structures as st
from .helpers import upload

CATALOGS = [
    vasp_catalog,
    cp2k_catalog,
    abinit_catalog,
    aims_catalog,
    forcefields_catalog,
    lammps_catalog,
]
EXPECTED_PROPERTIES = {
    "vasp": [
        "relaxation",
        "static",
        "band_structure",
        "dos",
        "pdos",
        "charge_density",
        "phonons",
        "thermal_expansion",
        "thermal_conductivity",
        "raman_ir",
        "molecular_dynamics",
        "elastic",
        "eos",
        "formation_energy",
        "magnetism",
        "magnetic_anisotropy",
        "spin_orbit_bands",
        "optics",
        "dielectric",
        "transport",
        "polarization",
        "point_defects",
        "migration_barrier",
        "surfaces",
        "gw",
        "bse",
        "dft_u",
    ],
    "cp2k": [
        "relaxation",
        "static",
        "band_structure",
        "dos",
        "pdos",
        "charge_density",
        "phonons",
        "thermal_expansion",
        "molecular_dynamics",
        "elastic",
        "eos",
        "formation_energy",
        "magnetism",
        "optics",
        "dielectric",
        "transport",
        "polarization",
        "point_defects",
        "migration_barrier",
        "surfaces",
        "dft_u",
    ],
    "abinit": [
        "relaxation",
        "static",
        "band_structure",
        "dos",
        "pdos",
        "charge_density",
        "phonons",
        "thermal_expansion",
        "elastic",
        "eos",
        "formation_energy",
        "magnetism",
        "magnetic_anisotropy",
        "spin_orbit_bands",
        "optics",
        "dielectric",
        "transport",
        "polarization",
        "point_defects",
        "migration_barrier",
        "surfaces",
        "gw",
        "bse",
        "dft_u",
    ],
    "aims": [
        "relaxation",
        "static",
        "band_structure",
        "dos",
        "pdos",
        "charge_density",
        "phonons",
        "thermal_expansion",
        "molecular_dynamics",
        "elastic",
        "eos",
        "formation_energy",
        "magnetism",
        "spin_orbit_bands",
        "optics",
        "dielectric",
        "transport",
        "polarization",
        "point_defects",
        "migration_barrier",
        "surfaces",
        "gw",
        "dft_u",
    ],
    "forcefields": ["relaxation", "static", "phonons", "elastic", "eos"],
    "lammps": [
        "relaxation",
        "static",
        "phonons",
        "thermal_expansion",
        "thermal_conductivity",
        "molecular_dynamics",
        "elastic",
        "eos",
        "formation_energy",
        "point_defects",
        "migration_barrier",
        "surfaces",
    ],
}
LIMITS = ClusterLimits(
    cores_per_node=32,
    max_nodes=8,
    max_concurrent_jobs=8,
    max_walltime_hours=48,
    single_node_walltime_hours=12,
)
SI_FACTS = StructureFacts(
    8, ("Si",), (5.43,) * 3, (90.0,) * 3, (1.157,) * 3, 160.1, 227, 1
)


def _defaults(module) -> dict:
    return {s["key"]: s["default"] for s in module.PROGRAM["parameter_schema"]}


def _supported(module, method) -> list[dict]:
    allowed = method.get("supported_properties")
    return [
        p for p in module.PROPERTIES if allowed is None or p["property_id"] in allowed
    ]


@pytest.mark.parametrize("module", CATALOGS, ids=lambda m: m.PROGRAM_ID)
def test_catalog_integrity(module):
    program = module.PROGRAM
    adapter = ADAPTERS[program["workflow_implementation"]]
    assert adapter.program_id == program["program_id"] == module.PROGRAM_ID
    assert validate_schema(program["parameter_schema"]) == []
    keys = {s["key"] for s in program["parameter_schema"]}
    property_ids = [p["property_id"] for p in module.PROPERTIES]
    assert property_ids == EXPECTED_PROPERTIES[module.PROGRAM_ID]
    for prop in module.PROPERTIES:
        assert (
            prop["program_id"] == module.PROGRAM_ID
            and prop["validation_status"] == "testing"
        )
        assert set(prop["stages"]) <= set(adapter.stage_labels), prop["property_id"]
        for stage in prop["stages"]:
            assert stage in program["estimation_model"]["stage_core_hours"], (
                prop["property_id"],
                stage,
            )
    for stage, params in adapter.stage_parameter_keys.items():
        assert set(params) <= keys, stage
    for schema in program["parameter_schema"]:
        applies = schema.get("applies_to") or []
        assert applies == ["*"] or set(applies) <= set(property_ids), schema["key"]
    for method in module.METHODS:
        assert method["program_id"] == module.PROGRAM_ID
        assert set(method.get("supported_properties") or []) <= set(property_ids)
    for profile in module.PROFILES:
        assert set(profile["defaults"]) <= keys, profile["profile_id"]
    assert [p["profile_id"] for p in module.PROFILES][-1] == "custom"


@pytest.mark.parametrize("module", CATALOGS, ids=lambda m: m.PROGRAM_ID)
def test_every_method_builds_a_complete_flow(module):
    """Build the real atomate2 flow for all supported properties of every method;
    every job must belong to a planned stage, and every runtime job name must map
    back to its stage."""
    adapter = ADAPTERS[module.PROGRAM["workflow_implementation"]]
    params = _defaults(module)
    for method in module.METHODS:
        request = CalculationRequest(
            module.PROGRAM,
            _supported(module, method),
            method,
            module.PROFILES[1],
            params,
            SI_FACTS,
        )
        planned = adapter.required_stages(request)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            built = adapter.build_workflow(request, list(planned), st.silicon(), "test")

        def walk(flow):
            for item in flow.jobs:
                yield from walk(item) if hasattr(item, "jobs") else [item]

        jobs = list(walk(built.flow))
        assert jobs and all(
            built.job_stages.get(j.uuid) in planned for j in jobs
        ), method["method_id"]
        assert set(built.compute_jobs) | set(built.dynamic_filters) <= set(planned)
        compute_stages = {
            s
            for s in planned
            if not adapter.is_serial(s, request) or s in built.compute_jobs
        }
        for stage in compute_stages - {
            "phonon_analysis",
            "elastic_analysis",
            "eos_analysis",
        }:
            assert stage in built.compute_jobs or stage in built.dynamic_filters, (
                method["method_id"],
                stage,
            )
        for stage, name_filter in built.dynamic_filters.items():
            assert adapter.stage_for_job_name(f"{name_filter} 1/4") == stage

        estimate = adapter.estimate(request, LIMITS)
        assert [s.key for s in estimate.stages] == list(planned)
        assert estimate.total_core_hours > 0 and estimate.estimated_runtime_hours > 0


@pytest.mark.parametrize("module", CATALOGS, ids=lambda m: m.PROGRAM_ID)
def test_api_lists_program_properties_and_validates_each(
    auth_client, catalog, reference_cluster, module
):
    client, _ = auth_client()
    pid = module.PROGRAM_ID
    props = client.get(f"/api/v1/modeling-programs/{pid}/properties/").json()["results"]
    assert [p["property_id"] for p in props] == EXPECTED_PROPERTIES[pid]
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    method = next(
        m["method_id"]
        for m in module.METHODS  # a potential that covers silicon
        if "Si" in ((m.get("program_settings") or {}).get("elements") or ["Si"])
    )
    for prop in EXPECTED_PROPERTIES[pid]:
        body = client.post(
            "/api/v1/calculations/estimate/",
            {
                "material_id": mid,
                "program_id": pid,
                "properties": [prop],
                "method_id": method,
                "profile_id": "standard",
                "parameters": {},
            },
            format="json",
        ).json()
        assert body["valid"] is True, (pid, prop, body.get("errors"))
        assert body["estimate"]["total_core_hours"] > 0


def test_stages_longer_than_the_walltime_limit_are_rejected():
    """A stage whose estimated walltime per job exceeds the cluster's limit makes the
    request invalid, with the stage and both numbers in the message."""
    module = vasp_catalog
    adapter = ADAPTERS[module.PROGRAM["workflow_implementation"]]
    method = module.METHODS[0]
    md = [p for p in module.PROPERTIES if p["property_id"] == "molecular_dynamics"]
    request = CalculationRequest(
        module.PROGRAM, md, method, module.PROFILES[1], _defaults(module), SI_FACTS
    )
    small_cluster = ClusterLimits(
        cores_per_node=16,
        max_nodes=1,
        max_concurrent_jobs=1,
        max_walltime_hours=48,
        single_node_walltime_hours=12,
    )

    errors, _ = adapter.check_request(request, small_cluster)
    assert [issue.field for issue in errors] == ["parameters"]
    assert "Molecular dynamics" in errors[0].message
    assert "above the 48 h limit" in errors[0].message

    errors, _ = adapter.check_request(request, LIMITS)
    assert errors == []


def test_parameters_never_cross_programs(auth_client, catalog):
    client, _ = auth_client()
    vasp = client.get(
        "/api/v1/modeling-programs/vasp/parameters/", {"properties": "static"}
    ).json()
    cp2k = client.get(
        "/api/v1/modeling-programs/cp2k/parameters/", {"properties": "static"}
    ).json()
    assert "encut" in {p["key"] for p in vasp["parameters"]} and "encut" not in {
        p["key"] for p in cp2k["parameters"]
    }
    assert "cutoff" in {p["key"] for p in cp2k["parameters"]}
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/validate/",
        {
            "material_id": mid,
            "program_id": "cp2k",
            "properties": ["static"],
            "method_id": "pbe",
            "profile_id": "custom",
            "parameters": {"encut": 600},
        },
        format="json",
    ).json()
    assert body["valid"] is False


def test_methods_are_program_specific(auth_client, catalog):
    client, _ = auth_client()
    ff = client.get("/api/v1/modeling-programs/forcefields/methods/").json()["results"]
    assert {m["method_id"] for m in ff} == {"mace_mp_0", "chgnet", "m3gnet"}
    vasp = client.get(
        "/api/v1/modeling-programs/vasp/methods/", {"properties": "dielectric"}
    ).json()["results"]
    # no DFPT for meta-GGA or hybrids
    assert {m["method_id"] for m in vasp} == {
        "pbe",
        "pbesol",
    }


def test_kpoint_helpers():
    # 5 x 1.157 = 5.8 -> 6 per axis
    assert kpoints_from_density((1.157,) * 3, 5, even=True) == 216
    assert kpoints_from_reciprocal_density(160.1, 64) == round(64 * 248.05 / 160.1)


def test_force_field_jobs_run_as_single_process():
    adapter = ADAPTERS["forcefields"]
    module = forcefields_catalog
    request = CalculationRequest(
        module.PROGRAM,
        module.PROPERTIES,
        module.METHODS[0],
        module.PROFILES[1],
        _defaults(module),
        SI_FACTS,
    )
    assert all(
        s.cores == 1 and s.nodes == 1 for s in adapter.estimate(request, LIMITS).stages
    )


def test_exec_config_is_passed_to_compute_jobs(monkeypatch):
    from jobflow import Flow, job

    from backend.integrations.jobflow_remote import gateway as gw

    calls = []
    monkeypatch.setattr(
        "jobflow_remote.set_run_config", lambda *a, **k: calls.append(k)
    )
    monkeypatch.setattr("jobflow_remote.submit_flow", lambda *a, **k: ["uuid"])

    @job
    def add(a, b):
        return a + b

    j = add(1, 2)
    res = {
        "worker_kind": "single",
        "nodes": 1,
        "processes_per_node": 32,
        "time_limit_seconds": 3600,
    }
    spec = gw.SubmissionSpec(
        calculation_id="c1",
        workers={"single": "w1", "multi": "w2"},
        default_resources=res,
        job_resources=[(j, res)],
        dynamic_resources=[("phonon", res)],
        exec_config="cp2k_env",
    )
    gw.JobflowRemoteGateway("p").submit(Flow([j]), spec)
    assert len(calls) == 2 and all(c["exec_config"] == "cp2k_env" for c in calls)
