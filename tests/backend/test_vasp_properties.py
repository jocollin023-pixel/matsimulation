"""VASP property engines (vasp/*.py) with VASP replaced.

* Ground states and relaxations: ASE's EMT potential stands in for VASP
  (:class:`FakeRunner`), as for the other engines, so the shared numerics (references,
  phonons, quasi-harmonic fits, defects, NEB) run for real. INCAR, POSCAR and KPOINTS
  are still rendered for every run (no POTCAR: the library is a cluster resource).
* Runs whose results come from files get prepared files: CHGCAR, LOCPOT and ELFCAR
  written with pymatgen, OUTCAR excerpts (Berry phase, GW quasiparticle table) in VASP's
  format. Readers of vasprun.xml (DOS, bands, dielectric function, Hessian, trajectory)
  are replaced by known data, so the analyses must recover known answers (Born charges,
  Raman selection, exciton binding, MAE easy axis).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.engines.workflow.adapters.vasp import (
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

SETTINGS = engine.vasp_settings(
    {
        "encut": 400,
        "kspacing": 0.5,
        "ediff": 1e-5,
        "ismear": 0,
        "sigma": 0.05,
        "ispin": 1,
        "ediffg": -0.01,
        "reference_box": 9.0,
        "slab_thickness": 6.0,
        "slab_vacuum": 10.0,
        "surface_miller": "1 1 1",
        "dos_kspacing": 0.3,
        "band_line_density": 5,
        "qha_points": 5,
        "phonon_min_length": 6.0,
    },
    {"GGA": "PE"},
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


class FakeRunner(engine.VaspRunner):
    """EMT in place of VASP for ground states and relaxations; prepared files for
    everything else."""

    def __init__(self):
        self.inputs: dict[str, engine.VaspInput] = {}
        self.files: dict[str, dict[str, Path | str]] = {}
        self.copies: dict[str, tuple] = {}
        self.results: dict[str, dict] = {}

    @staticmethod
    def _atoms(inp):
        from ase.calculators.emt import EMT
        from pymatgen.io.ase import AseAtomsAdaptor

        atoms = AseAtomsAdaptor.get_atoms(inp.structure)
        atoms.calc = EMT()
        return atoms

    @staticmethod
    def _render(inp):
        inp.incar_text()
        inp.poscar()
        inp.kpoints_text()

    def _result(self, inp, atoms, name) -> dict:
        from ase.stress import voigt_6_to_full_3x3_stress
        from pymatgen.io.ase import AseAtomsAdaptor

        result = {
            "energy": float(atoms.get_potential_energy()),
            "forces": atoms.get_forces().tolist(),
            "stress": voigt_6_to_full_3x3_stress(atoms.get_stress()).tolist(),
            "n_atoms": len(atoms),
            "efermi": 0.0,
            "bandgap": 0.0,
            "vbm": None,
            "cbm": None,
            "magnetization": None,
            "n_electrons": None,
            "nbands": None,
            "structure": AseAtomsAdaptor.get_structure(atoms).as_dict(),
            "dir_name": str(Path.cwd() / name),
        }
        if inp.incar.get("ISPIN") == 2:
            m = [float(x) for x in inp.incar.get("MAGMOM") or []]
            result["magnetization"] = {
                "total_mu_b": float(sum(m)),
                "absolute_mu_b": float(sum(abs(x) for x in m)),
                "site_moments_mu_b": m,
            }
        return {**result, **self.results.get(name, {})}

    def ground_state(self, inp, name):
        self.inputs[name] = inp
        self._render(inp)
        return self._result(inp, self._atoms(inp), name)

    def relax(self, inp, name):
        from ase.constraints import FixAtoms
        from ase.filters import FrechetCellFilter
        from ase.optimize import BFGS

        self.inputs[name] = inp
        self._render(inp)
        atoms = self._atoms(inp)
        if inp.fixed:
            atoms.set_constraint(FixAtoms(indices=inp.fixed))
        tol = abs(float(inp.incar["EDIFFG"]))
        history = []
        cell = inp.incar.get("ISIF") == 3
        opt = BFGS(FrechetCellFilter(atoms) if cell else atoms, logfile=None)
        opt.attach(
            lambda: history.append(
                {"energy": float(atoms.get_potential_energy()), "forces": None}
            )
        )
        opt.run(fmax=tol * 0.5, steps=500)
        result = self._result(inp, atoms, name)
        return result["structure"], result, history

    def vasp(self, inp, name, *, copy_from=None, files=()):
        self.inputs[name] = inp
        self.copies[name] = (copy_from, list(files))
        work = Path.cwd() / name
        inp.write(work, potcar=False)
        for target, source in self.files.get(name, {}).items():
            if isinstance(source, Path):
                shutil.copy(source, work / target)
            else:
                (work / target).write_text(source)
        return work


def file_result(fake: FakeRunner):
    def read(work, s):
        base = {
            "energy": -10.0,
            "bandgap": 1.0,
            "efermi": 0.5,
            "magnetization": None,
            "n_electrons": 8.0,
            "nbands": 12,
            "vbm": 0.0,
            "cbm": 1.0,
            "dir_name": str(work),
        }
        return {**base, **fake.results.get(Path(work).name, {})}

    return read


@pytest.fixture
def vasp(tmp_path, monkeypatch):
    fake = FakeRunner()
    monkeypatch.setattr(engine, "RUNNER", fake)
    for module in (electronic, response, dynamics, correlated):
        monkeypatch.setattr(module, "RUNNER", fake)
    for module in (electronic, response, correlated):
        monkeypatch.setattr(module, "read_result", file_result(fake))
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return fake


# --- inputs ---------------------------------------------------------------------------


def test_incar_poscar_kpoints_inputs(tmp_path):
    from pymatgen.core import Molecule

    relax = engine.make_input(aluminium(), SETTINGS, relax="cell", fixed=[0])
    assert (
        relax.incar["ISIF"] == 3
        and relax.incar["IBRION"] == 2
        and relax.incar["EDIFFG"] == -0.01
    )
    assert (
        relax.incar["KSPACING"] == 0.5
        and relax.incar["GGA"] == "PE"
        and relax.incar["ISPIN"] == 1
    )
    assert "F F F" in relax.poscar() and relax.kpoints_text() is None
    relax.write(tmp_path / "r", potcar=False)
    assert {"INCAR", "POSCAR"} <= {p.name for p in (tmp_path / "r").iterdir()}

    atom = engine.make_input(
        Molecule(["O"], [[0, 0, 0]]), SETTINGS, moments=[2.0], extra={"NUPDOWN": 2.0}
    )
    assert atom.structure.lattice.abc == pytest.approx((9.0, 9.1, 9.2))
    assert (
        atom.incar["ISYM"] == 0
        and atom.incar["ISPIN"] == 2
        and "KSPACING" not in atom.incar
    )
    assert "Gamma" in atom.kpoints_text()

    soc = engine.make_input(
        nial(), SETTINGS, ncl=True, moments=[[0, 0, 1.0], [0, 0, 0.0]]
    )
    assert (
        soc.ncl
        and soc.incar["LSORBIT"]
        and len(soc.incar["MAGMOM"]) == 6
        and "ISPIN" not in soc.incar
    )

    path = engine.line_kpoints(aluminium(), 5)
    line = engine.make_input(
        aluminium(), SETTINGS, kpoints=path, extra={"ICHARG": 11, "LORBIT": None}
    )
    assert (
        "KSPACING" not in line.incar
        and "LORBIT" not in line.incar
        and "Reciprocal" in line.kpoints_text()
    )

    scan = engine.vasp_settings({"encut": 520}, {"METAGGA": "R2SCAN"})
    inp = engine.make_input(aluminium(), scan)
    assert inp.incar["METAGGA"] == "R2SCAN" and "GGA" not in inp.incar
    hse = engine.vasp_settings({}, {"LHFCALC": True, "HFSCREEN": 0.2, "EVIL": 1})
    assert (
        engine.hybrid(hse) and "EVIL" not in engine.make_input(aluminium(), hse).incar
    )


def test_charged_cell_sets_nelect_from_potcar(tmp_path, monkeypatch):
    class Pot:
        def __init__(self, zval):
            self.ZVAL = zval

    monkeypatch.setattr(engine, "make_potcar", lambda s: [Pot(10.0), Pot(3.0)])
    inp = engine.make_input(nial(), SETTINGS, charge=1)
    inp.write(tmp_path, potcar=True)
    text = (tmp_path / "INCAR").read_text()
    assert "NELECT = 12.0" in text


def test_missing_vasp_and_potcars_are_named(monkeypatch):
    from atomate2 import SETTINGS as A2

    monkeypatch.setattr(A2, "VASP_CMD", "srun no_such_vasp_std")
    with pytest.raises(engine.ToolMissing, match="no_such_vasp_std"):
        engine.command()
    monkeypatch.setattr(A2, "VASP_NCL_CMD", "")
    with pytest.raises(engine.ToolMissing, match="vasp_ncl|VASP"):
        engine.command(ncl=True)
    from pymatgen.core import SETTINGS as PMG

    monkeypatch.setitem(PMG, "PMG_VASP_PSP_DIR", None)
    monkeypatch.delenv("PMG_VASP_PSP_DIR", raising=False)
    with pytest.raises(engine.ToolMissing, match="PMG_VASP_PSP_DIR"):
        engine.make_potcar(aluminium())


def test_species_groups_keep_site_order():
    from pymatgen.core import Lattice, Structure

    s = Structure(
        Lattice.cubic(4),
        ["Ni", "O", "Ni", "O"],
        [[0, 0, 0], [0.5, 0, 0], [0, 0.5, 0], [0.5, 0.5, 0]],
    )
    assert engine.species_groups(s) == ["Ni", "O", "Ni", "O"] and engine.species_counts(
        s
    ) == [1, 1, 1, 1]
    tags = correlated.hubbard_tags(s, {"Ni": 2}, 6.0, 1.0)
    assert (
        tags["LDAUL"] == [2, -1, 2, -1]
        and tags["LDAUU"] == [6.0, 0.0, 6.0, 0.0]
        and tags["LMAXMIX"] == 4
    )
    assert engine.default_moments(s)[0] == 5.0


# --- parsers --------------------------------------------------------------------------


def test_stress_sign_and_berry_phase_lines():
    # 10 kBar compressive
    stress = engine.physical_stress([[10.0, 0, 0], [0, 10.0, 0], [0, 0, 10.0]])
    assert (
        stress[0][0] < 0
        and pytest.approx(-stress[0][0]) == engine.KBAR_TO_EV_PER_A3 * 10
    )
    text = (
        " Total electronic dipole moment: p[elc]=(     0.10000     0.20000    -0.30000"
        " ) electrons Angst\n Ionic dipole moment: p[ion]=(     1.00000     0.00000    "
        " 2.00000 ) electrons Angst\n"
    )
    p_elec, p_ion = engine.read_berry(text)
    assert p_elec.tolist() == [0.1, 0.2, -0.3] and p_ion.tolist() == [1.0, 0.0, 2.0]
    with pytest.raises(RuntimeError, match="LCALCPOL"):
        engine.read_berry("nothing")


QP_TABLE = """
 QP shifts <psi_nk| G(iteration)W_0 |psi_nk>: iteration 1
 for sc-GW calculations column KS-energies equals QP-energies in previous step

 k-point   1 :       0.0000    0.0000    0.0000
  band No.  KS-energies  QP-energies   sigma(KS)   V_xc(KS)     V^pw_x(r,r')   Z            occupation Imag(sigma)

      1     -6.0000     -6.3000    -12.0000    -11.0000    -17.0000      0.7600      2.0000      0.4000
      2      1.0000      0.9000    -10.0000     -9.0000    -14.0000      0.7700      2.0000      0.1000
      3      1.0000      0.9000    -10.0000     -9.0000    -14.0000      0.7700      2.0000      0.1000
      4      1.0000      0.8000    -10.0000     -9.0000    -14.0000      0.7700      2.0000      0.1000
      5      3.5000      4.1000     -5.0000     -6.0000     -4.0000      0.7800      0.0000      0.1000
      6      4.0000      4.7000     -5.0000     -6.0000     -4.0000      0.7800      0.0000      0.1000

 k-point   2 :       0.5000    0.0000    0.0000
  band No.  KS-energies  QP-energies   sigma(KS)   V_xc(KS)     V^pw_x(r,r')   Z            occupation Imag(sigma)

      1     -5.0000     -5.3000    -12.0000    -11.0000    -17.0000      0.7600      2.0000      0.4000
      2      0.0000     -0.1000    -10.0000     -9.0000    -14.0000      0.7700      2.0000      0.1000
      3      0.0000     -0.1000    -10.0000     -9.0000    -14.0000      0.7700      2.0000      0.1000
      4      0.5000      0.3000    -10.0000     -9.0000    -14.0000      0.7700      2.0000      0.1000
      5      2.0000      2.6000     -5.0000     -6.0000     -4.0000      0.7800      0.0000      0.1000
      6      5.0000      5.7000     -5.0000     -6.0000     -4.0000      0.7800      0.0000      0.1000
"""


def test_gw_quasiparticle_table():
    rows = correlated.read_qp_table("garbage\n" + QP_TABLE)
    assert (
        len(rows) == 12
        and rows[0]["z"] == pytest.approx(0.76)
        and rows[4]["occupation"] == 0.0
    )
    summary = correlated.qp_summary(rows, 4)
    assert summary["ks_gap_ev"] == pytest.approx(1.0)  # VBM 1.0 at Γ, CBM 2.0 at X
    assert summary["qp_gap_ev"] == pytest.approx(1.8)
    assert summary["gap_correction_ev"] == pytest.approx(0.8)
    assert summary["vbm_shift_ev"] == pytest.approx(-0.2) and summary[
        "cbm_shift_ev"
    ] == pytest.approx(0.6)
    assert summary["qp_direct_gap_ev"] == pytest.approx(2.3)
    with pytest.raises(RuntimeError, match="quasiparticle table"):
        correlated.read_qp_table("no table")


def test_slab_vacuum_levels_with_dipole_step():
    z = np.array([0.40, 0.45, 0.50, 0.55, 0.60])  # slab in the middle of the cell
    bottom, top, gap = basic.slab_extent(z)
    assert (
        bottom == pytest.approx(0.40)
        and top == pytest.approx(0.60)
        and gap == pytest.approx(0.8)
    )
    grid = np.arange(200) / 200
    potential = np.where(
        (grid > 0.38) & (grid < 0.62), -10.0, np.where(grid >= 0.62, 5.0, 4.0)
    )
    potential[grid < 0.38] = 4.0
    upper, lower = basic.vacuum_levels(potential, z)
    assert upper == pytest.approx(5.0) and lower == pytest.approx(4.0)
    wrapped = basic.slab_extent(np.array([0.9, 0.95, 0.02, 0.05]))
    assert wrapped[0] == pytest.approx(0.9) and wrapped[1] == pytest.approx(1.05)


def test_raman_tensor_invariants():
    activity, depol = response.raman_tensor_activity(np.eye(3) * 2.0)
    assert activity == pytest.approx(45 * 4.0) and depol == pytest.approx(0.0)
    off = np.zeros((3, 3))
    off[0, 1] = off[1, 0] = 1.0
    activity, depol = response.raman_tensor_activity(off)
    assert activity == pytest.approx(21.0) and depol == pytest.approx(0.75)


# --- energetics, surfaces, thermodynamics ---------------------------------------------


def test_formation_and_cohesive_energy(vasp):
    doc = basic.vasp_energetics.original(aluminium().as_dict(), SETTINGS)
    e = normalize("energetics", doc)
    assert e["formation_energy_ev_per_atom"] == pytest.approx(0.0, abs=1e-2)
    assert e["cohesive_energy_ev_per_atom"] > 2.0
    atom = vasp.inputs["atom_Al"]
    assert (
        atom.incar["ISPIN"] == 2
        and atom.incar["NUPDOWN"] == 1.0
        and atom.incar["ISYM"] == 0
    )
    assert vasp.inputs["ref_Al"].incar["ISIF"] == 3


def test_surface_energy_and_work_function(vasp, monkeypatch):
    def potential(work, axis=2):
        slab = vasp.inputs["surf_workfunction"].structure
        bottom, top, _ = basic.slab_extent(slab.frac_coords[:, 2])
        grid = np.arange(300) / 300
        inside = ((grid >= bottom - 0.02) & (grid <= top + 0.02)) | (
            (grid + 1 >= bottom - 0.02) & (grid + 1 <= top + 0.02)
        )
        return np.where(inside, -8.0, 4.5)

    monkeypatch.setattr(basic, "read_planar_potential", potential)
    doc = basic.vasp_surface.original(aluminium().as_dict(), SETTINGS)
    surf = normalize("surface", doc)
    assert 0.2 < surf["surface_energy_j_per_m2"] < 2.0 and surf["symmetric"]
    assert surf["work_function_ev"] == pytest.approx(4.5) and surf[
        "work_function_lower_ev"
    ] == pytest.approx(4.5)
    assert vasp.inputs["surf_workfunction"].incar["LVHAR"] is True
    # symmetric slab: no dipole
    assert "LDIPOL" not in vasp.inputs["surf_workfunction"].incar


def test_dipole_tags_center_on_the_slab():
    tags = basic.dipole_tags(nial(0.1))
    assert tags["LDIPOL"] and tags["IDIPOL"] == 3 and 0.0 <= tags["DIPOL"][2] < 1.0


def test_quasi_harmonic_thermal_expansion(vasp):
    doc = basic.vasp_qha.original(aluminium().as_dict(), SETTINGS)
    thermal = normalize("thermal", doc)
    assert thermal["temperature_k"] and doc["program"] == "vasp"
    assert any(name.startswith("qha_v1_ph") for name in vasp.inputs)


def test_thermal_conductivity_needs_phono3py(vasp):
    try:
        import phono3py  # noqa: F401
    except ImportError:
        with pytest.raises(engine.ToolMissing, match="phono3py"):
            basic.vasp_thermal_conductivity.original(aluminium().as_dict(), SETTINGS)
    else:
        pytest.skip(
            "phono3py is installed; the BTE with EMT forces is covered by the LAMMPS"
            " tests"
        )


# --- electronic structure -------------------------------------------------------------


def test_projected_dos_through_the_platform_normalizer(vasp, monkeypatch):
    from pymatgen.electronic_structure.core import Orbital, Spin
    from pymatgen.electronic_structure.dos import CompleteDos, Dos

    s = nial()
    energies = np.linspace(-10, 5, 301)
    total = Dos(0.5, energies, {Spin.up: np.exp(-(energies**2))})
    pdos = {
        site: {
            Orbital.s: {Spin.up: 0.3 * np.exp(-(energies**2))},
            Orbital.dxy: {Spin.up: 0.7 * np.exp(-(energies**2))},
        }
        for site in s
    }
    monkeypatch.setattr(
        electronic,
        "read_complete_dos",
        lambda work: CompleteDos(s, total, pdos).as_dict(),
    )
    doc = electronic.vasp_pdos.original(s.as_dict(), SETTINGS)
    d = normalize("dos", doc)
    assert set(d["elements"]) == {"Ni", "Al"} and {"s", "d"} <= set(d["orbitals"])
    inp = vasp.inputs["pdos"]
    assert (
        inp.incar["LORBIT"] == 11
        and inp.incar["KSPACING"] == 0.3
        and inp.incar["NEDOS"] == 3001
    )
    assert doc["charges"] is None or doc["charges"]["sites"]


def _volumetric(s, values: np.ndarray, cls, path: Path, diff=None) -> Path:
    from pymatgen.io.vasp.inputs import Poscar

    data = {"total": values}
    if diff is not None:
        data["diff"] = diff
    cls(Poscar(s), data).write_file(str(path))
    return path


def test_charge_density_fields_from_chgcar_locpot_elfcar(vasp, tmp_path):
    from pymatgen.io.vasp.outputs import Chgcar, Elfcar, Locpot

    s = aluminium()
    grid = np.ones((6, 6, 6))
    files = tmp_path / "fields"
    files.mkdir()
    vasp.files["charge"] = {
        "CHGCAR": _volumetric(
            s,
            grid * 0.05 * s.volume,
            Chgcar,
            files / "CHGCAR",
            diff=grid * 0.01 * s.volume,
        ),
        "LOCPOT": _volumetric(s, grid * -3.0, Locpot, files / "LOCPOT"),
        "ELFCAR": _volumetric(s, grid * 0.4, Elfcar, files / "ELFCAR"),
    }
    doc = electronic.vasp_charge.original(s.as_dict(), {**SETTINGS, "ispin": 2})
    fields = normalize("charge_density", doc)["fields"]
    assert set(fields) == {"density", "spin_density", "hartree_potential", "elf"}
    assert fields["density"]["max"] == pytest.approx(0.05, rel=1e-3)
    assert fields["spin_density"]["max"] == pytest.approx(0.01, rel=1e-3)
    assert fields["hartree_potential"]["min"] == pytest.approx(-3.0) and fields["elf"][
        "max"
    ] == pytest.approx(0.4)
    inp = vasp.inputs["charge"]
    assert inp.incar["LVHAR"] and inp.incar["LELF"] and inp.incar["LCHARG"]


def test_transport_needs_boltztrap2(vasp):
    try:
        import BoltzTraP2  # noqa: F401
    except ImportError:
        with pytest.raises(engine.ToolMissing, match="BoltzTraP2"):
            electronic.vasp_transport.original(aluminium().as_dict(), SETTINGS)
        assert "transport" not in vasp.inputs
    else:
        pytest.skip(
            "BoltzTraP2 is installed; the transport run needs real VASP eigenvalues"
        )


def test_spin_orbit_bands_share_the_scalar_relativistic_density(vasp, monkeypatch):
    gaps = {"sr_bands": 1.2, "soc_bands": 0.9}
    monkeypatch.setattr(
        electronic,
        "read_bands",
        lambda work, efermi: ({"bands": Path(work).name}, gaps[Path(work).name]),
    )
    doc = electronic.vasp_soc_bands.original(nial().as_dict(), SETTINGS)
    soc = normalize("spin_orbit", doc)
    assert soc["bandgap_soc_ev"] == 0.9 and soc["gap_change_ev"] == pytest.approx(-0.3)
    inp = vasp.inputs["soc_bands"]
    assert (
        inp.ncl
        and inp.incar["ICHARG"] == 11
        and inp.incar["NBANDS"] == 24
        and inp.incar["LSORBIT"]
    )
    assert (
        vasp.copies["soc_bands"][1] == ["CHGCAR"]
        and Path(vasp.copies["soc_bands"][0]).name == "soc_scf"
    )
    assert vasp.inputs["soc_scf"].incar["ISPIN"] == 1


# --- response -------------------------------------------------------------------------


def _emt_force_constants(s, delta=0.005) -> np.ndarray:
    from ase.calculators.emt import EMT
    from pymatgen.io.ase import AseAtomsAdaptor

    atoms = AseAtomsAdaptor.get_atoms(s)
    atoms.calc = EMT()
    n = len(atoms)
    phi = np.zeros((3 * n, 3 * n))
    for k in range(n):
        for b in range(3):
            forces = {}
            for sign in (1, -1):
                moved = atoms.copy()
                moved.calc = EMT()
                moved.positions[k, b] += sign * delta
                forces[sign] = moved.get_forces()
            phi[3 * k + b] = -(forces[1] - forces[-1]).reshape(-1) / (2 * delta)
    return (phi + phi.T) / 2


def test_infrared_and_raman_from_linear_response(vasp, monkeypatch):
    from backend.engines.workflow.adapters.analysis.structures import primitive

    prim = primitive(nial().as_dict())
    masses = np.repeat(np.sqrt([site.specie.atomic_mass for site in prim]), 3)
    hessian = -_emt_force_constants(prim) / np.outer(masses, masses)
    born = np.array([2.0 * np.eye(3), -2.0 * np.eye(3)])
    monkeypatch.setattr(
        response,
        "read_dfpt",
        lambda work, n: {
            "hessian": hessian,
            "eps_inf": 5.0 * np.eye(3),
            "eps_ion": None,
            "born": born,
        },
    )

    def epsilon(work):  # ε∞ depends on the x displacement of atom 0
        cell = vasp.inputs[Path(work).name].structure
        ux = float(cell.cart_coords[0][0] - prim.cart_coords[0][0])
        eps = 5.0 * np.eye(3)
        eps[0, 1] = eps[1, 0] = 40.0 * ux
        return eps

    monkeypatch.setattr(response, "read_epsilon", epsilon)
    doc = response.vasp_dfpt.original(nial().as_dict(), SETTINGS)
    spectra = normalize("vibrational_spectra", doc)
    modes = spectra["modes"]
    assert len(modes) == 6 and sum(m["acoustic"] for m in modes) == 3
    assert sum(1 for m in modes if m.get("ir_active")) == 3
    raman = [m for m in modes if (m.get("raman_activity") or 0) > 1e-8]
    assert raman and all(m["depolarization"] == pytest.approx(0.75) for m in raman)
    assert spectra["raman"] and spectra["raman_units"] == "Å⁴/amu"
    dielectric = normalize("dielectric", doc)
    assert (
        dielectric["born_charges"][0][0][0] == pytest.approx(2.0)
        and dielectric["epsilon_poly"] > 5.0
    )
    inp = vasp.inputs["dfpt"]
    assert (
        inp.incar["IBRION"] == 8 and inp.incar["LEPSILON"] and inp.incar["ISPIN"] == 1
    )
    # ± for the three optical modes
    assert sum(1 for name in vasp.inputs if name.startswith("raman_")) == 6


def test_linear_response_refuses_hybrids_and_metals(vasp):
    hse = engine.vasp_settings({}, {"LHFCALC": True, "HFSCREEN": 0.2})
    with pytest.raises(ValueError, match="LDA and GGA"):
        response.vasp_dfpt.original(nial().as_dict(), hse)
    vasp.results["dfpt"] = {"bandgap": 0.0}
    with pytest.raises(Exception, match="insulator|gap|metal"):
        response.vasp_dfpt.original(nial().as_dict(), SETTINGS)


def test_berry_phase_polarization(vasp):
    vasp.files["berry"] = {
        "OUTCAR": (
            " p[elc]=( 0.0 0.0 -0.5 ) electrons Angst\n p[ion]=( 0.0 0.0 0.8 )"
            " electrons Angst\n"
        )
    }
    s = nial(0.05)
    doc = response.vasp_polarization.original(s.as_dict(), SETTINGS)
    pol = normalize("dielectric", doc)
    c = s.lattice.c
    expected = (0.3 / c - round(0.3 / c)) * c / s.volume * response.EA2_TO_C_M2
    assert pol["polarization_c_per_m2"][2] == pytest.approx(expected, abs=1e-5)
    assert vasp.inputs["berry"].incar["LCALCPOL"]


# --- dynamics -------------------------------------------------------------------------


def _trajectory(sc, n_frames=60, dt=1.0):
    rng = np.random.default_rng(0)
    base = np.asarray(sc.cart_coords)
    frames = np.asarray(
        [base + rng.normal(0, 0.05, base.shape) for _ in range(n_frames)]
    )
    cells = np.asarray([sc.lattice.matrix] * n_frames)
    t = np.arange(1, n_frames + 1) * dt
    energies = {
        "step": np.arange(1, n_frames + 1),
        "time_fs": t,
        "temperature_k": 300 + rng.normal(0, 5, n_frames),
        "potential_ev": -50 + rng.normal(0, 0.01, n_frames),
        "kinetic_ev": np.full(n_frames, 1.0),
        "conserved_ev": np.full(n_frames, -49.0),
    }
    return [site.specie.symbol for site in sc], frames, cells, energies


def test_molecular_dynamics_tags_and_analysis(vasp, monkeypatch):
    monkeypatch.setattr(
        dynamics, "read_md", lambda work: _trajectory(vasp.inputs["md"].structure)
    )
    settings = {**SETTINGS, "md_steps": 60, "md_min_length": 6.0}
    doc = dynamics.vasp_md.original(aluminium().as_dict(), settings)
    md = normalize("md", doc)
    assert md["ensemble"] == "NVT" and md["averages"]["temperature_k"] == pytest.approx(
        300, abs=5
    )
    assert "Nosé-Hoover" in md["method"] and md["rdf"]
    inp = vasp.inputs["md"]
    assert (
        inp.incar["IBRION"] == 0
        and inp.incar["MDALGO"] == 2
        and inp.incar["SMASS"] == 0
    )
    assert (
        inp.incar["NSW"] == 60 and inp.incar["ISYM"] == 0 and inp.incar["TEBEG"] == 300
    )

    npt = dynamics.md_tags(
        nial(), {**settings, "md_ensemble": "NPT_I", "md_pressure": 2.0}
    )
    assert (
        npt["MDALGO"] == 3
        and npt["ISIF"] == 3
        and npt["PSTRESS"] == 20.0
        and len(npt["LANGEVIN_GAMMA"]) == 2
    )
    assert npt["ENCUT"] == pytest.approx(520)
    assert (
        dynamics.md_tags(nial(), {**settings, "md_ensemble": "NVE"})["ANDERSEN_PROB"]
        == 0.0
    )
    with pytest.raises(ValueError, match="NVT, NPT_I and NVE"):
        dynamics.md_tags(nial(), {**settings, "md_ensemble": "NPH"})


# --- magnetism, DFT+U, GW, BSE --------------------------------------------------------


def test_magnetic_orderings(vasp):
    doc = correlated.vasp_magnetic.original(nial().as_dict(), SETTINGS)
    mag = normalize("magnetism", doc)
    names = [c["name"] for c in mag["configurations"]]
    assert names[:2] == ["Non-magnetic", "Ferromagnetic"] and len(names) > 2
    assert vasp.inputs["mag_fm"].incar["MAGMOM"][0] == engine.MAGNETIC_START
    assert vasp.inputs["mag_nm"].incar["ISPIN"] == 1
    with pytest.raises(ValueError, match="no magnetic elements"):
        correlated.vasp_magnetic.original(aluminium().as_dict(), SETTINGS)


def test_magnetic_anisotropy_force_theorem(vasp, monkeypatch):
    vasp.results["mae_collinear"] = {
        "magnetization": {
            "total_mu_b": 0.6,
            "absolute_mu_b": 0.6,
            "site_moments_mu_b": [0.6, 0.0],
        }
    }

    def read(work, s):
        name = Path(work).name
        if name == "mae_collinear":
            return file_result(vasp)(work, s)
        saxis = np.asarray(vasp.inputs[name].incar["SAXIS"])
        return {"energy": -10.0 + 1e-3 * saxis[2] ** 2, "magnetization": None}

    monkeypatch.setattr(correlated, "read_result", read)
    doc = correlated.vasp_magnetic_anisotropy.original(nial().as_dict(), SETTINGS)
    mae = normalize("magnetism", doc)["anisotropy"]
    assert mae["easy_axis"] == "[100]" and mae["hard_axis"] == "[001]"
    assert mae["mae_mev_per_magnetic_atom"] == pytest.approx(1.0)
    inp = vasp.inputs["mae_001"]
    assert (
        inp.ncl
        and inp.incar["ICHARG"] == 11
        and inp.incar["MAGMOM"][:3] == [0.0, 0.0, 0.6]
    )
    assert inp.incar["NBANDS"] == 24 and vasp.copies["mae_001"][1] == ["CHGCAR"]
    assert (
        vasp.inputs["mae_collinear"].incar["LCHARG"]
        and vasp.inputs["mae_collinear"].incar["LMAXMIX"] == 4
    )


def test_dft_plus_u(vasp):
    doc = correlated.vasp_hubbard.original(nial().as_dict(), SETTINGS)
    hub = normalize("hubbard", doc)
    assert hub["u_eff_ev"] == 4.0 and hub["shells"] == [{"element": "Ni", "l": "d"}]
    tags = vasp.inputs["dft_plus_u"].incar
    assert (
        tags["LDAU"]
        and tags["LDAUTYPE"] == 2
        and tags["LDAUL"] == [2, -1]
        and tags["LDAUU"] == [4.0, 0.0]
    )
    assert "LDAU" not in vasp.inputs["dft_u0"].incar


def test_gw_three_steps_and_quasiparticle_gap(vasp):
    vasp.files["gw_evgw0"] = {"OUTCAR": QP_TABLE}
    doc = correlated.vasp_gw.original(nial().as_dict(), SETTINGS)
    gw = normalize("gw", doc)
    assert (
        gw["qp_gap_ev"] == pytest.approx(1.8)
        and gw["nband"] == 16
        and len(gw["quasiparticles"]) == 12
    )
    assert (
        vasp.inputs["gw_exact"].incar["ALGO"] == "Exact"
        and vasp.inputs["gw_exact"].incar["LOPTICS"]
    )
    gw_inp = vasp.inputs["gw_evgw0"].incar
    assert (
        gw_inp["ALGO"] == "EVGW0"
        and gw_inp["NELMGW"] == 1
        and gw_inp["NBANDS"] == 16
        and gw_inp["NOMEGA"] == 50
    )
    assert vasp.copies["gw_evgw0"][1] == correlated.GW_COPY and vasp.copies["gw_exact"][
        1
    ] == ["WAVECAR"]


def test_bse_exciton_binding(vasp, monkeypatch):
    vasp.files["gw_evgw0"] = {"OUTCAR": QP_TABLE}
    energy = np.linspace(0.0, 10.0, 1001)

    def lorentz(center):
        return 1.0 + 1j * 0.1 / ((energy - center) ** 2 + 0.01)

    monkeypatch.setattr(
        correlated,
        "read_dielectric",
        lambda work: (energy, lorentz(3.0 if Path(work).name == "bse" else 3.2)),
    )
    doc = correlated.vasp_bse.original(nial().as_dict(), SETTINGS)
    exc = normalize("excitons", doc)
    assert exc["first_peak_ev"] == pytest.approx(3.0, abs=0.02) and exc[
        "scissor_ev"
    ] == pytest.approx(0.8)
    assert exc["qp_rpa_first_peak_ev"] == pytest.approx(4.0, abs=0.02)
    assert exc["exciton_binding_ev"] == pytest.approx(1.0, abs=0.03)
    bse = vasp.inputs["bse"].incar
    assert (
        bse["ALGO"] == "BSE"
        and bse["ANTIRES"] == 0
        and bse["NBANDSO"] == 4
        and bse["NBANDSV"] == 8
    )
    assert (
        vasp.inputs["gw_evgw0"].incar["LWAVE"] is True
        and vasp.copies["bse"][1] == correlated.BSE_COPY
    )


# --- defects --------------------------------------------------------------------------


def test_point_defects_in_a_metal(vasp):
    settings = {
        **SETTINGS,
        "defect_min_length": 7.0,
        "defect_max_interstitials": 0,
        "defect_charges": 1,
    }
    doc = defects.vasp_defects.original(aluminium().as_dict(), settings)
    data = normalize("defects", doc)
    vacancy = next(d for d in data["defects"] if d["type"] == "vacancy")
    assert vacancy["formation_energy_ev"] > 0
    host = vasp.inputs["defect_host"]
    assert (
        host.incar["LVHAR"] and host.incar["ISPIN"] == 2 and len(host.structure) == 32
    )
    assert any("NELECT" in n for n in data["notes"])


def test_vacancy_migration(vasp):
    settings = {**SETTINGS, "defect_min_length": 7.0, "neb_images": 3, "neb_fmax": 0.2}
    doc = defects.vasp_migration.original(aluminium().as_dict(), settings)
    paths = normalize("migration", doc)["paths"]
    assert paths and paths[0]["barrier_ev"] > 0


# --- planning and workflow building ---------------------------------------------------


def vasp_req(mid, properties, method="pbe", **params):
    return {
        "material_id": mid,
        "program_id": "vasp",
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
                "pdos",
                "charge_density",
                "formation_energy",
                "surfaces",
                "thermal_expansion",
                "thermal_conductivity",
            ],
            [
                "relax",
                "pdos",
                "charge",
                "energetics",
                "surface",
                "qha",
                "thermal_conductivity",
            ],
        ),
        (
            [
                "raman_ir",
                "molecular_dynamics",
                "magnetism",
                "magnetic_anisotropy",
                "dft_u",
            ],
            ["relax", "dfpt", "md", "magnetic", "magnetic_anisotropy", "hubbard"],
        ),
        (
            [
                "point_defects",
                "migration_barrier",
                "transport",
                "spin_orbit_bands",
                "polarization",
                "gw",
                "bse",
            ],
            [
                "relax",
                "defects",
                "migration",
                "transport",
                "soc_bands",
                "polarization",
                "gw",
                "bse",
            ],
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
        "/api/v1/calculations/plan/", vasp_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    assert sorted(s["key"] for s in body["plan"]["stages"]) == sorted(stages)
    assert all(s["core_hours"] > 0 for s in body["plan"]["stages"])
    resp = submit(client, vasp_req(mid, props))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert sorted(j.name for j in flow.jobs) == sorted(stages)


def test_methods_reach_the_engines_and_linear_response_is_gga_only(
    auth_client, catalog, gateway
):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    for method in ("hse06", "r2scan"):
        bad = client.post(
            "/api/v1/calculations/plan/",
            vasp_req(mid, ["raman_ir"], method),
            format="json",
        ).json()
        assert not bad["valid"], method
    resp = submit(client, vasp_req(mid, ["static", "gw"], "hse06"))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    gw = next(j for j in flow.jobs if j.name == "gw")
    settings = gw.function_args[1]
    assert settings["incar"]["LHFCALC"] is True and settings["incar"]["ALGO"] == "All"
    resp = submit(client, vasp_req(mid, ["pdos"], "r2scan"))
    flow, _ = gateway.submissions[1]
    pdos = next(j for j in flow.jobs if j.name == "pdos")
    assert (
        pdos.function_args[1]["incar"]["METAGGA"] == "R2SCAN"
        and "GGA" in pdos.function_args[1]["drop"]
    )
