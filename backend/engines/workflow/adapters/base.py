"""Program adapter interface (webapp.md 6.3) and the data passed to adapters.

Phase 2 covers request checks and resource estimation. Phase 3 adds input
generation, workflow construction, output parsing and result normalization.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class StructureFacts:
    """Structure summary computed once at upload (no pymatgen needed afterwards)."""

    n_sites: int
    elements: tuple[str, ...]
    abc: tuple[float, float, float]  # Å
    angles: tuple[float, float, float]  # degrees
    # Å⁻¹, including 2π (VASP KSPACING convention)
    reciprocal_abc: tuple[float, float, float]
    volume: float  # Å³
    spacegroup_number: int
    n_inequivalent_sites: int

    @classmethod
    def from_dict(cls, d: dict) -> StructureFacts:
        return cls(
            n_sites=int(d["n_sites"]),
            elements=tuple(d["elements"]),
            abc=tuple(d["abc"]),
            angles=tuple(d["angles"]),
            reciprocal_abc=tuple(d["reciprocal_abc"]),
            volume=float(d["volume"]),
            spacegroup_number=int(d["spacegroup_number"]),
            n_inequivalent_sites=int(d["n_inequivalent_sites"]),
        )


@dataclass(frozen=True)
class ClusterLimits:
    """Application policy limits (webapp.md 5.6); real limits are enforced by SLURM."""

    cores_per_node: int
    max_nodes: int
    max_concurrent_jobs: int
    max_walltime_hours: float
    single_node_walltime_hours: float  # above this a job is spread over more nodes


@dataclass
class CalculationRequest:
    program: dict
    properties: list[dict]
    method: dict
    profile: dict
    parameters: dict[str, Any]
    structure: StructureFacts
    # stage key -> fingerprint of a completed stage of an earlier calculation that
    # this one starts from instead of running the stage again (e.g. "relax")
    reused_stages: dict[str, str] = field(default_factory=dict)

    @property
    def property_ids(self) -> list[str]:
        return [p["property_id"] for p in self.properties]


@dataclass
class Issue:
    field: str
    message: str

    def to_dict(self) -> dict:
        return {"field": self.field, "message": self.message}


@dataclass
class StageEstimate:
    key: str
    label: str
    properties: list[str]
    depends_on: list[str]
    jobs: int
    core_hours_per_job: float
    nodes: int
    cores: int
    walltime_hours_per_job: float
    memory_mb_per_job: float | None = (
        None  # predicted peak memory of one job (measured data only)
    )
    basis: str = (
        "default"  # "measured", "measured:method" or "default" (catalog numbers)
    )
    samples: int = 0  # measured jobs behind the estimate
    features: dict = field(default_factory=dict)

    @property
    def core_hours(self) -> float:
        return self.core_hours_per_job * self.jobs


@dataclass
class Estimate:
    stages: list[StageEstimate]
    total_core_hours: float
    estimated_runtime_hours: float
    credits: float
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "stages": [
                {**asdict(s), "core_hours": round(s.core_hours, 2)} for s in self.stages
            ],
            "total_core_hours": round(self.total_core_hours, 2),
            "estimated_runtime_hours": round(self.estimated_runtime_hours, 2),
            "credits": round(self.credits, 1),
            "notes": self.notes,
        }


def round_walltime(hours: float) -> float:
    """Round up to the next quarter hour (minimum 15 minutes)."""
    return max(0.25, math.ceil(hours * 4) / 4)


@dataclass
class BuiltWorkflow:
    """A jobflow Flow plus where each job belongs.

    * ``job_stages``: uuid -> stage key, for every job known at build time.
    * ``compute_jobs``: stage key -> the jobs that run the program (get stage
      resources).
    * ``dynamic_filters``: stage key -> job-name filter for compute jobs created at
      runtime. Every other job is a light helper (parsing, analysis, bookkeeping).
    """

    flow: Any
    job_stages: dict[str, str]
    compute_jobs: dict[str, list[Any]] = field(default_factory=dict)
    dynamic_filters: dict[str, str] = field(default_factory=dict)


@dataclass
class WorkflowParts:
    """The pieces of a BuiltWorkflow collected while an adapter builds its flow.

    ``add`` registers a compute job of a stage; flows built by atomate2 makers (phonons,
    elastic, EOS) are appended to ``jobs`` directly and their jobs assigned in
    ``job_stages``. With ``name_by_stage`` (the default) ``add`` names each job after
    its stage; otherwise the job keeps its maker's name unless one is given.
    """

    name_by_stage: bool = True
    jobs: list[Any] = field(default_factory=list)
    job_stages: dict[str, str] = field(default_factory=dict)
    compute_jobs: dict[str, list[Any]] = field(default_factory=dict)
    dynamic_filters: dict[str, str] = field(default_factory=dict)

    def add(self, job, stage: str, name: str | None = None):
        if name or self.name_by_stage:
            job.name = name or stage
        self.jobs.append(job)
        self.job_stages[job.uuid] = stage
        self.compute_jobs.setdefault(stage, []).append(job)
        return job

    def build(self, name: str) -> BuiltWorkflow:
        from jobflow import Flow

        return BuiltWorkflow(
            flow=Flow(self.jobs, name=name),
            job_stages=self.job_stages,
            compute_jobs=self.compute_jobs,
            dynamic_filters=self.dynamic_filters,
        )


@dataclass(frozen=True)
class JobResources:
    worker_kind: str  # "single" or "multi"
    nodes: int
    processes_per_node: int
    time_limit_seconds: int

    def to_dict(self) -> dict:
        return {
            "worker_kind": self.worker_kind,
            "nodes": self.nodes,
            "processes_per_node": self.processes_per_node,
            "time_limit_seconds": self.time_limit_seconds,
        }


HELPER_RESOURCES = JobResources(
    worker_kind="single", nodes=1, processes_per_node=1, time_limit_seconds=1800
)


def stage_resources(stage: Any, limits: ClusterLimits) -> JobResources:
    hours = min(stage.walltime_hours_per_job, limits.max_walltime_hours)
    if stage.cores <= 1:
        return JobResources("single", 1, 1, int(math.ceil(hours * 3600)))
    return JobResources(
        worker_kind="multi" if stage.nodes > 1 else "single",
        nodes=stage.nodes,
        processes_per_node=limits.cores_per_node,
        time_limit_seconds=int(math.ceil(hours * 3600)),
    )


class ProgramAdapter(ABC):
    program_id: str
    workflow_version: (
        str  # bump when generated workflows change; part of every stage fingerprint
    )

    @abstractmethod
    def check_request(
        self, request: CalculationRequest, limits: ClusterLimits
    ) -> tuple[list[Issue], list[Issue]]:
        """Program-specific checks. Returns (errors, warnings)."""

    @abstractmethod
    def estimate(self, request: CalculationRequest, limits: ClusterLimits) -> Estimate:
        """Resource, runtime and credit estimate for a request that passed
        validation."""

    @abstractmethod
    def stage_parameters(
        self, stage_key: str, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        """The parameters that influence one stage's result (used in the stage
        fingerprint)."""

    @abstractmethod
    def build_workflow(
        self,
        request: CalculationRequest,
        stage_keys: list[str],
        structure: Any,
        name: str,
    ) -> BuiltWorkflow:
        """Construct the jobflow Flow for the planned stages (atomate2 where
        supported)."""

    @abstractmethod
    def stage_for_job_name(self, job_name: str) -> str | None:
        """Stage of a job created at runtime (unknown uuid), from its name."""


def resource_assignments(
    built: BuiltWorkflow, stages: list[Any], limits: ClusterLimits
) -> tuple[list[tuple[Any, JobResources]], list[tuple[str, JobResources]]]:
    """(job, resources) for compute jobs and (name filter, resources) for dynamic
    jobs, per planned stage."""
    by_key = {s.key: s for s in stages}
    static = [
        (job, stage_resources(by_key[key], limits))
        for key, jobs in built.compute_jobs.items()
        if key in by_key
        for job in jobs
    ]
    dynamic = [
        (flt, stage_resources(by_key[key], limits))
        for key, flt in built.dynamic_filters.items()
        if key in by_key
    ]
    return static, dynamic
