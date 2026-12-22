"""Descriptor of the Tools service (next.md E)."""

from backend.services.base import Mount, NavEntry, ServiceDescriptor

SERVICE = ServiceDescriptor(
    id="tools",
    name="Tools",
    description=(
        "Structure editor (substitution, supercells, defects) and band/DOS/phonon"
        " plotter."
    ),
    mounts=(Mount("tools/", "backend.apps.tools.urls"),),
    nav=(NavEntry("Tools", "/tools", order=60),),
)
