"""ABINIT property engines (abinit/*.py) with the ABINIT executables replaced.

* Ground states and relaxations: ASE's EMT potential stands in for ABINIT
  (:class:`FakeRunner`), exactly as for the Quantum ESPRESSO engines, so the numerics
  (fits, stress-strain, references) are tested for real. The ABINIT inputs are still
  built with abipy from real pseudopotential files (abipy's bundled Al and Ni).
* File post-processing: abipy's own reference outputs (Ni: GSR, DEN, FATBANDS, POT, VHA)
  are copied where ABINIT would have written them and read through the engines' abipy
  readers.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.engines.workflow.adapters.abinit import (
    defects,
    dfpt,
    electronic,
    energetics,
    engine,
    excited,
    hubbard,
    magnetism,
    mechanics,
    optics,
    surfaces,
)
from backend.engines.workflow.adapters.analysis import defects as defect_analysis
from backend.engines.workflow.adapters.analysis.mechanics import pressure_gpa
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .helpers import submit, upload

abipy = pytest.importorskip("abipy")
PSEUDO_DIR = Path(abipy.__file__).parent / "data" / "pseudos"
REFS = Path(abipy.__file__).parent / "data" / "refs"
NI = REFS / "ni_ebands"

SETTINGS = engine.abinit_settings(
    {
        "ecut": 20,
        "kppa": 200,
        "tolmxf": 2e-4,
        "relax_steps": 200,
        "eos_points": 7,
        "eos_strain": 0.06,
        "elastic_strain": 0.01,
        "reference_box": 9.0,
        "slab_thickness": 6.0,
        "slab_vacuum": 10.0,
        "surface_miller": "1 1 1",
    },
    {
        "pseudos": [
            str(PSEUDO_DIR / name)
            for name in ("Al.oncvpsp", "Ni-sp.psp8", "Si.oncvpsp", "33as.pspnc")
        ]
    },
)


def aluminium(a: float = 4.05):
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(a),
        ["Al"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def ni3al():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(3.57),
        ["Al", "Ni", "Ni", "Ni"],
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


class FakeRunner(engine.AbinitRunner):
    """EMT in place of ABINIT for ground states and relaxations; reference files for
    everything else."""

    def __init__(self):
        self.inputs: dict[str, object] = {}
        # abinit run name -> {suffix: reference file}
        self.files: dict[str, dict[str, Path]] = {}
        # anaddb run name -> {file name: reference file}
        self.anaddb_files: dict[str, dict[str, Path]] = {}
        # ground-state name -> synthetic result (no EMT)
        self.results: dict[str, dict] = {}
        self.relax_gsr: dict[str, Path] = {}  # relaxation name -> reference GSR.nc
        self.edges: dict = {}  # band gap / VBM / CBM added to every EMT result

    @staticmethod
    def _atoms(inp):
        from ase.calculators.emt import EMT
        from pymatgen.io.ase import AseAtomsAdaptor

        atoms = AseAtomsAdaptor.get_atoms(inp.structure)
        atoms.calc = EMT()
        return atoms

    @staticmethod
    def _result(atoms) -> dict:
        from ase.stress import voigt_6_to_full_3x3_stress
        from pymatgen.io.ase import AseAtomsAdaptor

        return {
            "energy": float(atoms.get_potential_energy()),
            "forces": atoms.get_forces().tolist(),
            "stress": voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist(),
            "n_atoms": len(atoms),
            "efermi": 0.0,
            "bandgap": 0.0,
            "nelect": 0.0,
            "nsppol": 1,
            "magnetization": None,
            "structure": AseAtomsAdaptor.get_structure(atoms).as_dict(),
            "dir_name": str(Path.cwd()),
        }

    def ground_state(self, inp, name):
        self.inputs[name] = inp
        if name in self.results:
            return {**self._blank(inp), **self.results[name]}
        return {**self._result(self._atoms(inp)), **self.edges}

    @staticmethod
    def _blank(inp) -> dict:
        return {
            "energy": 0.0,
            "forces": [[0.0] * 3] * len(inp.structure),
            "stress": [[0.0] * 3] * 3,
            "n_atoms": len(inp.structure),
            "efermi": 0.0,
            "bandgap": 0.0,
            "nsppol": 1,
            "magnetization": None,
            "structure": inp.structure.as_dict(),
        }

    def anaddb(self, anaddb_inp, ddb, name):
        self.inputs[name] = anaddb_inp
        work = Path.cwd() / name
        (work / engine.OUTDIR).mkdir(parents=True, exist_ok=True)
        for target, source in self.anaddb_files[name].items():
            shutil.copy(source, work / target)
        return work

    def relax(self, inp, name):
        from ase.constraints import FixAtoms
        from ase.filters import FrechetCellFilter
        from ase.optimize import BFGS

        self.inputs[name] = inp
        if name in self.relax_gsr:
            work = Path.cwd() / name / engine.OUTDIR
            work.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.relax_gsr[name], work / "out_GSR.nc")
            return engine.read_relaxation(work.parent)
        atoms = self._atoms(inp)
        fixed = [i - 1 for i in (inp.get("iatfix") or [])]
        if fixed:
            atoms.set_constraint(FixAtoms(indices=fixed))
        history = []
        if inp.get("ionmov"):
            target = atoms if not inp.get("optcell") else FrechetCellFilter(atoms)
            opt = BFGS(target, logfile=None)
            opt.attach(
                lambda: history.append(
                    {"energy": float(atoms.get_potential_energy()), "forces": None}
                )
            )
            opt.run(fmax=float(inp["tolmxf"]) / engine.EV_A_TO_HA_BOHR * 0.5, steps=500)
        result = {**self._result(atoms), **self.edges}
        return result["structure"], result, history

    def optic(self, text, name):
        self.inputs[name] = text
        work = Path.cwd() / name / engine.OUTDIR
        work.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.files[name]["_OPTIC.nc"], work / "out_OPTIC.nc")
        return work.parent

    def abinit(self, inp, name, *, inputs=None):
        self.inputs[name] = inp
        if name not in self.files:
            raise engine.ToolMissing(
                f"No such file: ABINIT program abinit (fake) for {name}"
            )
        work = Path.cwd() / name / engine.OUTDIR
        work.mkdir(parents=True, exist_ok=True)
        for suffix, source in self.files[name].items():
            shutil.copy(source, work / f"out{suffix}")
        return work.parent


@pytest.fixture
def abinit(tmp_path, monkeypatch):
    fake = FakeRunner()
    for module in (engine, electronic, surfaces, dfpt, optics, magnetism, excited):
        monkeypatch.setattr(module, "RUNNER", fake)
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- engine ---------------------------------------------------------------------------


def test_inputs_are_built_with_abipy_and_real_pseudopotentials():
    inp = engine.make_input(
        ni3al(), {**SETTINGS, "spin_mode": "polarized"}, extra={"prtdos": 3}
    )
    text = engine.input_text(inp)
    assert "Ni-sp.psp8" in text and "Al.oncvpsp" in text
    assert inp["prtdos"] == 3 and inp["iomode"] == 3 and inp["nsppol"] == 2
    assert [m[2] for m in inp["spinat"]] == [0.2, 3.0, 3.0, 3.0]  # Ni starts magnetic
    assert engine.valences(ni3al(), SETTINGS) == {"Al": 3.0, "Ni": 18.0}
    iso = engine.make_input(aluminium(), SETTINGS, **engine.isolated_options())
    assert iso["ngkpt"] == [1, 1, 1] and iso["nsym"] == 1 and iso["nsppol"] == 2


def test_missing_programs_and_pseudopotentials_are_named(monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(engine.ToolMissing, match="anaddb"):
        engine.command("anaddb")
    with pytest.raises(ValueError, match="fr_pseudos"):
        engine.pseudos_for(SETTINGS, "fr_pseudos", "Spin-orbit coupling")


def test_relax_passes_abinit_variables(abinit):
    relaxed, result, _ = engine.relax(aluminium(4.0), SETTINGS, "cell", cell=True)
    inp = abinit.inputs["cell"]
    assert inp["ionmov"] == 22 and inp["optcell"] == 2 and inp["ecutsm"] == 0.5
    assert abs(pressure_gpa(result["stress"])) < 0.5
    engine.relax(ni3al(), SETTINGS, "fixed", fixed=[0, 1])
    assert (
        abinit.inputs["fixed"]["iatfix"] == [1, 2]
        and abinit.inputs["fixed"]["natfix"] == 2
    )


def test_ground_state_is_read_with_abipy(tmp_path):
    work = tmp_path / "gs" / "outdata"
    work.mkdir(parents=True)
    for suffix in ("_GSR.nc", "_DEN.nc"):
        shutil.copy(NI / f"ni_666k{suffix}", work / f"out{suffix}")
    gs = engine.read_ground_state(work.parent)
    assert gs["nsppol"] == 2 and gs["n_atoms"] == 1 and gs["bandgap"] == 0.0
    assert len(gs["stress"]) == 3 and np.isfinite(gs["energy"])
    mag = gs["magnetization"]
    assert 0.5 < mag["total_mu_b"] < 0.8 and mag["absolute_mu_b"] >= mag["total_mu_b"]
    assert mag["site_moments_mu_b"][0] == pytest.approx(0.68, abs=0.05)


# --- structural and mechanical --------------------------------------------------------


def test_equation_of_state_and_enthalpy(abinit):
    doc = mechanics.abinit_eos.original(aluminium().as_dict(), SETTINGS)
    out = normalize("eos", doc)
    fit = out["datasets"]["relax"]["fits"]["birch_murnaghan"]
    assert 20 < fit["b0_gpa"] < 120 and len(out["datasets"]["relax"]["volume"]) == 7
    p = out["pressure"]["pressure_gpa"]
    assert p[0] > 0 > p[-1]
    assert (
        abs(out["equilibrium"]["pressure_gpa"]) < 2
        and out["equilibrium"]["lattice"]["a"] > 3.8
    )
    h = doc["enthalpy"]
    assert h["pressure_gpa"] == sorted(h["pressure_gpa"]) and len(h["enthalpy_ev"]) == 7
    assert out["enthalpy"]["pressure_gpa"] == h["pressure_gpa"]
    assert doc["program"] == "abinit"


def test_elastic_constants_from_stress_strain(abinit):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = mechanics.abinit_elastic.original(relaxed, SETTINGS)
    out = normalize("elastic", doc)
    c = np.asarray(out["voigt_gpa"])
    assert (
        c[0, 0] > c[0, 1] > 0
        and c[3, 3] > 0
        and c[0, 0] == pytest.approx(c[2, 2], rel=0.02)
    )
    assert (
        out["mechanical_stability"]["stable"]
        and 0.2 < out["derived"]["homogeneous_poisson"] < 0.45
    )
    assert (
        len(doc["stress_strain"]) == 24
        and len(doc["stress_strain"][0]["stress_voigt_gpa"]) == 6
    )


# --- energetics -----------------------------------------------------------------------


def test_formation_and_cohesive_energy(abinit):
    doc = energetics.abinit_energetics.original(ni3al().as_dict(), SETTINGS)
    out = normalize("energetics", doc)
    assert out["formula"] == "AlNi3" and out["cohesive_energy_ev_per_atom"] > 0
    assert (
        out["formation_energy_ev_per_atom"] is not None
        and abs(out["formation_energy_ev_per_atom"]) < 0.5
    )
    assert {r["element"] for r in out["references"]} == {"Al", "Ni"}
    atom = abinit.inputs["atom_Ni"]
    assert (
        atom["nsppol"] == 2
        and atom["ngkpt"] == [1, 1, 1]
        and atom["spinat"] == [[0.0, 0.0, 1.0]]
    )
    assert abinit.inputs["ref_Ni"]["optcell"] == 2


def test_formation_energy_of_an_element_is_zero(abinit):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = energetics.abinit_energetics.original(relaxed, SETTINGS)
    assert normalize("energetics", doc)[
        "formation_energy_ev_per_atom"
    ] == pytest.approx(0.0, abs=0.01)


# --- projected DOS and fields ---------------------------------------------------------


def _ni():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice([[0, 1.76, 1.76], [1.76, 0, 1.76], [1.76, 1.76, 0]]),
        ["Ni"],
        [[0, 0, 0]],
    )


def test_projected_dos_from_fatbands(abinit):
    abinit.files["pdos"] = {
        "_GSR.nc": NI / "ni_666k_GSR.nc",
        "_DEN.nc": NI / "ni_666k_DEN.nc",
        "_FATBANDS.nc": NI / "ni_666k_FATBANDS.nc",
    }
    doc = electronic.abinit_pdos.original(
        _ni().as_dict(), {**SETTINGS, "spin_mode": "polarized"}
    )
    assert abinit.inputs["pdos"]["prtdos"] == 3 and abinit.inputs["pdos"]["iomode"] == 3
    out = normalize("dos", doc)
    assert set(out["elements"]) == {"Ni"} and {"s", "p", "d"} <= set(out["orbitals"])
    assert (
        len(out["orbitals"]["d"]["up"]) == len(out["energies_ev"])
        and "down" in out["orbitals"]["d"]
    )
    # Ni: d states dominate
    assert max(out["orbitals"]["d"]["up"]) > max(out["orbitals"]["s"]["up"])
    assert out["at_fermi"]["total"] > 0
    charges = normalize("charges", doc)
    assert (
        charges["sites"][0]["species"] == "Ni"
        and 15 < charges["sites"][0]["charge"] < 18.5
    )
    assert charges["sites"][0]["valence"] == 18.0


def test_charge_density_fields(abinit):
    abinit.files["charge"] = {
        "_GSR.nc": NI / "ni_666k_GSR.nc",
        "_DEN.nc": NI / "ni_666k_DEN.nc",
        "_VHA.nc": NI / "ni_666k_VHA.nc",
        "_POT.nc": NI / "ni_666k_POT.nc",
        # generic reader: a Hartree file stands in for VPSP, a density file for ELF
        "_VPSP.nc": NI / "ni_666k_VHA.nc",
        "_ELF.nc": NI / "ni_666k_DEN.nc",
    }
    doc = electronic.abinit_charge.original(
        _ni().as_dict(), {**SETTINGS, "spin_mode": "polarized"}
    )
    inp = abinit.inputs["charge"]
    assert all(inp[k] == 1 for k in ("prtvha", "prtpot", "prtvpsp", "prtelf"))
    out = normalize("charge_density", doc)
    fields = out["fields"]
    assert {
        "density",
        "spin_density",
        "potential",
        "hartree_potential",
        "ks_potential",
        "elf",
    } <= set(fields)
    assert fields["density"]["unit"] == "e/Å³" and fields["potential"]["unit"] == "eV"
    assert (
        abinit_dir := Path.cwd() / "density.cube"
    ).exists() and abinit_dir.stat().st_size > 1000
    # the generic reader gives exactly abipy's Hartree potential: V = V_H + "V_loc" = 2
    # V_H here
    assert fields["potential"]["max"] == pytest.approx(
        2 * fields["hartree_potential"]["max"], rel=1e-6
    )
    assert len(fields["density"]["planar"]["a"]["value"]) > 5
    mag = normalize("magnetism", doc)
    assert mag["moments"]["sites"][0]["moment_mu_b"] == pytest.approx(0.68, abs=0.05)


# --- surfaces -------------------------------------------------------------------------


def test_surface_energy_of_al111(abinit):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = surfaces.abinit_surface.original(relaxed, SETTINGS)
    out = normalize("surface", doc)
    assert out["miller"] == [1, 1, 1] and 0.2 < out["surface_energy_j_per_m2"] < 2.0
    assert out["symmetric"] and not out["polar"]
    # no field files in this test
    assert any("work function" in w for w in out["warnings"])
    slab_inp = abinit.inputs["surf_slab"]
    assert slab_inp["ngkpt"][2] == 1 and slab_inp["ionmov"] == 22


# --- DFPT: phonons, dielectric, polarization, quasi-harmonic --------------------------

ALAS = REFS / "alas_phonons"
ALAS_DTE = REFS / "alas_nl_dfpt"
SI_QHA = REFS / "si_qha"


def _phbst_structure(path):
    with engine.abiopen(path) as f:
        return f.structure.as_dict()


def test_dfpt_multi_dataset_input():
    si = st.silicon()
    prim = dfpt.primitive(si.as_dict())
    multi, ddb = dfpt.dfpt_input(prim, SETTINGS, insulator=True, ngqpt=2, strain=True)
    qpts = dfpt.irreducible_qpoints(prim, 2)
    assert [0.0, 0.0, 0.0] in qpts and len(qpts) == 3  # Γ, L and X of the 2x2x2 mesh
    assert multi.ndtset == 3 + 2 * (len(qpts) - 1) and ddb == [3, 5, 7]
    gs, ddk, gamma = multi[0], multi[1], multi[2]
    assert (
        gs.get("occopt", 1) == 1 and gs["prtwf"] == 1 and gs["tolvrs"] == dfpt.GS_TOLVRS
    )
    assert (
        ddk["rfelfd"] == 2
        and ddk["iscf"] == -3
        and "tolvrs" not in ddk
        and ddk["tolwfr"] == dfpt.NSCF_TOLWFR
    )
    assert (
        gamma["rfphon"] == 1
        and gamma["rfelfd"] == 3
        and gamma["getddk"] == 2
        and gamma["rfstrs"] == 3
    )
    assert gamma["rfatpol"] == [1, 2] and gamma["kptopt"] == 2
    wfq, ph = multi[3], multi[4]
    assert (
        wfq["iscf"] == -2
        and wfq["kptopt"] == 3
        and wfq["qpt"] == ph["qpt"] != [0, 0, 0]
    )
    assert (
        ph["getwfq"] == 4
        and ph["getwfk"] == 1
        and ph["rfphon"] == 1
        and "rfelfd" not in ph
    )
    assert "ndtset 7" in engine.input_text(multi)
    metal, ddb = dfpt.dfpt_input(prim, SETTINGS, insulator=False, ngqpt=2)
    assert "rfelfd" not in metal[1] and metal[1]["rfphon"] == 1 and ddb == [2, 4, 6]


def _alas_runs(abinit, name, insulator=True):
    abinit.results[f"{name}_probe"] = {"bandgap": 1.5 if insulator else 0.0}
    abinit.files[name] = {"_DS3_DDB": ALAS / "trf2_3_DDB"}


def test_phonons_from_anaddb(abinit):
    structure = _phbst_structure(ALAS / "trf2_5.out_PHBST.nc")
    _alas_runs(abinit, "phonons")
    abinit.anaddb_files["phonons_anaddb"] = {
        "outdata/out_PHBST.nc": ALAS / "trf2_5.out_PHBST.nc",
        "outdata/out_PHDOS.nc": ALAS / "trf2_5.out_PHDOS.nc",
    }
    doc = dfpt.abinit_phonons.original(structure, {**SETTINGS, "ph_ngqpt": 4})
    anaddb_inp = abinit.inputs["phonons_anaddb"]
    assert anaddb_inp["dipdip"] == 1 and list(anaddb_inp["ngqpt"]) == [4, 4, 4]
    out = normalize("phonons", doc)
    assert out["bands"]["segments"] and out["dos"]["frequencies"]
    assert out["stability"]["dynamically_stable"] and not out["has_imaginary_modes"]
    optical = [m for m in out["gamma_modes"] if m["kind"] == "optical"]
    assert optical and 9 < optical[0]["frequency_thz"] < 12  # AlAs TO ≈ 361 cm⁻¹
    assert np.linalg.norm(optical[0]["eigendisplacement"]) == pytest.approx(
        1.0, abs=1e-3
    )
    thermo = out["thermo"]
    cv = thermo["heat_capacity"]
    # Dulong-Petit 6R ≈ 49.9
    assert cv[0] == pytest.approx(0.0, abs=1e-6) and 45 < cv[-1] < 50.5
    assert doc["zero_point_energy_ev"] > 0 and doc["program"] == "abinit"


def test_dielectric_born_charges_and_ir(abinit):
    structure = _phbst_structure(ALAS / "trf2_5.out_PHBST.nc")
    _alas_runs(abinit, "dielectric")
    abinit.anaddb_files["dielectric_anaddb"] = {
        "anaddb.nc": ALAS_DTE / "AlAs_nl_dte_anaddb.nc"
    }
    abinit.anaddb_files["dielectric_phonons"] = {
        "outdata/out_PHBST.nc": ALAS / "trf2_5.out_PHBST.nc",
        "outdata/out_PHDOS.nc": ALAS / "trf2_5.out_PHDOS.nc",
    }
    doc = dfpt.abinit_dielectric.original(structure, SETTINGS)
    assert abinit.inputs["dielectric"][2]["rfstrs"] == 3  # Γ dataset with strain
    out = normalize("dielectric", doc)
    assert out["epsilon_electronic"][0][0] == pytest.approx(9.20, abs=0.01)
    assert out["epsilon_total"][0][0] == pytest.approx(10.96, abs=0.01)
    assert out["epsilon_ionic"][0][0] == pytest.approx(1.76, abs=0.02)
    z = np.asarray(out["born_charges"])
    assert (
        z.shape == (2, 3, 3)
        and z[0, 0, 0] == pytest.approx(-z[1, 0, 0], abs=0.05)
        and abs(z[0, 0, 0]) > 1.5
    )
    ir = normalize("vibrational_spectra", doc)["modes"]
    active = [m for m in ir if m["ir_active"]]
    assert len(active) == 3 and all(
        m["ir_intensity"] == pytest.approx(1.0, abs=0.05) for m in active
    )


def test_dielectric_refuses_metals(abinit):
    _alas_runs(abinit, "dielectric", insulator=False)
    with pytest.raises(RuntimeError, match="metallic"):
        dfpt.abinit_dielectric.original(
            _phbst_structure(ALAS / "trf2_5.out_PHBST.nc"), SETTINGS
        )


def test_berry_phase_polarization(abinit, monkeypatch):
    abinit.results["berry_probe"] = {"bandgap": 1.0}
    abinit.files["berry"] = {}

    def fake(inp, name, *, inputs=None):
        abinit.inputs[name] = inp
        work = Path.cwd() / name
        work.mkdir()
        (work / "run.abo").write_text(
            " Polarization in cartesian coordinates (a.u.):\n     Total:  0.1E-02 "
            " 0.2E-02  0.3E-02\n Polarization in cartesian coordinates (C/m^2):\n    "
            " (the sum of the electronic and ionic Berry phase has been folded into"
            " [-1, 1])\n     Electronic berry phase:  0.1E+00  0.1E+00  0.1E+00\n    "
            " Total:   0.12345678E+00  -0.20000000E-01  0.00000000E+00\n"
        )
        return work

    monkeypatch.setattr(abinit, "abinit", fake)
    doc = dfpt.abinit_polarization.original(st.silicon().as_dict(), SETTINGS)
    assert (
        abinit.inputs["berry"]["berryopt"] == -1
        and abinit.inputs["berry"].get("occopt", 1) == 1
    )
    out = normalize("dielectric", doc)
    assert out["polarization_c_per_m2"] == [0.123457, -0.02, 0.0]
    assert all(q > 0 for q in out["polarization_quantum_c_per_m2"])


def test_quasi_harmonic_thermodynamics(abinit):
    names = ["-4", "-2", "+0", "+2", "+4", "+6"]
    for i, n in enumerate(names, start=1):
        abinit.relax_gsr[f"qha_v{i}"] = SI_QHA / f"mp-149_{n}_GSR.nc"
        abinit.results[f"qha_v{i}_dfpt_probe"] = {"bandgap": 0.5}
        abinit.files[f"qha_v{i}_dfpt"] = {"_DS3_DDB": ALAS / "trf2_3_DDB"}
        abinit.anaddb_files[f"qha_v{i}_anaddb"] = {
            "outdata/out_PHDOS.nc": SI_QHA / f"mp-149_{n}_PHDOS.nc"
        }
    structure = (
        engine.read_ground_state_structure(SI_QHA / "mp-149_+0_GSR.nc")
        if hasattr(engine, "read_ground_state_structure")
        else None
    )
    with engine.abiopen(SI_QHA / "mp-149_+0_GSR.nc") as g:
        structure = g.structure.as_dict()
    doc = dfpt.abinit_qha.original(
        structure, {**SETTINGS, "qha_points": 6, "thermal_t_max": 800}
    )
    out = normalize("thermal", doc)
    t = np.asarray(out["temperature_k"])
    i300 = int(np.argmin(np.abs(t - 300)))
    linear = out["linear_thermal_expansion_per_k"][i300]
    assert 2e-6 < linear < 5e-6  # Si: 2.6e-6 /K at room temperature (GGA: higher)
    assert out["thermal_expansion_per_k"][i300] == pytest.approx(3 * linear, rel=1e-3)
    assert out["volume_a3"][-1] > out["volume_a3"][i300]
    assert out["heat_capacity_p"][i300] > out["heat_capacity_v"][i300] > 15
    assert 70 < out["bulk_modulus_gpa"][i300] < 100
    assert (
        out["entropy_j_per_kmol"][i300] > 0
        and out["enthalpy_ev"][i300] > out["gibbs_free_energy_ev"][i300]
    )


# --- optics, transport, magnetism, spin-orbit -----------------------------------------


def test_optics_inputs_and_dielectric_function(abinit):
    si = st.silicon()
    multi, nscf, ddks = optics.optics_input(si, SETTINGS)
    assert multi.ndtset == 5 and nscf == 2 and ddks == [3, 4, 5]
    assert (
        multi[1]["iscf"] == -2
        and multi[1]["nband"] >= 3 * 16
        and "tolvrs" not in multi[1]
    )
    assert [multi[i]["rfdir"] for i in (2, 3, 4)] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert all(multi[i]["rfelfd"] == 2 and multi[i]["getwfk"] == 2 for i in (2, 3, 4))
    abinit.files["optics"] = {
        "_DS2_WFK.nc": REFS / "si_ebands" / "si_scf_WFK.nc",
        **{f"_DS{i}_DDK.nc": REFS / "si_ebands" / "si_scf_GSR.nc" for i in (3, 4, 5)},
    }
    abinit.files["optic"] = {"_OPTIC.nc": REFS / "gaas_optic" / "gaas_121212_OPTIC.nc"}
    doc = optics.abinit_optics.original(si.as_dict(), SETTINGS)
    text = abinit.inputs["optic"]
    assert (
        "&FILES" in text
        and "ddkfile_3" in text
        and "out_DS2_WFK.nc" in text
        and "lin_comp" in text
    )
    out = normalize("optics", doc)
    # yy taken as the mean (GaAs is cubic)
    assert out["computed_components"] == [
        "xx",
        "zz",
    ]
    assert 10 < out["eps_static"]["average"] < 16 and out["n_static"] == pytest.approx(
        np.sqrt(out["eps_static"]["average"]), rel=0.01
    )
    assert out["transitions"]["onset_ev"] < 2 and len(out["eels"]) == len(
        out["energy_ev"]
    )
    i = int(np.argmax(out["imaginary"]))
    e1, e2 = out["real"][i], out["imaginary"][i]
    assert out["eels"][i] == pytest.approx(e2 / (e1**2 + e2**2), rel=1e-3)


def test_transport_needs_boltztrap2(abinit):
    pytest.importorskip("pytest")
    try:
        import BoltzTraP2  # noqa: F401

        pytest.skip("BoltzTraP2 is installed")
    except ImportError:
        pass
    with pytest.raises(engine.ToolMissing, match="BoltzTraP2"):
        optics.abinit_transport.original(st.silicon().as_dict(), SETTINGS)
    assert "transport" not in abinit.inputs  # failed before running ABINIT
    atoms, kpts, bands, fermi, nelect, weight = optics.band_data(
        REFS / "si_ebands" / "si_scf_GSR.nc"
    )
    assert (
        len(atoms) == 2
        and bands.shape[1] == len(kpts)
        and nelect == 8
        and weight == 2.0
    )


def _fcc_ni():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(3.52),
        ["Ni"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def test_magnetic_orderings_and_exchange(abinit):
    ni = _fcc_ni()
    cands = magnetism.orderings(ni)
    abinit.results["mag_nm"] = {"energy": -40.0}
    abinit.results["mag_fm"] = {
        "energy": -40.4,
        "magnetization": {
            "total_mu_b": 2.4,
            "absolute_mu_b": 2.5,
            "site_moments_mu_b": [0.6] * 4,
        },
    }
    for n, cand in enumerate(cands, start=1):
        size = len(cand["structure"])
        abinit.results[f"mag_afm{n}"] = {
            "energy": -10.1 * size + 0.01 * size,
            "magnetization": {
                "total_mu_b": 0.0,
                "absolute_mu_b": 0.6 * size,
                "site_moments_mu_b": [0.6 * x for x in cand["signs"]],
            },
        }
    doc = magnetism.abinit_magnetic.original(ni.as_dict(), SETTINGS)
    fm_inp = abinit.inputs["mag_fm"]
    assert fm_inp["nsppol"] == 2 and [v[2] for v in fm_inp["spinat"]] == [3.0] * 4
    assert abinit.inputs["mag_nm"]["nsppol"] == 1
    out = normalize("magnetism", doc)
    assert out["ground_state"] == "Ferromagnetic" and out[
        "afm_minus_fm_mev_per_magnetic_atom"
    ] == pytest.approx(10)
    layered = next(e for e in out["exchange"] if "planes" in e["ordering"])
    assert layered["z_opposite"] == 8 and layered["spin"] == 0.3
    # J > 0: ferromagnetic
    assert layered["j1_mev"] == pytest.approx(10 / (8 * 0.09), rel=1e-3)


def test_magnetic_anisotropy_needs_and_uses_fr_pseudopotentials(abinit):
    ni = _fcc_ni()
    with pytest.raises(ValueError, match="fr_pseudos"):
        magnetism.abinit_magnetic_anisotropy.original(ni.as_dict(), SETTINGS)
    energies = {"001": -40.0, "100": -40.0, "110": -39.9996, "111": -39.9992}
    for label, e in energies.items():
        abinit.results[f"mae_{label}"] = {"energy": e}
    doc = magnetism.abinit_magnetic_anisotropy.original(
        ni.as_dict(), {**SETTINGS, "fr_pseudos": SETTINGS["pseudos"]}
    )
    inp = abinit.inputs["mae_111"]
    assert inp["nspinor"] == 2 and inp["nspden"] == 4 and inp["so_psp"] == [1]
    assert np.allclose(inp["spinat"][0], [3 / np.sqrt(3)] * 3, atol=1e-5)
    mae = normalize("magnetism", doc)["anisotropy"]
    assert mae["easy_axis"] in ("[001]", "[100]") and mae["hard_axis"] == "[111]"
    assert mae["mae_mev_per_magnetic_atom"] == pytest.approx(0.2, abs=1e-6)


def test_spin_orbit_bands(abinit):
    si_dir = REFS / "si_ebands"
    for name in ("soc_bands", "sr_bands"):
        abinit.files[name] = {
            "_DS1_GSR.nc": si_dir / "si_scf_GSR.nc",
            "_DS2_GSR.nc": si_dir / "si_nscf_GSR.nc",
        }
    settings = {**SETTINGS, "fr_pseudos": SETTINGS["pseudos"], "band_ndivsm": 5}
    doc = magnetism.abinit_soc_bands.original(st.silicon().as_dict(), settings)
    soc = abinit.inputs["soc_bands"]
    assert (
        soc[0]["nspinor"] == 2
        and soc[1]["nband"] == 2 * abinit.inputs["sr_bands"][1]["nband"]
    )
    out = normalize("band_structure", doc)
    assert out["segments"]
    so = normalize("spin_orbit", doc)
    # same reference files
    assert so["bandgap_soc_ev"] > 0 and so["gap_change_ev"] == 0.0


# --- catalog, plan and flow -----------------------------------------------------------


def abinit_req(mid, properties, **params):
    return {
        "material_id": mid,
        "program_id": "abinit",
        "properties": properties,
        "method_id": "pbe",
        "profile_id": "custom" if params else "standard",
        "parameters": params,
    }


def test_phase1_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = ["eos", "elastic", "formation_energy", "pdos", "charge_density", "surfaces"]
    body = client.post(
        "/api/v1/calculations/plan/", abinit_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == [
        "relax",
        "eos",
        "elastic",
        "energetics",
        "pdos",
        "charge",
        "surface",
    ]
    assert body["plan"]["estimate"]["total_core_hours"] > 0
    resp = submit(client, abinit_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == [
        "relax",
        "eos",
        "elastic",
        "energetics",
        "pdos",
        "charge",
        "surface",
    ]


def test_phase2_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = ["phonons", "thermal_expansion", "dielectric", "polarization"]
    body = client.post(
        "/api/v1/calculations/plan/", abinit_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == [
        "relax",
        "phonons",
        "dielectric",
        "polarization",
        "qha",
    ]
    costs = {s["key"]: s["core_hours"] for s in body["plan"]["stages"]}
    assert costs["qha"] > costs["phonons"] > costs["polarization"]
    resp = submit(client, abinit_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == [
        "relax",
        "phonons",
        "dielectric",
        "polarization",
        "qha",
    ]


def test_phase3_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = [
        "optics",
        "transport",
        "magnetism",
        "magnetic_anisotropy",
        "spin_orbit_bands",
    ]
    body = client.post(
        "/api/v1/calculations/plan/", abinit_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    stages = [
        "relax",
        "optics",
        "transport",
        "magnetic",
        "magnetic_anisotropy",
        "soc_bands",
    ]
    assert [s["key"] for s in body["plan"]["stages"]] == stages
    resp = submit(client, abinit_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == stages


# --- phase 4: defects -----------------------------------------------------------------

DEFECTS = {
    **SETTINGS,
    "defect_min_length": 7.0,
    "defect_max_interstitials": 1,
    "defect_dopant": None,
    "defect_charges": 1,
    "defect_dielectric": 10.0,
    "neb_images": 3,
    "neb_fmax": 0.1,
}


def test_madelung_energy_and_image_correction():
    from pymatgen.core import Lattice

    lattice = Lattice.cubic(10.0)
    # simple cubic point charges in a neutralizing background: −α/(2L) e²/(4πε₀), α =
    # 2.8373
    assert defect_analysis.madelung_energy(lattice) == pytest.approx(
        -2.837297 / 20 * defects.COULOMB_EV_A, rel=1e-3
    )
    s = aluminium()
    assert defect_analysis.image_correction(s, 0, 10) == 0.0
    assert defect_analysis.image_correction(s, 2, 10) == pytest.approx(
        4 * defect_analysis.image_correction(s, 1, 10)
    )
    assert defect_analysis.image_correction(s, 1, 10) > 0
    assert defect_analysis.image_correction(s, -1, 5) == pytest.approx(
        2 * defect_analysis.image_correction(s, 1, 10)
    )


def test_envelope_and_transition_levels():
    states = [
        {"charge": 0, "formation_energy_vbm_ev": 2.0},
        {"charge": 1, "formation_energy_vbm_ev": 1.0},
        {"charge": -1, "formation_energy_vbm_ev": 3.5},
    ]
    env = defect_analysis.envelope(states, 2.0)
    assert env["stable_charge"][0] == 1 and env["stable_charge"][-1] == -1
    assert [lv["label"] for lv in env["transition_levels"]] == ["ε(+1/+0)", "ε(+0/-1)"]
    assert [lv["level_ev"] for lv in env["transition_levels"]] == [1.0, 1.5]
    assert env["formation_energy_ev"][0] == 1.0 and env["formation_energy_ev"][
        -1
    ] == pytest.approx(1.5, abs=1e-3)


def test_charged_defects_in_an_insulating_host(abinit):
    # EMT energies, band edges of an insulator
    abinit.edges = {
        "bandgap": 2.0,
        "vbm": 0.0,
        "cbm": 2.0,
    }
    doc = defects.abinit_defects.original(aluminium().as_dict(), DEFECTS)
    out = normalize("defects", doc)
    by = {d["label"]: d for d in out["defects"]}
    assert (
        set(by) == {"V_Al", "Al_i1"}
        and out["supercell_atoms"] == 32
        and out["host_gap_ev"] == 2.0
    )
    vac = by["V_Al"]
    assert [s["charge"] for s in vac["charge_states"]] == [0, -1, 1]
    assert (
        abinit.inputs["defect_01_q+1"]["charge"] == 1
        and abinit.inputs["defect_01_q-1"]["charge"] == -1
    )
    assert abinit.inputs["defect_01_q+0"]["nsppol"] == 2  # spin-polarized defect cells
    q = {s["charge"]: s for s in vac["charge_states"]}
    corr = q[1]["correction_ev"]
    assert corr > 0 and q[-1]["correction_ev"] == corr
    # EMT ignores the charge: E_f(±1) = E_f(0) + correction at E_F = VBM = 0
    assert q[1]["formation_energy_vbm_ev"] == pytest.approx(
        q[0]["formation_energy_vbm_ev"] + corr, abs=2e-4
    )
    (level,) = vac["transition_levels"]
    assert level["charges"] == [0, -1] and level["level_ev"] == pytest.approx(
        corr, abs=2e-4
    )
    (optical,) = vac["optical_transitions"]
    # same geometry, same EMT energy
    assert optical["franck_condon_shift_ev"] == pytest.approx(0, abs=2e-4)
    assert "defect_01_q-1_at_q+0" in abinit.inputs
    assert len(vac["vs_fermi"]["fermi_ev"]) == defect_analysis.FERMI_POINTS
    assert q[0]["kohn_sham_levels_ev"] == {"highest_occupied": 0.0, "lowest_empty": 2.0}
    # no VHA files from EMT
    assert any("potential alignment" in w for w in out["warnings"])
    assert out["dielectric_constant"] == 10.0 and any(
        "image correction" in n for n in out["notes"]
    )


def test_neutral_defects_dopant_complexes_and_binding(abinit):
    doc = defects.abinit_defects.original(
        aluminium().as_dict(), {**DEFECTS, "defect_dopant": "Ni"}
    )
    out = normalize("defects", doc)
    by = {d["label"]: d for d in out["defects"]}
    assert set(by) == {"V_Al", "Ni_Al", "Al_i1", "Ni_i1", "Ni_Al+V_Al"}
    assert all(len(d["charge_states"]) == 1 for d in by.values())  # metal: neutral only
    assert any("metallic" in n for n in out["notes"])
    pair = by["Ni_Al+V_Al"]
    assert pair["n_atoms"] == 31 and pair["type"] == "complex"
    assert pair["binding_energy_ev"] == pytest.approx(
        by["V_Al"]["formation_energy_ev"]
        + by["Ni_Al"]["formation_energy_ev"]
        - pair["formation_energy_ev"],
        abs=1e-3,
    )
    assert 0.3 < by["V_Al"]["formation_energy_ev"] < 1.5  # EMT Al vacancy ~0.7 eV
    assert {m["element"] for m in out["chemical_potentials"]} == {"Al", "Ni"}


def test_vacancy_migration_with_abinit_forces(abinit):
    out = normalize(
        "migration", defects.abinit_migration.original(aluminium().as_dict(), DEFECTS)
    )
    (path,) = out["paths"]
    assert path["species"] == "Al" and 0.2 < path["barrier_ev"] < 1.5
    assert len(path["energies_ev"]) == 5 and path["energies_ev"][0] == 0.0
    assert path["reverse_barrier_ev"] == pytest.approx(path["barrier_ev"], abs=0.05)
    assert "neb1_img1" in abinit.inputs and "ABINIT" in out["method"]


def test_phase4_properties_plan_and_build(
    auth_client, catalog, gateway, reference_cluster
):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = ["point_defects", "migration_barrier"]
    body = client.post(
        "/api/v1/calculations/plan/", abinit_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    stages = ["relax", "defects", "migration"]
    assert [s["key"] for s in body["plan"]["stages"]] == stages
    resp = submit(client, abinit_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == stages


# --- phase 5: GW, BSE, DFT+U ----------------------------------------------------------


def _silicon():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.from_parameters(3.84, 3.84, 3.84, 60, 60, 60),
        ["Si", "Si"],
        [[0, 0, 0], [0.25, 0.25, 0.25]],
    )


SI_SETTINGS = {
    **SETTINGS,
    "ecut": 8.0,
    "kppa": 100,
    "pseudos": [str(PSEUDO_DIR / "14si.pspnc")],
}


def test_gw_input_and_quasiparticle_gap(abinit):
    multi, nband = excited.gw_input(_silicon(), SI_SETTINGS)
    assert multi.ndtset == 4 and nband == 16  # 4 x 4 occupied bands
    assert [multi[i]["optdriver"] for i in (2, 3)] == [3, 4]
    assert (
        multi[3]["getscr"] == 3
        and multi[3]["ecutsigx"] == 8.0
        and multi[1]["getden"] == 1
    )
    abinit.files["gw"] = {
        "_DS4_SIGRES.nc": REFS / "si_g0w0" / "si_g0w0ppm_nband30_SIGRES.nc"
    }
    out = normalize("gw", excited.abinit_gw.original(_silicon().as_dict(), SI_SETTINGS))
    assert 0.4 < out["ks_gap_ev"] < out["qp_gap_ev"] < 1.5  # GW opens the Si gap
    assert out["gap_correction_ev"] == pytest.approx(
        out["qp_gap_ev"] - out["ks_gap_ev"], abs=1e-3
    )
    assert out["vbm_shift_ev"] < out["cbm_shift_ev"]
    assert all(0.5 < r["z"] < 1.0 for r in out["quasiparticles"])
    bands = out["qp_bands"]
    assert (
        bands
        and len(bands["bands_ev"][0]) == len(bands["distance"])
        and bands["labels"][0]["label"] == "Γ"
    )
    # VBM = 0
    assert max(max(b) for b in bands["bands_ev"][:4]) == pytest.approx(0.0, abs=1e-3)


def test_bse_input_and_excitonic_absorption(abinit):
    settings = {**SI_SETTINGS, "bse_scissor": 0.8, "bse_epsinf": 12.0}
    multi, lo, hi = excited.bse_input(_silicon(), settings)
    assert (lo, hi) == (1, 8) and multi[2]["optdriver"] == 99
    assert multi[2]["getwfk"] == 2 and multi[2]["mbpt_sciss"] == pytest.approx(
        0.8 / engine.HA_EV
    )
    abinit.files["bse"] = {"_DS3_MDF.nc": REFS / "si_bse" / "tbs_4o_DS2_MDF.nc"}
    out = normalize(
        "excitons", excited.abinit_bse.original(_silicon().as_dict(), settings)
    )
    assert out["energy_ev"][0] > 0 and len(out["energy_ev"]) == len(out["imaginary"])
    assert 2.5 < out["first_peak_ev"] < 4.5 and out["eps_static"] > 10
    assert out["exciton_binding_ev"] >= 0 and out["qp_rpa"]["imaginary"]
    assert not out["warnings"]


def test_dft_plus_u_needs_paw_and_d_elements(abinit):
    with pytest.raises(engine.PseudopotentialError):
        hubbard.abinit_hubbard.original(_fcc_ni().as_dict(), SETTINGS)
    paw = {
        **SETTINGS,
        "paw_pseudos": [
            str(PSEUDO_DIR / "28ni.paw"),
            str(PSEUDO_DIR / "Al.GGA_PBE-JTH.xml"),
        ],
        "hubbard_u": 6.0,
        "hubbard_j": 1.0,
    }
    with pytest.raises(ValueError):
        hubbard.abinit_hubbard.original(aluminium().as_dict(), paw)
    out = normalize("hubbard", hubbard.abinit_hubbard.original(ni3al().as_dict(), paw))
    inp = abinit.inputs["gga_plus_u"]
    types = hubbard.species_order(ni3al(), paw)
    assert (
        inp["usepawu"] == 1
        and inp["pawecutdg"] == 2 * paw["ecut"]
        and inp["nsppol"] == 2
    )
    assert [inp["lpawu"][types.index(el)] for el in ("Ni", "Al")] == [2, -1]
    assert inp["upawu"][types.index("Ni")] == pytest.approx(6.0 / engine.HA_EV)
    assert "usepawu" not in abinit.inputs["gga_paw"].to_string()
    assert out["u_eff_ev"] == 5.0 and out["shells"] == [{"element": "Ni", "l": "d"}]
    assert out["gga"]["energy_ev"] == out["gga_plus_u"]["energy_ev"]  # EMT ignores U


def test_phase5_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = ["gw", "bse"]
    body = client.post(
        "/api/v1/calculations/plan/", abinit_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    stages = ["relax", "gw", "bse"]
    assert [s["key"] for s in body["plan"]["stages"]] == stages
    costs = {s["key"]: s["core_hours"] for s in body["plan"]["stages"]}
    assert costs["gw"] > costs["relax"]
    resp = submit(client, abinit_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == stages
