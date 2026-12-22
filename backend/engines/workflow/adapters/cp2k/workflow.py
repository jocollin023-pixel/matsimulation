"""Build CP2K flows from planned stages (verified against atomate2 0.1.7).

| stage        | job                                                                       |
|--------------|---------------------------------------------------------------------------|
| relax        | atomate2 ``CellOptMaker`` (CELL_OPT: positions and lattice)               |
| static       | atomate2 ``StaticMaker`` on the relaxed structure (``prev_dir`` = relax)  |
| nscf_line    | atomate2 ``NonSCFMaker(mode="line")`` from the static run                 |
| nscf_uniform | atomate2 ``NonSCFMaker(mode="uniform")`` from the static run              |
| eos          | ``cp2k_eos``: fixed-volume relaxations, EOS fits, enthalpy (mechanics)     |
| elastic      | ``cp2k_elastic``: strained cells, stress-strain fit (mechanics)            |
| energetics   | ``cp2k_energetics``: material, isolated atoms, references (energetics)     |
| pdos         | ``cp2k_pdos``: Γ-point supercell PDOS, charges (electronic)                |
| charge       | ``cp2k_charge``: density, Hartree potential, ELF cubes (electronic)        |
| surface      | ``cp2k_surface``: surface energy, work function, adsorption (surfaces)     |
| phonons      | ``cp2k_phonons``: finite displacements, phonopy (vibrations)               |
| qha          | ``cp2k_qha``: phonons at several volumes, phonopy QHA (vibrations)         |
| dielectric   | ``cp2k_dielectric``: ε∞, Born charges, IR, ε0, piezo (response)            |
| polarization | ``cp2k_polarization``: Berry-phase polarization (response)                 |
| md           | ``cp2k_md``: molecular dynamics, g(r), MSD, diffusion (dynamics)           |
| magnetic     | ``cp2k_magnetic``: NM/FM/AFM orderings, J₁, spin density (magnetism)       |
| hubbard      | ``cp2k_hubbard``: DFT+U against U = 0 (magnetism)                          |
| defects      | ``cp2k_defects``: charged point defects and levels (defects)               |
| migration    | ``cp2k_migration``: CI-NEB vacancy hops (defects)                          |
| optics       | ``cp2k_tddfpt``: TDDFT excitations and spectrum (excited)                  |
| transport    | ``cp2k_transport``: dense-mesh bands, BoltzTraP2 (transport)               |

Every engine starts from the relaxed structure when the relax stage is planned. The
method's functional, dispersion correction and hybrid settings reach both the atomate2
stages and the engines (``generator_settings``); hybrids run at the Γ point. Only the
keys of ``cp2k_settings`` reach the CP2K input; users cannot inject arbitrary sections.
"""

from __future__ import annotations

import warnings

from backend.engines.workflow.adapters.base import (
    BuiltWorkflow,
    CalculationRequest,
    WorkflowParts,
)


def input_settings(params: dict, method: dict) -> dict:
    """``user_input_settings`` of the atomate2 CP2K stages."""
    from backend.engines.workflow.adapters.cp2k.engine import (
        cp2k_settings,
        generator_settings,
    )

    return generator_settings(
        cp2k_settings(params, method.get("program_settings") or {})
    )


def build_cp2k_flow(
    request: CalculationRequest, stage_keys: list[str], structure, name: str
) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.cp2k.jobs.core import CellOptMaker, NonSCFMaker, StaticMaker
        from atomate2.cp2k.sets.core import (
            CellOptSetGenerator,
            HybridCellOptSetGenerator,
            HybridStaticSetGenerator,
            NonSCFSetGenerator,
            StaticSetGenerator,
        )

    from backend.engines.workflow.adapters.cp2k.defects import (
        cp2k_defects,
        cp2k_migration,
    )
    from backend.engines.workflow.adapters.cp2k.dynamics import cp2k_md
    from backend.engines.workflow.adapters.cp2k.electronic import cp2k_charge, cp2k_pdos
    from backend.engines.workflow.adapters.cp2k.energetics import cp2k_energetics
    from backend.engines.workflow.adapters.cp2k.engine import cp2k_settings
    from backend.engines.workflow.adapters.cp2k.excited import cp2k_tddfpt
    from backend.engines.workflow.adapters.cp2k.magnetism import (
        cp2k_hubbard,
        cp2k_magnetic,
    )
    from backend.engines.workflow.adapters.cp2k.mechanics import cp2k_elastic, cp2k_eos
    from backend.engines.workflow.adapters.cp2k.response import (
        cp2k_dielectric,
        cp2k_polarization,
    )
    from backend.engines.workflow.adapters.cp2k.surfaces import cp2k_surface
    from backend.engines.workflow.adapters.cp2k.transport import cp2k_transport
    from backend.engines.workflow.adapters.cp2k.vibrations import cp2k_phonons, cp2k_qha

    params, method = request.parameters, request.method
    stages = set(stage_keys)
    settings = input_settings(params, method)
    engine_settings = cp2k_settings(params, method.get("program_settings") or {})
    hybrid = bool(engine_settings.get("hybrid"))
    kpoints = None if hybrid else {"reciprocal_density": params["kpoint_density"]}
    # the hybrid generators size the truncated Coulomb operator from the (relaxed)
    # structure at run time
    cell_opt_set, static_set = (
        (HybridCellOptSetGenerator, HybridStaticSetGenerator)
        if hybrid
        else (CellOptSetGenerator, StaticSetGenerator)
    )
    parts = WorkflowParts()

    current, prev_dir = structure, None
    if "relax" in stages:
        relax = parts.add(
            CellOptMaker(
                input_set_generator=cell_opt_set(
                    user_input_settings=settings, user_kpoints_settings=kpoints
                )
            ).make(structure),
            "relax",
        )
        current, prev_dir = relax.output.structure, relax.output.dir_name

    for key, engine in (
        ("eos", cp2k_eos),
        ("elastic", cp2k_elastic),
        ("energetics", cp2k_energetics),
        ("pdos", cp2k_pdos),
        ("charge", cp2k_charge),
        ("surface", cp2k_surface),
        ("phonons", cp2k_phonons),
        ("qha", cp2k_qha),
        ("dielectric", cp2k_dielectric),
        ("polarization", cp2k_polarization),
        ("md", cp2k_md),
        ("magnetic", cp2k_magnetic),
        ("hubbard", cp2k_hubbard),
        ("defects", cp2k_defects),
        ("migration", cp2k_migration),
        ("optics", cp2k_tddfpt),
        ("transport", cp2k_transport),
    ):
        if key in stages:
            parts.add(engine(current, engine_settings), key)

    static = None
    if "static" in stages:
        static = parts.add(
            StaticMaker(
                input_set_generator=static_set(
                    user_input_settings=settings, user_kpoints_settings=kpoints
                )
            ).make(current, prev_dir=prev_dir),
            "static",
        )

    if "nscf_line" in stages:
        maker = NonSCFMaker(
            input_set_generator=NonSCFSetGenerator(
                mode="line",
                line_density=params["band_line_density"],
                user_input_settings=settings,
            )
        )
        parts.add(
            maker.make(
                static.output.structure, prev_dir=static.output.dir_name, mode="line"
            ),
            "nscf_line",
        )

    if "nscf_uniform" in stages:
        maker = NonSCFMaker(
            input_set_generator=NonSCFSetGenerator(
                mode="uniform",
                reciprocal_density=params["dos_kpoint_density"],
                user_input_settings=settings,
            )
        )
        parts.add(
            maker.make(
                static.output.structure, prev_dir=static.output.dir_name, mode="uniform"
            ),
            "nscf_uniform",
        )

    return parts.build(name)
