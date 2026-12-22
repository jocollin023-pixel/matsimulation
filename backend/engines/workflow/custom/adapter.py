"""Engine adapter for custom-workflow calculations (next.md D). No Django imports.

Custom runs are stored as ordinary calculations (``workflow.implementation = "custom"``)
so status sync, cancel, retry, files and readable errors work unchanged. This adapter
answers the two questions the rest of the platform asks an adapter after submission:
which job belongs to which stage, and which results each stage has (a summary of every
step). Planning and flow building go through
:mod:`backend.engines.workflow.custom.builder` instead of ``build_workflow``, because
the definition is not a catalog request.
"""

from __future__ import annotations


class _EveryStage(dict):
    """result_sources() for steps whose keys are chosen by the user: every step has a
    summary."""

    def __contains__(self, key) -> bool:
        return isinstance(key, str)

    def __getitem__(self, key):
        return ("summary",), None


class CustomWorkflowAdapter:
    program_id = "custom"
    workflow_version = "custom/1"

    def stage_for_job_name(self, name: str) -> str | None:
        return None  # every job is known by uuid (no runtime-created jobs)

    def result_sources(self) -> dict:
        return _EveryStage()
