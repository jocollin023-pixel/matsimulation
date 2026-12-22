"""Readable explanations of failures (next.md C2). No Django imports.

``status.classify_failure`` decides the :class:`ScientificOutcome`; this module turns
that outcome (plus the raw error text) into something a user can act on: a short title,
a hint, and the raw log for whoever wants the details. More specific patterns refine the
generic message for an outcome (SCF vs. ionic convergence, a missing POTCAR vs. a
missing program, a failed SLURM node, ...).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from shared.enums import ScientificOutcome, WorkflowStatus

RAW_LIMIT = 4000


@dataclass(frozen=True)
class Explanation:
    title: str
    hint: str

    def to_dict(self, raw: str, failed_stage: str | None, outcome: str | None) -> dict:
        return {
            "title": self.title,
            "hint": self.hint,
            "raw": raw,
            "failed_stage": failed_stage,
            "outcome": outcome,
        }


BY_OUTCOME: dict[ScientificOutcome, Explanation] = {
    ScientificOutcome.WALLTIME_EXCEEDED: Explanation(
        "Out of walltime",
        "A job hit its time limit. Use a cheaper profile, a smaller k-point density or"
        " fewer properties, or ask an administrator to raise the walltime limit.",
    ),
    ScientificOutcome.OUT_OF_MEMORY: Explanation(
        "Out of memory",
        "A job needed more memory than a node has. Use a smaller cell, a lower cutoff,"
        " or a profile that spreads the job over more nodes.",
    ),
    ScientificOutcome.CONVERGENCE_ERROR: Explanation(
        "Did not converge",
        "The calculation did not reach its convergence criteria. Check the structure,"
        " try a more robust profile, or loosen the convergence thresholds.",
    ),
    ScientificOutcome.NUMERICAL_INSTABILITY: Explanation(
        "Numerical problem in the solver",
        "The electronic solver hit a numerical error, often caused by a strange"
        " geometry or too-close atoms. Retrying sometimes helps; otherwise check the"
        " structure.",
    ),
    ScientificOutcome.MISSING_DEPENDENCY: Explanation(
        "Missing file or program on the cluster",
        "A required program, module or data file was not found on the compute node."
        " This is a cluster setup problem; contact an administrator.",
    ),
    ScientificOutcome.INPUT_ERROR: Explanation(
        "Invalid input",
        "The program rejected its input. Retrying will not help: correct the parameters"
        " or the structure and submit a new calculation.",
    ),
    ScientificOutcome.POST_PROCESSING_ERROR: Explanation(
        "Results could not be read",
        "The program finished but its output could not be parsed. The files are still"
        " available on the Files tab; contact an administrator if this persists.",
    ),
    ScientificOutcome.EXECUTION_ERROR: Explanation(
        "The job failed",
        "A job stopped with an error. See the details below; retrying may help if it"
        " was a transient problem.",
    ),
    ScientificOutcome.UNKNOWN: Explanation(
        "The job failed without an error message",
        "No error text was reported. Retry, and contact an administrator if it fails"
        " again.",
    ),
}

# (outcome or None for any, pattern, explanation): first match wins.
REFINEMENTS: list[tuple[ScientificOutcome | None, re.Pattern, Explanation]] = [
    (
        None,
        re.compile(r"NODE_FAIL|node fail|NodeFail", re.I),
        Explanation(
            "A compute node failed",
            "The cluster lost the node the job ran on. This is not caused by your"
            " input: retry the calculation.",
        ),
    ),
    (
        None,
        re.compile(r"PREEMPT", re.I),
        Explanation(
            "The job was preempted",
            "The scheduler stopped the job for higher-priority work. Retry the"
            " calculation.",
        ),
    ),
    (
        ScientificOutcome.CONVERGENCE_ERROR,
        re.compile(r"NELM|electronic|SCF|scf", re.I),
        Explanation(
            "Electronic (SCF) cycle did not converge",
            "The self-consistent field loop did not converge. Try more SCF steps, a"
            " different mixing or smearing, or a more robust profile.",
        ),
    ),
    (
        ScientificOutcome.CONVERGENCE_ERROR,
        re.compile(r"NSW|ionic|relax|BFGS|geometry", re.I),
        Explanation(
            "Geometry optimization did not converge",
            "The relaxation used all of its ionic steps. Start from a better structure"
            " or allow more steps.",
        ),
    ),
    (
        ScientificOutcome.MISSING_DEPENDENCY,
        re.compile(r"POTCAR|pseudo|UPF", re.I),
        Explanation(
            "Pseudopotential not found",
            "A pseudopotential (POTCAR/UPF) for one of the elements is not installed on"
            " the cluster. Contact an administrator.",
        ),
    ),
]


def explain_failure(
    outcome: str | None, errors: list[str] | None, failed_stage: str | None = None
) -> dict:
    """Readable explanation of a failed calculation's errors."""
    texts = [e for e in (errors or []) if e]
    raw = "\n\n".join(texts)
    try:
        oc = (
            ScientificOutcome(outcome)
            if outcome
            else (
                ScientificOutcome.UNKNOWN
                if not raw
                else ScientificOutcome.EXECUTION_ERROR
            )
        )
    except ValueError:
        oc = ScientificOutcome.EXECUTION_ERROR
    explanation = BY_OUTCOME.get(oc, BY_OUTCOME[ScientificOutcome.EXECUTION_ERROR])
    for scope, pattern, refined in REFINEMENTS:
        if (scope is None or scope == oc) and pattern.search(raw):
            explanation = refined
            break
    if len(raw) > RAW_LIMIT:
        raw = raw[:RAW_LIMIT] + "\n... (truncated)"
    return explanation.to_dict(raw, failed_stage, str(oc))


FAILED_STATUSES = {
    WorkflowStatus.FAILED,
    WorkflowStatus.PARTIALLY_COMPLETED,
    WorkflowStatus.RECOVERY_REQUIRED,
}


def readable_error(doc: dict) -> dict | None:
    """The readable error for a calculation record, or None when nothing failed."""
    try:
        status = WorkflowStatus(doc.get("status"))
    except ValueError:
        return None
    diagnostics = doc.get("diagnostics") or {}
    if status == WorkflowStatus.RECOVERY_REQUIRED:
        error = (doc.get("submission") or {}).get("error")
        return {
            "title": "Submission needs recovery",
            "hint": (
                "The hand-over to the queue could not be confirmed. The platform"
                " retries it automatically; an administrator can also run 'Reconcile"
                " now'."
            ),
            "raw": error or "",
            "failed_stage": None,
            "outcome": None,
        }
    if status not in FAILED_STATUSES or not (
        diagnostics.get("errors") or doc.get("outcome")
    ):
        return None
    if doc.get("outcome") == ScientificOutcome.SUCCESS:
        return None
    return explain_failure(
        doc.get("outcome"), diagnostics.get("errors"), diagnostics.get("failed_stage")
    )
