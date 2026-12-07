"""Code-level adapter registry.

A catalog program is usable only if its ``workflow_implementation`` names an
adapter registered here. That ties the database catalog to version-controlled
code (webapp.md 5.2, 5.5).
"""

from __future__ import annotations

from backend.engines.workflow.adapters.abinit.adapter import AbinitAdapter
from backend.engines.workflow.adapters.aims.adapter import AimsAdapter
from backend.engines.workflow.adapters.base import ProgramAdapter
from backend.engines.workflow.adapters.cp2k.adapter import Cp2kAdapter
from backend.engines.workflow.adapters.forcefields.adapter import ForceFieldAdapter
from backend.engines.workflow.adapters.lammps.adapter import LammpsAdapter
from backend.engines.workflow.adapters.qe.adapter import QeAdapter
from backend.engines.workflow.custom.adapter import CustomWorkflowAdapter
from backend.engines.workflow.adapters.vasp.adapter import VaspAdapter

ADAPTERS: dict[str, ProgramAdapter | CustomWorkflowAdapter] = {
    "vasp": VaspAdapter(),
    "cp2k": Cp2kAdapter(),
    "abinit": AbinitAdapter(),
    "aims": AimsAdapter(),
    "forcefields": ForceFieldAdapter(),
    "lammps": LammpsAdapter(),
    "qe": QeAdapter(),
    # Custom workflows (next.md D): only used after submission (status, results).
    "custom": CustomWorkflowAdapter(),
}


def get_adapter(implementation_id: str | None) -> ProgramAdapter | None:
    return ADAPTERS.get(implementation_id or "")
