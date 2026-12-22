"""Density-functional perturbation theory with ABINIT, post-processed with anaddb and
abipy (compute nodes).

One multi-dataset ABINIT run per structure, written here directly (no abipy
TaskManager), on the standard primitive cell:

1. ground state (``prtwf 1``, fixed occupations for insulators, smearing for metals);
2. insulators only: response to the k-derivative (DDK, ``rfelfd 2``);
3. Γ: atomic displacements (``rfphon 1``), insulators also the electric field (``rfelfd
   3``) and, for the dielectric engine, the strain (``rfstrs 3``);
4. every other irreducible q-point of the ``ph_ngqpt``³ mesh: a non-SCF run for the k+q
   wavefunctions (``iscf -2``) and the phonon response (``rfphon 1``).

The DDB files are merged with ``mrgddb`` and analysed with ``anaddb`` (inputs from
abipy's ``AnaddbInput`` factories); the netCDF results are read with abipy
(``PhbstFile``, ``PhdosFile``, ``AnaddbNcFile``).

``abinit_phonons``
    Phonon dispersion along the high-symmetry path and phonon DOS (Fourier-interpolated
    force constants, dipole-
    dipole and LO-TO splitting for polar insulators), frequencies and eigenvectors at Γ,
    dynamical stability,
    zero-point energy and the harmonic F, S, Cv and U up to ``thermal_t_max`` (abipy
    ``PhononDos``).
``abinit_dielectric``
    Insulators: electronic (ε∞) and static (ε0) dielectric tensors, Born effective
    charges, relaxed-ion
    piezoelectric (e) and elastic tensors, infrared intensities of the Γ modes (mode
    effective charges).
``abinit_polarization``
    Berry-phase polarization (``berryopt -1``); defined modulo the polarization quantum,
    which is reported.
``abinit_qha``
    Quasi-harmonic approximation: ``qha_points`` volumes within ±``qha_strain``,
    positions relaxed and DFPT
    phonon DOS at each, combined with abipy's ``QHA``: G(T) = F(T) at P = 0, V(T), α(T),
    B(T), S(T), H(T), Cv
    and Cp(T).
"""

from __future__ import annotations

import re
import warnings

import numpy as np
from jobflow import job

from backend.engines.workflow.adapters.abinit.engine import (
    BOHR_A,
    EV_PER_A3_TO_GPA,
    RUNNER,
    abiopen,
    as_structure,
    base_document,
    find_output,
    ground_state,
    make_input,
    relax,
)
from backend.engines.workflow.adapters.analysis.dielectric import INSULATOR_GAP_EV
from backend.engines.workflow.adapters.analysis.mechanics import elastic_summary
from backend.engines.workflow.adapters.analysis.phonons import (
    IMAGINARY_TOLERANCE_THZ,
    THZ_TO_CM,
)
from backend.engines.workflow.adapters.analysis.structures import primitive

EV_TO_THZ = 241.79892623
EV_TO_J_PER_MOL = 96485.33212  # eV per cell -> J per mole of cells
GS_TOLVRS, RF_TOLVRS, NSCF_TOLWFR = 1e-18, 1e-8, 1e-22
T_STEP = 10.0
NQSMALL, NDIVSM = 10, 20


# --- inputs ---------------------------------------------------------------------------


def irreducible_qpoints(structure, n: int) -> list[list[float]]:
    """Irreducible points of the Γ-centred n x n x n q-mesh (reduced coordinates of
    ``structure``)."""
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

    mesh = SpacegroupAnalyzer(
        as_structure(structure), symprec=1e-3
    ).get_ir_reciprocal_mesh(mesh=(n, n, n), is_shift=(0, 0, 0))
    return [[round(float(x), 10) for x in q] for q, _ in mesh]


def _copy(inp, **variables):
    new = inp.deepcopy()
    for key, value in variables.items():
        if value is None:
            new.pop(key, None)
        else:
            new[key] = value
    return new


def dfpt_input(
    structure, settings: dict, *, insulator: bool, ngqpt: int, strain: bool = False
):
    """(MultiDataset, indices of the datasets that write a DDB) for the DFPT run
    described in the module."""
    from abipy.abio.inputs import MultiDataset

    s = as_structure(structure)
    natom = len(s)
    gs = make_input(
        s,
        settings,
        smearing="nosmearing" if insulator else None,
        extra={"tolvrs": GS_TOLVRS, "prtwf": 1, "prtden": 1},
    )
    datasets, ddb = [gs], []
    phonon = {
        "rfphon": 1,
        "rfatpol": [1, natom],
        "rfdir": [1, 1, 1],
        "nqpt": 1,
        "getwfk": 1,
        "tolvrs": RF_TOLVRS,
        "prtwf": 0,
    }
    ddk_index = None
    if insulator:
        datasets.append(
            _copy(
                gs,
                iscf=-3,
                rfelfd=2,
                rfdir=[1, 1, 1],
                nqpt=1,
                qpt=[0, 0, 0],
                kptopt=2,
                getwfk=1,
                tolvrs=None,
                tolwfr=NSCF_TOLWFR,
            )
        )
        ddk_index = len(datasets)
    gamma = {**phonon, "qpt": [0, 0, 0], "kptopt": 2}
    if insulator:
        gamma.update({"rfelfd": 3, "getddk": ddk_index})
        if strain:
            gamma["rfstrs"] = 3
    datasets.append(_copy(gs, **gamma))
    ddb.append(len(datasets))
    for q in irreducible_qpoints(s, ngqpt):
        if not any(abs(x) > 1e-8 for x in q):
            continue
        datasets.append(
            _copy(
                gs,
                iscf=-2,
                nqpt=1,
                qpt=q,
                getwfk=1,
                kptopt=3,
                tolvrs=None,
                tolwfr=NSCF_TOLWFR,
                prtwf=1,
            )
        )
        datasets.append(
            _copy(gs, **{**phonon, "qpt": q, "kptopt": 3, "getwfq": len(datasets)})
        )
        ddb.append(len(datasets))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return MultiDataset.from_inputs(datasets), ddb


def is_insulator(gs: dict) -> bool:
    return gs.get("bandgap") is not None and gs["bandgap"] > INSULATOR_GAP_EV


def run_dfpt(
    structure, settings: dict, name: str, *, strain: bool = False
) -> tuple[object, bool]:
    """Probe ground state, DFPT run and mrgddb: (merged DDB path, insulator?)."""
    probe = ground_state(structure, settings, f"{name}_probe")
    insulator = is_insulator(probe)
    multi, ddb_sets = dfpt_input(
        structure,
        settings,
        insulator=insulator,
        ngqpt=int(settings["ph_ngqpt"]),
        strain=strain and insulator,
    )
    work = RUNNER.abinit(multi, name)
    ddbs = [
        p
        for i in ddb_sets
        for p in [find_output(work, f"_DS{i}_DDB", required=False)]
        if p is not None
    ]
    if not ddbs:
        ddbs = [find_output(work, "_DDB")]
    return RUNNER.mrgddb(ddbs, f"{name}_mrgddb"), insulator


# --- phonons --------------------------------------------------------------------------


def gamma_modes(phbands, structure) -> list[dict]:
    """Frequencies and eigendisplacements at Γ (degenerate sets grouped like the QE
    engine)."""
    q = np.asarray(phbands.qpoints.frac_coords, dtype=float)
    iq = int(np.argmin(np.linalg.norm(q, axis=1)))
    freqs = np.asarray(phbands.phfreqs[iq], dtype=float) * EV_TO_THZ
    displ = np.asarray(phbands.phdispl_cart[iq])
    natom = len(as_structure(structure))
    modes, i = [], 0
    while i < len(freqs):
        j = i
        while (
            j + 1 < len(freqs)
            and abs(freqs[j + 1] - freqs[i]) < 1e-3 * max(1.0, abs(freqs[i])) + 1e-3
        ):
            j += 1
        vec = np.real(displ[i]).reshape(natom, 3)
        norm = np.linalg.norm(vec)
        modes.append(
            {
                "modes": f"{i + 1}" if i == j else f"{i + 1}-{j + 1}",
                "degeneracy": j - i + 1,
                "frequency_thz": round(float(freqs[i]), 4),
                "frequency_cm-1": round(float(freqs[i]) * THZ_TO_CM, 2),
                "kind": "acoustic" if j < 3 else "optical",
                "eigendisplacement": (vec / norm if norm else vec).round(4).tolist(),
            }
        )
        i = j + 1
    return modes


def harmonic_thermo(phdos, t_max: float) -> dict:
    """F, S, Cv, U per mole of cells from abipy's PhononDos (eV per cell → J/mol)."""
    num = int(round(t_max / T_STEP)) + 1

    def values(fn):
        return np.nan_to_num(np.asarray(fn(0.0, t_max, num).values, dtype=float))

    temps = np.linspace(0.0, t_max, num)
    return {
        "temperatures": temps.round(2).tolist(),
        "free_energies": (
            (values(phdos.get_free_energy) * EV_TO_J_PER_MOL).round(4).tolist()
        ),
        "entropies": (values(phdos.get_entropy) * EV_TO_J_PER_MOL).round(5).tolist(),
        "heat_capacities": (values(phdos.get_cv) * EV_TO_J_PER_MOL).round(5).tolist(),
        "internal_energies": (
            (values(phdos.get_internal_energy) * EV_TO_J_PER_MOL).round(4).tolist()
        ),
        "zero_point_energy_ev": round(float(phdos.zero_point_energy), 6),
    }


def phonon_document(work, structure, t_max: float) -> dict:
    """PhononBSDOSDoc-shaped document from anaddb's PHBST.nc and PHDOS.nc (abipy)."""
    with abiopen(find_output(work, "_PHBST.nc")) as f:
        phbands = f.phbands
        bs = phbands.to_pymatgen()
        modes = gamma_modes(phbands, structure)
        lowest = float(np.min(phbands.phfreqs)) * EV_TO_THZ
    with abiopen(find_output(work, "_PHDOS.nc")) as f:
        phdos = f.phdos
        dos = phdos.to_pymatgen()
        thermo = harmonic_thermo(phdos, t_max)
    imaginary = lowest < -IMAGINARY_TOLERANCE_THZ
    return {
        "phonon_bandstructure": bs.as_dict(),
        "phonon_dos": dos.as_dict(),
        "has_imaginary_modes": imaginary,
        **thermo,
        "gamma_modes": modes,
        "stability": {
            "dynamically_stable": not imaginary,
            "min_frequency_thz": round(lowest, 4),
            "tolerance_thz": IMAGINARY_TOLERANCE_THZ,
        },
    }


def phonon_anaddb(structure, ddb, name: str, ngqpt: int, insulator: bool):
    from abipy.abio.inputs import AnaddbInput

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        inp = AnaddbInput.phbands_and_dos(
            as_structure(structure),
            ngqpt=[ngqpt] * 3,
            nqsmall=NQSMALL,
            ndivsm=NDIVSM,
            asr=2,
            chneut=1,
            dipdip=1 if insulator else 0,
            lo_to_splitting=insulator,
        )
    return RUNNER.anaddb(inp, ddb, name)


@job
def abinit_phonons(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    ngqpt = int(settings["ph_ngqpt"])
    ddb, insulator = run_dfpt(prim, settings, "phonons")
    doc = phonon_document(
        phonon_anaddb(prim, ddb, "phonons_anaddb", ngqpt, insulator),
        prim,
        float(settings["thermal_t_max"]),
    )
    return base_document(
        prim,
        **doc,
        q_mesh=[ngqpt] * 3,
        n_atoms_primitive=len(prim),
        method=(
            "DFPT (ABINIT) on a Γ-centred q-mesh, Fourier interpolation (anaddb),"
            " abipy; "
        )
        + (
            "dipole-dipole interaction and LO-TO splitting included."
            if insulator
            else "metal: no electric-field response."
        ),
    )


# --- dielectric, Born charges, piezoelectric ------------------------------------------


def _tensor(value) -> list[list[float]] | None:
    if value is None:
        return None
    return np.asarray(value, dtype=float).round(4).tolist()


def ir_intensities(modes_iq, becs: np.ndarray, natom: int) -> list[float]:
    """Relative infrared intensities Σ_α |Σ_κβ Z*_κ,αβ u_ν(κβ)|² of the Γ modes
    (normalized to 1)."""
    out = []
    for displ in modes_iq:
        u = np.real(np.asarray(displ)).reshape(natom, 3)
        z = np.einsum("kab,kb->a", becs, u)
        out.append(float(np.dot(z, z)))
    top = max(out, default=0.0)
    return [round(x / top, 5) if top > 0 else 0.0 for x in out]


def dielectric_document(work, structure) -> dict:
    """ε∞, ε0, Born charges, piezoelectric and elastic tensors from anaddb.nc (abipy
    AnaddbNcFile)."""
    out: dict = {}
    with abiopen(find_output(work, "anaddb.nc")) as nc:
        eps_inf, eps0 = nc.epsinf, nc.eps0
        if eps_inf is not None:
            out["epsilon_electronic"] = _tensor(eps_inf)
        if eps0 is not None:
            out["epsilon_total"] = _tensor(eps0)
            if eps_inf is not None:
                out["epsilon_ionic"] = _tensor(
                    np.asarray(eps0, dtype=float) - np.asarray(eps_inf, dtype=float)
                )
        total = out.get("epsilon_total") or out.get("epsilon_electronic")
        if total is not None:
            out["epsilon_poly"] = round(float(np.trace(np.asarray(total)) / 3), 4)
        if nc.becs is not None:
            out["born_charges"] = (
                np.asarray(nc.becs.values, dtype=float).round(4).tolist()
            )
        if nc.has_elastic_data:
            data = nc.elastic_data
            piezo = getattr(data, "piezo_relaxed", None)
            if piezo is not None:
                out["piezo_c_per_m2"] = _tensor(getattr(piezo, "voigt", piezo))
            clamped = getattr(data, "piezo_clamped", None)
            if clamped is not None:
                out["piezo_clamped_c_per_m2"] = _tensor(
                    getattr(clamped, "voigt", clamped)
                )
            elastic = getattr(data, "elastic_relaxed", None)
            if elastic is not None:
                out["elastic_relaxed_gpa"] = _tensor(getattr(elastic, "voigt", elastic))
    out["method"] = (
        "DFPT (ABINIT) analysed with anaddb: relaxed-ion tensors, acoustic and"
        " charge-neutrality sum rules (asr 2, chneut 1)."
    )
    return out


def vibrational_document(work, structure, born) -> dict | None:
    """Γ modes with relative infrared intensities from the anaddb phonon output."""
    path = find_output(work, "_PHBST.nc", required=False)
    if path is None or born is None:
        return None
    natom = len(as_structure(structure))
    with abiopen(path) as f:
        phbands = f.phbands
        q = np.asarray(phbands.qpoints.frac_coords, dtype=float)
        iq = int(np.argmin(np.linalg.norm(q, axis=1)))
        freqs = np.asarray(phbands.phfreqs[iq], dtype=float) * EV_TO_THZ
        intensities = ir_intensities(
            phbands.phdispl_cart[iq], np.asarray(born, dtype=float), natom
        )
    acoustic = set(np.argsort(np.abs(freqs))[:3].tolist())
    modes = [
        {
            "mode": i + 1,
            "frequency_thz": round(float(f), 4),
            "frequency_cm-1": round(float(f) * THZ_TO_CM, 2),
            "ir_intensity": intensities[i],
            "acoustic": i in acoustic,
            "ir_active": i not in acoustic and intensities[i] > 0.01,
        }
        for i, f in enumerate(freqs)
    ]
    return {
        "modes": modes,
        "raman": False,
        "ir_units": "relative",
        "notes": [
            (
                "Γ-point frequencies from DFPT (anaddb, acoustic sum rule); infrared"
                " intensities from the mode effective charges (Born charges x"
                " eigendisplacements), normalized to the strongest."
            ),
            (
                "Raman activities need the non-linear response (ABINIT DFPT with dte);"
                " not computed."
            ),
        ],
    }


@job
def abinit_dielectric(structure: dict, settings: dict) -> dict:
    from abipy.abio.inputs import AnaddbInput

    prim = primitive(structure)
    ddb, insulator = run_dfpt(prim, settings, "dielectric", strain=True)
    if not insulator:
        raise RuntimeError(
            "Dielectric tensors, Born effective charges and piezoelectric coefficients"
            " need an insulator or semiconductor: the ground state of this structure is"
            " metallic."
        )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        inp = AnaddbInput.dfpt(
            prim, relaxed_ion=True, piezo=True, dde=True, strain=True
        )
    work = RUNNER.anaddb(inp, ddb, "dielectric_anaddb")
    dielectric = dielectric_document(work, prim)
    ngqpt = int(settings["ph_ngqpt"])
    bands = phonon_anaddb(prim, ddb, "dielectric_phonons", ngqpt, True)
    extra = {}
    if dielectric.get("elastic_relaxed_gpa"):
        from pymatgen.analysis.elasticity import ElasticTensor

        tensor = ElasticTensor.from_voigt(dielectric["elastic_relaxed_gpa"])
        extra = {
            **elastic_summary(tensor, prim),
            "fitting_method": "DFPT strain response (anaddb, relaxed ions)",
            "order": 2,
        }
    return base_document(
        prim,
        dielectric=dielectric,
        vibrational_spectra=vibrational_document(
            bands, prim, dielectric.get("born_charges")
        ),
        **extra,
    )


# --- Berry-phase polarization ---------------------------------------------------------

_POL = re.compile(
    r"Polarization in cartesian coordinates"
    r" \(C/m\^2\):(.*?)Total:\s*([-+\dEe.]+)\s+([-+\dEe.]+)"
    r"\s+([-+\dEe.]+)",
    re.S,
)


def parse_polarization(text: str) -> list[float] | None:
    hits = _POL.findall(text)
    if not hits:
        return None
    return [float(x.replace("D", "E")) for x in hits[-1][1:]]


def polarization_quantum(structure) -> list[float]:
    """e·R_i/Ω (C/m²) along each lattice vector: the polarization is defined modulo
    these."""
    s = as_structure(structure)
    e, volume = 1.602176634e-19, s.volume * 1e-30
    return [
        round(e * float(np.linalg.norm(v)) * 1e-10 / volume, 5)
        for v in s.lattice.matrix
    ]


@job
def abinit_polarization(structure: dict, settings: dict) -> dict:
    s = as_structure(structure)
    probe = ground_state(s, settings, "berry_probe")
    if not is_insulator(probe):
        raise RuntimeError(
            "The Berry-phase polarization is defined for insulators only: the ground"
            " state of this structure is metallic."
        )
    inp = make_input(
        s,
        settings,
        smearing="nosmearing",
        extra={"berryopt": -1, "rfdir": [1, 1, 1], "kptopt": 2},
    )
    work = RUNNER.abinit(inp, "berry")
    text = (
        (work / "run.abo").read_text(errors="replace")
        if (work / "run.abo").exists()
        else ""
    )
    value = parse_polarization(text)
    if value is None:
        raise RuntimeError(
            "ABINIT printed no Berry-phase polarization (see run.abo of the berry run)."
        )
    return base_document(
        s,
        dielectric={
            "polarization_c_per_m2": [round(v, 6) for v in value],
            "polarization_quantum_c_per_m2": polarization_quantum(s),
            "method": (
                "Berry phase (ABINIT berryopt -1). The absolute value is defined modulo"
                " the polarization quantum; spontaneous polarization is the difference"
                " to a centrosymmetric reference structure."
            ),
        },
    )


# --- quasi-harmonic approximation -----------------------------------------------------


def qha_document(structures, phdos_paths, energies, t_max: float) -> dict:
    """abipy QHA (Vinet) at P = 0: G, V, α, B, S, H, Cv, Cp versus T."""
    from abipy.dfpt.qha import QHA

    phdoses = []
    for path in phdos_paths:
        with abiopen(path) as f:
            phdoses.append(f.phdos)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        qha = QHA(
            [as_structure(s) for s in structures],
            phdoses,
            list(energies),
            eos_name="vinet",
        )
        num = int(round(t_max / T_STEP)) + 1
        fit = qha.fit_energies(0.0, t_max, num)
        thermo = qha.get_thermodynamic_properties(0.0, t_max, num)
        alpha_inner = np.asarray(
            qha.get_thermal_expansion_coeff(0.0, t_max, num).values, dtype=float
        )
    temps = np.asarray(fit.temp, dtype=float)
    volumes = np.asarray(qha.volumes, dtype=float)
    v_t = np.asarray(fit.min_vol, dtype=float)
    g_t = np.asarray(fit.min_en, dtype=float)
    b_t = np.asarray([f.b0 for f in fit.fits], dtype=float)  # eV/Å³
    alpha = np.full(temps.size, np.nan)
    alpha[1:-1] = alpha_inner[: temps.size - 2]

    def at_volume(prop):  # property per volume, interpolated at V(T)
        prop = np.asarray(prop, dtype=float)  # (nvols, num)
        order = np.argsort(volumes)
        return np.array(
            [
                np.interp(v_t[i], volumes[order], prop[order, i])
                for i in range(temps.size)
            ]
        )

    cv = at_volume(thermo.cv)  # eV/K per cell
    entropy = at_volume(thermo.entropy)
    cp = cv + np.nan_to_num(alpha) ** 2 * b_t * v_t * temps
    keep = slice(1, temps.size - 1)  # α needs both neighbours
    t = temps[keep]

    def fmt(values, digits):
        return [
            None if not np.isfinite(v) else round(float(v), digits)
            for v in np.asarray(values)[keep]
        ]

    return {
        "temperature_k": [round(float(v), 2) for v in t],
        "gibbs_free_energy_ev": fmt(g_t, 6),
        "helmholtz_free_energy_ev": fmt(g_t, 6),
        "enthalpy_ev": fmt(g_t + temps * entropy, 6),
        "entropy_j_per_kmol": fmt(entropy * EV_TO_J_PER_MOL, 4),
        "volume_a3": fmt(v_t, 5),
        "thermal_expansion_per_k": [
            None if not np.isfinite(v) else float(f"{v:.6e}") for v in alpha[keep]
        ],
        "linear_thermal_expansion_per_k": [
            None if not np.isfinite(v) else float(f"{v / 3:.6e}") for v in alpha[keep]
        ],
        "bulk_modulus_gpa": fmt(b_t * EV_PER_A3_TO_GPA, 3),
        "heat_capacity_v": fmt(cv * EV_TO_J_PER_MOL, 4),
        "heat_capacity_p": fmt(cp * EV_TO_J_PER_MOL, 4),
        "volumes_a3": volumes.round(5).tolist(),
        "electronic_energies_ev": [round(float(e), 6) for e in energies],
        "zero_point_energies_ev": np.asarray(thermo.zpe, dtype=float).round(6).tolist(),
        "n_atoms": len(as_structure(structures[0])),
        "pressure_gpa": 0.0,
        "units": {
            "gibbs_free_energy": "eV/cell",
            "heat_capacity_p": "J/(K·mol)",
            "volume": "Å³/cell",
        },
        "method": (
            f"Quasi-harmonic approximation (abipy QHA, Vinet EOS) from {len(volumes)}"
            " volumes, DFPT phonon DOS (ABINIT + anaddb) at each; at P = 0, G = F and"
            " H = G + TS."
        ),
    }


@job
def abinit_qha(structure: dict, settings: dict) -> dict:
    prim = primitive(structure)
    n, span = int(settings["qha_points"]), float(settings["qha_strain"])
    ngqpt = int(settings["ph_ngqpt"])
    structures, energies, phdos_paths = [], [], []
    for i, factor in enumerate(np.linspace(1 - span, 1 + span, n), start=1):
        cell = prim.copy()
        cell.scale_lattice(prim.volume * float(factor))
        relaxed, result, _ = relax(cell, settings, f"qha_v{i}")
        ddb, insulator = run_dfpt(relaxed, settings, f"qha_v{i}_dfpt")
        work = phonon_anaddb(relaxed, ddb, f"qha_v{i}_anaddb", ngqpt, insulator)
        structures.append(relaxed)
        energies.append(result["energy"])
        phdos_paths.append(find_output(work, "_PHDOS.nc"))
    return base_document(
        prim,
        thermal=qha_document(
            structures, phdos_paths, energies, float(settings["thermal_t_max"])
        ),
    )


BOHR = BOHR_A  # re-exported for the tests
