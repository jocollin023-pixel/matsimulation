"""ABINIT property engines (abinit/*.py) with the ABINIT executables replaced.

* Ground states and relaxations: ASE's EMT potential stands in for ABINIT (:class:`FakeRunner`), exactly as
  for the Quantum ESPRESSO engines, so the numerics (fits, stress-strain, references) are tested for real. The
  ABINIT inputs are still built with abipy from real pseudopotential files (abipy's bundled Al and Ni).
* File post-processing: abipy's own reference outputs (Ni: GSR, DEN, FATBANDS, POT, VHA) are copied where
  ABINIT would have written them and read through the engines' abipy readers.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.engines.workflow.adapters.abinit import electronic, energetics, engine, mechanics, surfaces
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .test_materials import upload
from .test_submission import gateway, no_sync_throttle, submit  # noqa: F401  (fixtures)

abipy = pytest.importorskip("abipy")
PSEUDO_DIR = Path(abipy.__file__).parent / "data" / "pseudos"
REFS = Path(abipy.__file__).parent / "data" / "refs"
NI = REFS / "ni_ebands"

SETTINGS = engine.abinit_settings(
    {"ecut": 20, "kppa": 200, "tolmxf": 2e-4, "relax_steps": 200, "eos_points": 7, "eos_strain": 0.06,
     "elastic_strain": 0.01, "reference_box": 9.0, "slab_thickness": 6.0, "slab_vacuum": 10.0,
     "surface_miller": "1 1 1"},
    {"pseudos": [str(PSEUDO_DIR / "Al.oncvpsp"), str(PSEUDO_DIR / "Ni-sp.psp8")]})


def aluminium(a: float = 4.05):
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(a), ["Al"] * 4, [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])


def ni3al():
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(3.57), ["Al", "Ni", "Ni", "Ni"],
                     [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])


class FakeRunner(engine.AbinitRunner):
    """EMT in place of ABINIT for ground states and relaxations; reference files for everything else."""

    def __init__(self):
        self.inputs: dict[str, object] = {}
        self.files: dict[str, dict[str, Path]] = {}       # run name -> {suffix: reference file}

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
        return {"energy": float(atoms.get_potential_energy()), "forces": atoms.get_forces().tolist(),
                "stress": voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist(), "n_atoms": len(atoms),
                "efermi": 0.0, "bandgap": 0.0, "nelect": 0.0, "nsppol": 1, "magnetization": None,
                "structure": AseAtomsAdaptor.get_structure(atoms).as_dict(), "dir_name": str(Path.cwd())}

    def ground_state(self, inp, name):
        self.inputs[name] = inp
        return self._result(self._atoms(inp))

    def relax(self, inp, name):
        from ase.constraints import FixAtoms
        from ase.filters import FrechetCellFilter
        from ase.optimize import BFGS

        self.inputs[name] = inp
        atoms = self._atoms(inp)
        fixed = [i - 1 for i in (inp.get("iatfix") or [])]
        if fixed:
            atoms.set_constraint(FixAtoms(indices=fixed))
        history = []
        if inp.get("ionmov"):
            target = atoms if not inp.get("optcell") else FrechetCellFilter(atoms)
            opt = BFGS(target, logfile=None)
            opt.attach(lambda: history.append({"energy": float(atoms.get_potential_energy()), "forces": None}))
            opt.run(fmax=float(inp["tolmxf"]) / engine.EV_A_TO_HA_BOHR * 0.5, steps=500)
        result = self._result(atoms)
        return result["structure"], result, history

    def abinit(self, inp, name, *, inputs=None):
        self.inputs[name] = inp
        if name not in self.files:
            raise engine.ToolMissing(f"No such file: ABINIT program abinit (fake) for {name}")
        work = Path.cwd() / name / engine.OUTDIR
        work.mkdir(parents=True, exist_ok=True)
        for suffix, source in self.files[name].items():
            shutil.copy(source, work / f"out{suffix}")
        return work.parent


@pytest.fixture
def abinit(tmp_path, monkeypatch):
    fake = FakeRunner()
    for module in (engine, electronic, surfaces):
        monkeypatch.setattr(module, "RUNNER", fake)
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- engine ------------------------------------------------------------------------------------

def test_inputs_are_built_with_abipy_and_real_pseudopotentials():
    inp = engine.make_input(ni3al(), {**SETTINGS, "spin_mode": "polarized"}, extra={"prtdos": 3})
    text = engine.input_text(inp)
    assert "Ni-sp.psp8" in text and "Al.oncvpsp" in text
    assert inp["prtdos"] == 3 and inp["iomode"] == 3 and inp["nsppol"] == 2
    assert [m[2] for m in inp["spinat"]] == [0.2, 3.0, 3.0, 3.0]          # Ni starts magnetic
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
    assert abs(engine.pressure_gpa(result["stress"])) < 0.5
    engine.relax(ni3al(), SETTINGS, "fixed", fixed=[0, 1])
    assert abinit.inputs["fixed"]["iatfix"] == [1, 2] and abinit.inputs["fixed"]["natfix"] == 2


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


# --- structural and mechanical ---------------------------------------------------------------

def test_equation_of_state_and_enthalpy(abinit):
    doc = mechanics.abinit_eos.original(aluminium().as_dict(), SETTINGS)
    out = normalize("eos", doc)
    fit = out["datasets"]["relax"]["fits"]["birch_murnaghan"]
    assert 20 < fit["b0_gpa"] < 120 and len(out["datasets"]["relax"]["volume"]) == 7
    p = out["pressure"]["pressure_gpa"]
    assert p[0] > 0 > p[-1]
    assert abs(out["equilibrium"]["pressure_gpa"]) < 2 and out["equilibrium"]["lattice"]["a"] > 3.8
    h = doc["enthalpy"]
    assert h["pressure_gpa"] == sorted(h["pressure_gpa"]) and len(h["enthalpy_ev"]) == 7
    assert out["enthalpy"]["pressure_gpa"] == h["pressure_gpa"]
    assert doc["program"] == "abinit"


def test_elastic_constants_from_stress_strain(abinit):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = mechanics.abinit_elastic.original(relaxed, SETTINGS)
    out = normalize("elastic", doc)
    c = np.asarray(out["voigt_gpa"])
    assert c[0, 0] > c[0, 1] > 0 and c[3, 3] > 0 and c[0, 0] == pytest.approx(c[2, 2], rel=0.02)
    assert out["mechanical_stability"]["stable"] and 0.2 < out["derived"]["homogeneous_poisson"] < 0.45
    assert len(doc["stress_strain"]) == 24 and len(doc["stress_strain"][0]["stress_voigt_gpa"]) == 6


# --- energetics ------------------------------------------------------------------------------

def test_formation_and_cohesive_energy(abinit):
    doc = energetics.abinit_energetics.original(ni3al().as_dict(), SETTINGS)
    out = normalize("energetics", doc)
    assert out["formula"] == "AlNi3" and out["cohesive_energy_ev_per_atom"] > 0
    assert out["formation_energy_ev_per_atom"] is not None and abs(out["formation_energy_ev_per_atom"]) < 0.5
    assert {r["element"] for r in out["references"]} == {"Al", "Ni"}
    atom = abinit.inputs["atom_Ni"]
    assert atom["nsppol"] == 2 and atom["ngkpt"] == [1, 1, 1] and atom["spinat"] == [[0.0, 0.0, 1.0]]
    assert abinit.inputs["ref_Ni"]["optcell"] == 2


def test_formation_energy_of_an_element_is_zero(abinit):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = energetics.abinit_energetics.original(relaxed, SETTINGS)
    assert normalize("energetics", doc)["formation_energy_ev_per_atom"] == pytest.approx(0.0, abs=0.01)


# --- projected DOS and fields ----------------------------------------------------------------

def _ni():
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice([[0, 1.76, 1.76], [1.76, 0, 1.76], [1.76, 1.76, 0]]), ["Ni"], [[0, 0, 0]])


def test_projected_dos_from_fatbands(abinit):
    abinit.files["pdos"] = {"_GSR.nc": NI / "ni_666k_GSR.nc", "_DEN.nc": NI / "ni_666k_DEN.nc",
                            "_FATBANDS.nc": NI / "ni_666k_FATBANDS.nc"}
    doc = electronic.abinit_pdos.original(_ni().as_dict(), {**SETTINGS, "spin_mode": "polarized"})
    assert abinit.inputs["pdos"]["prtdos"] == 3 and abinit.inputs["pdos"]["iomode"] == 3
    out = normalize("dos", doc)
    assert set(out["elements"]) == {"Ni"} and {"s", "p", "d"} <= set(out["orbitals"])
    assert len(out["orbitals"]["d"]["up"]) == len(out["energies_ev"]) and "down" in out["orbitals"]["d"]
    assert max(out["orbitals"]["d"]["up"]) > max(out["orbitals"]["s"]["up"])      # Ni: d states dominate
    assert out["at_fermi"]["total"] > 0
    charges = normalize("charges", doc)
    assert charges["sites"][0]["species"] == "Ni" and 15 < charges["sites"][0]["charge"] < 18.5
    assert charges["sites"][0]["valence"] == 18.0


def test_charge_density_fields(abinit):
    abinit.files["charge"] = {"_GSR.nc": NI / "ni_666k_GSR.nc", "_DEN.nc": NI / "ni_666k_DEN.nc",
                              "_VHA.nc": NI / "ni_666k_VHA.nc", "_POT.nc": NI / "ni_666k_POT.nc",
                              # generic reader: a Hartree file stands in for VPSP, a density file for ELF
                              "_VPSP.nc": NI / "ni_666k_VHA.nc", "_ELF.nc": NI / "ni_666k_DEN.nc"}
    doc = electronic.abinit_charge.original(_ni().as_dict(), {**SETTINGS, "spin_mode": "polarized"})
    inp = abinit.inputs["charge"]
    assert all(inp[k] == 1 for k in ("prtvha", "prtpot", "prtvpsp", "prtelf"))
    out = normalize("charge_density", doc)
    fields = out["fields"]
    assert {"density", "spin_density", "potential", "hartree_potential", "ks_potential", "elf"} <= set(fields)
    assert fields["density"]["unit"] == "e/Å³" and fields["potential"]["unit"] == "eV"
    assert (abinit_dir := Path.cwd() / "density.cube").exists() and abinit_dir.stat().st_size > 1000
    # the generic reader gives exactly abipy's Hartree potential: V = V_H + "V_loc" = 2 V_H here
    assert fields["potential"]["max"] == pytest.approx(2 * fields["hartree_potential"]["max"], rel=1e-6)
    assert len(fields["density"]["planar"]["a"]["value"]) > 5
    mag = normalize("magnetism", doc)
    assert mag["moments"]["sites"][0]["moment_mu_b"] == pytest.approx(0.68, abs=0.05)


# --- surfaces --------------------------------------------------------------------------------

def test_surface_energy_of_al111(abinit):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = surfaces.abinit_surface.original(relaxed, SETTINGS)
    out = normalize("surface", doc)
    assert out["miller"] == [1, 1, 1] and 0.2 < out["surface_energy_j_per_m2"] < 2.0
    assert out["symmetric"] and not out["polar"]
    assert any("work function" in w for w in out["warnings"])         # no field files in this test
    slab_inp = abinit.inputs["surf_slab"]
    assert slab_inp["ngkpt"][2] == 1 and slab_inp["ionmov"] == 22


# --- catalog, plan and flow --------------------------------------------------------------------

def abinit_req(mid, properties, **params):
    return {"material_id": mid, "program_id": "abinit", "properties": properties, "method_id": "pbe",
            "profile_id": "custom" if params else "standard", "parameters": params}


def test_phase1_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole
    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    props = ["eos", "elastic", "formation_energy", "pdos", "charge_density", "surfaces"]
    body = client.post("/api/v1/calculations/plan/", abinit_req(mid, props), format="json").json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == ["relax", "eos", "elastic", "energetics", "pdos",
                                                         "charge", "surface"]
    assert body["plan"]["estimate"]["total_core_hours"] > 0
    resp = submit(client, abinit_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == ["relax", "eos", "elastic", "energetics", "pdos", "charge", "surface"]
