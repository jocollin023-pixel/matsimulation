"""Program adapters (webapp.md 6.3).

``base.py`` defines the interface, ``staged.py`` the shared stage-based implementation
(planning, checks, estimates), ``catalog_common.py`` catalog entries shared by programs.
Each program package has ``catalog.py`` (default catalog seeded into MongoDB),
``adapter.py`` (stages, costs, checks) and ``workflow.py`` (atomate2 flow builder).
``registry.py`` registers the adapters by their ``workflow_implementation`` id.
"""
