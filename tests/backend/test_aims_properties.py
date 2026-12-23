"""FHI-aims property engines (aims/*.py) with FHI-aims replaced.

* Ground states and relaxations: ASE's EMT potential stands in for FHI-aims
  (:class:`FakeRunner`), exactly as for the Quantum ESPRESSO, ABINIT and CP2K engines,
  so the numerics (fits, references, phonons, defects) are tested for real.
  ``control.in`` and ``geometry.in`` are still rendered for every run.
* Berry-phase runs get the polarization of rigid point ions (``ion_charges``) and DFPT
  runs the tensor ``eps_inf``, so the dielectric engine must recover known Born charges,
  ε∞ and ε_ion.
* Output parsing: ASE's FHI-aims test outputs (single point, relaxation, polarization,
  DFPT, MD) and hand-written DOS, band, GW-band, cube and dielectric files in FHI-aims'
  formats.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.engines.workflow.adapters.aims import (
    basic,
    correlated,
    defects,
    dynamics,
    electronic,
    engine,
    response,
)
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .helpers import submit, upload

ASE_DATA = Path(__import__("ase").__file__).parent / "test" / "testdata" / "aims"

SETTINGS = engine.aims_settings(
    {
        "basis": "light",
        "k_density": 3.0,
        "sc_accuracy_rho": 1e-5,
        "spin": "none",
        "relax_max_force": 2e-3,
        "reference_box": 9.0,
        "slab_thickness": 6.0,
        "slab_vacuum": 10.0,
        "surface_miller": "1 1 1",
        "dos_k_density": 6.0,
        "band_density": 5,
    },
    {"xc": "pbe"},
)


def aluminium(a: float = 4.05):
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(a),
        ["Al"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def nial(shift: float = 0.0):
    """B2 (CsCl) NiAl; ``shift`` moves Al along z (fractional) to break inversion."""
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(2.887), ["Ni", "Al"], [[0, 0, 0], [0.5, 0.5, 0.5 + shift]]
    )


def silicon_primitive():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.from_parameters(3.84, 3.84, 3.84, 60, 60, 60),
        ["Si", "Si"],
        [[0, 0, 0], [0.25, 0.25, 0.25]],
    )


class FakeRunner(engine.AimsRunner):
    """EMT in place of FHI-aims for ground states and relaxations; prepared files for
    everything else."""

    def __init__(self):
        self.inputs: dict[str, engine.AimsInput] = {}
        self.files: dict[str, dict[str, Path | str]] = {}
        self.edges: dict = {}
        self.ion_charges: dict[str, float] = {}
        self.eps_inf = 1.0
        self.results: dict[str, dict] = {}

    @staticmethod
    def _atoms(inp):
        from ase.calculators.emt import EMT
        from pymatgen.io.ase import AseAtomsAdaptor

        atoms = AseAtomsAdaptor.get_atoms(inp.structure)
        atoms.calc = EMT()
        return atoms

    def _result(self, inp, atoms) -> dict:
        from ase.stress import voigt_6_to_full_3x3_stress
        from pymatgen.io.ase import AseAtomsAdaptor

        periodic = engine.periodic(inp.structure)
        result = {
            "energy": float(atoms.get_potential_energy()),
            "forces": atoms.get_forces().tolist(),
            "stress": (
                voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist()
                if periodic
                else None
            ),
            "n_atoms": len(atoms),
            "efermi": 0.0,
            "bandgap": 0.0,
            "vbm": None,
            "cbm": None,
            "charges": {},
            "magnetization": None,
            "dipole": None,
            "polarization_c_per_m2": None,
            "dielectric_tensor": None,
            "structure": (
                (
                    AseAtomsAdaptor.get_structure(atoms)
                    if periodic
                    else AseAtomsAdaptor.get_molecule(atoms)
                ).as_dict()
            ),
            "dir_name": str(Path.cwd()),
            **self.edges,
        }
        if inp.moments is not None and inp.keyword("spin") == "collinear":
            m = list(inp.moments)
            result["magnetization"] = {
                "total_mu_b": float(sum(m)),
                "absolute_mu_b": float(sum(abs(x) for x in m)),
                "site_moments_mu_b": m,
            }
        if any(o.startswith("polarization") for o in inp.outputs):
            s = inp.structure
            q = np.array([self.ion_charges.get(site.specie.symbol, 0.0) for site in s])
            d = (q[:, None] * s.cart_coords).sum(axis=0)
            frac = d @ np.linalg.inv(s.lattice.matrix)
            frac -= np.floor(frac + 0.5)
            result["polarization_c_per_m2"] = (
                (frac @ s.lattice.matrix) / s.volume * response.EA2_TO_C_M2
            ).tolist()
        if inp.keyword("DFPT") == "dielectric":
            result["dielectric_tensor"] = (self.eps_inf * np.eye(3)).tolist()
        return result

    def ground_state(self, inp, name):
        self.inputs[name] = inp
        inp.control(None)  # renders without species defaults
        inp.geometry()
        return {**self._result(inp, self._atoms(inp)), **self.results.get(name, {})}

    def relax(self, inp, name):
        from ase.constraints import FixAtoms
        from ase.filters import FrechetCellFilter
        from ase.optimize import BFGS

        self.inputs[name] = inp
        atoms = self._atoms(inp)
        if inp.fixed:
            atoms.set_constraint(FixAtoms(indices=inp.fixed))
        tol = float(inp.keyword("relax_geometry").split()[1])
        history = []
        cell = inp.keyword("relax_unit_cell") == "full"
        opt = BFGS(FrechetCellFilter(atoms) if cell else atoms, logfile=None)
        opt.attach(
            lambda: history.append(
                {"energy": float(atoms.get_potential_energy()), "forces": None}
            )
        )
        opt.run(fmax=tol * 0.5, steps=500)
        result = {**self._result(inp, atoms), **self.results.get(name, {})}
        return result["structure"], result, history

    def aims(self, inp, name):
        self.inputs[name] = inp
        if name not in self.files:
            raise engine.ToolMissing(f"No such file: FHI-aims (fake) for {name}")
        work = Path.cwd() / name
        work.mkdir(parents=True, exist_ok=True)
        for target, source in self.files[name].items():
            if isinstance(source, Path):
                shutil.copy(source, work / target)
            else:
                (work / target).write_text(source)
        return work


@pytest.fixture
def aims(tmp_path, monkeypatch):
    fake = FakeRunner()
    monkeypatch.setattr(engine, "RUNNER", fake)
    for module in (electronic, response, dynamics, correlated):
        if hasattr(module, "RUNNER"):
            monkeypatch.setattr(module, "RUNNER", fake)
    monkeypatch.setattr(
        electronic,
        "read_result",
        lambda work, s: fake.results.get(
            "files",
            {
                "energy": -10.0,
                "bandgap": 1.0,
                "efermi": 0.5,
                "charges": {"hirshfeld": [0.1] * len(s), "mulliken": [0.2] * len(s)},
                "magnetization": None,
                "n_electrons": 8.0,
            },
        ),
    )
    for module in (response, correlated):
        monkeypatch.setattr(
            module,
            "read_result",
            lambda work, s: {"energy": -10.0, "bandgap": 1.0, "efermi": 0.5},
        )
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- inputs ---------------------------------------------------------------------------


def test_control_and_geometry_inputs(tmp_path):
    species = tmp_path / "species" / "light"
    species.mkdir(parents=True)
    (species / "28_Ni_default").write_text(
        "  species        Ni\n    nucleus 28\n    l_hartree 4\n"
    )
    (species / "13_Al_default").write_text("  species        Al\n    nucleus 13\n")
    settings = engine.aims_settings(
        {"basis": "light", "k_density": 4, "spin": "collinear"},
        {"xc": "hse06", "vdw": "ts"},
    )
    inp = engine.make_input(
        nial(),
        settings,
        relax="cell",
        charge=1,
        fixed=[1],
        species_lines={"Ni": ["plus_u 3 d 4"]},
        outputs=["mulliken"],
    )
    control = inp.control(tmp_path / "species")
    assert (
        "xc hse06 0.11" in control
        and "hse_unit bohr-1" in control
        and "vdw_correction_hirshfeld" in control
    )
    assert "relax_geometry bfgs 0.001" in control and "relax_unit_cell full" in control
    assert (
        "compute_analytical_stress .true." in control
        and "charge 1" in control
        and "spin collinear" in control
    )
    assert "output mulliken" in control and "k_grid 10 10 10" in control
    ni = control.index("species        Ni")
    assert (
        control.index("plus_u 3 d 4") == control.index("\n", ni) + 5
        and "nucleus 28" in control
    )
    geometry = inp.geometry()
    assert (
        geometry.count("lattice_vector") == 3 and "initial_moment 2.000000" in geometry
    )
    assert geometry.split("atom ")[2].count("constrain_relaxation .true.") == 1
    with pytest.raises(engine.ToolMissing, match="species defaults for Al"):
        engine.make_input(nial(), settings).control(tmp_path)

    from pymatgen.core import Molecule

    atom = engine.make_input(Molecule(["O"], [[0, 0, 0]]), SETTINGS, hund=True)
    text = atom.control(None)
    assert "k_grid" not in text and "default_initial_moment hund" in text
    assert "lattice_vector" not in atom.geometry()


def test_missing_aims_and_species_are_named(monkeypatch):
    monkeypatch.setattr(engine.shutil, "which", lambda exe: None)
    with pytest.raises(engine.ToolMissing, match="FHI-aims"):
        engine.command()
    monkeypatch.delenv("AIMS_SPECIES_DIR", raising=False)
    from pymatgen.core import SETTINGS as PMG

    monkeypatch.delitem(PMG, "AIMS_SPECIES_DIR", raising=False)
    with pytest.raises(engine.ToolMissing, match="species"):
        engine.species_root()


# --- output parsing -------------------------------------------------------------------


def _copy(name: str, tmp_path: Path) -> Path:
    work = tmp_path / name.replace(".", "_")
    work.mkdir()
    shutil.copy(ASE_DATA / name, work / "aims.out")
    return work


def test_parsers_on_fhi_aims_outputs(tmp_path):
    from pymatgen.io.ase import AseAtomsAdaptor

    work = _copy("relax.out", tmp_path)
    images = engine.read_images(work / "aims.out")
    s = AseAtomsAdaptor.get_structure(images[0])
    relaxed, result, history = engine.read_relaxation(work, s)
    assert len(history) == len(images) > 3 and result["energy"] == pytest.approx(
        history[-1]["energy"]
    )
    assert result["stress"] is not None and result["efermi"] == pytest.approx(
        -5.90347327, abs=1
    )
    assert result["bandgap"] > 0 and result["n_electrons"] == 28

    work = _copy("polarization.out", tmp_path)
    s = AseAtomsAdaptor.get_structure(engine.read_images(work / "aims.out")[-1])
    assert engine.read_result(work, s)["polarization_c_per_m2"][2] == pytest.approx(
        -0.051458008
    )
    work = _copy("DFPT_dielectric.out", tmp_path)
    s = AseAtomsAdaptor.get_structure(engine.read_images(work / "aims.out")[-1])
    assert engine.read_result(work, s)["dielectric_tensor"][1][1] == pytest.approx(
        7.1875928, rel=1e-6
    )


def test_mulliken_hirshfeld_and_work_function_lines():
    text = """
  Summary of the per-atom charge analysis:
  |
  |  atom       electrons          charge             l=0             l=1             l=2
  |     1       27.71000         0.29000         6.50000        12.00000         9.21000
  |     2       12.29000        -0.29000         5.80000         6.49000         0.00000
  |  total      40.00000         0.00000
  Summary of the per-atom spin analysis:
  |
  |  atom          spin             l=0             l=1             l=2
  |     1        1.60000         0.01000         0.02000         1.57000
  |     2       -0.10000        -0.01000        -0.09000         0.00000
  |  Hirshfeld charge        :     0.25000
  |  Hirshfeld charge        :    -0.25000
  | Work function ("upper" slab surface)   :    4.23456789 eV
  | Work function ("lower" slab surface)   :    4.11111111 eV
"""
    charges = engine.read_charges(text, 2)
    assert charges["mulliken"] == [0.29, -0.29] and charges["mulliken_spin"] == [
        1.6,
        -0.1,
    ]
    assert charges["mulliken_electrons"] == [27.71, 12.29] and charges["hirshfeld"] == [
        0.25,
        -0.25,
    ]
    mag = engine.magnetization(charges)
    assert mag["total_mu_b"] == pytest.approx(1.5) and mag[
        "absolute_mu_b"
    ] == pytest.approx(1.7)
    assert basic.read_work_function(text) == {
        "upper": pytest.approx(4.23456789),
        "lower": pytest.approx(4.11111111),
    }
    rows = electronic.charge_rows({"charges": charges}, nial())
    assert rows["sites"][0]["valence"] == 28 and rows["sites"][0]["transfer"] == 0.25


# --- phase 1: energetics, surfaces, DOS, fields ---------------------------------------


def test_formation_and_cohesive_energy(aims):
    doc = basic.aims_energetics.original(aluminium().as_dict(), SETTINGS)
    e = normalize("energetics", doc)
    # unrelaxed vs relaxed fcc
    assert e["formation_energy_ev_per_atom"] == pytest.approx(0.0, abs=1e-2)
    assert e["cohesive_energy_ev_per_atom"] > 2.0
    atom = aims.inputs["atom_Al"]
    assert (
        atom.keyword("default_initial_moment") == "hund"
        and "k_grid" not in atom.keywords
    )
    assert aims.inputs["ref_Al"].keyword("relax_unit_cell") == "full"


def test_surface_energy_and_missing_work_function(aims):
    doc = basic.aims_surface.original(aluminium().as_dict(), SETTINGS)
    surf = normalize("surface", doc)
    assert 0.2 < surf["surface_energy_j_per_m2"] < 2.0 and surf["symmetric"]
    assert any("work function" in w for w in surf["warnings"])
    assert aims.inputs["surf_workfunction"].keyword("use_dipole_correction") == ".true."


def test_dos_and_species_projections(aims):
    energies = np.linspace(-10, 5, 301)
    al = np.column_stack(
        [
            energies,
            np.exp(-(energies**2)),
            0.3 * np.exp(-(energies**2)),
            0.7 * np.exp(-(energies**2)),
        ]
    )
    total = np.column_stack([energies, np.exp(-(energies**2))])
    aims.files["dos"] = {
        "Al_l_proj_dos_raw.dat": "\n".join(" ".join(f"{x:.6f}" for x in r) for r in al),
        "KS_DOS_total_raw.dat": (
            "# header\n" + "\n".join(f"{a:.6f} {b:.6f}" for a, b in total)
        ),
    }
    doc = electronic.aims_dos.original(aluminium().as_dict(), SETTINGS)
    d = normalize("dos", doc)
    assert d is not None and doc["dos_projections"]["orbitals"].keys() == {"s", "p"}
    assert doc["charges"]["sites"][0]["transfer"] == 0.1
    inp = aims.inputs["dos"]
    assert any(o.startswith("species_proj_dos") for o in inp.outputs)
    assert inp.keyword("k_grid") == " ".join(
        str(k) for k in engine.k_grid(aluminium(), 6.0)
    )


def test_charge_density_fields_from_cubes(aims, tmp_path):
    from ase.io.cube import write_cube
    from pymatgen.io.ase import AseAtomsAdaptor

    atoms = AseAtomsAdaptor.get_atoms(aluminium())
    files = {}
    for name, value in (
        ("cube_001_total_density.cube", 0.02),
        ("cube_002_hartree_potential.cube", -3.0),
        ("cube_003_elf.cube", 0.5),
    ):
        path = tmp_path / name
        with open(path, "w") as fd:
            write_cube(fd, atoms, data=np.full((4, 4, 4), value))
        files[name] = path
    aims.files["charge"] = files
    doc = electronic.aims_charge.original(aluminium().as_dict(), SETTINGS)
    fields = normalize("charge_density", doc)["fields"]
    assert set(fields) == {"density", "hartree_potential", "elf"}
    assert fields["density"]["max"] == pytest.approx(0.02 / electronic.BOHR_A**3)
    raw = aims.inputs["charge"].raw
    assert (
        "output cube total_density" in raw
        and sum(r.strip().startswith("cube edge") for r in raw) == 9
    )


# --- phase 2: QHA, dielectric response, polarization, MD ------------------------------


def test_quasi_harmonic_thermal_expansion(aims):
    settings = {
        **SETTINGS,
        "phonon_min_length": 7.0,
        "qha_points": 5,
        "qha_strain": 0.03,
        "thermal_t_max": 400.0,
    }
    thermal = normalize(
        "thermal", basic.aims_qha.original(aluminium().as_dict(), settings)
    )
    t = np.asarray(thermal["temperature_k"])
    assert np.asarray(thermal["thermal_expansion_per_k"])[np.argmin(abs(t - 300))] > 0
    assert aims.inputs["qha_v1"].keyword("relax_geometry").startswith("bfgs")


def test_dielectric_born_charges_ir_and_static_epsilon(aims):
    from backend.engines.workflow.adapters.analysis.dielectric import (
        E2_OVER_EPS0_A,
        VASP_THZ,
    )

    aims.edges = {"bandgap": 1.0}
    aims.ion_charges = {"Ni": -1.0, "Al": 1.0}
    aims.eps_inf = 4.0
    doc = response.aims_dielectric.original(nial().as_dict(), SETTINGS)
    d = normalize("dielectric", doc)
    assert np.allclose(d["epsilon_electronic"], 4.0 * np.eye(3))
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
    w2 = (optical[0]["frequency_thz"] / VASP_THZ) ** 2
    mu = 58.6934 * 26.9815385 / (58.6934 + 26.9815385)
    expected = E2_OVER_EPS0_A / nial().volume / (mu * w2)
    assert np.allclose(d["epsilon_ionic"], expected * np.eye(3), rtol=0.02, atol=1e-3)
    assert "piezo_note" in d
    assert aims.inputs["dfpt_dielectric"].keyword("DFPT") == "dielectric"
    assert (
        len(
            [
                o
                for o in aims.inputs["disp_001xp"].outputs
                if o.startswith("polarization")
            ]
        )
        == 3
    )
    with pytest.raises(ValueError, match="DFPT"):
        response.aims_dielectric.original(nial().as_dict(), {**SETTINGS, "xc": "hse06"})


def test_piezoelectric_tensor_and_metal_refusal(aims):
    with pytest.raises(RuntimeError, match="metallic"):
        response.aims_dielectric.original(nial().as_dict(), SETTINGS)
    aims.edges = {"bandgap": 1.0}
    aims.ion_charges = {"Ni": -1.0, "Al": 1.0}
    aims.eps_inf = 3.0
    d = normalize(
        "dielectric", response.aims_dielectric.original(nial(0.03).as_dict(), SETTINGS)
    )
    e = np.asarray(d["piezo_c_per_m2"])
    assert (
        np.allclose(d["piezo_clamped_c_per_m2"], 0.0, atol=1e-4) and abs(e[2, 2]) > 1e-3
    )


def test_berry_phase_polarization(aims):
    aims.edges = {"bandgap": 1.0}
    aims.ion_charges = {"Ni": -1.0, "Al": 1.0}
    polar = normalize(
        "dielectric",
        response.aims_polarization.original(nial(0.02).as_dict(), SETTINGS),
    )
    centro = normalize(
        "dielectric", response.aims_polarization.original(nial().as_dict(), SETTINGS)
    )
    quantum = polar["polarization_quantum_c_per_m2"][2]
    delta = polar["polarization_c_per_m2"][2] - centro["polarization_c_per_m2"][2]
    expected = 0.02 * 2.887 / nial().volume * response.EA2_TO_C_M2
    assert (delta - expected) / quantum == pytest.approx(
        round((delta - expected) / quantum), abs=1e-4
    )


def test_molecular_dynamics_from_aims_output(aims):
    aims.files["md"] = {"aims.out": ASE_DATA / "md.out"}
    settings = {
        **SETTINGS,
        "md_ensemble": "NVT",
        "md_steps": 10,
        "md_timestep": 1.0,
        "md_equilibration": 0.0,
    }
    doc = dynamics.aims_md.original(aluminium().as_dict(), settings)
    md = normalize("md", doc)
    assert (
        md["n_atoms"] == 3
        and md["time_ps"][1] == pytest.approx(0.001)
        and md["timestep_fs"] == pytest.approx(1)
    )
    assert md["temperature_k"][0] == pytest.approx(300.0) and "FHI-aims" in md["method"]
    kw = aims.inputs["md"].keywords
    assert (
        kw["MD_run"] == "0.010000 NVT_parrinello 300 0.1"
        and kw["MD_time_step"] == "0.001000"
    )
    with pytest.raises(ValueError, match="NVT and NVE"):
        dynamics.md_keywords({**settings, "md_ensemble": "NPT_I"})


# --- phase 3: magnetism, DFT+U, defects, NEB, optics, transport, SOC, GW --------------


def test_magnetic_orderings(aims):
    doc = correlated.aims_magnetic.original(nial().as_dict(), SETTINGS)
    m = normalize("magnetism", doc)
    names = [c["name"] for c in m["configurations"]]
    assert names[:2] == ["Non-magnetic", "Ferromagnetic"] and len(names) > 2
    assert (
        aims.inputs["mag_fm"].keyword("spin") == "collinear"
        and "spin" not in aims.inputs["mag_nm"].keywords
    )
    with pytest.raises(ValueError, match="no magnetic"):
        correlated.aims_magnetic.original(aluminium().as_dict(), SETTINGS)


def test_dft_plus_u_species_lines(aims):
    aims.results["dft_u0"] = {
        "energy": -80.0,
        "bandgap": 0.5,
        "magnetization": {"total_mu_b": 0.0, "absolute_mu_b": 1.6},
    }
    aims.results["dft_plus_u"] = {
        "energy": -76.0,
        "bandgap": 3.0,
        "magnetization": {"total_mu_b": 0.0, "absolute_mu_b": 1.8},
    }
    h = normalize(
        "hubbard",
        correlated.aims_hubbard.original(
            nial().as_dict(), {**SETTINGS, "hubbard_u": 6.0, "hubbard_j": 1.0}
        ),
    )
    assert h["u_eff_ev"] == 5.0 and h["shells"] == [{"element": "Ni", "l": "d", "n": 3}]
    assert h["gap_change_ev"] == 2.5
    assert aims.inputs["dft_plus_u"].species_lines == {"Ni": ["plus_u 3 d 5"]}
    assert (
        "plus_u" in aims.inputs["dft_plus_u"].control(None)
        and not aims.inputs["dft_u0"].species_lines
    )
    assert (
        correlated.principal_number("Gd", 3) == 4
        and correlated.principal_number("Mo", 2) == 4
    )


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


def test_charged_defects(aims):
    aims.edges = {"bandgap": 2.0, "vbm": 0.0, "cbm": 2.0}
    out = normalize(
        "defects", defects.aims_defects.original(aluminium().as_dict(), DEFECTS)
    )
    vac = next(d for d in out["defects"] if d["label"] == "V_Al")
    assert [s["charge"] for s in vac["charge_states"]] == [0, -1, 1] and out[
        "supercell_atoms"
    ] == 32
    run = aims.inputs["defect_01_q+1"]
    assert run.keyword("charge") == "1" and run.keyword("relax_geometry").startswith(
        "bfgs"
    )
    assert (
        "output cube hartree_potential" in run.raw
        and run.keyword("spin") == "collinear"
    )
    assert any("FHI-aims" in n for n in out["notes"])


def test_vacancy_migration(aims):
    out = normalize(
        "migration", defects.aims_migration.original(aluminium().as_dict(), DEFECTS)
    )
    (path,) = out["paths"]
    assert 0.2 < path["barrier_ev"] < 1.5 and "FHI-aims" in out["method"]


def test_independent_particle_optics(aims):
    omega = np.linspace(0, 10, 501)
    eps2 = 5 * np.exp(-(((omega - 4) / 1.0) ** 2))
    eps1 = 1 + 4 * np.exp(-(((omega - 3) / 1.5) ** 2))
    table = "# omega Re Im\n" + "\n".join(
        f"{a:.4f} {b:.6f} {c:.6f}" for a, b, c in zip(omega, eps1, eps2)
    )
    aims.files["optics"] = {
        f"dielectric_function_{c}.out": table for c in ("x_x", "y_y", "z_z")
    }
    doc = response.aims_optics.original(
        aluminium().as_dict(), {**SETTINGS, "optics_max_energy": 10.0}
    )
    o = normalize("optics", doc)
    assert (
        max(o["imaginary"]) == pytest.approx(5.0, rel=1e-3) and "refractive_index" in o
    )
    assert aims.inputs["optics"].keyword("compute_dielectric") == "10 1000"
    assert aims.inputs["optics"].keyword("dielectric_broadening") == "lorentzian 0.1"


def test_transport_needs_boltztrap2(aims):
    try:
        import BoltzTraP2  # noqa: F401
    except ImportError:
        with pytest.raises(engine.ToolMissing, match="BoltzTraP2"):
            electronic.aims_transport.original(aluminium().as_dict(), SETTINGS)
        assert "transport" not in aims.inputs
    else:
        pytest.skip(
            "BoltzTraP2 is installed; the transport run needs real FHI-aims eigenvalues"
        )


def _band_tables(structure, shift_valence=0.0, shift_conduction=0.0):
    tables = []
    for ka, kb, n, _, _ in electronic.band_path(structure, 5.0):
        rows = []
        for i, t in enumerate(np.linspace(0, 1, n)):
            k = np.asarray(ka) + t * (np.asarray(kb) - np.asarray(ka))
            dk = float(np.linalg.norm(k))
            valence = [-6 - dk, -3 - dk, -2 - dk, -1 - dk + shift_valence]
            conduction = [0.5 + dk + shift_conduction, 2.0 + dk + shift_conduction]
            pairs = [f"2.0 {e:.5f}" for e in valence] + [
                f"0.0 {e:.5f}" for e in conduction
            ]
            rows.append(f"{i + 1} {k[0]:.6f} {k[1]:.6f} {k[2]:.6f} " + " ".join(pairs))
        tables.append("\n".join(rows))
    return tables


def test_spin_orbit_bands_with_scalar_relativistic_comparison(aims):
    si = silicon_primitive()
    soc = _band_tables(si, shift_valence=0.1)
    sr = _band_tables(si)
    files = {f"band1{i + 1:03d}.out": t for i, t in enumerate(soc)}
    files.update({f"band1{i + 1:03d}.out.no_soc": t for i, t in enumerate(sr)})
    aims.files["soc_bands"] = files
    doc = electronic.aims_soc_bands.original(si.as_dict(), SETTINGS)
    so = normalize("spin_orbit", doc)
    assert so["gap_change_ev"] == pytest.approx(-0.1, abs=1e-4)
    assert normalize("band_structure", doc)["band_gap"]["energy_ev"] == pytest.approx(
        so["bandgap_soc_ev"], abs=1e-3
    )
    inp = aims.inputs["soc_bands"]
    assert inp.keyword("include_spin_orbit") == "non_self_consistent"
    assert len([o for o in inp.outputs if o.startswith("band ")]) == len(soc)


def test_gw_quasiparticle_gap_from_band_files(aims):
    si = silicon_primitive()
    ks = _band_tables(si)
    qp = _band_tables(si, shift_valence=-0.2, shift_conduction=0.6)
    files = {f"band1{i + 1:03d}.out": t for i, t in enumerate(ks)}
    files.update({f"GW_band1{i + 1:03d}.out": t for i, t in enumerate(qp)})
    aims.files["gw"] = files
    gw = normalize(
        "gw",
        correlated.aims_gw.original(
            si.as_dict(), {**SETTINGS, "gw_frequency_points": 40}
        ),
    )
    assert gw["gap_correction_ev"] == pytest.approx(0.8, abs=1e-4)
    assert gw["vbm_shift_ev"] == pytest.approx(-0.2, abs=1e-4) and gw[
        "cbm_shift_ev"
    ] == pytest.approx(0.6, abs=1e-4)
    assert gw["qp_bands"]["bands_ev"] and gw["qp_bands"]["labels"][0]["distance"] == 0.0
    assert aims.inputs["gw"].keyword("qpe_calc") == "gw_expt"


# --- planning and workflow building ---------------------------------------------------


def aims_req(mid, properties, method="pbe", **params):
    return {
        "material_id": mid,
        "program_id": "aims",
        "properties": properties,
        "method_id": method,
        "profile_id": "custom" if params else "standard",
        "parameters": params,
    }


@pytest.mark.parametrize(
    "props,stages",
    [
        (
            [
                "dos",
                "pdos",
                "charge_density",
                "formation_energy",
                "surfaces",
                "thermal_expansion",
            ],
            ["relax", "dos", "charge", "energetics", "surface", "qha"],
        ),
        (
            ["dielectric", "polarization", "molecular_dynamics", "magnetism", "dft_u"],
            ["relax", "dielectric", "polarization", "md", "magnetic", "hubbard"],
        ),
        (
            [
                "point_defects",
                "migration_barrier",
                "optics",
                "transport",
                "spin_orbit_bands",
                "gw",
            ],
            ["relax", "defects", "migration", "optics", "transport", "soc_bands", "gw"],
        ),
    ],
)
def test_engine_properties_plan_and_build(
    auth_client, catalog, gateway, reference_cluster, props, stages
):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/plan/", aims_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    assert sorted(s["key"] for s in body["plan"]["stages"]) == sorted(stages)
    assert all(s["core_hours"] > 0 for s in body["plan"]["stages"])
    resp = submit(client, aims_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert sorted(j.name for j in flow.jobs) == sorted(stages)


def test_hybrid_and_dispersion_methods_reach_atomate2_and_engines(
    auth_client, catalog, gateway
):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    bad = client.post(
        "/api/v1/calculations/plan/",
        aims_req(mid, ["dielectric"], "hse06"),
        format="json",
    ).json()
    assert not bad["valid"]
    resp = submit(client, aims_req(mid, ["static", "dos"], "hse06"))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    static = next(j for j in flow.jobs if j.name == "static")
    params = static.function.__self__.input_set_generator.user_params
    assert params["xc"] == "hse06 0.11" and params["hse_unit"] == "bohr-1"
    dos = next(j for j in flow.jobs if j.name == "dos")
    assert dos.function_args[1]["xc"] == "hse06"
    resp = submit(client, aims_req(mid, ["static"], "pbe_mbd"))
    flow, _ = gateway.submissions[1]
    static = next(j for j in flow.jobs if j.name == "static")
    assert (
        "many_body_dispersion"
        in static.function.__self__.input_set_generator.user_params
    )
