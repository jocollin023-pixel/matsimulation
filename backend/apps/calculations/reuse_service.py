"""Starting a calculation from the optimized geometry of an earlier one.

Several jobs on the same material often begin with the same geometry optimization.
When the plan finds a completed optimization with an identical fingerprint (same
structure, program, workflow version, method and optimization settings) in the same
project, the user is asked whether to reuse it. If they agree, the request names the
earlier calculation (``reuse_relax_from``); the new calculation then skips the stage
and starts from the optimized structure.

The structure is copied into the new calculation (``doc["reuse"]``), so retries and
rebuilds do not depend on the earlier calculation still existing.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.apps.calculations.repository import CalculationRepository

REUSABLE_STAGE = "relax"


class ReuseNotPossible(Exception):
    """The named calculation cannot provide the stage; the message says why."""


@dataclass(frozen=True)
class StageReuse:
    stage: str
    calculation_id: str
    fingerprint: str
    structure: dict  # pymatgen Structure dict

    def to_record(self) -> dict:
        return {
            "stage": self.stage,
            "calculation_id": self.calculation_id,
            "fingerprint": self.fingerprint,
            "structure": self.structure,
        }

    @classmethod
    def from_record(cls, record: dict | None) -> StageReuse | None:
        if not record:
            return None
        return cls(
            stage=record["stage"],
            calculation_id=record["calculation_id"],
            fingerprint=record["fingerprint"],
            structure=record["structure"],
        )


def candidate(plan) -> str | None:
    """Calculation holding a completed geometry optimization identical to the plan's,
    or None."""
    stage = next((s for s in plan.stages if s.key == REUSABLE_STAGE), None)
    return stage.reusable_from if stage else None


def resolve(owner_id: str, scope: dict, plan, source_id: str) -> StageReuse:
    """Check that ``source_id`` (one of the owner's calculations within ``scope``)
    holds a completed geometry optimization identical to the one ``plan`` would run,
    and read its optimized structure."""
    # results_service imports submission_service, which imports this module
    from backend.apps.calculations import results_service

    stage = next((s for s in plan.stages if s.key == REUSABLE_STAGE), None)
    if stage is None:
        raise ReuseNotPossible(
            "This request has no geometry optimization that could be reused."
        )
    source = CalculationRepository().get_with_completed_stage(
        owner_id, source_id, stage.fingerprint, scope
    )
    if source is None:
        raise ReuseNotPossible(
            f"{source_id} has no completed geometry optimization with the same"
            " structure, program, method and settings in this project."
        )
    structure = results_service.structures(source)["stages"].get(REUSABLE_STAGE)
    if not structure:
        raise ReuseNotPossible(
            f"The optimized structure of {source_id} could not be read."
        )
    return StageReuse(
        stage=REUSABLE_STAGE,
        calculation_id=source_id,
        fingerprint=stage.fingerprint,
        structure=structure,
    )
