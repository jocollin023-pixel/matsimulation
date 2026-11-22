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
    abc: tuple[float, float, float]                 # Å
    angles: tuple[float, float, float]              # degrees
    reciprocal_abc: tuple[float, float, float]      # Å⁻¹, including 2π (VASP KSPACING convention)
    volume: float                                   # Å³
    spacegroup_number: int
    n_inequivalent_sites: int

    @classmethod
    def from_dict(cls, d: dict) -> "StructureFacts":
        return cls(
            n_sites=int(d["n_sites"]), elements=tuple(d["elements"]), abc=tuple(d["abc"]),
            angles=tuple(d["angles"]), reciprocal_abc=tuple(d["reciprocal_abc"]), volume=float(d["volume"]),
            spacegroup_number=int(d["spacegroup_number"]), n_inequivalent_sites=int(d["n_inequivalent_sites"]),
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
            "stages": [{**asdict(s), "core_hours": round(s.core_hours, 2)} for s in self.stages],
            "total_core_hours": round(self.total_core_hours, 2),
            "estimated_runtime_hours": round(self.estimated_runtime_hours, 2),
            "credits": round(self.credits, 1),
            "notes": self.notes,
        }


def round_walltime(hours: float) -> float:
    """Round up to the next quarter hour (minimum 15 minutes)."""
    return max(0.25, math.ceil(hours * 4) / 4)


class ProgramAdapter(ABC):
    program_id: str

    @abstractmethod
    def check_request(self, request: CalculationRequest, limits: ClusterLimits) -> tuple[list[Issue], list[Issue]]:
        """Program-specific checks. Returns (errors, warnings)."""

    @abstractmethod
    def estimate(self, request: CalculationRequest, limits: ClusterLimits) -> Estimate:
        """Resource, runtime and credit estimate for a request that passed validation."""
