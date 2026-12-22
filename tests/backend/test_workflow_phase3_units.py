"""Unit tests: DAG, status mapping, VASP INCAR mapping, atomate2 flow construction,
resource assignment."""

import warnings

import pytest

from backend.engines.workflow.adapters.base import (
    CalculationRequest,
    ClusterLimits,
    resource_assignments,
)
from backend.engines.workflow.adapters.vasp import catalog
from backend.engines.workflow.adapters.vasp.adapter import VaspAdapter
from backend.engines.workflow.adapters.vasp.inputs import (
    base_incar,
    nscf_incar,
    reciprocal_density,
    relax_incar,
)
from backend.engines.workflow.adapters.vasp.workflow import stage_for_job_name
from backend.engines.workflow.dag import CycleError, layers, topological_order
from backend.engines.workflow.parameters import resolve_defaults, schema_for
from backend.engines.workflow.planner import build_plan
from backend.engines.workflow.status import (
    aggregate_stage_state,
    classify_failure,
    derive_status,
)
from backend.engines.workflow.structures import facts_and_summary
from shared.enums import ScientificOutcome, WorkflowStatus

from . import structures as st

METHODS = {m["method_id"]: m for m in catalog.METHODS}
LIMITS = ClusterLimits(
    cores_per_node=32,
    max_nodes=8,
    max_concurrent_jobs=8,
    max_walltime_hours=48,
    single_node_walltime_hours=12,
)


def request_for(props, method="pbe", **overrides):
    structure = st.silicon()
    facts, _ = facts_and_summary(structure, 0.1)
    properties = [p for p in catalog.PROPERTIES if p["property_id"] in props]
    schema = schema_for(catalog.PROGRAM["parameter_schema"], props)
    params = {**resolve_defaults(schema, catalog.PROFILES[1]["defaults"]), **overrides}
    return structure, CalculationRequest(
        catalog.PROGRAM, properties, METHODS[method], catalog.PROFILES[1], params, facts
    )


# --- DAG ------------------------------------------------------------------------------


def test_topological_order_and_layers():
    graph = {
        "relax": [],
        "static": ["relax"],
        "line": ["static"],
        "uniform": ["static"],
        "ph": ["relax"],
    }
    order = topological_order(graph)
    assert order.index("relax") < order.index("static") < order.index("line")
    assert layers(graph) == {"relax": 0, "static": 1, "ph": 1, "line": 2, "uniform": 2}
    with pytest.raises(CycleError):
        topological_order({"a": ["b"], "b": ["a"]})
    with pytest.raises(ValueError):
        topological_order({"a": ["missing"]})


# --- status mapping -------------------------------------------------------------------


def test_stage_aggregation():
    assert aggregate_stage_state(["COMPLETED", "COMPLETED"]) == "completed"
    assert aggregate_stage_state(["COMPLETED", "RUNNING"]) == "running"
    assert aggregate_stage_state(["COMPLETED", "REMOTE_ERROR", "RUNNING"]) == "failed"
    assert (
        aggregate_stage_state(["WAITING"]) == "queued"
        and aggregate_stage_state([]) == "queued"
    )


@pytest.mark.parametrize(
    "error,outcome",
    [
        ("CANCELLED DUE TO TIME LIMIT", ScientificOutcome.WALLTIME_EXCEEDED),
        (
            "slurmstepd: error: Detected 1 oom-kill event",
            ScientificOutcome.OUT_OF_MEMORY,
        ),
        ("NonConvergingErrorHandler: unconverged", ScientificOutcome.CONVERGENCE_ERROR),
        ("ZBRENT: fatal error in bracketing", ScientificOutcome.NUMERICAL_INSTABILITY),
        ("vasp_std: command not found", ScientificOutcome.MISSING_DEPENDENCY),
        ("something odd happened", ScientificOutcome.EXECUTION_ERROR),
        ("", ScientificOutcome.UNKNOWN),
    ],
)
def test_failure_classification(error, outcome):
    assert classify_failure([error]) == outcome


def _jobs(**states):
    return {k: [{"state": v, "error": None}] for k, v in states.items()}


def test_derive_status_cases():
    props = {
        "band_structure": ["relax", "static", "nscf_line"],
        "dos": ["relax", "static", "nscf_uniform"],
    }
    d = derive_status(
        flow_state="READY",
        jobs_by_stage=_jobs(relax="READY"),
        property_stages=props,
        cancellation_requested=False,
    )
    assert d.status == WorkflowStatus.QUEUED
    d = derive_status(
        flow_state="RUNNING",
        jobs_by_stage=_jobs(relax="RUNNING", static="WAITING"),
        property_stages=props,
        cancellation_requested=False,
    )
    assert d.status == WorkflowStatus.RUNNING and d.stage_states == {
        "relax": "running",
        "static": "queued",
    }
    d = derive_status(
        flow_state="RUNNING",
        jobs_by_stage=_jobs(relax="RUNNING"),
        property_stages=props,
        cancellation_requested=True,
    )
    assert d.status == WorkflowStatus.CANCELLATION_REQUESTED
    d = derive_status(
        flow_state="STOPPED",
        jobs_by_stage=_jobs(relax="USER_STOPPED"),
        property_stages=props,
        cancellation_requested=True,
    )
    assert d.status == WorkflowStatus.CANCELLED
    d = derive_status(
        flow_state="FAILED",
        jobs_by_stage=_jobs(
            relax="COMPLETED",
            static="COMPLETED",
            nscf_line="COMPLETED",
            nscf_uniform="FAILED",
        ),
        property_stages=props,
        cancellation_requested=False,
    )
    assert (
        d.status == WorkflowStatus.PARTIALLY_COMPLETED
        and d.completed_properties == ["band_structure"]
    )
    assert (
        derive_status(
            flow_state=None,
            jobs_by_stage={},
            property_stages=props,
            cancellation_requested=False,
        ).status
        == WorkflowStatus.RECOVERY_REQUIRED
    )


# --- VASP inputs ----------------------------------------------------------------------


def test_incar_mapping_per_method():
    _, r = request_for(["static"])
    params = r.parameters
    pbe = base_incar(params, METHODS["pbe"])
    assert pbe["ENCUT"] == 520 and pbe["KSPACING"] == 0.25 and pbe["GGA"] == "PE"
    assert base_incar(params, METHODS["pbesol"])["GGA"] == "PS"
    r2 = base_incar(params, METHODS["r2scan"])
    assert r2["METAGGA"] == "R2SCAN" and r2["GGA"] is None and r2["LASPH"] is True
    hse = base_incar(params, METHODS["hse06"])
    assert hse["LHFCALC"] is True and hse["HFSCREEN"] == 0.2 and hse["ALGO"] == "All"
    assert relax_incar(params, METHODS["pbe"])["EDIFFG"] == params["ediffg"]
    assert "KSPACING" not in nscf_incar(params, METHODS["pbe"])
    assert reciprocal_density(0.2) == 125 and reciprocal_density(0.1) == 1000


def test_method_settings_cannot_inject_arbitrary_tags():
    _, r = request_for(["static"])
    evil = {"program_settings": {"GGA": "PS", "LWAVE": True, "SYSTEM": "rm -rf /"}}
    incar = base_incar(r.parameters, evil)
    assert incar["GGA"] == "PS" and "LWAVE" not in incar and "SYSTEM" not in incar


def test_generated_incar_contains_user_settings():
    """Real atomate2 input generation (POTCAR.spec only; no pseudopotential files
    needed)."""
    structure, r = request_for(["relaxation"], method="pbesol")
    built = VaspAdapter().build_workflow(r, ["relax"], structure, "calc-test")
    relax = built.compute_jobs["relax"][0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        incar = relax.maker.input_set_generator.get_input_set(
            structure, potcar_spec=True
        ).incar
    assert (
        incar["ENCUT"] == 520
        and incar["GGA"].upper() == "PS"
        and incar["EDIFFG"] == r.parameters["ediffg"]
    )
    assert incar["KSPACING"] == 0.25 and incar["ISIF"] == 3


# --- flow construction ----------------------------------------------------------------


def test_flow_shares_stages_and_maps_jobs():
    structure, r = request_for(["band_structure", "dos", "phonons"])
    adapter = VaspAdapter()
    plan = build_plan(adapter, r, LIMITS, structure_hash="h")
    built = adapter.build_workflow(r, [s.key for s in plan.stages], structure, "calc-x")
    names = [j.name for j in built.flow.jobs]
    # shared stages built once
    assert names.count("relax") == 1 and names.count("static") == 1
    assert set(built.compute_jobs) == {"relax", "static", "nscf_line", "nscf_uniform"}
    assert built.dynamic_filters == {"phonon_displacement": "phonon static"}
    assert set(built.job_stages.values()) == {
        "relax",
        "static",
        "nscf_line",
        "nscf_uniform",
        "phonon_displacement",
        "phonon_analysis",
    }
    static = built.compute_jobs["static"][0]
    nscf = built.compute_jobs["nscf_line"][0]
    # non-SCF starts from the static run
    assert static.uuid in {ref.uuid for ref in nscf.input_references}

    job_res, dyn_res = resource_assignments(built, plan.stages, LIMITS)
    assert len(job_res) == 4 and dyn_res[0][0] == "phonon static"
    assert all(
        r.processes_per_node == 32 and r.time_limit_seconds >= 900 for _, r in job_res
    )


def test_phonon_displacement_kpoints_follow_kspacing():
    structure, r = request_for(["phonons"])
    built = VaspAdapter().build_workflow(
        r, ["relax", "phonon_displacement", "phonon_analysis"], structure, "c"
    )
    phonon_flow = built.flow.jobs[-1]
    gens = [j for j in phonon_flow.jobs if j.name == "run_phonon_displacements"]
    disp_maker = gens[0].function_kwargs["phonon_maker"]
    gen = disp_maker.input_set_generator
    assert (
        "KSPACING" not in gen.user_incar_settings
        and gen.user_incar_settings["ENCUT"] == 520
    )
    assert gen.user_kpoints_settings == {"reciprocal_density": 64}  # 1 / 0.25^3
    with warnings.catch_warnings():
        warnings.simplefilter("error", category=UserWarning)
        warnings.filterwarnings("ignore", message=".*POTCAR.*")
        iset = gen.get_input_set(structure, potcar_spec=True)
    assert iset.kpoints is not None and "KSPACING" not in iset.incar


def test_relax_first_false_skips_relaxation():
    structure, r = request_for(["band_structure"], relax_first=False)
    adapter = VaspAdapter()
    plan = build_plan(adapter, r, LIMITS, structure_hash="h")
    built = adapter.build_workflow(r, [s.key for s in plan.stages], structure, "calc-y")
    assert [j.name for j in built.flow.jobs] == ["static", "nscf_line"]


@pytest.mark.parametrize(
    "name,stage",
    [
        ("phonon static 3/8", "phonon_displacement"),
        ("generate_frequencies_eigenvectors", "phonon_analysis"),
        ("relax", "relax"),
        ("store_inputs", None),
    ],
)
def test_stage_for_job_name(name, stage):
    assert stage_for_job_name(name) == stage
