"""The calculations service: the reference implementation of the service contract.

It owns the materials, modeling-programs and calculations APIs and runs on the
jobflow-remote/SLURM workflow engine.
"""

from django.conf import settings

from backend.engines.jobflow_remote import ENGINE_ID, JobflowRemoteEngine
from backend.services.base import Mount, NavEntry, ServiceDescriptor


def _engine() -> JobflowRemoteEngine:
    return JobflowRemoteEngine(lambda: settings.JOBFLOW_REMOTE["PROJECT"] or None)


SERVICE = ServiceDescriptor(
    id="calculations",
    name="Calculations",
    description="Automatic DFT and force-field calculations on the cluster.",
    mounts=(
        Mount("materials/", "backend.apps.materials.urls"),
        Mount("modeling-programs/", "backend.apps.modeling_programs.urls"),
        Mount("calculations/", "backend.apps.calculations.urls"),
        Mount("projects/", "backend.apps.projects.urls"),
    ),
    nav=(
        NavEntry("Dashboard", "/dashboard", order=10),
        NavEntry("Projects", "/projects", order=15),
        NavEntry("Submit calculation", "/submit", order=20),
        NavEntry("My jobs", "/jobs", order=30),
        NavEntry("Batches", "/batches", order=35),
        NavEntry("Results", "/results", order=40),
    ),
    engines={ENGINE_ID: _engine},
)
