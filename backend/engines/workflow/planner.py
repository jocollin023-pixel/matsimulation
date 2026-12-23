"""Central workflow planner (webapp.md 6.1 steps 7-11, 6.2, 6.4).

The planner turns a validated request into a DAG of stages:
* Each stage appears once, even when several properties need it (shared prerequisite).
* Each stage gets a fingerprint covering the exact structure, program and
  workflow version, method, every parameter that affects that stage, and the
  fingerprints of its upstream stages. Two stages are interchangeable only when
  their fingerprints are equal, never merely because the formula matches.

Reuse is reported as *candidates* (a completed stage with an identical
fingerprint). A candidate geometry optimization can be reused on request: the stage
is left out of the plan (``CalculationRequest.reused_stages``) and the workflow starts
from the optimized structure; the plan lists it under ``reused_stages``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.engines.workflow.adapters.base import (
    CalculationRequest,
    ClusterLimits,
    Estimate,
    ProgramAdapter,
)
from backend.engines.workflow.dag import layout, topological_order


@dataclass
class PlanStage:
    key: str
    label: str
    properties: list[str]
    depends_on: list[str]
    jobs: int
    nodes: int
    cores: int
    walltime_hours_per_job: float
    core_hours: float
    fingerprint: str
    reusable_from: str | None = (
        None  # calculation id holding an identical completed stage
    )

    @property
    def shared(self) -> bool:
        return len(self.properties) > 1

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "properties": self.properties,
            "depends_on": self.depends_on,
            "jobs": self.jobs,
            "nodes": self.nodes,
            "cores": self.cores,
            "walltime_hours_per_job": self.walltime_hours_per_job,
            "core_hours": round(self.core_hours, 2),
            "fingerprint": self.fingerprint,
            "shared": self.shared,
            "reusable_from": self.reusable_from,
        }


@dataclass
class WorkflowPlan:
    program_id: str
    workflow_version: str
    stages: list[PlanStage]
    estimate: Estimate
    property_stages: dict[str, list[str]] = field(default_factory=dict)
    # stages taken from earlier calculations: [{key, label, calculation_id}]
    reused_stages: list[dict] = field(default_factory=list)

    def stage(self, key: str) -> PlanStage:
        return next(s for s in self.stages if s.key == key)

    def to_dict(self) -> dict:
        graph = {s.key: s.depends_on for s in self.stages}
        positions = layout(graph)
        return {
            "program_id": self.program_id,
            "workflow_version": self.workflow_version,
            "stages": [
                {**s.to_dict(), "position": positions[s.key]} for s in self.stages
            ],
            "edges": [[d, s.key] for s in self.stages for d in s.depends_on],
            "property_stages": self.property_stages,
            "reused_stages": self.reused_stages,
            "estimate": self.estimate.to_dict(),
        }


def _fingerprint(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def build_plan(
    adapter: ProgramAdapter,
    request: CalculationRequest,
    limits: ClusterLimits,
    *,
    structure_hash: str,
    find_reusable: Callable[[str], str | None] | None = None,
    reused_from: dict[str, str] | None = None,
) -> WorkflowPlan:
    """``reused_from`` names the calculation (stage key -> calculation id) behind each
    of ``request.reused_stages``."""
    estimate = adapter.estimate(request, limits)
    by_key = {s.key: s for s in estimate.stages}
    order = topological_order({s.key: s.depends_on for s in estimate.stages})

    fingerprints: dict[str, str] = {}
    stages: list[PlanStage] = []
    for key in order:
        s = by_key[key]
        payload = {
            "program": request.program["program_id"],
            "workflow_version": adapter.workflow_version,
            "structure": structure_hash,
            "method": request.method["method_id"],
            "method_settings": request.method.get("program_settings"),
            "stage": key,
            "parameters": adapter.stage_parameters(key, request.parameters),
            "upstream": [fingerprints[d] for d in s.depends_on],
        }
        if request.reused_stages:
            # the stage runs on a structure from an earlier calculation
            payload["starts_from"] = request.reused_stages
        fingerprints[key] = _fingerprint(payload)
        stages.append(
            PlanStage(
                key=key,
                label=s.label,
                properties=s.properties,
                depends_on=s.depends_on,
                jobs=s.jobs,
                nodes=s.nodes,
                cores=s.cores,
                walltime_hours_per_job=s.walltime_hours_per_job,
                core_hours=s.core_hours,
                fingerprint=fingerprints[key],
                reusable_from=(
                    find_reusable(fingerprints[key]) if find_reusable else None
                ),
            )
        )

    property_stages = {
        p: [s.key for s in stages if p in s.properties] for p in request.property_ids
    }
    return WorkflowPlan(
        program_id=request.program["program_id"],
        workflow_version=adapter.workflow_version,
        stages=stages,
        estimate=estimate,
        property_stages=property_stages,
        reused_stages=[
            {
                "key": key,
                "label": getattr(adapter, "stage_labels", {}).get(key, key),
                "calculation_id": calculation_id,
            }
            for key, calculation_id in (reused_from or {}).items()
        ],
    )
