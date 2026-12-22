"""Build atomate2 VASP flows from planned stages (verified against atomate2 0.1.7).

Stage to atomate2 maker:

| stage               | atomate2
                      |
|---------------------|-----------------------------------------------------------------|
| relax               | ``RelaxMaker`` (ISIF=3 full relaxation)
                      |
| static              | ``StaticMaker`` on the relaxed structure (``prev_dir`` = relax)
                      |
| nscf_line           | ``NonSCFMaker(mode="line")`` from the static run
                      |
| nscf_uniform        | ``NonSCFMaker(mode="uniform")`` from the static run
                      |
| phonon_displacement | ``PhononMaker`` displacements (relax supplied by our stage)
|
| phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job
                      |
| nscf_optics         | ``NonSCFMaker`` with ``optics=True`` (LOPTICS) from the static
                      |
| dielectric          | ``DielectricMaker`` (DFPT, LEPSILON) on the relaxed structure
                      |
| elastic_deformation | ``ElasticMaker`` strained fixed-cell relaxations (runtime jobs)
|
| elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job
                      |
| eos_deformation     | ``EosMaker`` fixed-cell relaxations at six volumes             |
| eos_analysis        | ``EosMaker``'s post-processing (Birch-Murnaghan fits)          |
| pdos                | ``vasp_pdos``: LORBIT = 11 projected DOS, Bader (electronic)
                      |
| charge              | ``vasp_charge``: CHGCAR, LOCPOT, ELFCAR fields (electronic)
                      |
| energetics          | ``vasp_energetics``: atoms, references, formation (basic)
                      |
| surface             | ``vasp_surface``: surface energy, work function (basic)
                      |
| qha                 | ``vasp_qha``: phonons at several volumes, phonopy QHA (basic)
                      |
| thermal_conductivity| ``vasp_thermal_conductivity``: phono3py BTE (basic)
|
| dfpt                | ``vasp_dfpt``: IBRION = 8 modes, IR, Raman (response)
                      |
| md                  | ``vasp_md``: NVT/NPT/NVE MD, g(r), MSD, diffusion (dynamics)
                      |
| magnetic            | ``vasp_magnetic``: NM/FM/AFM orderings, J₁ (correlated)
                      |
| magnetic_anisotropy | ``vasp_magnetic_anisotropy``: force-theorem MAE (correlated)
|
| hubbard             | ``vasp_hubbard``: DFT+U against U = 0 (correlated)
                      |
| defects             | ``vasp_defects``: charged point defects and levels (defects)
                      |
| migration           | ``vasp_migration``: CI-NEB vacancy hops (defects)
                      |
| transport           | ``vasp_transport``: dense-mesh eigenvalues, BoltzTraP2
                      |
| soc_bands           | ``vasp_soc_bands``: bands with and without SOC (electronic)
                      |
| polarization        | ``vasp_polarization``: LCALCPOL Berry phase (response)
                      |
| gw                  | ``vasp_gw``: SCF, exact diagonalization, EVGW0 (correlated)
                      |
| bse                 | ``vasp_bse``: G₀W₀ then ALGO = BSE (correlated)
                      |

Shared stages are built once: band structure, DOS and optics start from the same
static job; phonons, elastic, EOS and dielectric start from the same relaxation
(atomate2's own initial relaxations are disabled).

Jobs that write explicit KPOINTS (phonon, elastic, EOS displacements) get the
KSPACING value translated into the equivalent reciprocal density.

The property engines (one job each, every VASP run of the property inside it) get the
request's INCAR settings through ``vasp_settings``; only the tags of
``inputs.base_incar`` and the engine's own run options reach their INCAR.

Phonon limitation: ``born_maker`` is disabled, so no Born charges and no LO-TO
splitting. Polar materials need that added and validated before the property is
published.
"""

from __future__ import annotations

import dataclasses
import warnings

from backend.engines.workflow.adapters.base import (
    BuiltWorkflow,
    CalculationRequest,
    WorkflowParts,
)
from backend.engines.workflow.adapters.staged import assign_eos_jobs
from backend.engines.workflow.adapters.vasp.inputs import (
    base_incar,
    nscf_incar,
    reciprocal_density,
    relax_incar,
)

PHONON_ANALYSIS_JOB = "generate_frequencies_eigenvectors"
# atomate2 PhononDisplacementMaker default name ("phonon static i/n")
PHONON_DISPLACEMENT_JOB = "phonon static"
ELASTIC_DEFORMATION_JOB = (  # atomate2 ElasticRelaxMaker name ("elastic relax i/n")
    "elastic relax"
)
ELASTIC_ANALYSIS_JOB = "fit_elastic_tensor"
EOS_POINTS = 6
ENGINE_JOBS = {
    "pdos": ("electronic", "vasp_pdos"),
    "charge": ("electronic", "vasp_charge"),
    "energetics": ("basic", "vasp_energetics"),
    "surface": ("basic", "vasp_surface"),
    "qha": ("basic", "vasp_qha"),
    "thermal_conductivity": ("basic", "vasp_thermal_conductivity"),
    "dfpt": ("response", "vasp_dfpt"),
    "md": ("dynamics", "vasp_md"),
    "magnetic": ("correlated", "vasp_magnetic"),
    "magnetic_anisotropy": ("correlated", "vasp_magnetic_anisotropy"),
    "hubbard": ("correlated", "vasp_hubbard"),
    "defects": ("defects", "vasp_defects"),
    "migration": ("defects", "vasp_migration"),
    "transport": ("electronic", "vasp_transport"),
    "soc_bands": ("electronic", "vasp_soc_bands"),
    "polarization": ("response", "vasp_polarization"),
    "gw": ("correlated", "vasp_gw"),
    "bse": ("correlated", "vasp_bse"),
}


def _explicit_kpoints_generator(generator, params, method, extra_incar=None):
    """Copy an atomate2 input set generator with our INCAR settings and KSPACING as
    reciprocal density."""
    incar = {
        **generator.user_incar_settings,
        **base_incar(params, method),
        **(extra_incar or {}),
    }
    incar.pop("KSPACING", None)
    return dataclasses.replace(
        generator,
        user_incar_settings=incar,
        user_kpoints_settings={
            "reciprocal_density": reciprocal_density(params["kspacing"])
        },
    )


def build_vasp_flow(
    request: CalculationRequest, stage_keys: list[str], structure, name: str
) -> BuiltWorkflow:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from atomate2.vasp.jobs.core import NonSCFMaker, RelaxMaker, StaticMaker
        from atomate2.vasp.sets.core import (
            NonSCFSetGenerator,
            RelaxSetGenerator,
            StaticSetGenerator,
        )

    params, method = request.parameters, request.method
    stages = set(stage_keys)
    parts = WorkflowParts(name_by_stage=False)

    current_structure, prev_dir = structure, None
    if "relax" in stages:
        relax = parts.add(
            RelaxMaker(
                input_set_generator=RelaxSetGenerator(
                    user_incar_settings=relax_incar(params, method)
                )
            ).make(structure),
            "relax",
            "relax",
        )
        current_structure, prev_dir = relax.output.structure, relax.output.dir_name

    static = None
    if "static" in stages:
        static = parts.add(
            StaticMaker(
                input_set_generator=StaticSetGenerator(
                    user_incar_settings=base_incar(params, method)
                )
            ).make(current_structure, prev_dir=prev_dir),
            "static",
            "static",
        )

    if "nscf_line" in stages:
        maker = NonSCFMaker(
            input_set_generator=NonSCFSetGenerator(
                mode="line",
                line_density=params["band_line_density"],
                user_incar_settings=nscf_incar(params, method),
            )
        )
        parts.add(
            maker.make(
                static.output.structure, prev_dir=static.output.dir_name, mode="line"
            ),
            "nscf_line",
            "nscf_line",
        )

    if "nscf_uniform" in stages:
        maker = NonSCFMaker(
            input_set_generator=NonSCFSetGenerator(
                mode="uniform",
                reciprocal_density=reciprocal_density(params["dos_kspacing"]),
                user_incar_settings=nscf_incar(params, method),
            )
        )
        parts.add(
            maker.make(
                static.output.structure, prev_dir=static.output.dir_name, mode="uniform"
            ),
            "nscf_uniform",
            "nscf_uniform",
        )

    if "phonon_displacement" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.vasp.flows.phonons import PhononMaker
            from atomate2.vasp.jobs.phonons import PhononDisplacementMaker
        default_disp = PhononDisplacementMaker()
        # The displacement set writes explicit KPOINTS, so KSPACING would be ignored:
        # translate it into the equivalent reciprocal density instead (pymatgen warns
        # otherwise).
        disp_incar = {
            **default_disp.input_set_generator.user_incar_settings,
            **base_incar(params, method),
        }
        disp_incar.pop("KSPACING", None)
        generator = dataclasses.replace(
            default_disp.input_set_generator,
            user_incar_settings=disp_incar,
            user_kpoints_settings={
                "reciprocal_density": reciprocal_density(params["kspacing"])
            },
        )
        phonon_flow = PhononMaker(
            min_length=params["phonon_min_length"],
            displacement=params["phonon_displacement"],
            bulk_relax_maker=None,
            static_energy_maker=None,
            born_maker=None,
            phonon_displacement_maker=PhononDisplacementMaker(
                input_set_generator=generator
            ),
        ).make(current_structure, prev_dir=prev_dir)
        parts.jobs.append(phonon_flow)
        for job in phonon_flow.jobs:
            # Static jobs here are light helpers; the VASP displacement runs are created
            # at runtime.
            parts.job_stages[job.uuid] = (
                "phonon_analysis"
                if job.name == PHONON_ANALYSIS_JOB
                else "phonon_displacement"
            )
        parts.dynamic_filters["phonon_displacement"] = PHONON_DISPLACEMENT_JOB

    if "nscf_optics" in stages:
        maker = NonSCFMaker(
            input_set_generator=NonSCFSetGenerator(
                mode="uniform",
                optics=True,
                reciprocal_density=reciprocal_density(params["dos_kspacing"]),
                user_incar_settings=nscf_incar(params, method),
            )
        )
        parts.add(
            maker.make(
                static.output.structure, prev_dir=static.output.dir_name, mode="uniform"
            ),
            "nscf_optics",
            "nscf_optics",
        )

    if "dielectric" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.vasp.jobs.core import DielectricMaker
        default = DielectricMaker()
        generator = dataclasses.replace(
            default.input_set_generator,
            user_incar_settings={
                **default.input_set_generator.user_incar_settings,
                **base_incar(params, method),
            },
        )
        parts.add(
            DielectricMaker(input_set_generator=generator).make(
                current_structure, prev_dir=prev_dir
            ),
            "dielectric",
            "dielectric",
        )

    if "elastic_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.vasp.flows.elastic import ElasticMaker
            from atomate2.vasp.jobs.elastic import ElasticRelaxMaker
        default = ElasticRelaxMaker()
        generator = _explicit_kpoints_generator(
            default.input_set_generator,
            params,
            method,
            {"EDIFFG": params.get("ediffg", -0.05)},
        )
        elastic_flow = ElasticMaker(
            bulk_relax_maker=None,
            elastic_relax_maker=ElasticRelaxMaker(input_set_generator=generator),
        ).make(current_structure, prev_dir=prev_dir)
        parts.jobs.append(elastic_flow)
        for job in elastic_flow.jobs:
            parts.job_stages[job.uuid] = (
                "elastic_analysis"
                if job.name == ELASTIC_ANALYSIS_JOB
                else "elastic_deformation"
            )
        parts.dynamic_filters["elastic_deformation"] = ELASTIC_DEFORMATION_JOB

    if "eos_deformation" in stages:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from atomate2.vasp.flows.eos import EosMaker
            from atomate2.vasp.jobs.eos import EosRelaxMaker
        default = EosRelaxMaker()
        generator = _explicit_kpoints_generator(
            default.input_set_generator,
            params,
            method,
            {"ISIF": 2, "EDIFFG": params.get("ediffg", -0.05)},
        )
        strain = params.get("eos_max_strain", 0.05)
        eos_flow = EosMaker(
            initial_relax_maker=None,
            eos_relax_maker=EosRelaxMaker(input_set_generator=generator),
            linear_strain=(-strain, strain),
            number_of_frames=EOS_POINTS,
        ).make(current_structure, prev_dir=prev_dir)
        parts.jobs.append(eos_flow)
        assign_eos_jobs(eos_flow, parts.job_stages, parts.compute_jobs)

    engines = [key for key in ENGINE_JOBS if key in stages]
    if engines:
        from backend.engines.workflow.adapters.vasp.engine import vasp_settings

        settings = vasp_settings(params, method.get("program_settings") or {})
        for key in engines:
            module, function = ENGINE_JOBS[key]
            engine = getattr(
                __import__(
                    f"backend.engines.workflow.adapters.vasp.{module}",
                    fromlist=[function],
                ),
                function,
            )
            parts.add(engine(current_structure, settings), key, key)

    return parts.build(name)


def stage_for_job_name(job_name: str) -> str | None:
    """Jobs created at runtime (phonon/elastic displacements) have unknown uuids; map
    them by name."""
    from backend.engines.workflow.adapters.vasp.adapter import VaspAdapter

    return VaspAdapter().stage_for_job_name(job_name)
