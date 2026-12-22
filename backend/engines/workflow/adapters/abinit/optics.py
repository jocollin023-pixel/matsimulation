"""Optical properties with ABINIT and ``optic``, transport with BoltzTraP2, read with
abipy (compute nodes).

``abinit_optics``
    One multi-dataset ABINIT run on the dense mesh (``dos_kppa``): SCF, non-SCF with
    ``optics_nband_factor`` x
    the occupied bands (``kptopt 2``), and the three d/dk responses (DDK). ``optic``
    then computes the
    independent-particle (RPA without local fields) dielectric tensor ε_ii(ω), i = x, y,
    z, with broadening
    ``optics_broadening`` up to ``optics_max_energy``; OPTIC.nc is read with abipy
    (``OpticNcFile``). Derived:
    ε1, ε2, refractive index n, extinction k, reflectivity R, absorption α, optical
    conductivity σ₁, the
    electron energy-loss function −Im(1/ε) (EELS), the static ε∞, the absorption onset
    and the main
    interband transitions. Interband only (no Drude term for metals), no excitonic
    effects (see the BSE
    engine).

``abinit_transport``
    The eigenvalues of a dense-mesh SCF (GSR.nc, read with abipy) interpolated with
    BoltzTraP2 in the constant
    relaxation-time approximation (:func:`analysis.transport.boltzmann`): σ, Seebeck S,
    κₑ, power factor,
    carrier concentration and mobility versus T and chemical potential. Effective masses
    come with the band
    structure (band analysis of the nscf_line stage).
"""

from __future__ import annotations

import warnings

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    HA_EV,
    RUNNER,
    abiopen,
    as_structure,
    base_document,
    find_output,
    make_input,
    read_ground_state,
)
from backend.engines.workflow.adapters.analysis.optics import (
    ENERGY_STEP_EV,
    optical_constants,
    transitions,
)

NSCF_TOLWFR = 1e-20
EXTRA_BANDS = 4
DIRECTIONS = ([1, 0, 0], [0, 1, 0], [0, 0, 1])


def optics_input(structure, settings: dict):
    """(MultiDataset, index of the non-SCF dataset, indices of the DDK datasets)."""
    from abipy.abio.inputs import MultiDataset

    s = as_structure(structure)
    gs = make_input(s, settings, kppa=settings["dos_kppa"])
    occupied = int(np.ceil(gs.num_valence_electrons / 2))
    nband = max(
        occupied + EXTRA_BANDS,
        int(round(float(settings["optics_nband_factor"]) * occupied)) + EXTRA_BANDS,
    )
    nscf = gs.deepcopy()
    nscf.pop("tolvrs", None)
    nscf.set_vars(iscf=-2, getden=1, prtwf=1, kptopt=2, nband=nband, tolwfr=NSCF_TOLWFR)
    datasets = [gs, nscf]
    for direction in DIRECTIONS:
        ddk = gs.deepcopy()
        ddk.pop("tolvrs", None)
        ddk.set_vars(
            iscf=-3,
            rfelfd=2,
            rfdir=direction,
            nqpt=1,
            qpt=[0, 0, 0],
            getwfk=2,
            kptopt=2,
            nband=nband,
            tolwfr=NSCF_TOLWFR,
            prtwf=1,
        )
        datasets.append(ddk)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return MultiDataset.from_inputs(datasets), 2, [3, 4, 5]


def optic_text(wfk, ddks, settings: dict) -> str:
    """optic input: the &FILES namelist (WFK and DDK files) and abipy's OpticInput
    namelists."""
    from abipy.abio.inputs import OpticInput
    from abipy.flowtk.tasks import nmltostring

    width = float(settings["optics_broadening"]) / HA_EV
    emax = float(settings["optics_max_energy"]) / HA_EV
    inp = OpticInput(
        broadening=width,
        domega=ENERGY_STEP_EV / HA_EV,
        maxomega=emax,
        scissor=0.0,
        tolerance=1e-3,
        num_lin_comp=3,
        lin_comp=[11, 22, 33],
        num_nonlin_comp=0,
        nonlin_comp=0,
        num_linel_comp=0,
        linel_comp=0,
        num_nonlin2_comp=0,
        nonlin2_comp=0,
    )
    files = {
        "FILES": {
            **{f"ddkfile_{i + 1}": str(p) for i, p in enumerate(ddks)},
            "wfkfile": str(wfk),
        }
    }
    return nmltostring(files) + nmltostring(inp.as_dict())


def _ddk_file(work, index: int):
    return (
        find_output(work, f"_DS{index}_DDK.nc", required=False)
        or find_output(work, f"_DS{index}_1WF7", required=False)
        or find_output(work, f"_DS{index}_1WF", required=False)
    )


def read_optic(path) -> dict:
    """ε(ω) components (complex) and the photon energies in eV from OPTIC.nc (abipy)."""
    with abiopen(path) as nc:
        energy = np.asarray(nc.wmesh, dtype=float)  # eV
        eps = {k: np.asarray(v) for k, v in nc.reader.read_lineps("all").items()}
    keep = energy > 1e-8  # optic writes ε = 0 at ω = 0
    return {"energy": energy[keep], "eps": {k: v[keep] for k, v in eps.items()}}


def optics_document(energy, eps: dict, settings: dict) -> dict:
    """The optics section (QE engine shape) from ε_ii(ω); missing diagonal components
    equal the mean of the computed ones (e.g. cubic crystals computed along x only)."""
    diag = {k: v for k, v in eps.items() if k in ("xx", "yy", "zz")}
    if not diag:
        raise RuntimeError(
            "optic computed no diagonal component of the dielectric tensor."
        )
    mean = np.mean(list(diag.values()), axis=0)
    comps = {axis: diag.get(axis, mean) for axis in ("xx", "yy", "zz")}
    eps1, eps2 = np.real(mean), np.imag(mean)
    derived = optical_constants(energy, eps1, eps2)
    with np.errstate(divide="ignore", invalid="ignore"):
        loss = np.nan_to_num(eps2 / (eps1**2 + eps2**2))
    first = int(np.argmin(energy))

    def rounded(values, digits=5):
        return [round(float(v), digits) for v in values]

    return {
        "energy_ev": rounded(energy, 4),
        "real": rounded(eps1),
        "imaginary": rounded(eps2),
        "components": {
            axis: {"real": rounded(np.real(v)), "imaginary": rounded(np.imag(v))}
            for axis, v in comps.items()
        },
        **{
            key: rounded(values, 6 if key == "reflectivity" else 5)
            for key, values in derived.items()
        },
        "eels": rounded(loss, 5),
        "eps_static": {
            **{axis: round(float(np.real(v[first])), 4) for axis, v in comps.items()},
            "average": round(float(eps1[first]), 4),
        },
        "n_static": round(float(derived["refractive_index"][first]), 4),
        "transitions": transitions(energy, eps2),
        "computed_components": sorted(diag),
        "broadening_ev": float(settings["optics_broadening"]),
        "method": (
            "Independent-particle dielectric tensor from ABINIT DDK + optic (abipy),"
            " interband only: no local-field, excitonic (see BSE) or intraband (Drude)"
            " contributions."
        ),
    }


@job
def abinit_optics(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    multi, nscf_index, ddk_indices = optics_input(s, settings)
    work = RUNNER.abinit(multi, "optics")
    wfk = find_output(work, f"_DS{nscf_index}_WFK.nc", required=False) or find_output(
        work, f"_DS{nscf_index}_WFK"
    )
    ddks = [_ddk_file(work, i) for i in ddk_indices]
    if any(d is None for d in ddks):
        raise FileNotFoundError(
            "No such file: ABINIT wrote no DDK file for one of the three directions."
        )
    optic = RUNNER.optic(optic_text(wfk, ddks, settings), "optic")
    data = read_optic(find_output(optic, "_OPTIC.nc"))
    return base_document(
        s, optics=optics_document(data["energy"], data["eps"], settings)
    )


# --- transport ------------------------------------------------------------------------


def band_data(gsr_path):
    """(ASE atoms, IBZ k-points, bands in eV (nbands·nsppol x nk), Fermi level,
    electrons, dosweight)."""
    from pymatgen.io.ase import AseAtomsAdaptor

    with abiopen(gsr_path) as g:
        ebands = g.ebands
        eig = np.asarray(ebands.eigens, dtype=float)  # (nsppol, nkpt, nband), eV
        kpts = np.asarray(ebands.kpoints.frac_coords, dtype=float)
        bands = np.concatenate([eig[s].T for s in range(eig.shape[0])])
        atoms = AseAtomsAdaptor.get_atoms(g.structure)
        return (
            atoms,
            kpts,
            bands,
            float(ebands.fermie),
            float(ebands.nelect),
            1.0 if eig.shape[0] == 2 else 2.0,
        )


@job
def abinit_transport(structure: dict, settings: dict) -> dict:
    from backend.engines.workflow.adapters.analysis.transport import boltzmann

    try:  # fail before any ABINIT run when BoltzTraP2 is missing
        import BoltzTraP2  # noqa: F401
    except ImportError as exc:
        from backend.engines.workflow.adapters.abinit.engine import ToolMissing

        raise ToolMissing(
            "Transport properties need BoltzTraP2, which is not installed in the worker"
            " environment (an administrator installs it; see docs/modeling"
            " program/abinit-properties.md)."
        ) from exc
    s = as_structure(structure)
    occupied = int(np.ceil(make_input(s, settings).num_valence_electrons / 2))
    inp = make_input(
        s,
        settings,
        kppa=settings["dos_kppa"],
        nband=occupied + 2 * EXTRA_BANDS,
        smearing=(
            None if settings["smearing"] != "nosmearing" else "fermi_dirac:0.01 eV"
        ),
    )
    work = RUNNER.abinit(inp, "transport")
    gs = read_ground_state(work)
    atoms, kpts, bands, fermi, nelect, dosweight = band_data(
        find_output(work, "_GSR.nc")
    )
    data = boltzmann(
        atoms,
        kpts,
        bands,
        fermi,
        nelect,
        dosweight,
        float(settings["transport_tau"]),
        float(settings["transport_t_max"]),
    )
    data["bandgap_ev"] = gs["bandgap"]
    return base_document(s, transport=data)
