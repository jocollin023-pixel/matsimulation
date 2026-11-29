"""Descriptor of the custom-workflows service (next.md D)."""

from backend.services.base import Mount, NavEntry, ServiceDescriptor

SERVICE = ServiceDescriptor(
    id="workflows_custom",
    name="Custom workflows",
    description="Hand-edited inputs wired into reusable workflows.",
    mounts=(Mount("workflows/", "backend.apps.workflows_custom.urls"),),
    nav=(NavEntry("Workflows", "/workflows", order=45),),
)
