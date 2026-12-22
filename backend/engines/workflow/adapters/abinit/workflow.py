"""Build atomate2 ABINIT flows from planned stages (verified against atomate2 0.1.7 +
abipy 1.0).

| stage        | atomate2                                                                  |
|--------------|---------------------------------------------------------------------------|
| relax        | ``RelaxMaker`` with ``RelaxSetGenerator(relax_cell=True)`` (ions + cell)   |
| static       | ``StaticMaker`` (SCF) on the relaxed structure                            |
| nscf_line    | ``LineNonSCFMaker`` from the SCF density (``prev_outputs``)               |
| nscf_uniform | ``UniformNonSCFMaker`` from the SCF density                               |

Property engines (jobflow jobs in this package that run ABINIT directly and read the
results with abipy):

| stage        | job                                                                       |
|--------------|---------------------------------------------------------------------------|
| eos          | ``abinit_eos``: fixed-volume relaxations, EOS fits, enthalpy (mechanics)   |
| elastic      | ``abinit_elastic``: strained cells, stress-strain fit (mechanics)          |
| energetics   | ``abinit_energetics``: material, isolated atoms, references (energetics)   |
| pdos         | ``abinit_pdos``: prtdos 3 on the dense mesh, FATBANDS.nc (electronic)      |
| charge       | ``abinit_charge``: DEN/VHA/VPSP/POT/ELF fields (electronic)                |
| surface      | ``abinit_surface``: surface energy, work function, adsorption (surfaces)   |
| phonons      | ``abinit_phonons``: DFPT q-mesh, mrgddb, anaddb bands/DOS/thermo (dfpt)    |
| dielectric   | ``abinit_dielectric``: ε∞, ε0, Born charges, piezo, IR (dfpt)              |
| polarization | ``abinit_polarization``: Berry phase (dfpt)                                |
| qha          | ``abinit_qha``: DFPT phonon DOS at several volumes, abipy QHA (dfpt)       |
| optics       | ``abinit_optics``: DDK + optic dielectric function, EELS (optics)          |
| transport    | ``abinit_transport``: BoltzTraP2 on dense-mesh GSR bands (optics)          |
| magnetic     | ``abinit_magnetic``: orderings, J₁ by energy mapping (magnetism)           |
| magnetic_anisotropy | ``abinit_magnetic_anisotropy``: SOC along four directions (magnetism) |
| soc_bands    | ``abinit_soc_bands``: spinor band structure vs scalar-relativistic         |
| defects      | ``abinit_defects``: charged defects, corrections, levels, binding (defects) |
| migration    | ``abinit_migration``: climbing-image NEB with ABINIT forces (defects)      |
| gw           | ``abinit_gw``: G₀W₀ plasmon-pole, SIGRES quasiparticles (excited)          |
| bse          | ``abinit_bse``: Bethe-Salpeter, model dielectric function, MDF (excited)   |
| hubbard      | ``abinit_hubbard``: PAW DFT+U versus U = 0 (hubbard)                       |

Every engine starts from the relaxed structure (atomate2's relax output) when the relax
stage is planned.

Settings reach ABINIT through the abipy input factories (``scf_input``,
``ion_ioncell_relax_input``, ``ebands_from_gsinput``, ``dos_from_gsinput``) as
factory keyword arguments; only the keys below are passed.
"""

from __future__ import annotations

import warnings

from backend.engines.workflow.adapters.base import (
    BuiltWorkflow,
    CalculationRequest,
    WorkflowParts,
)

DEFAULT_PSEUDOS = "ONCVPSP-PBE-SR-PDv0.4:standard"


def gs_factory_kwargs(params: dict) -> dict:
    return {
        "ecut": params["ecut"],
        "kppa": params["kppa"],
        "spin_mode": params["spin_mode"],
        "smearing": params["smearing"],
    }


def build_abinit_flow(
    request: CalculationRequest, stage_keys: list[str], structure, name: str
) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.abinit.jobs.core import (
            LineNonSCFMaker,
            RelaxMaker,
            StaticMaker,
            UniformNonSCFMaker,
        )
        from atomate2.abinit.sets.core import (
            LineNonSCFSetGenerator,
            RelaxSetGenerator,
            StaticSetGenerator,
            UniformNonSCFSetGenerator,
        )

    from backend.engines.workflow.adapters.abinit.defects import (
        abinit_defects,
        abinit_migration,
    )
    from backend.engines.workflow.adapters.abinit.dfpt import (
        abinit_dielectric,
        abinit_phonons,
        abinit_polarization,
        abinit_qha,
    )
    from backend.engines.workflow.adapters.abinit.electronic import (
        abinit_charge,
        abinit_pdos,
    )
    from backend.engines.workflow.adapters.abinit.energetics import abinit_energetics
    from backend.engines.workflow.adapters.abinit.engine import abinit_settings
    from backend.engines.workflow.adapters.abinit.excited import abinit_bse, abinit_gw
    from backend.engines.workflow.adapters.abinit.hubbard import abinit_hubbard
    from backend.engines.workflow.adapters.abinit.magnetism import (
        abinit_magnetic,
        abinit_magnetic_anisotropy,
        abinit_soc_bands,
    )
    from backend.engines.workflow.adapters.abinit.mechanics import (
        abinit_elastic,
        abinit_eos,
    )
    from backend.engines.workflow.adapters.abinit.optics import (
        abinit_optics,
        abinit_transport,
    )
    from backend.engines.workflow.adapters.abinit.surfaces import abinit_surface

    params = request.parameters
    method_settings = request.method.get("program_settings") or {}
    pseudos = method_settings.get("pseudos", DEFAULT_PSEUDOS)
    settings = abinit_settings(params, method_settings)
    stages = set(stage_keys)
    parts = WorkflowParts()

    current = structure
    if "relax" in stages:
        relax = parts.add(
            RelaxMaker(
                input_set_generator=RelaxSetGenerator(
                    relax_cell=True,
                    tolmxf=params["tolmxf"],
                    pseudos=pseudos,
                    factory_kwargs=gs_factory_kwargs(params),
                )
            ).make(structure=structure),
            "relax",
        )
        current = relax.output.structure

    for key, engine in (
        ("eos", abinit_eos),
        ("elastic", abinit_elastic),
        ("energetics", abinit_energetics),
        ("pdos", abinit_pdos),
        ("charge", abinit_charge),
        ("surface", abinit_surface),
        ("phonons", abinit_phonons),
        ("dielectric", abinit_dielectric),
        ("polarization", abinit_polarization),
        ("qha", abinit_qha),
        ("optics", abinit_optics),
        ("transport", abinit_transport),
        ("magnetic", abinit_magnetic),
        ("magnetic_anisotropy", abinit_magnetic_anisotropy),
        ("soc_bands", abinit_soc_bands),
        ("defects", abinit_defects),
        ("migration", abinit_migration),
        ("gw", abinit_gw),
        ("bse", abinit_bse),
        ("hubbard", abinit_hubbard),
    ):
        if key in stages:
            parts.add(engine(current, settings), key)

    static = None
    if "static" in stages:
        static = parts.add(
            StaticMaker(
                input_set_generator=StaticSetGenerator(
                    pseudos=pseudos, factory_kwargs=gs_factory_kwargs(params)
                )
            ).make(structure=current),
            "static",
        )

    if "nscf_line" in stages:
        parts.add(
            LineNonSCFMaker(
                input_set_generator=LineNonSCFSetGenerator(
                    factory_kwargs={"ndivsm": params["band_ndivsm"]}
                )
            ).make(prev_outputs=static.output.dir_name),
            "nscf_line",
        )

    if "nscf_uniform" in stages:
        parts.add(
            UniformNonSCFMaker(
                input_set_generator=UniformNonSCFSetGenerator(
                    factory_kwargs={"kppa": params["dos_kppa"]}
                )
            ).make(prev_outputs=static.output.dir_name),
            "nscf_uniform",
        )

    return parts.build(name)
