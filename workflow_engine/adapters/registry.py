"""Code-level adapter registry.

A catalog program is usable only if its ``workflow_implementation`` names an
adapter registered here. That ties the database catalog to version-controlled
code (webapp.md 5.2, 5.5).
"""

from __future__ import annotations

from workflow_engine.adapters.base import ProgramAdapter
from workflow_engine.adapters.vasp.adapter import VaspAdapter

ADAPTERS: dict[str, ProgramAdapter] = {
    "vasp": VaspAdapter(),
}


def get_adapter(implementation_id: str | None) -> ProgramAdapter | None:
    return ADAPTERS.get(implementation_id or "")
