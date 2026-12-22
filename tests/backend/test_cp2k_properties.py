"""CP2K property engines (cp2k/*.py) with CP2K replaced.

* Ground states and relaxations: ASE's EMT potential stands in for CP2K
  (:class:`FakeRunner`), exactly as for the Quantum ESPRESSO and ABINIT engines, so the
  numerics (fits, stress-strain, references) are tested for real. The CP2K inputs are
  still built with atomate2's input generator (basis sets, GTH potentials).
* Output parsing: hand-written excerpts of CP2K output in the formats of CP2K 9 and of
  CP2K 2023+, ``.pdos`` files, cube files, trajectories and cell files.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.engines.workflow.adapters.analysis import dielectric
from backend.engines.workflow.adapters.analysis import dynamics as md_analysis
from backend.engines.workflow.adapters.analysis.mechanics import pressure_gpa
from backend.engines.workflow.adapters.analysis.structures import supercell_with_count
from backend.engines.workflow.adapters.cp2k import (
    defects,
    dynamics,
    electronic,
    energetics,
    engine,
    excited,
    magnetism,
    mechanics,
    response,
    surfaces,
    transport,
    vibrations,
)
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .helpers import submit, upload

pytest.importorskip("atomate2.cp2k")

SETTINGS = engine.cp2k_settings(
    {
        "cutoff": 300,
        "rel_cutoff": 40,
        "kpoint_density": 20,
        "max_force": 2e-4,
        "relax_steps": 300,
        "eos_points": 7,
        "eos_strain": 0.06,
        "elastic_strain": 0.01,
        "reference_box": 9.0,
        "slab_thickness": 6.0,
        "slab_vacuum": 10.0,
        "surface_miller": "1 1 1",
        "gamma_min_length": 7.0,
        "pdos_nlumo": 4,
    },
    {"xc_functionals": ["PBE"]},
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


def section(inp, path: str):
    """Keyword value (first) or Section at a slash-separated path of a pymatgen
    Cp2kInput, or None."""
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
    """EMT in place of CP2K for ground states and relaxations; prepared files for
    everything else.

    Berry-phase runs (MOMENTS) get the dipole of rigid point ions (``ion_charges``, e
    per element) plus an electronic response that gives ε∞ = ``eps_inf``, folded into
    the branch [-½, ½) of the cell like CP2K; a periodic field adds the forces qE on
    the ions (Born charges = the point charges)."""

    def __init__(self):
        self.inputs: dict[str, object] = {}
        # run name -> {file name: source path or text}
        self.files: dict[str, dict[str, Path | str]] = {}
        self.edges: dict = {}  # gap / band edges added to every EMT result
        self.ion_charges: dict[str, float] = {}
        self.eps_inf = 1.0
        self.results: dict[str, dict] = {}  # run name -> fixed result entries

    def _field(self, inp) -> np.ndarray:
        if not inp.check("FORCE_EVAL/DFT/PERIODIC_EFIELD"):
            return np.zeros(3)
        sec = inp["FORCE_EVAL"]["DFT"]["PERIODIC_EFIELD"]
        direction = np.array(
            [float(x) for v in sec.get("POLARISATION").values for x in str(v).split()]
        )
        return (
            float(sec.get("INTENSITY").values[0])
            * direction
            / np.linalg.norm(direction)
        )

    def _berry(self, input_set, result: dict) -> dict:
        inp = input_set.cp2k_input
        if not inp.check("FORCE_EVAL/DFT/PRINT/MOMENTS"):
            return result
        s = inp.structure
        field_au = self._field(inp)
        q = np.array([self.ion_charges.get(site.specie.symbol, 0.0) for site in s])
        d = (q[:, None] * s.cart_coords).sum(axis=0)
        d = d + (self.eps_inf - 1) * s.volume * field_au / (
            4 * np.pi * engine.BOHR_A**2
        )
        frac = d @ np.linalg.inv(s.lattice.matrix)
        frac -= np.floor(frac + 0.5)
        forces = np.asarray(result["forces"]) + np.outer(
            q, field_au * response.AU_FIELD_V_PER_A
        )
        return {
            **result,
            "dipole": (frac @ s.lattice.matrix).tolist(),
            "forces": forces.tolist(),
        }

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

        return {
            "energy": float(atoms.get_potential_energy()),
            "forces": atoms.get_forces().tolist(),
            "stress": voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist(),
            "n_atoms": len(atoms),
            "efermi": 0.0,
            "bandgap": 0.0,
            "charges": {},
            "magnetization": None,
            "structure": AseAtomsAdaptor.get_structure(atoms).as_dict(),
            "dir_name": str(Path.cwd()),
            **self.edges,
        }

    def ground_state(self, input_set, name):
        self.inputs[name] = input_set
        return {
            **self._berry(input_set, self._result(self._atoms(input_set))),
            **self.results.get(name, {}),
        }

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
            atoms.set_constraint(
                FixAtoms(indices=[int(i) - 1 for i in str(fixed).split()])
            )
        max_force = float(section(inp, f"MOTION/{run_type}/MAX_FORCE"))
        history = []
        opt = BFGS(
            FrechetCellFilter(atoms) if run_type == "CELL_OPT" else atoms, logfile=None
        )
        opt.attach(
            lambda: history.append(
                {"energy": float(atoms.get_potential_energy()), "forces": None}
            )
        )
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
    for module in (
        engine,
        electronic,
        surfaces,
        dynamics,
        magnetism,
        excited,
        transport,
    ):
        monkeypatch.setattr(module, "RUNNER", fake)
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- output excerpts ------------------------------------------------------------------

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


# --- engine ---------------------------------------------------------------------------


def test_inputs_use_atomate2_generators_and_options():
    s = SETTINGS | {"vdw": "DFTD3(BJ)"}
    inp = engine.make_input(
        ni3al(),
        s,
        run_type="GEO_OPT",
        kpoints="gamma",
        charge=1,
        multiplicity=2,
        moments=[0, 1, 1, -1],
        extra={"activate_motion": {"max_force": 1e-4}},
        overrides={"MOTION": {"CONSTRAINT": {"FIXED_ATOMS": {"LIST": "1 2"}}}},
    ).cp2k_input
    assert (
        section(inp, "GLOBAL/RUN_TYPE") == "GEO_OPT"
        and section(inp, "GLOBAL/PROJECT_NAME") == engine.PROJECT
    )
    assert (
        section(inp, "FORCE_EVAL/DFT/CHARGE") == 1
        and section(inp, "FORCE_EVAL/DFT/MULTIPLICITY") == 2
    )
    assert section(inp, "FORCE_EVAL/DFT/KPOINTS") is None  # Γ only
    assert section(inp, "FORCE_EVAL/DFT/MGRID/CUTOFF") == 300
    assert section(inp, "MOTION/GEO_OPT/MAX_FORCE") == 1e-4
    assert section(inp, "MOTION/CONSTRAINT/FIXED_ATOMS/LIST") == "1 2"
    vdw = section(inp, "FORCE_EVAL/DFT/XC/VDW_POTENTIAL")
    assert vdw["DISPERSION_FUNCTIONAL"].values[0] == "PAIR_POTENTIAL"
    assert vdw["PAIR_POTENTIAL"]["TYPE"].values[0] == "DFTD3(BJ)"
    text = inp.get_str()
    assert "MAGNETIZATION -1" in text and "MAGNETIZATION 1" in text
    kp = engine.make_input(ni3al(), SETTINGS).cp2k_input
    assert (
        section(kp, "FORCE_EVAL/DFT/KPOINTS") is not None
        and section(kp, "GLOBAL/RUN_TYPE") == "ENERGY_FORCE"
    )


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
        # sign flipped
        assert r["stress"][2][2] == pytest.approx(-3.0 / engine.EV_PER_A3_TO_GPA)
        assert r["bandgap"] == 0.5  # smaller spin channel
        assert r["charges"]["hirshfeld"] == [-0.1, 0.1] and r["charges"][
            "mulliken_spin"
        ] == [0.2, 0.0]
        assert r["magnetization"]["total_mu_b"] == pytest.approx(0.2)
        rows = electronic.charge_rows(text, _two_al())
        assert rows["sites"][0] == {
            "site": 1,
            "species": "Al",
            "charge": 3.1,
            "valence": 3.0,
            "transfer": -0.1,
            "orbitals": {},
            "mulliken": {"population": 3.0, "net_charge": 0.0},
        }
    else:
        assert r["energy"] == pytest.approx(-10.25 * engine.HA_EV)
        assert r["forces"][1] == pytest.approx([-0.01 * f, 0, 0])
        # CP2K: tensile -0.5 GPa
        assert pressure_gpa(r["stress"]) == pytest.approx(-0.5)
        assert r["efermi"] == pytest.approx(0.1 * engine.HA_EV) and r["bandgap"] is None
        assert r["magnetization"] is None


def test_relaxation_reads_trajectory_and_cell(tmp_path):
    (tmp_path / engine.OUTPUT_NAME).write_text(NEW_OUTPUT)
    frames = "".join(
        f"2\n i = {i}, time = 0.0, E = {-10 - 0.1 * i}\nAl 0.0 0.0 0.0\nAl"
        f" {2.0 + 0.1 * i} 2.0 2.0\n"
        for i in range(3)
    )
    (tmp_path / f"{engine.PROJECT}-pos-1.xyz").write_text(frames)
    (tmp_path / f"{engine.PROJECT}-1.cell").write_text(
        "# Step Time Ax Ay Az Bx By Bz Cx Cy Cz Volume\n"
        "0 0.0 4.0 0 0 0 4.0 0 0 0 4.0 64.0\n2 0.0 4.1 0 0 0 4.1 0 0 0 4.1 68.921\n"
    )
    final, result, history = engine.read_relaxation(tmp_path, _two_al())
    from pymatgen.core import Structure

    s = Structure.from_dict(final)
    assert s.lattice.a == pytest.approx(4.1) and s.cart_coords[1][0] == pytest.approx(
        2.2
    )
    assert [round(h["energy"] / engine.HA_EV, 3) for h in history] == [
        -10.0,
        -10.1,
        -10.2,
    ]
    assert result["structure"] == final


def test_relax_passes_cp2k_motion(cp2k):
    relaxed, result, _ = engine.relax(aluminium(4.0), SETTINGS, "r", fixed=[0])
    inp = cp2k.inputs["r"].cp2k_input
    assert (
        section(inp, "GLOBAL/RUN_TYPE") == "GEO_OPT"
        and section(inp, "MOTION/GEO_OPT/MAX_FORCE") == 2e-4
    )
    assert section(inp, "MOTION/CONSTRAINT/FIXED_ATOMS/LIST") == "1"
    _, _, _ = engine.relax(aluminium(4.0), SETTINGS, "c", cell=True)
    assert section(cp2k.inputs["c"].cp2k_input, "GLOBAL/RUN_TYPE") == "CELL_OPT"


# --- phase 1 engines ------------------------------------------------------------------


def test_equation_of_state_and_enthalpy(cp2k):
    doc = mechanics.cp2k_eos.original(aluminium().as_dict(), SETTINGS)
    out = normalize("eos", doc)
    fit = out["datasets"]["relax"]["fits"]["birch_murnaghan"]
    assert 20 < fit["b0_gpa"] < 120 and len(out["datasets"]["relax"]["volume"]) == 7
    p = out["pressure"]["pressure_gpa"]
    assert p[0] > 0 > p[-1]
    assert (
        abs(out["equilibrium"]["pressure_gpa"]) < 2
        and out["equilibrium"]["lattice"]["a"] > 3.8
    )
    assert len(doc["enthalpy"]["enthalpy_ev"]) == 7 and doc["program"] == "cp2k"
    assert section(cp2k.inputs["eos_01"].cp2k_input, "GLOBAL/RUN_TYPE") == "GEO_OPT"


def test_elastic_constants_from_stress_strain(cp2k):
    relaxed, _, _ = engine.relax(aluminium(), SETTINGS, "pre", cell=True)
    doc = mechanics.cp2k_elastic.original(relaxed, SETTINGS)
    out = normalize("elastic", doc)
    c = np.asarray(out["voigt_gpa"])
    assert (
        c[0, 0] > c[0, 1] > 0
        and c[3, 3] > 0
        and c[0, 0] == pytest.approx(c[2, 2], rel=0.02)
    )
    assert out["mechanical_stability"]["stable"] and len(doc["stress_strain"]) == 24


def test_formation_and_cohesive_energy(cp2k):
    doc = energetics.cp2k_energetics.original(ni3al().as_dict(), SETTINGS)
    out = normalize("energetics", doc)
    assert out["formula"] == "AlNi3" and out["cohesive_energy_ev_per_atom"] > 0
    assert abs(out["formation_energy_ev_per_atom"]) < 0.5
    atom = cp2k.inputs["atom_Ni"].cp2k_input
    assert (
        section(atom, "FORCE_EVAL/DFT/MULTIPLICITY") == 3
        and section(atom, "FORCE_EVAL/DFT/KPOINTS") is None
    )
    assert section(cp2k.inputs["ref_Ni"].cp2k_input, "GLOBAL/RUN_TYPE") == "CELL_OPT"
    assert {r["element"]: r["multiplicity"] for r in out["references"]} == {
        "Al": 2,
        "Ni": 3,
    }


def _pdos_text(kind: str, spin_note: str, rows: list[tuple]) -> str:
    head = (
        f"# Projected DOS for atomic kind {kind} at iteration step i = 0, E(Fermi) =   "
        "  0.100000 a.u.\n#     MO Eigenvalue [a.u.]      Occupation                 s"
        "                 p                 d\n"
    )
    return head + "".join(
        f"{i + 1:8d} {e:15.6f} {o:12.6f} {s:15.6f} {p:15.6f} {d:15.6f}\n"
        for i, (e, o, s, p, d) in enumerate(rows)
    )


def test_projected_dos_from_gamma_supercell(cp2k):
    rows = [
        (0.0, 1.0, 0.6, 0.4, 0.0),
        (0.05, 1.0, 0.2, 0.7, 0.1),
        (0.2, 0.0, 0.1, 0.3, 0.6),
    ]
    cp2k.files["pdos"] = {
        "CP2K-ALPHA_k1-1.pdos": _pdos_text("Al_1", "a", rows),
        "CP2K-BETA_k1-1.pdos": _pdos_text("Al_1", "b", rows),
        engine.OUTPUT_NAME: NEW_OUTPUT + OLD_OUTPUT,
    }
    doc = electronic.cp2k_pdos.original(aluminium().as_dict(), SETTINGS)
    inp = cp2k.inputs["pdos"].cp2k_input
    # 2x2x2 of 4.05 Å
    assert (
        section(inp, "FORCE_EVAL/DFT/KPOINTS") is None and doc["supercell_cells"] == 8
    )
    assert section(inp, "FORCE_EVAL/DFT/PRINT/PDOS/NLUMO") == 32
    out = normalize("dos", doc)
    assert set(out["elements"]) == {"Al"} and set(out["orbitals"]) == {"s", "p", "d"}
    assert (
        out["efermi_ev"] == pytest.approx(0.1 * engine.HA_EV) and "down" in out["total"]
    )
    proj = doc["dos_projections"]
    step = proj["energies_ev"][1] - proj["energies_ev"][0]
    states = sum(proj["elements"]["Al"]["up"]) * step  # 3 orbitals / 8 cells, one spin
    assert states == pytest.approx(3 / 8, rel=1e-3)
    charges = normalize("charges", doc)
    assert charges["sites"][0]["transfer"] == -0.1 and "Hirshfeld" in charges["method"]


def test_charge_density_fields_from_cubes(cp2k):
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    atoms = AseAtomsAdaptor.get_atoms(aluminium())
    grid = np.fromfunction(
        lambda i, j, k: 0.01 * (1 + np.cos(2 * np.pi * k / 8)), (8, 8, 8)
    )
    for name, data in (
        ("CP2K-ELECTRON_DENSITY-1_0.cube", grid),
        ("CP2K-SPIN_DENSITY-1_0.cube", grid * 0.1),
        ("CP2K-v_hartree-1_0.cube", grid * 10),
        ("CP2K-ELF_S1-1_0.cube", grid * 50),
    ):
        with open(cp2k_path := Path.cwd() / name, "w") as fd:
            write_cube(fd, atoms, data=data)
        cp2k.files.setdefault("charge", {})[name] = cp2k_path
    cp2k.files["charge"][engine.OUTPUT_NAME] = OLD_OUTPUT
    out = normalize(
        "charge_density",
        electronic.cp2k_charge.original(aluminium().as_dict(), SETTINGS),
    )
    fields = out["fields"]
    assert set(fields) == {"density", "spin_density", "hartree_potential", "elf"}
    assert fields["density"]["max"] == pytest.approx(0.02 / engine.BOHR_A**3, rel=1e-4)
    assert fields["hartree_potential"]["max"] == pytest.approx(
        0.2 * engine.HA_EV, rel=1e-4
    )
    assert fields["density"]["cube"] == "density.cube" and Path("density.cube").exists()
    inp = cp2k.inputs["charge"].cp2k_input
    assert section(inp, "FORCE_EVAL/DFT/PRINT/ELF_CUBE") is not None
    assert section(inp, "FORCE_EVAL/DFT/PRINT/V_HARTREE_CUBE") is not None


def test_surface_energy_of_al111(cp2k):
    doc = surfaces.cp2k_surface.original(aluminium().as_dict(), SETTINGS)
    out = normalize("surface", doc)
    assert out["miller"] == [1, 1, 1] and out["symmetric"]
    assert 0.2 < out["surface_energy_j_per_m2"] < 2.0
    # no CP2K cube files in the fake
    assert any("work function" in w for w in out["warnings"])
    assert section(cp2k.inputs["surf_slab"].cp2k_input, "GLOBAL/RUN_TYPE") == "GEO_OPT"


def test_work_function_from_hartree_cube(cp2k):
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    from backend.engines.workflow.adapters.analysis.surfaces import make_slab

    slab, _ = make_slab(aluminium().as_dict(), (1, 1, 1), 6.0, 10.0)
    # bulk-like, then vacuum (Ha)
    profile = np.concatenate([np.full(10, -0.4), np.full(10, 0.15)])
    data = np.broadcast_to(profile, (4, 4, 20)).copy()
    with open("v.cube", "w") as fd:
        write_cube(fd, AseAtomsAdaptor.get_atoms(slab), data=data)
    cp2k.files["surf_fields"] = {
        "CP2K-v_hartree-1_0.cube": Path("v.cube").resolve(),
        engine.OUTPUT_NAME: NEW_OUTPUT,
    }
    wf = surfaces.work_function(slab, SETTINGS, True, [])
    assert wf["vacuum_level_ev"] == pytest.approx(0.15 * engine.HA_EV, abs=1e-3)
    assert wf["work_function_ev"] == pytest.approx(
        (0.15 - 0.1) * engine.HA_EV, abs=1e-3
    )
    assert (
        section(
            cp2k.inputs["surf_fields"].cp2k_input,
            "FORCE_EVAL/DFT/SURFACE_DIPOLE_CORRECTION",
        )
        is True
    )


# --- catalog, plan and flow -----------------------------------------------------------


def cp2k_req(mid, properties, method="pbe", **params):
    return {
        "material_id": mid,
        "program_id": "cp2k",
        "properties": properties,
        "method_id": method,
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
        "/api/v1/calculations/plan/", cp2k_req(mid, props), format="json"
    ).json()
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
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/plan/", cp2k_req(mid, ["static"], "hse06"), format="json"
    ).json()
    assert body["valid"], body
    assert any("Γ point" in w["message"] for w in body["warnings"])
    bad = client.post(
        "/api/v1/calculations/plan/",
        cp2k_req(mid, ["band_structure"], "hse06"),
        format="json",
    ).json()
    assert not bad["valid"]
    resp = submit(client, cp2k_req(mid, ["static"], "hse06"))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    static = next(j for j in flow.jobs if j.name == "static")
    gen = static.function.__self__.input_set_generator
    assert gen.user_kpoints_settings is None and gen.user_input_settings[
        "activate_hybrid"
    ] == {"hybrid_functional": "HSE06"}


def test_phase2_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = [
        "phonons",
        "thermal_expansion",
        "dielectric",
        "polarization",
        "molecular_dynamics",
    ]
    body = client.post(
        "/api/v1/calculations/plan/", cp2k_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    stages = ["relax", "phonons", "qha", "dielectric", "polarization", "md"]
    assert [s["key"] for s in body["plan"]["stages"]] == stages
    assert all(s["core_hours"] > 0 for s in body["plan"]["stages"])
    resp = submit(client, cp2k_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == stages


# --- phase 2: phonons, quasi-harmonic, dielectric response, polarization, molecular dynamics ---


def nial(shift: float = 0.0):
    """B2 (CsCl) NiAl; ``shift`` moves Al along z (fractional) to break inversion."""
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(2.887), ["Ni", "Al"], [[0, 0, 0], [0.5, 0.5, 0.5 + shift]]
    )


def test_phonons_from_cp2k_forces(cp2k):
    doc = vibrations.cp2k_phonons.original(
        aluminium().as_dict(), {**SETTINGS, "phonon_min_length": 7.0}
    )
    out = normalize("phonons", doc)
    assert doc["program"] == "cp2k" and doc["stability"]["dynamically_stable"]
    assert doc["n_displacements"] == 1 and doc["n_atoms_primitive"] == 1
    # THz, EMT aluminium
    assert 5 < max(max(b) for b in doc["phonon_bandstructure"]["bands"]) < 12
    assert out is not None and "finite displacements" in doc["method"].lower()
    run = cp2k.inputs["ph_0001"].cp2k_input
    assert section(run, "GLOBAL/RUN_TYPE") == "ENERGY_FORCE"


def test_quasi_harmonic_thermal_expansion(cp2k):
    settings = {
        **SETTINGS,
        "phonon_min_length": 7.0,
        "qha_points": 5,
        "qha_strain": 0.03,
        "thermal_t_max": 400.0,
    }
    doc = vibrations.cp2k_qha.original(aluminium().as_dict(), settings)
    thermal = normalize("thermal", doc)
    t = np.asarray(thermal["temperature_k"])
    alpha = np.asarray(thermal["thermal_expansion_per_k"])
    assert alpha[np.argmin(abs(t - 300))] > 0 and len(thermal["volumes_a3"]) == 5
    assert section(cp2k.inputs["qha_v1"].cp2k_input, "GLOBAL/RUN_TYPE") == "GEO_OPT"


def test_dielectric_born_charges_ir_and_static_epsilon(cp2k):
    cp2k.edges = {"bandgap": 1.0}
    cp2k.ion_charges = {"Ni": -1.0, "Al": 1.0}
    cp2k.eps_inf = 4.0
    doc = response.cp2k_dielectric.original(
        nial().as_dict(), {**SETTINGS, "gamma_min_length": 5.0}
    )
    d = normalize("dielectric", doc)
    eps_inf = np.asarray(d["epsilon_electronic"])
    assert np.allclose(eps_inf, 4.0 * np.eye(3), atol=1e-3)
    born = {
        site["species"][0]["element"]: np.asarray(z)
        for site, z in zip(doc["structure"]["sites"], d["born_charges"])
    }
    assert np.allclose(born["Al"], np.eye(3), atol=1e-3) and np.allclose(
        born["Ni"], -np.eye(3), atol=1e-3
    )
    modes = normalize("vibrational_spectra", doc)["modes"]
    optical = [m for m in modes if not m["acoustic"]]
    assert len(optical) == 3 and all(m["ir_active"] for m in optical)
    assert all(abs(m["frequency_thz"]) < 0.5 for m in modes if m["acoustic"])
    # one triply degenerate optical mode: ε_ion = (e²/ε₀Ω) Z²/(μ ω²)
    w2 = (optical[0]["frequency_thz"] / dielectric.VASP_THZ) ** 2
    mu = 58.6934 * 26.9815385 / (58.6934 + 26.9815385)
    expected = dielectric.E2_OVER_EPS0_A / nial().volume / (mu * w2)
    assert np.allclose(d["epsilon_ionic"], expected * np.eye(3), rtol=0.02, atol=1e-3)
    assert d["epsilon_total"][0][0] == pytest.approx(4.0 + expected, rel=0.02)
    assert "piezo_note" in d and "piezo_c_per_m2" not in d
    probe = cp2k.inputs["dielectric_probe"].cp2k_input
    assert probe.check("FORCE_EVAL/DFT/PRINT/MOMENTS") and not probe.check(
        "FORCE_EVAL/SUBSYS/KPOINTS"
    )
    field = cp2k.inputs["efield_yp"].cp2k_input["FORCE_EVAL"]["DFT"]["PERIODIC_EFIELD"]
    assert float(field.get("INTENSITY").values[0]) == response.EFIELD_AU


def test_piezoelectric_tensor_of_a_polar_distortion(cp2k):
    cp2k.edges = {"bandgap": 1.0}
    cp2k.ion_charges = {"Ni": -1.0, "Al": 1.0}
    cp2k.eps_inf = 3.0
    doc = response.cp2k_dielectric.original(
        nial(0.03).as_dict(), {**SETTINGS, "gamma_min_length": 5.0}
    )
    d = normalize("dielectric", doc)
    e = np.asarray(d["piezo_c_per_m2"])
    # rigid ions
    assert e.shape == (3, 6) and np.allclose(
        d["piezo_clamped_c_per_m2"], 0.0, atol=1e-4
    )
    assert abs(e[2, 2]) > 1e-3  # P ∥ z responds to ε_zz
    assert np.allclose(e[0, :3], 0.0, atol=1e-4) and np.allclose(
        e[1, :3], 0.0, atol=1e-4
    )


def test_metal_is_refused_for_the_dielectric_response(cp2k):
    with pytest.raises(RuntimeError, match="metallic"):
        response.cp2k_dielectric.original(
            nial().as_dict(), {**SETTINGS, "gamma_min_length": 5.0}
        )


def test_berry_phase_polarization_modulo_the_quantum(cp2k):
    cp2k.edges = {"bandgap": 1.0}
    cp2k.ion_charges = {"Ni": -1.0, "Al": 1.0}
    settings = {**SETTINGS, "gamma_min_length": 5.0}
    polar = normalize(
        "dielectric",
        response.cp2k_polarization.original(nial(0.02).as_dict(), settings),
    )
    centro = normalize(
        "dielectric", response.cp2k_polarization.original(nial().as_dict(), settings)
    )
    quantum = polar["polarization_quantum_c_per_m2"][2]
    delta = polar["polarization_c_per_m2"][2] - centro["polarization_c_per_m2"][2]
    expected = 0.02 * 2.887 / nial().volume * response.EA2_TO_C_M2  # q·δ/Ω
    assert (delta - expected) / quantum == pytest.approx(
        round((delta - expected) / quantum), abs=1e-4
    )
    assert (
        section(
            cp2k.inputs["berry"].cp2k_input, "FORCE_EVAL/DFT/PRINT/MOMENTS/PERIODIC"
        )
        is True
    )


def test_dipole_parser_and_branch_unwrapping():
    text = (
        " Dipole moment [Debye]\n    X=    1.00000000 Y=   -2.00000000 Z=    0.50000000"
        "     Total=  2.29\n"
    )
    assert engine.read_dipole(text) == pytest.approx(
        [engine.DEBYE_EA, -2 * engine.DEBYE_EA, 0.5 * engine.DEBYE_EA]
    )
    assert engine.read_dipole("no moments") is None
    lattice = np.eye(3) * 5.0
    assert response.wrapped_difference(
        [4.9, 0, 0], [-0.05, 0, 0], lattice
    ) == pytest.approx([-0.05, 0, 0])


def _write_md_files(sc, steps: int = 120, dt: float = 2.0, temperature: float = 300.0):
    """CP2K-style trajectory and energy files of an EMT Langevin run of ``sc``."""
    from ase import units
    from ase.calculators.emt import EMT
    from ase.md.langevin import Langevin
    from ase.md.velocitydistribution import MaxwellBoltzmannDistribution
    from pymatgen.io.ase import AseAtomsAdaptor

    atoms = AseAtomsAdaptor.get_atoms(sc)
    atoms.calc = EMT()
    MaxwellBoltzmannDistribution(
        atoms, temperature_K=temperature, rng=np.random.default_rng(1)
    )
    dyn = Langevin(
        atoms,
        dt * units.fs,
        temperature_K=temperature,
        friction=0.02,
        rng=np.random.default_rng(2),
    )
    xyz, ener = [], []
    for i in range(steps + 1):
        if i:
            dyn.run(1)
        e_pot, e_kin = atoms.get_potential_energy(), atoms.get_kinetic_energy()
        xyz.append(
            f"{len(atoms)}\n i = {i}, time = {i * dt:.3f}, E ="
            f" {e_pot / engine.HA_EV:.10f}"
        )
        xyz += [
            f"{a.symbol} {a.position[0]:.6f} {a.position[1]:.6f} {a.position[2]:.6f}"
            for a in atoms
        ]
        ener.append(
            f"{i} {i * dt:.3f} {e_kin / engine.HA_EV:.10f}"
            f" {atoms.get_temperature():.3f} {e_pot / engine.HA_EV:.10f}"
            f" {(e_pot + e_kin) / engine.HA_EV:.10f} 0.1"
        )
    return (
        "\n".join(xyz) + "\n",
        "# Step Nr. Time[fs] Kin.[a.u.] Temp[K] Pot.[a.u.] Cons Qty[a.u.] UsedTime[s]\n"
        + "\n".join(ener)
        + "\n",
    )


def test_molecular_dynamics_run_and_structure_analysis(cp2k):
    settings = {
        **SETTINGS,
        "md_min_length": 7.0,
        "md_steps": 120,
        "md_timestep": 2.0,
        "md_temperature": 300.0,
        "md_ensemble": "NVT",
        "md_equilibration": 0.2,
    }
    sc, _ = supercell_with_count(aluminium(), 7.0)
    xyz, ener = _write_md_files(sc)
    cp2k.files["md"] = {"CP2K-pos-1.xyz": xyz, "CP2K-1.ener": ener}
    doc = dynamics.cp2k_md.original(aluminium().as_dict(), settings)
    md = normalize("md", doc)
    al = next(p for p in md["rdf"]["pairs"] if p["pair"] == "Al-Al")
    assert al["first_peak_a"] == pytest.approx(2.86, abs=0.15) and al[
        "coordination"
    ] == pytest.approx(12, abs=1.5)
    assert 100 < md["averages"]["temperature_k"] < 500 and md["n_atoms"] == 32
    assert md["averages"]["density_g_cm3"] == pytest.approx(
        4 * 26.98 / 4.05**3 / 0.6022, rel=0.01
    )
    assert md["simulated_time_ps"] == pytest.approx(0.24) and md["equilibration_ps"] > 0
    # a solid
    assert (
        md["diffusion"][0]["element"] == "Al"
        and md["diffusion"][0]["msd_final_a2"] < 0.5
    )
    inp = cp2k.inputs["md"].cp2k_input
    assert (
        section(inp, "GLOBAL/RUN_TYPE") == "MD"
        and section(inp, "MOTION/MD/ENSEMBLE") == "NVT"
    )
    assert section(inp, "MOTION/MD/THERMOSTAT/TYPE") == "CSVR"
    assert not inp.check("FORCE_EVAL/SUBSYS/KPOINTS") and not inp.check(
        "FORCE_EVAL/DFT/KPOINTS"
    )
    assert len(doc["structure"]["sites"]) == 32


def test_npt_input_sets_the_barostat():
    settings = {**SETTINGS, "md_ensemble": "NPT_I", "md_pressure": 2.0}
    inp = dynamics.md_input(aluminium(), settings).cp2k_input
    assert section(inp, "MOTION/MD/BAROSTAT/PRESSURE") == pytest.approx(2.0e4)
    assert section(inp, "FORCE_EVAL/STRESS_TENSOR") == "ANALYTICAL"


def test_diffusion_coefficient_of_a_random_walk():
    rng = np.random.default_rng(3)
    n, steps, dt, d_true = 24, 3000, 1.0, 2e-3  # Å²/fs
    box = np.eye(3) * 10.0
    walk = np.cumsum(
        rng.normal(0, np.sqrt(2 * d_true * dt), (steps, n, 3)), axis=0
    ) + rng.uniform(0, 10, (n, 3))
    wrapped = walk % 10.0
    cells = np.repeat(box[None], steps, axis=0)
    energies = {
        "step": np.arange(steps),
        "time_fs": np.arange(steps) * dt,
        "kinetic_ev": np.zeros(steps),
        "temperature_k": np.full(steps, 300.0),
        "potential_ev": np.zeros(steps),
        "conserved_ev": np.zeros(steps),
    }
    settings = {
        "md_equilibration": 0.0,
        "md_ensemble": "NVT",
        "md_temperature": 300.0,
        "md_pressure": 0.0,
    }
    md = dynamics.md_document(["Ar"] * n, wrapped, cells, energies, dt, settings)
    d = md["diffusion"][0]["diffusion_cm2_per_s"]
    assert d == pytest.approx(d_true * md_analysis.A2_PER_FS_TO_CM2_PER_S, rel=0.25)
    assert md["rdf"]["pairs"][0]["g"][-1] == pytest.approx(1.0, abs=0.3)  # ideal gas


# --- phase 3: magnetism, DFT+U, defects, migration, TDDFT optics, transport -----------


def _fcc_ni():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(3.52),
        ["Ni"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def _nio():
    from pymatgen.core import Lattice, Structure

    return Structure(Lattice.cubic(4.17), ["Ni", "O"], [[0, 0, 0], [0.5, 0.5, 0.5]])


def test_magnetic_orderings_with_unrestricted_kohn_sham(cp2k):
    ni = _fcc_ni()
    cands = magnetism.orderings(ni)
    cp2k.results["mag_nm"] = {"energy": -40.0, "magnetization": None}
    cp2k.results["mag_fm"] = {
        "energy": -40.4,
        "magnetization": {
            "total_mu_b": 2.4,
            "absolute_mu_b": 2.5,
            "site_moments_mu_b": [0.6] * 4,
        },
    }
    for n, cand in enumerate(cands, start=1):
        size = len(cand["structure"])
        cp2k.results[f"mag_afm{n}"] = {
            "energy": -10.1 * size + 0.01 * size,
            "magnetization": {
                "total_mu_b": 0.0,
                "absolute_mu_b": 0.6 * size,
                "site_moments_mu_b": [0.6 * x for x in cand["signs"]],
            },
        }
    out = normalize(
        "magnetism", magnetism.cp2k_magnetic.original(ni.as_dict(), SETTINGS)
    )
    assert out["ground_state"] == "Ferromagnetic" and out[
        "afm_minus_fm_mev_per_magnetic_atom"
    ] == pytest.approx(10)
    layered = next(e for e in out["exchange"] if "planes" in e["ordering"])
    assert layered["j1_mev"] == pytest.approx(10 / (8 * 0.09), rel=1e-3)
    nm, fm = cp2k.inputs["mag_nm"].cp2k_input, cp2k.inputs["mag_fm"].cp2k_input
    assert (
        not nm["FORCE_EVAL"]["DFT"].get("UKS").values[0]
        and fm["FORCE_EVAL"]["DFT"].get("UKS").values[0]
    )
    kinds = [
        k
        for k in fm["FORCE_EVAL"]["SUBSYS"].subsections.values()
        if k.name.upper() == "KIND"
    ]
    assert {float(k.get("MAGNETIZATION").values[0]) for k in kinds} == {
        magnetism.START_MOMENT
    }
    assert fm.check("FORCE_EVAL/DFT/SCF/SMEAR")


def test_dft_plus_u_kinds_and_comparison(cp2k):
    cp2k.results["dft_u0"] = {
        "energy": -80.0,
        "bandgap": 0.5,
        "magnetization": {"total_mu_b": 0.0, "absolute_mu_b": 12.8},
    }
    cp2k.results["dft_plus_u"] = {
        "energy": -76.0,
        "bandgap": 3.0,
        "magnetization": {"total_mu_b": 0.0, "absolute_mu_b": 14.4},
    }
    doc = magnetism.cp2k_hubbard.original(
        _nio().as_dict(),
        {**SETTINGS, "gamma_min_length": 7.0, "hubbard_u": 6.0, "hubbard_j": 1.0},
    )
    h = normalize("hubbard", doc)
    assert (
        h["u_eff_ev"] == 5.0
        and h["shells"] == [{"element": "Ni", "l": "d"}]
        and h["gap_change_ev"] == 2.5
    )
    assert h["supercell_cells"] == 8 and h["gga_plus_u"][
        "absolute_magnetization_mu_b"
    ] == pytest.approx(1.8)
    inp = cp2k.inputs["dft_plus_u"].cp2k_input
    text = inp.get_str()
    assert (
        "DFT_PLUS_U" in text
        and "U_MINUS_J [eV] 5.0" in text
        and "PLUS_U_METHOD MULLIKEN" in text
    )
    ni_kinds = [
        k
        for k in inp["FORCE_EVAL"]["SUBSYS"].subsections.values()
        if k.name.upper() == "KIND" and k.get("ELEMENT").values[0] == "Ni"
    ]
    assert ni_kinds and all(k.check("DFT_PLUS_U") for k in ni_kinds)
    assert "DFT_PLUS_U" not in cp2k.inputs["dft_u0"].cp2k_input.get_str()
    with pytest.raises(ValueError, match="d or f"):
        magnetism.cp2k_hubbard.original(aluminium().as_dict(), SETTINGS)


DEFECTS = {
    **SETTINGS,
    "defect_min_length": 7.0,
    "defect_max_interstitials": 1,
    "defect_dopant": None,
    "defect_charges": 1,
    "defect_dielectric": 10.0,
    "neb_images": 3,
    "neb_fmax": 0.1,
    "reference_box": 9.0,
}


def test_charged_defects_with_cp2k(cp2k):
    cp2k.edges = {"bandgap": 2.0, "vbm": 0.0, "cbm": 2.0}
    out = normalize(
        "defects", defects.cp2k_defects.original(aluminium().as_dict(), DEFECTS)
    )
    vac = next(d for d in out["defects"] if d["label"] == "V_Al")
    assert [s["charge"] for s in vac["charge_states"]] == [0, -1, 1] and out[
        "supercell_atoms"
    ] == 32
    run = cp2k.inputs["defect_01_q+1"].cp2k_input
    assert (
        section(run, "FORCE_EVAL/DFT/CHARGE") == 1
        and section(run, "GLOBAL/RUN_TYPE") == "GEO_OPT"
    )
    assert (
        run.check("FORCE_EVAL/DFT/PRINT/V_HARTREE_CUBE")
        and section(run, "FORCE_EVAL/DFT/PRINT/PDOS/NLUMO") == 8
    )
    assert not run.check("FORCE_EVAL/SUBSYS/KPOINTS") and not run.check(
        "FORCE_EVAL/DFT/KPOINTS"
    )
    q = {s["charge"]: s for s in vac["charge_states"]}
    assert q[1]["formation_energy_vbm_ev"] == pytest.approx(
        q[0]["formation_energy_vbm_ev"] + q[1]["correction_ev"], abs=2e-4
    )
    assert vac["transition_levels"] and any("Γ point" in n for n in out["notes"])


def test_band_edges_from_pdos_files(tmp_path):
    header = (
        "# Projected DOS for atomic kind Si at iteration step i = 0, E(Fermi) =    "
        " 0.200000 a.u.\n# MO Eigenvalue [a.u.] Occupation s p d\n"
    )
    rows = [
        (1, -0.30, 2.0),
        (2, 0.10, 2.0),
        (3, 0.20, 2.0),
        (4, 0.25, 0.0),
        (5, 0.40, 0.0),
    ]
    (tmp_path / "CP2K-k1-1.pdos").write_text(
        header + "\n".join(f"{i} {e} {o} 0.5 0.5 0.0" for i, e, o in rows)
    )
    edges = defects.edges_from_pdos([tmp_path / "CP2K-k1-1.pdos"])
    assert edges["vbm"] == pytest.approx(0.20 * engine.HA_EV) and edges[
        "cbm"
    ] == pytest.approx(0.25 * engine.HA_EV)
    assert edges["bandgap"] == pytest.approx(0.05 * engine.HA_EV)
    filled = defects.with_edges({"dir_name": str(tmp_path), "energy": 1.0})
    assert filled["vbm"] == edges["vbm"] and filled["energy"] == 1.0


def test_vacancy_migration_with_cp2k_forces(cp2k):
    out = normalize(
        "migration", defects.cp2k_migration.original(aluminium().as_dict(), DEFECTS)
    )
    (path,) = out["paths"]
    assert 0.2 < path["barrier_ev"] < 1.5 and "CP2K" in out["method"]
    assert not cp2k.inputs["neb1_img1"].cp2k_input.check("FORCE_EVAL/DFT/KPOINTS")


TDDFPT_OUTPUT = """
 R-TDDFPT states of multiplicity 1
 Transition dipoles calculated using Berry operator formulation

         State    Excitation        Transition dipole (a.u.)        Oscillator
         number   energy (eV)       x           y           z     strength (a.u.)
         ------------------------------------------------------------------------
 TDDFPT|      1       3.20000   1.0000E-03   0.0000E+00   0.0000E+00   1.00000E-06
 TDDFPT|      2       3.50000   5.0000E-01   1.0000E-01   0.0000E+00   2.10000E-02
 TDDFPT|      3       4.10000   9.0000E-01   0.0000E+00   0.0000E+00   8.00000E-02

 TDDFPT : CheckSum  =         0.1234567890
 ENERGY| Total FORCE_EVAL ( QS ) energy [a.u.]:                -15.000000000000000
 HOMO - LUMO gap [eV] :    2.900000
"""


def test_tddfpt_excitations_and_spectrum(cp2k):
    cp2k.files["tddfpt"] = {engine.OUTPUT_NAME: TDDFPT_OUTPUT}
    settings = {
        **SETTINGS,
        "gamma_min_length": 7.0,
        "tddfpt_states": 3,
        "optics_broadening": 0.1,
    }
    out = normalize(
        "optics", excited.cp2k_tddfpt.original(st.silicon().as_dict(), settings)
    )
    assert [e["energy_ev"] for e in out["excitations"]] == [3.2, 3.5, 4.1]
    assert (
        out["optical_gap_ev"] == 3.5
        and out["lowest_excitation_ev"] == 3.2
        and out["kohn_sham_gap_ev"] == 2.9
    )
    energy = np.asarray(out["energy_ev"])
    eps2 = np.asarray(out["imaginary"])
    assert (
        energy[np.argmax(eps2)] == pytest.approx(4.1, abs=0.05) and out["real"][0] > 1.0
    )
    assert out["transitions"]["peaks"] and out["refractive_index"]
    inp = cp2k.inputs["tddfpt"].cp2k_input
    assert (
        section(inp, "FORCE_EVAL/PROPERTIES/TDDFPT/NSTATES") == 3
        and section(inp, "GLOBAL/RUN_TYPE") == "ENERGY"
    )
    assert not section(inp, "FORCE_EVAL/DFT/UKS")
    cp2k.files["tddfpt"] = {engine.OUTPUT_NAME: "no table"}
    with pytest.raises(RuntimeError, match="TDDFPT"):
        excited.cp2k_tddfpt.original(st.silicon().as_dict(), settings)


def test_lorentz_oscillators_obey_the_f_sum_rule():
    states = [{"energy_ev": 5.0, "oscillator_strength": 2.0}]
    volume = 100.0
    energy, eps1, eps2 = excited.lorentz_dielectric(states, volume, 0.05, 40.0)
    w = energy / engine.HA_EV
    integral = np.trapezoid(w * eps2, w)
    # (π/2) ω_p² with N = Σ f
    expected = 2 * np.pi**2 * 2.0 / (volume / engine.BOHR_A**3)
    assert integral == pytest.approx(expected, rel=0.03)


BANDS_FILE = """# Set 1: 2 special points, 2 k-points, 3 bands
#  Special point 1      0.00000000    0.00000000    0.00000000  K1
#  Special point 2      0.50000000    0.00000000    0.00000000  K2
#  Point 1  Spin 1:     0.00000000    0.00000000    0.00000000   1.00000000
#   Band    Energy [eV]     Occupation
       1     -5.00000000      2.00000000
       2      1.00000000      2.00000000
       3      3.00000000      0.00000000
#  Point 2  Spin 1:     0.50000000    0.00000000    0.00000000   1.00000000
#   Band    Energy [eV]     Occupation
       1     -4.00000000      2.00000000
       2      0.50000000      2.00000000
       3      2.50000000      0.00000000
"""


def test_transport_bands_input_and_missing_boltztrap2(cp2k, tmp_path):
    (tmp_path / "t.bs").write_text(BANDS_FILE)
    kpts, bands = transport.read_bands_file(tmp_path / "t.bs")
    assert kpts.tolist() == [[0, 0, 0], [0.5, 0, 0]] and bands.tolist() == [
        [-5, -4],
        [1, 0.5],
        [3, 2.5],
    ]
    assert (
        transport.electrons(
            " Number of electrons:     8\n SCF WAVEFUNCTION OPTIMIZATION\n"
        )
        == 8.0
    )
    si = st.silicon()
    k = transport.irreducible_kpoints(si, [4, 4, 4])
    assert 5 < len(k) < 64
    inp = transport.transport_input(si, SETTINGS, k).cp2k_input
    text = inp.get_str()
    assert (
        "BAND_STRUCTURE" in text
        and text.count("SPECIAL_POINT") == len(k)
        and "NPOINTS 0" in text
    )
    try:
        import BoltzTraP2  # noqa: F401
    except ImportError:
        with pytest.raises(engine.ToolMissing, match="BoltzTraP2"):
            transport.cp2k_transport.original(si.as_dict(), SETTINGS)
        assert "transport" not in cp2k.inputs


def test_phase3_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = [
        "magnetism",
        "dft_u",
        "point_defects",
        "migration_barrier",
        "optics",
        "transport",
    ]
    body = client.post(
        "/api/v1/calculations/plan/", cp2k_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    stages = [
        "relax",
        "magnetic",
        "hubbard",
        "defects",
        "migration",
        "optics",
        "transport",
    ]
    assert sorted(s["key"] for s in body["plan"]["stages"]) == sorted(stages)
    assert all(s["core_hours"] > 0 for s in body["plan"]["stages"])
    resp = submit(client, cp2k_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert sorted(j.name for j in flow.jobs) == sorted(stages)
