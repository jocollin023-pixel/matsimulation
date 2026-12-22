"""Plan and jobflow Flow for a custom workflow (next.md D). No Django imports.

Each step becomes one job of :func:`run_custom_step`. A step's structure comes from the
step it ``uses`` for "structure", or from the calculation's material. Charge densities,
wavefunctions and result files ("files", keyed ``files:<step>``) are passed as the
producing job's directory. The plan reuses the engine's DAG layout and fingerprints,
with the user's resources as the estimate.
"""

from __future__ import annotations

from pathlib import Path

from jobflow import job

from backend.engines.workflow.adapters.base import (
    BuiltWorkflow,
    Estimate,
    StageEstimate,
)
from backend.engines.workflow.custom.runners import copy_result_files, get_runner
from backend.engines.workflow.custom.validate import dependencies
from backend.engines.workflow.dag import topological_order
from backend.engines.workflow.planner import PlanStage, WorkflowPlan, _fingerprint

WORKFLOW_VERSION = "custom/1"


def build_plan(
    steps: list[dict],
    *,
    structure_hash: str,
    cores_per_node: int,
    credits_per_core_hour: float = 1.0,
) -> WorkflowPlan:
    deps = dependencies(steps)
    by_key = {s["key"]: s for s in steps}
    fingerprints: dict[str, str] = {}
    stages, estimates = [], []
    for key in topological_order(deps):
        s = by_key[key]
        nodes = int((s.get("resources") or {}).get("nodes", 1))
        hours = float((s.get("resources") or {}).get("walltime_hours", 1))
        cores = nodes * cores_per_node
        fingerprints[key] = _fingerprint(
            {
                "custom": WORKFLOW_VERSION,
                "program": s["program_id"],
                "method": s.get("method_id"),
                "files": s["files"],
                "uses": s.get("uses") or [],
                "structure": structure_hash,
                "upstream": [fingerprints[d] for d in deps[key]],
            }
        )
        stages.append(
            PlanStage(
                key=key,
                label=s.get("label") or key,
                properties=[key],
                depends_on=deps[key],
                jobs=1,
                nodes=nodes,
                cores=cores,
                walltime_hours_per_job=hours,
                core_hours=cores * hours,
                fingerprint=fingerprints[key],
            )
        )
        estimates.append(
            StageEstimate(
                key=key,
                label=s.get("label") or key,
                properties=[key],
                depends_on=deps[key],
                jobs=1,
                core_hours_per_job=cores * hours,
                nodes=nodes,
                cores=cores,
                walltime_hours_per_job=hours,
            )
        )
    total = sum(e.core_hours for e in estimates)
    runtime = _longest_path(deps, {s.key: s.walltime_hours_per_job for s in stages})
    estimate = Estimate(
        stages=estimates,
        total_core_hours=total,
        estimated_runtime_hours=runtime,
        credits=total * credits_per_core_hour,
        notes=[
            "Custom workflow: resources are the ones you set; inputs are run as"
            " written."
        ],
    )
    return WorkflowPlan(
        program_id="custom",
        workflow_version=WORKFLOW_VERSION,
        stages=stages,
        estimate=estimate,
        property_stages={s.key: [s.key] for s in stages},
    )


def _longest_path(deps: dict[str, list[str]], hours: dict[str, float]) -> float:
    finish: dict[str, float] = {}
    for key in topological_order(deps):
        finish[key] = hours[key] + max((finish[d] for d in deps[key]), default=0.0)
    return max(finish.values(), default=0.0)


@job
def run_custom_step(
    program_id: str, files: dict, structure: dict, upstream: dict, method_settings: dict
) -> dict:
    """Run one hand-edited step in the job's directory (on the compute node)."""
    runner = get_runner(program_id)
    # earlier steps' result files first: the inputs win
    copy_result_files(upstream, Path.cwd(), runner)
    return runner.run(files, structure, upstream, Path.cwd(), method_settings)


def build_custom_workflow(
    steps: list[dict], structure, name: str, method_settings: dict[str, dict]
) -> BuiltWorkflow:
    from jobflow import Flow

    deps = dependencies(steps)
    by_key = {s["key"]: s for s in steps}
    jobs_by_key: dict = {}
    job_stages, compute_jobs, jobs = {}, {}, []
    for key in topological_order(deps):
        s = by_key[key]
        uses = s.get("uses") or []
        source = next((u["step"] for u in uses if u["output"] == "structure"), None)
        step_structure = (
            jobs_by_key[source].output["output"]["structure"]
            if source
            else structure.as_dict()
        )
        upstream = {
            ("files:" + u["step"] if u["output"] == "files" else u["output"]): (
                jobs_by_key[u["step"]].output["dir_name"]
            )
            for u in uses
            if u["output"] != "structure"
        }
        # Steps that only need another step's files still wait for it.
        for u in uses:
            if u["output"] == "structure" and u["step"] != source:
                upstream.setdefault(
                    "_after_" + u["step"], jobs_by_key[u["step"]].output["dir_name"]
                )
        j = run_custom_step(
            s["program_id"],
            s["files"],
            step_structure,
            upstream,
            method_settings.get(key) or {},
        )
        j.name = key
        jobs.append(j)
        jobs_by_key[key] = j
        job_stages[j.uuid] = key
        compute_jobs[key] = [j]
    return BuiltWorkflow(
        flow=Flow(jobs, name=name),
        job_stages=job_stages,
        compute_jobs=compute_jobs,
        dynamic_filters={},
    )
