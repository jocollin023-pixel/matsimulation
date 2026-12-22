"""Build the Quantum ESPRESSO flow from planned stages (next.md C5).

| stage         | job
                |
|---------------|-----------------------------------------------------------------------------|
| relax         | ``qe_relax`` (positions and cell)
                |
| static        | ``qe_scf`` on the relaxed (or input) structure
                |
| nscf_line     | ``qe_nscf_bands`` from the static stage's saved charge density
                |
| nscf_uniform  | ``qe_nscf_dos`` from the static stage's saved charge density
                |
| eos           | ``qe_eos``: fixed-volume relaxations and EOS fits (mechanics.py)
                |
| elastic       | ``qe_elastic``: strained cells, stress-strain fit (mechanics.py)
                |
| energetics    | ``qe_energetics``: isolated atoms and elemental references
                (energetics.py)  |
| pdos          | ``qe_pdos``: projwfc.x on the dense-mesh non-SCF run (electronic.py)
                |
| charge        | ``qe_charge``: pp.x fields, density difference, Löwdin charges
                |
| magnetic      | ``qe_magnetic``: non-magnetic, ferromagnetic and AFM orderings
                |
| magnetic_anisotropy | ``qe_magnetic_anisotropy``: spin-orbit runs along four
directions     |
| phonons       | ``qe_phonons``: finite displacements, phonopy (phonons.py)
                |
| qha           | ``qe_qha``: phonons at several volumes, quasi-harmonic approximation
                |
| thermal_conductivity | ``qe_thermal_conductivity``: phono3py, relaxation-time
approximation |
| optics        | ``qe_optics``: SCF, dense non-SCF and epsilon.x (optics.py)
                |
| dfpt          | ``qe_dfpt``: ph.x and dynmat.x at Γ, infrared and Raman (dfpt.py)
                |
| defects       | ``qe_defects``: vacancies, interstitials, substitutions (defects.py)
                |
| migration     | ``qe_migration``: vacancy hops by climbing-image NEB (defects.py)
                |
| surface       | ``qe_surface``: surface energy, work function, adsorption
                (surfaces.py)     |
| transport     | ``qe_transport``: BoltzTraP2 on the dense-mesh bands (transport.py)
                |

The non-SCF jobs take the SCF job's directory (``dir_name``) and Fermi level as inputs,
so jobflow orders them after it and passes the values at run time. Property engines
start from the relaxed structure (or the static one when they need its energy).
"""

from __future__ import annotations

from backend.engines.workflow.adapters.base import (
    BuiltWorkflow,
    CalculationRequest,
    WorkflowParts,
)
from backend.engines.workflow.adapters.qe.inputs import qe_settings

SCF_CONSUMERS = {
    "nscf_line",
    "nscf_uniform",
    "energetics",
    "pdos",
    "charge",
    "transport",
}


def build_qe_flow(
    request: CalculationRequest, stage_keys: list[str], structure, name: str
) -> BuiltWorkflow:

    from backend.engines.workflow.adapters.qe.defects import qe_defects, qe_migration
    from backend.engines.workflow.adapters.qe.dfpt import qe_dfpt
    from backend.engines.workflow.adapters.qe.electronic import qe_charge, qe_pdos
    from backend.engines.workflow.adapters.qe.energetics import qe_energetics
    from backend.engines.workflow.adapters.qe.jobs import (
        qe_nscf_bands,
        qe_nscf_dos,
        qe_relax,
        qe_scf,
    )
    from backend.engines.workflow.adapters.qe.magnetism import (
        qe_magnetic,
        qe_magnetic_anisotropy,
    )
    from backend.engines.workflow.adapters.qe.mechanics import qe_elastic, qe_eos
    from backend.engines.workflow.adapters.qe.optics import qe_optics
    from backend.engines.workflow.adapters.qe.phonons import (
        qe_phonons,
        qe_qha,
        qe_thermal_conductivity,
    )
    from backend.engines.workflow.adapters.qe.surfaces import qe_surface
    from backend.engines.workflow.adapters.qe.transport import qe_transport

    settings = qe_settings(
        request.parameters, request.method.get("program_settings") or {}
    )
    stages = set(stage_keys)
    parts = WorkflowParts()

    current = structure.as_dict()
    if "relax" in stages:
        current = parts.add(qe_relax(current, settings), "relax").output["output"][
            "structure"
        ]
    relaxed = current
    if "eos" in stages:
        parts.add(qe_eos(relaxed, settings), "eos")
    if "elastic" in stages:
        parts.add(qe_elastic(relaxed, settings), "elastic")
    if "magnetic" in stages:
        parts.add(qe_magnetic(relaxed, settings), "magnetic")
    if "magnetic_anisotropy" in stages:
        parts.add(qe_magnetic_anisotropy(relaxed, settings), "magnetic_anisotropy")
    for key, engine in (
        ("phonons", qe_phonons),
        ("qha", qe_qha),
        ("thermal_conductivity", qe_thermal_conductivity),
        ("optics", qe_optics),
        ("dfpt", qe_dfpt),
        ("defects", qe_defects),
        ("migration", qe_migration),
        ("surface", qe_surface),
    ):
        if key in stages:
            parts.add(engine(relaxed, settings), key)
    scf = None
    if "static" in stages or stages & SCF_CONSUMERS:
        scf = parts.add(qe_scf(current, settings), "static")
        current = scf.output["output"]["structure"]
    if "nscf_line" in stages:
        parts.add(
            qe_nscf_bands(
                current,
                settings,
                scf.output["dir_name"],
                scf.output["output"]["efermi"],
            ),
            "nscf_line",
        )
    dos = None
    if stages & {"nscf_uniform", "pdos", "transport"}:
        dos = parts.add(
            qe_nscf_dos(
                current,
                settings,
                scf.output["dir_name"],
                scf.output["output"]["efermi"],
            ),
            "nscf_uniform",
        )
    if "pdos" in stages:
        parts.add(
            qe_pdos(
                current,
                settings,
                dos.output["dir_name"],
                dos.output["output"]["efermi"],
            ),
            "pdos",
        )
    if "transport" in stages:
        parts.add(
            qe_transport(
                current,
                settings,
                dos.output["dir_name"],
                dos.output["output"]["efermi"],
            ),
            "transport",
        )
    if "charge" in stages:
        parts.add(
            qe_charge(
                current,
                settings,
                scf.output["dir_name"],
                scf.output["output"]["efermi"],
            ),
            "charge",
        )
    if "energetics" in stages:
        parts.add(
            qe_energetics(
                current,
                scf.output["output"]["energy"],
                scf.output["output"]["stress"],
                settings,
            ),
            "energetics",
        )
    return parts.build(name)
