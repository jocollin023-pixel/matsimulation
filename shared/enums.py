"""Application-wide enumerations (webapp.md sections 4.1 and 6.5).

Stdlib only, so both the Dash frontend and the Django backend can import it.
"""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    USER = "user"  # calculations need administrator approval before they are queued
    EXPERT = "expert"  # submits without approval; sees calculations shared with them
    ADMIN = "admin"


# Role hierarchy for "at least this role" checks (service and navigation visibility).
ROLE_RANK: dict[str, int] = {
    UserRole.USER: 0,
    UserRole.EXPERT: 50,
    UserRole.ADMIN: 100,
}


def role_at_least(role: str | None, minimum: str) -> bool:
    """True when ``role`` ranks at or above ``minimum``. Unknown roles rank lowest."""
    return ROLE_RANK.get(role or "", -1) >= ROLE_RANK[minimum]


class AccountStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class WorkflowStatus(StrEnum):
    """Application-level workflow status. Kept separate from scientific outcome."""

    DRAFT = "draft"
    PENDING_APPROVAL = (  # waiting for an administrator (users' submissions)
        "pending_approval"
    )
    REJECTED = "rejected"  # an administrator declined it; never queued
    SUBMITTED = "submitted"
    VALIDATING = "validating"
    QUEUED = "queued"
    RUNNING = "running"
    PARTIALLY_COMPLETED = "partially_completed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLATION_REQUESTED = "cancellation_requested"
    CANCELLED = "cancelled"
    RECOVERY_REQUIRED = "recovery_required"


class ScientificOutcome(StrEnum):
    SUCCESS = "success"
    PARTIAL_SUCCESS = "partial_success"
    INPUT_ERROR = "input_error"
    CONVERGENCE_ERROR = "convergence_error"
    EXECUTION_ERROR = "execution_error"
    OUT_OF_MEMORY = "out_of_memory"
    WALLTIME_EXCEEDED = "walltime_exceeded"
    NUMERICAL_INSTABILITY = "numerical_instability"
    MISSING_DEPENDENCY = "missing_dependency"
    POST_PROCESSING_ERROR = "post_processing_error"
    UNKNOWN = "unknown"


# Dashboard counters (webapp.md 4.2) -> the workflow statuses they include.
DASHBOARD_STATUS_GROUPS: dict[str, tuple[WorkflowStatus, ...]] = {
    "pending": (WorkflowStatus.PENDING_APPROVAL,),
    "queued": (
        WorkflowStatus.SUBMITTED,
        WorkflowStatus.VALIDATING,
        WorkflowStatus.QUEUED,
    ),
    "running": (WorkflowStatus.RUNNING, WorkflowStatus.CANCELLATION_REQUESTED),
    "completed": (WorkflowStatus.COMPLETED, WorkflowStatus.PARTIALLY_COMPLETED),
    "failed": (WorkflowStatus.FAILED, WorkflowStatus.RECOVERY_REQUIRED),
}

TERMINAL_STATUSES: frozenset[WorkflowStatus] = frozenset(
    {
        WorkflowStatus.COMPLETED,
        WorkflowStatus.PARTIALLY_COMPLETED,
        WorkflowStatus.FAILED,
        WorkflowStatus.CANCELLED,
        WorkflowStatus.REJECTED,
    }
)
