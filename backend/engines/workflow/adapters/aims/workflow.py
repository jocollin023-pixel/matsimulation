"""Build atomate2 FHI-aims flows from planned stages (verified against atomate2 0.1.7).

| stage               | atomate2
                      |
|---------------------|-------------------------------------------------------------------|
| relax               | ``RelaxMaker.full_relaxation`` (positions and lattice)
                      |
| static              | ``StaticMaker`` on the relaxed structure
                      |
| bands               | ``BandStructureMaker`` (SCF with band output along the k-path)
                      |
| phonon_displacement | ``PhononMaker`` displaced supercells (runtime jobs)
|
| phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job
                      |
| elastic_deformation | ``ElasticMaker`` strained fixed-cell relaxations (runtime jobs)
|
| elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job
                      |
| eos_deformation     | ``AimsEosMaker`` fixed-cell relaxations at six volumes
                      |
| eos_analysis        | ``AimsEosMaker``'s post-processing
                      |
| dos                 | ``aims_dos``: total and projected DOS, charges (electronic)
                      |
| charge              | ``aims_charge``: density, Hartree potential, ELF cubes
                      (electronic)|
| energetics          | ``aims_energetics``: atoms, references, formation energy (basic)
                      |
| surface             | ``aims_surface``: surface energy, work function, adsorption
                      (basic)|
| qha                 | ``aims_qha``: phonons at several volumes, phonopy QHA (basic)
                      |
| dielectric          | ``aims_dielectric``: DFPT ε∞, Born charges, IR, ε0, piezo
                      |
| polarization        | ``aims_polarization``: Berry-phase polarization (response)
                      |
| md                  | ``aims_md``: molecular dynamics, g(r), MSD, diffusion (dynamics)
                      |
| magnetic            | ``aims_magnetic``: NM/FM/AFM orderings, J₁ (correlated)
                      |
| hubbard             | ``aims_hubbard``: DFT+U against U = 0 (correlated)
                      |
| defects             | ``aims_defects``: charged point defects and levels (defects)
                      |
| migration           | ``aims_migration``: CI-NEB vacancy hops (defects)
                      |
| optics              | ``aims_optics``: independent-particle ε(ω) (response)
                      |
| transport           | ``aims_transport``: dense-mesh eigenvalues, BoltzTraP2
                      |
| soc_bands           | ``aims_soc_bands``: spin-orbit bands, second variation
                      |
| gw                  | ``aims_gw``: periodic G₀W₀ quasiparticle bands (correlated)
                      |

The species defaults level (light/intermediate/tight) is passed as the relative
``species_dir``; the root comes from ``AIMS_SPECIES_DIR`` on the HPC. atomate2's
own initial relaxations are disabled because the relax stage is shared. The method's
functional (including the PBE0/HSE06 hybrids) and dispersion correction (TS, MBD) reach
both the atomate2 stages and the engines; only the keys of ``aims_settings`` reach the
engines' control.in.
"""

from __future__ import annotations

import warnings

from backend.engines.workflow.adapters.base import (
    BuiltWorkflow,
    CalculationRequest,
    WorkflowParts,
)

ALLOWED_METHOD_KEYS = {"xc", "vdw"}
RELATIVISTIC = "atomic_zora scalar"
PHONON_DISPLACEMENT_JOB = "phonon static aims"
ELASTIC_DEFORMATION_JOB = "elastic relax"
EOS_POINTS = 6


def user_params(params: dict, method: dict, **extra) -> dict:
    settings = {
        "species_dir": params["basis"],
        "relativistic": RELATIVISTIC,
        "sc_accuracy_rho": params["sc_accuracy_rho"],
        "spin": params["spin"],
    }
    from backend.engines.workflow.adapters.aims.engine import VDW_KEYWORDS, XC_KEYWORDS

    program = {
        k: v
        for k, v in (method.get("program_settings") or {}).items()
        if k in ALLOWED_METHOD_KEYS
    }
    xc = str(program.get("xc") or "pbe").lower()
    settings["xc"] = XC_KEYWORDS.get(xc, xc)
    if xc == "hse06":
        settings["hse_unit"] = "bohr-1"
    if program.get("vdw") in VDW_KEYWORDS:
        settings[VDW_KEYWORDS[program["vdw"]]] = True if program["vdw"] == "ts" else ""
    settings.update(extra)
    return settings


def build_aims_flow(
    request: CalculationRequest, stage_keys: list[str], structure, name: str
) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.aims.jobs.core import BandStructureMaker, RelaxMaker, StaticMaker
        from pymatgen.io.aims.sets.bs import BandStructureSetGenerator
        from pymatgen.io.aims.sets.core import RelaxSetGenerator, StaticSetGenerator

    params, method = request.parameters, request.method
    stages = set(stage_keys)
    kpoints = {"density": params["k_density"], "even": True}
    parts = WorkflowParts()

    def fixed_cell_relax(job_name: str):
        return RelaxMaker(
            name=job_name,
            input_set_generator=RelaxSetGenerator(
                relax_cell=False,
                max_force=params["relax_max_force"],
                user_params=user_params(params, method, compute_analytical_stress=True),
                user_kpoints_settings=kpoints,
            ),
        )

    current, prev_dir = structure, None
    if "relax" in stages:
        relax = parts.add(
            RelaxMaker(
                input_set_generator=RelaxSetGenerator(
                    relax_cell=True,
                    max_force=params["relax_max_force"],
                    user_params=user_params(params, method),
                    user_kpoints_settings=kpoints,
                )
            ).make(structure),
            "relax",
        )
        current, prev_dir = relax.output.structure, relax.output.dir_name

    if "static" in stages:
        parts.add(
            StaticMaker(
                input_set_generator=StaticSetGenerator(
                    user_params=user_params(params, method),
                    user_kpoints_settings=kpoints,
                )
            ).make(current, prev_dir=prev_dir),
            "static",
        )

    if "bands" in stages:
        parts.add(
            BandStructureMaker(
                input_set_generator=BandStructureSetGenerator(
                    user_params=user_params(params, method),
                    user_kpoints_settings=kpoints,
                    k_point_density=params["band_density"],
                )
            ).make(current, prev_dir=prev_dir),
            "bands",
        )

    if "phonon_displacement" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.aims.flows.phonons import PhononMaker
            from atomate2.aims.jobs.phonons import PhononDisplacementMaker
        displacement_maker = PhononDisplacementMaker(
            input_set_generator=StaticSetGenerator(
                user_params=user_params(params, method, compute_forces=True),
                user_kpoints_settings=kpoints,
            )
        )
        phonon_flow = PhononMaker(
            min_length=params["phonon_min_length"],
            displacement=params["phonon_displacement"],
            bulk_relax_maker=None,
            static_energy_maker=None,
            born_maker=None,
            phonon_displacement_maker=displacement_maker,
        ).make(current, prev_dir=prev_dir)
        parts.jobs.append(phonon_flow)
        for job in phonon_flow.jobs:
            parts.job_stages[job.uuid] = (
                "phonon_analysis"
                if job.name == "generate_frequencies_eigenvectors"
                else "phonon_displacement"
            )
        parts.dynamic_filters["phonon_displacement"] = PHONON_DISPLACEMENT_JOB

    if "elastic_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.aims.flows.elastic import ElasticMaker
        elastic_flow = ElasticMaker(
            bulk_relax_maker=None,
            elastic_relax_maker=fixed_cell_relax(ELASTIC_DEFORMATION_JOB),
        ).make(current, prev_dir=prev_dir)
        parts.jobs.append(elastic_flow)
        for job in elastic_flow.jobs:
            parts.job_stages[job.uuid] = (
                "elastic_analysis"
                if job.name == "fit_elastic_tensor"
                else "elastic_deformation"
            )
        parts.dynamic_filters["elastic_deformation"] = ELASTIC_DEFORMATION_JOB

    if "eos_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.aims.flows.eos import AimsEosMaker

            from backend.engines.workflow.adapters.staged import assign_eos_jobs
        strain = params.get("eos_max_strain", 0.05)
        eos_flow = AimsEosMaker(
            initial_relax_maker=None,
            eos_relax_maker=fixed_cell_relax("eos relax"),
            static_maker=None,
            linear_strain=(-strain, strain),
            number_of_frames=EOS_POINTS,
        ).make(current, prev_dir=prev_dir)
        parts.jobs.append(eos_flow)
        assign_eos_jobs(eos_flow, parts.job_stages, parts.compute_jobs)

    from backend.engines.workflow.adapters.aims.basic import (
        aims_energetics,
        aims_qha,
        aims_surface,
    )
    from backend.engines.workflow.adapters.aims.correlated import (
        aims_gw,
        aims_hubbard,
        aims_magnetic,
    )
    from backend.engines.workflow.adapters.aims.defects import (
        aims_defects,
        aims_migration,
    )
    from backend.engines.workflow.adapters.aims.dynamics import aims_md
    from backend.engines.workflow.adapters.aims.electronic import (
        aims_charge,
        aims_dos,
        aims_soc_bands,
        aims_transport,
    )
    from backend.engines.workflow.adapters.aims.engine import aims_settings
    from backend.engines.workflow.adapters.aims.response import (
        aims_dielectric,
        aims_optics,
        aims_polarization,
    )

    engine_settings = aims_settings(params, method.get("program_settings") or {})
    for key, engine in (
        ("dos", aims_dos),
        ("charge", aims_charge),
        ("energetics", aims_energetics),
        ("surface", aims_surface),
        ("qha", aims_qha),
        ("dielectric", aims_dielectric),
        ("polarization", aims_polarization),
        ("md", aims_md),
        ("magnetic", aims_magnetic),
        ("hubbard", aims_hubbard),
        ("defects", aims_defects),
        ("migration", aims_migration),
        ("optics", aims_optics),
        ("transport", aims_transport),
        ("soc_bands", aims_soc_bands),
        ("gw", aims_gw),
    ):
        if key in stages:
            parts.add(engine(current, engine_settings), key)

    return parts.build(name)
