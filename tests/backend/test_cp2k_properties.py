"""CP2K property engines (cp2k/*.py) with CP2K replaced.

* Ground states and relaxations: ASE's EMT potential stands in for CP2K (:class:`FakeRunner`), exactly as for
  the Quantum ESPRESSO and ABINIT engines, so the numerics (fits, stress-strain, references) are tested for
  real. The CP2K inputs are still built with atomate2's input generator (basis sets, GTH potentials).
* Output parsing: hand-written excerpts of CP2K output in the formats of CP2K 9 and of CP2K 2023+, ``.pdos``
  files, cube files, trajectories and cell files.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.engines.workflow.adapters.cp2k import electronic, energetics, engine, mechanics, surfaces
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .test_materials import upload
from .test_submission import gateway, no_sync_throttle, submit  # noqa: F401  (fixtures)

pytest.importorskip("atomate2.cp2k")

SETTINGS = engine.cp2k_settings(
    {"cutoff": 300, "rel_cutoff": 40, "kpoint_density": 20, "max_force": 2e-4, "relax_steps": 300,
     "eos_points": 7, "eos_strain": 0.06, "elastic_strain": 0.01, "reference_box": 9.0, "slab_thickness": 6.0,
     "slab_vacuum": 10.0, "surface_miller": "1 1 1", "gamma_min_length": 7.0, "pdos_nlumo": 4},
    {"xc_functionals": ["PBE"]})


def aluminium(a: float = 4.05):
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(a), ["Al"] * 4, [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])


def ni3al():
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(3.57), ["Al", "Ni", "Ni", "Ni"],
                     [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])


def section(inp, path: str):
    """Keyword value (first) or Section at a slash-separated path of a pymatgen Cp2kInput, or None."""
    node = inp
    parts = path.split("/")
    for part in parts[:-1]:
        if not node.check(part):
            return None
        node = node[part]
    last = parts[-1]
    if node.check(last):
        return node[last]
    keyword = node.get(last)
    return None if keyword is None else keyword.values[0]


class FakeRunner(engine.Cp2kRunner):
    """EMT in place of CP2K for ground states and relaxations; prepared files for everything else."""

    def __init__(self):
        self.inputs: dict[str, object] = {}
        self.files: dict[str, dict[str, Path | str]] = {}     # run name -> {file name: source path or text}
        self.edges: dict = {}                                 # gap / band edges added to every EMT result

    @staticmethod
    def _atoms(input_set):
        from ase.calculators.emt import EMT
        from pymatgen.io.ase import AseAtomsAdaptor
        atoms = AseAtomsAdaptor.get_atoms(input_set.cp2k_input.structure)
        atoms.calc = EMT()
        return atoms

    def _result(self, atoms) -> dict:
        from ase.stress import voigt_6_to_full_3x3_stress
        from pymatgen.io.ase import AseAtomsAdaptor
        return {"energy": float(atoms.get_potential_energy()), "forces": atoms.get_forces().tolist(),
                "stress": voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist(), "n_atoms": len(atoms),
                "efermi": 0.0, "bandgap": 0.0, "charges": {}, "magnetization": None,
                "structure": AseAtomsAdaptor.get_structure(atoms).as_dict(), "dir_name": str(Path.cwd()),
                **self.edges}

    def ground_state(self, input_set, name):
        self.inputs[name] = input_set
        return self._result(self._atoms(input_set))

    def relax(self, input_set, name):
        from ase.constraints import FixAtoms
        from ase.filters import FrechetCellFilter
        from ase.optimize import BFGS

        self.inputs[name] = input_set
        inp = input_set.cp2k_input
        run_type = section(inp, "GLOBAL/RUN_TYPE")
        atoms = self._atoms(input_set)
        fixed = section(inp, "MOTION/CONSTRAINT/FIXED_ATOMS/LIST")
        if fixed:
            atoms.set_constraint(FixAtoms(indices=[int(i) - 1 for i in str(fixed).split()]))
        max_force = float(section(inp, f"MOTION/{run_type}/MAX_FORCE"))
        history = []
        opt = BFGS(FrechetCellFilter(atoms) if run_type == "CELL_OPT" else atoms, logfile=None)
        opt.attach(lambda: history.append({"energy": float(atoms.get_potential_energy()), "forces": None}))
        opt.run(fmax=max_force * engine.HA_BOHR_TO_EV_A * 0.5, steps=500)
        result = self._result(atoms)
        return result["structure"], result, history

    def cp2k(self, input_set, name):
        self.inputs[name] = input_set
        if name not in self.files:
            raise engine.ToolMissing(f"No such file: CP2K (fake) for {name}")
        work = Path.cwd() / name
        work.mkdir(parents=True, exist_ok=True)
        for target, source in self.files[name].items():
            if isinstance(source, Path):
                shutil.copy(source, work / target)
            else:
                (work / target).write_text(source)
        return work


@pytest.fixture
def cp2k(tmp_path, monkeypatch):
    fake = FakeRunner()
    for module in (engine, electronic, surfaces):
        monkeypatch.setattr(module, "RUNNER", fake)
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- output excerpts ---------------------------------------------------------------------------

OLD_OUTPUT = """
 UKS
 ENERGY| Total FORCE_EVAL ( QS ) energy (a.u.):              -9.000000000000000
 HOMO - LUMO gap [eV] :    0.500000
 HOMO - LUMO gap [eV] :    0.600000

                     Mulliken Population Analysis

 #  Atom  Element  Kind  Atomic population (alpha,beta) Net charge  Spin moment
       1     Al       1          1.600000  1.400000      0.000000   0.200000
       2     Al       1          1.500000  1.500000      0.000000   0.000000
 # Total charge and spin        3.100000  2.900000      0.000000   0.200000

                           Hirshfeld Charges

  #Atom  Element  Kind  Ref Charge     Population       Spin moment  Net charge
      1       Al     1       3.000          1.700  1.400   0.300        -0.100
      2       Al     1       3.000          1.400  1.500  -0.100         0.100

  Total Charge                                                          0.000

 ENERGY| Total FORCE_EVAL ( QS ) energy [a.u.]:              -9.500000000000000

 ATOMIC FORCES in [a.u.]

 # Atom   Kind   Element          X              Y              Z
      1      1      Al          0.01000000     0.00000000    -0.02000000
      2      1      Al         -0.01000000     0.00000000     0.02000000
 SUM OF ATOMIC FORCES           0.00000000     0.00000000     0.00000000     0.00000000

 STRESS TENSOR [GPa]

                X               Y               Z
  X       1.00000000E+00  0.00000000E+00  0.00000000E+00
  Y       0.00000000E+00  2.00000000E+00  0.00000000E+00
  Z       0.00000000E+00  0.00000000E+00  3.00000000E+00

 PROGRAM ENDED AT
"""

NEW_OUTPUT = """
 ENERGY| Total FORCE_EVAL ( QS ) energy [hartree]           -10.250000000000000
 Fermi energy:   0.10000000
 FORCES| Atomic forces [hartree/bohr]
 FORCES| Atom x y z |f|
 FORCES|      1   1.00000000E-02  0.00000000E+00  0.00000000E+00  1.00000000E-02
 FORCES|      2  -1.00000000E-02  0.00000000E+00  0.00000000E+00  1.00000000E-02
 FORCES| Sum   0.00000000E+00  0.00000000E+00  0.00000000E+00  0.00000000E+00
 STRESS| Analytical stress tensor [GPa]
 STRESS|                        x                   y                   z
 STRESS|      x        -5.00000000E-01      0.00000000E+00      0.00000000E+00
 STRESS|      y         0.00000000E+00     -5.00000000E-01      0.00000000E+00
 STRESS|      z         0.00000000E+00      0.00000000E+00     -5.00000000E-01
 STRESS| 1/3 Trace                                         -5.00000000E-01
 PROGRAM ENDED AT
"""


def _two_al():
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(4.0), ["Al", "Al"], [[0, 0, 0], [0.5, 0.5, 0.5]])


# --- engine ------------------------------------------------------------------------------------

def test_inputs_use_atomate2_generators_and_options():
    s = SETTINGS | {"vdw": "DFTD3(BJ)"}
    inp = engine.make_input(ni3al(), s, run_type="GEO_OPT", kpoints="gamma", charge=1, multiplicity=2,
                            moments=[0, 1, 1, -1], extra={"activate_motion": {"max_force": 1e-4}},
                            overrides={"MOTION": {"CONSTRAINT": {"FIXED_ATOMS": {"LIST": "1 2"}}}}).cp2k_input
    assert section(inp, "GLOBAL/RUN_TYPE") == "GEO_OPT" and section(inp, "GLOBAL/PROJECT_NAME") == engine.PROJECT
    assert section(inp, "FORCE_EVAL/DFT/CHARGE") == 1 and section(inp, "FORCE_EVAL/DFT/MULTIPLICITY") == 2
    assert section(inp, "FORCE_EVAL/DFT/KPOINTS") is None                         # Γ only
    assert section(inp, "FORCE_EVAL/DFT/MGRID/CUTOFF") == 300
    assert section(inp, "MOTION/GEO_OPT/MAX_FORCE") == 1e-4
    assert section(inp, "MOTION/CONSTRAINT/FIXED_ATOMS/LIST") == "1 2"
    vdw = section(inp, "FORCE_EVAL/DFT/XC/VDW_POTENTIAL")
    assert vdw["DISPERSION_FUNCTIONAL"].values[0] == "PAIR_POTENTIAL"
    assert vdw["PAIR_POTENTIAL"]["TYPE"].values[0] == "DFTD3(BJ)"
    text = inp.get_str()
    assert "MAGNETIZATION -1" in text and "MAGNETIZATION 1" in text
    kp = engine.make_input(ni3al(), SETTINGS).cp2k_input
    assert section(kp, "FORCE_EVAL/DFT/KPOINTS") is not None and section(kp, "GLOBAL/RUN_TYPE") == "ENERGY_FORCE"


def test_hybrid_inputs_are_gamma_only_with_truncation_radius():
    s = SETTINGS | {"hybrid": {"hybrid_functional": "PBE0"}}
    inp = engine.make_input(ni3al(), s).cp2k_input
    assert section(inp, "FORCE_EVAL/DFT/KPOINTS") is None
    radius = section(inp, "FORCE_EVAL/DFT/XC/HF/INTERACTION_POTENTIAL/CUTOFF_RADIUS")
    assert 0 < radius <= 3.57 / 2 + 1e-6
    assert section(inp, "FORCE_EVAL/DFT/AUXILIARY_DENSITY_MATRIX_METHOD") is not None


def test_missing_cp2k_is_named(monkeypatch):
    import atomate2
    monkeypatch.setattr(atomate2.SETTINGS, "CP2K_CMD", "srun /nowhere/cp2k.psmp")
    with pytest.raises(engine.ToolMissing, match="cp2k.psmp"):
        engine.command()
    monkeypatch.setattr(engine.shutil, "which", lambda exe: "/usr/bin/" + exe)
    assert engine.command() == ["srun", "/nowhere/cp2k.psmp"]


@pytest.mark.parametrize("text", [OLD_OUTPUT, NEW_OUTPUT])
def test_output_parsers_old_and_new_formats(text, tmp_path):
    (tmp_path / engine.OUTPUT_NAME).write_text(text)
    r = engine.read_result(tmp_path, _two_al())
    f = engine.HA_BOHR_TO_EV_A
    if text is OLD_OUTPUT:
        assert r["energy"] == pytest.approx(-9.5 * engine.HA_EV)
        assert r["forces"][0] == pytest.approx([0.01 * f, 0, -0.02 * f])
        assert r["stress"][2][2] == pytest.approx(-3.0 / engine.EV_PER_A3_TO_GPA)       # sign flipped
        assert r["bandgap"] == 0.5                                                  # smaller spin channel
        assert r["charges"]["hirshfeld"] == [-0.1, 0.1] and r["charges"]["mulliken_spin"] == [0.2, 0.0]
        assert r["magnetization"]["total_mu_b"] == pytest.approx(0.2)
        rows = electronic.charge_rows(text, _two_al())
        assert rows["sites"][0] == {"site": 1, "species": "Al", "charge": 3.1, "valence": 3.0, "transfer": -0.1,
                                    "orbitals": {}, "mulliken": {"population": 3.0, "net_charge": 0.0}}
    else:
        assert r["energy"] == pytest.approx(-10.25 * engine.HA_EV)
        assert r["forces"][1] == pytest.approx([-0.01 * f, 0, 0])
        assert engine.pressure_gpa(r["stress"]) == pytest.approx(-0.5)               # CP2K: tensile -0.5 GPa
        assert r["efermi"] == pytest.approx(0.1 * engine.HA_EV) and r["bandgap"] is None
        assert r["magnetization"] is None


def test_relaxation_reads_trajectory_and_cell(tmp_path):
    (tmp_path / engine.OUTPUT_NAME).write_text(NEW_OUTPUT)
    frames = "".join(f"2\n i = {i}, time = 0.0, E = {-10 - 0.1 * i}\nAl 0.0 0.0 0.0\nAl {2.0 + 0.1 * i} 2.0 2.0\n"
                     for i in range(3))
    (tmp_path / f"{engine.PROJECT}-pos-1.xyz").write_text(frames)
    (tmp_path / f"{engine.PROJECT}-1.cell").write_text(
        "# Step Time Ax Ay Az Bx By Bz Cx Cy Cz Volume\n"
        "0 0.0 4.0 0 0 0 4.0 0 0 0 4.0 64.0\n2 0.0 4.1 0 0 0 4.1 0 0 0 4.1 68.921\n")
    final, result, history = engine.read_relaxation(tmp_path, _two_al())
    from pymatgen.core import Structure
    s = Structure.from_dict(final)
    assert s.lattice.a == pytest.approx(4.1) and s.cart_coords[1][0] == pytest.approx(2.2)
    assert [round(h["energy"] / engine.HA_EV, 3) for h in history] == [-10.0, -10.1, -10.2]
    assert result["structure"] == final


def test_relax_passes_cp2k_motion(cp2k):
    relaxed, result, _ = engine.relax(aluminium(4.0), SETTINGS, "r", fixed=[0])
    inp = cp2k.inputs["r"].cp2k_input
    assert section(inp, "GLOBAL/RUN_TYPE") == "GEO_OPT" and section(inp, "MOTION/GEO_OPT/MAX_FORCE") == 2e-4
    assert section(inp, "MOTION/CONSTRAINT/FIXED_ATOMS/LIST") == "1"
    _, _, _ = engine.relax(aluminium(4.0), SETTINGS, "c", cell=True)
    assert section(cp2k.inputs["c"].cp2k_input, "GLOBAL/RUN_TYPE") == "CELL_OPT"


# --- phase 1 engines ------------------------------------------------------------------------------

def test_equation_of_state_and_enthalpy(cp2k):
    doc = mechanics.cp2k_eos.original(aluminium().as_dict(), SETTINGS)
    out = normalize("eos", doc)
    fit = out["datasets"]["relax"]["fits"]["birch_murnaghan"]
    assert 20 < fit["b0_gpa"] < 120 and len(out["datasets"]["relax"]["volume"]) == 7
    p = out["pressure"]["pressure_gpa"]
    assert p[0] > 0 > p[-1]
    assert abs(out["equilibrium"]["pressure_gpa"]) < 2 and out["equilibrium"]["lattice"]["a"] > 3.8
    assert len(doc["enthalpy"]["enthalpy_ev"]) == 7 and doc["program"] == "cp2k"
    assert section(cp2k.inputs["eos_01"].cp2k_input, "GLOBAL/RUN_TYPE") == "GEO_OPT"


def test_elastic_constants_from_stress_strain(cp2k):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = mechanics.cp2k_elastic.original(relaxed, SETTINGS)
    out = normalize("elastic", doc)
    c = np.asarray(out["voigt_gpa"])
    assert c[0, 0] > c[0, 1] > 0 and c[3, 3] > 0 and c[0, 0] == pytest.approx(c[2, 2], rel=0.02)
    assert out["mechanical_stability"]["stable"] and len(doc["stress_strain"]) == 24


def test_formation_and_cohesive_energy(cp2k):
    doc = energetics.cp2k_energetics.original(ni3al().as_dict(), SETTINGS)
    out = normalize("energetics", doc)
    assert out["formula"] == "AlNi3" and out["cohesive_energy_ev_per_atom"] > 0
    assert abs(out["formation_energy_ev_per_atom"]) < 0.5
    atom = cp2k.inputs["atom_Ni"].cp2k_input
    assert section(atom, "FORCE_EVAL/DFT/MULTIPLICITY") == 3 and section(atom, "FORCE_EVAL/DFT/KPOINTS") is None
    assert section(cp2k.inputs["ref_Ni"].cp2k_input, "GLOBAL/RUN_TYPE") == "CELL_OPT"
    assert {r["element"]: r["multiplicity"] for r in out["references"]} == {"Al": 2, "Ni": 3}


def _pdos_text(kind: str, spin_note: str, rows: list[tuple]) -> str:
    head = (f"# Projected DOS for atomic kind {kind} at iteration step i = 0, E(Fermi) =     0.100000 a.u.\n"
            "#     MO Eigenvalue [a.u.]      Occupation                 s                 p                 d\n")
    return head + "".join(f"{i + 1:8d} {e:15.6f} {o:12.6f} {s:15.6f} {p:15.6f} {d:15.6f}\n"
                          for i, (e, o, s, p, d) in enumerate(rows))


def test_projected_dos_from_gamma_supercell(cp2k):
    rows = [(0.0, 1.0, 0.6, 0.4, 0.0), (0.05, 1.0, 0.2, 0.7, 0.1), (0.2, 0.0, 0.1, 0.3, 0.6)]
    cp2k.files["pdos"] = {"CP2K-ALPHA_k1-1.pdos": _pdos_text("Al_1", "a", rows),
                          "CP2K-BETA_k1-1.pdos": _pdos_text("Al_1", "b", rows),
                          engine.OUTPUT_NAME: NEW_OUTPUT + OLD_OUTPUT}
    doc = electronic.cp2k_pdos.original(aluminium().as_dict(), SETTINGS)
    inp = cp2k.inputs["pdos"].cp2k_input
    assert section(inp, "FORCE_EVAL/DFT/KPOINTS") is None and doc["supercell_cells"] == 8     # 2x2x2 of 4.05 Å
    assert section(inp, "FORCE_EVAL/DFT/PRINT/PDOS/NLUMO") == 32
    out = normalize("dos", doc)
    assert set(out["elements"]) == {"Al"} and set(out["orbitals"]) == {"s", "p", "d"}
    assert out["efermi_ev"] == pytest.approx(0.1 * engine.HA_EV) and "down" in out["total"]
    proj = doc["dos_projections"]
    step = proj["energies_ev"][1] - proj["energies_ev"][0]
    states = sum(proj["elements"]["Al"]["up"]) * step                  # 3 orbitals / 8 cells, one spin
    assert states == pytest.approx(3 / 8, rel=1e-3)
    charges = normalize("charges", doc)
    assert charges["sites"][0]["transfer"] == -0.1 and "Hirshfeld" in charges["method"]


def test_charge_density_fields_from_cubes(cp2k):
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    atoms = AseAtomsAdaptor.get_atoms(aluminium())
    grid = np.fromfunction(lambda i, j, k: 0.01 * (1 + np.cos(2 * np.pi * k / 8)), (8, 8, 8))
    for name, data in (("CP2K-ELECTRON_DENSITY-1_0.cube", grid), ("CP2K-SPIN_DENSITY-1_0.cube", grid * 0.1),
                       ("CP2K-v_hartree-1_0.cube", grid * 10), ("CP2K-ELF_S1-1_0.cube", grid * 50)):
        with open(cp2k_path := Path.cwd() / name, "w") as fd:
            write_cube(fd, atoms, data=data)
        cp2k.files.setdefault("charge", {})[name] = cp2k_path
    cp2k.files["charge"][engine.OUTPUT_NAME] = OLD_OUTPUT
    out = normalize("charge_density", electronic.cp2k_charge.original(aluminium().as_dict(), SETTINGS))
    fields = out["fields"]
    assert set(fields) == {"density", "spin_density", "hartree_potential", "elf"}
    assert fields["density"]["max"] == pytest.approx(0.02 / engine.BOHR_A ** 3, rel=1e-4)
    assert fields["hartree_potential"]["max"] == pytest.approx(0.2 * engine.HA_EV, rel=1e-4)
    assert fields["density"]["cube"] == "density.cube" and Path("density.cube").exists()
    inp = cp2k.inputs["charge"].cp2k_input
    assert section(inp, "FORCE_EVAL/DFT/PRINT/ELF_CUBE") is not None
    assert section(inp, "FORCE_EVAL/DFT/PRINT/V_HARTREE_CUBE") is not None


def test_surface_energy_of_al111(cp2k):
    doc = surfaces.cp2k_surface.original(aluminium().as_dict(), SETTINGS)
    out = normalize("surface", doc)
    assert out["miller"] == [1, 1, 1] and out["symmetric"]
    assert 0.2 < out["surface_energy_j_per_m2"] < 2.0
    assert any("work function" in w for w in out["warnings"])                 # no CP2K cube files in the fake
    assert section(cp2k.inputs["surf_slab"].cp2k_input, "GLOBAL/RUN_TYPE") == "GEO_OPT"


def test_work_function_from_hartree_cube(cp2k):
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    from backend.engines.workflow.adapters.qe.surfaces import make_slab
    slab, _ = make_slab(aluminium().as_dict(), (1, 1, 1), 6.0, 10.0)
    profile = np.concatenate([np.full(10, -0.4), np.full(10, 0.15)])     # bulk-like, then vacuum (Ha)
    data = np.broadcast_to(profile, (4, 4, 20)).copy()
    with open("v.cube", "w") as fd:
        write_cube(fd, AseAtomsAdaptor.get_atoms(slab), data=data)
    cp2k.files["surf_fields"] = {"CP2K-v_hartree-1_0.cube": Path("v.cube").resolve(),
                                 engine.OUTPUT_NAME: NEW_OUTPUT}
    wf = surfaces.work_function(slab, SETTINGS, True, [])
    assert wf["vacuum_level_ev"] == pytest.approx(0.15 * engine.HA_EV, abs=1e-3)
    assert wf["work_function_ev"] == pytest.approx((0.15 - 0.1) * engine.HA_EV, abs=1e-3)
    assert section(cp2k.inputs["surf_fields"].cp2k_input, "FORCE_EVAL/DFT/SURFACE_DIPOLE_CORRECTION") is True


# --- catalog, plan and flow --------------------------------------------------------------------

def cp2k_req(mid, properties, method="pbe", **params):
    return {"material_id": mid, "program_id": "cp2k", "properties": properties, "method_id": method,
            "profile_id": "custom" if params else "standard", "parameters": params}


def test_phase1_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole
    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    props = ["eos", "elastic", "formation_energy", "pdos", "charge_density", "surfaces"]
    body = client.post("/api/v1/calculations/plan/", cp2k_req(mid, props), format="json").json()
    assert body["valid"], body
    stages = ["relax", "eos", "elastic", "energetics", "pdos", "charge", "surface"]
    assert [s["key"] for s in body["plan"]["stages"]] == stages
    resp = submit(client, cp2k_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == stages


def test_hybrid_method_plan_warns_and_runs_at_gamma(auth_client, catalog, gateway):
    from shared.enums import UserRole
    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    body = client.post("/api/v1/calculations/plan/", cp2k_req(mid, ["static"], "hse06"), format="json").json()
    assert body["valid"], body
    assert any("Γ point" in w["message"] for w in body["warnings"])
    bad = client.post("/api/v1/calculations/plan/", cp2k_req(mid, ["band_structure"], "hse06"), format="json").json()
    assert not bad["valid"]
    resp = submit(client, cp2k_req(mid, ["static"], "hse06"))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    static = next(j for j in flow.jobs if j.name == "static")
    gen = static.function.__self__.input_set_generator
    assert gen.user_kpoints_settings is None and gen.user_input_settings["activate_hybrid"] == {
        "hybrid_functional": "HSE06"}
