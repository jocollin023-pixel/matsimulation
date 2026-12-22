"""Quantum ESPRESSO property engines (qe/engine.py, mechanics.py, energetics.py) with
pw.x replaced.

ASE's EMT potential stands in for pw.x (as in test_qe_adapter.py): it gives physically
sensible energies, forces and stresses for Cu, Au, Al, Ni, ... so the engines' numerics
(fits, stress-strain, references) are tested for real. The pw.x input files are still
written with the real pseudopotential lookup.
"""

import re

import numpy as np
import pytest

from backend.engines.workflow.adapters.analysis.mechanics import pressure_gpa
from backend.engines.workflow.adapters.qe import (
    energetics,
    engine,
    inputs,
    mechanics,
    pw_runner,
)
from backend.engines.workflow.results.geometry import analyze
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .helpers import submit, upload
from .test_qe_adapter import copper, qe_req

SETTINGS = inputs.qe_settings(
    {
        "ecutwfc": 40,
        "kspacing": 0.5,
        "relax_fmax": 0.02,
        "relax_steps": 200,
        "eos_points": 7,
        "eos_strain": 0.06,
        "elastic_strain": 0.01,
        "reference_box": 9.0,
    },
    {"pseudo_family": "SSSP_efficiency"},
)


@pytest.fixture
def pw(tmp_path, monkeypatch):
    """EMT in place of pw.x, pseudopotentials for Cu and Au, the job running in
    tmp_path."""
    from ase.calculators.emt import EMT

    lib = tmp_path / "pseudo" / "SSSP_efficiency"
    lib.mkdir(parents=True)
    for name in ("Cu_pbe_v1.2.uspp.F.UPF", "Au_ONCV_PBE-1.0.upf"):
        (lib / name).write_text("fake")
    monkeypatch.setenv(inputs.PSEUDO_ENV, str(tmp_path / "pseudo"))
    monkeypatch.setattr(pw_runner, "calculator", lambda input_path, log_path: EMT())
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def cu3au():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(3.75),
        ["Au", "Cu", "Cu", "Cu"],
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


# --- structure analysis (any program) -------------------------------------------------


def test_structure_analysis_of_silicon():
    a = analyze(st.silicon().as_dict())
    assert a["spacegroup"]["number"] == 227 and a["lattice"]["alpha"] == 90.0
    (bond,) = a["bonds"]
    assert (
        bond["pair"] == "Si–Si"
        and bond["min"] == pytest.approx(2.35, abs=0.02)
        and bond["count"] == 16
    )
    assert (
        a["coordination"][0]["cn"] == 4 and a["coordination"][0]["neighbors"] == "4 Si"
    )
    assert a["angles"][0]["values"] == [109.5]
    assert len(a["sites"]) == 8 and len(a["sites"][0]["frac"]) == 3


def test_structure_analysis_result_of_a_task():
    doc = {"output": {"structure": st.rocksalt().as_dict()}}
    out = normalize("structure_analysis", doc)
    assert {b["pair"] for b in out["bonds"]} == {"Cl–Na"}
    assert {c["cn"] for c in out["coordination"]} == {6}


# --- engine ---------------------------------------------------------------------------


def test_single_point_writes_pw_input_and_reads_magnetization(pw):
    result = engine.single_point(engine.atoms_of(copper().as_dict()), SETTINGS, "probe")
    assert (
        (pw / "pw_probe.in").exists()
        and result["energy"] is not None
        and len(result["stress"]) == 3
    )
    (pw / "pw_spin.out").write_text(
        "     total magnetization       =     2.10 Bohr mag/cell\n"
        "     absolute magnetization    =     2.30 Bohr mag/cell\n"
        "     atom    1 (R=0.200)  charge= 7.1234  magn= 2.0500  constr=  0.0000\n"
    )
    assert engine.magnetization(pw / "pw_spin.out") == {
        "total_mu_b": 2.1,
        "absolute_mu_b": 2.3,
        "site_moments_mu_b": [2.05],
    }


def test_spin_polarized_runs_start_magnetic(pw):
    atoms = engine.atoms_of(copper().as_dict())
    engine.pw_calculator(atoms, {**SETTINGS, "spin_polarized": True}, "spin")
    text = (pw / "pw_spin.in").read_text()
    assert (
        "nspin" in text
        and "starting_magnetization(1)" in text
        and "= 0.0\n" not in text.split("nspin")[0][-40:]
    )


# --- mechanics ------------------------------------------------------------------------


def test_equation_of_state(pw):
    doc = mechanics.qe_eos.original(copper().as_dict(), SETTINGS)
    out = normalize("eos", doc)
    fit = out["datasets"]["relax"]["fits"]["birch_murnaghan"]
    assert 80 < fit["b0_gpa"] < 250 and len(out["datasets"]["relax"]["volume"]) == 7
    p = out["pressure"]["pressure_gpa"]
    assert p[0] > 0 > p[-1]  # compressed cells push outwards
    assert (
        abs(out["equilibrium"]["pressure_gpa"]) < 2
        and out["equilibrium"]["lattice"]["a"] > 3.5
    )


def test_elastic_constants(pw):
    relaxed, _, _ = engine.relax(
        engine.atoms_of(copper().as_dict()), SETTINGS, "pre", cell=True, fmax=0.001
    )
    doc = mechanics.qe_elastic.original(engine.structure_of(relaxed), SETTINGS)
    out = normalize("elastic", doc)
    c = np.asarray(out["voigt_gpa"])
    assert c[0, 0] > c[0, 1] > 0 and c[3, 3] > 0
    assert c[0, 0] == pytest.approx(c[1, 1], rel=0.02) and abs(c[0, 3]) < 2
    assert (
        out["mechanical_stability"]["stable"]
        and 0.2 < out["derived"]["homogeneous_poisson"] < 0.45
    )
    assert out["derived"]["k_vrh"] == pytest.approx(
        (c[0, 0] + 2 * c[0, 1]) / 3, rel=0.02
    )


# --- energetics -----------------------------------------------------------------------


def test_formation_and_cohesive_energy(pw):
    single = engine.single_point(
        engine.atoms_of(cu3au().as_dict()), SETTINGS, "material"
    )
    stress_kbar = (np.asarray(single["stress"]) * 1602.1766208).tolist()
    doc = energetics.qe_energetics.original(
        cu3au().as_dict(), single["energy"], stress_kbar, SETTINGS
    )
    out = normalize("energetics", doc)
    assert out["formula"] == "Cu3Au" and out["cohesive_energy_ev_per_atom"] > 0
    assert (
        out["formation_energy_ev_per_atom"] is not None
        and abs(out["formation_energy_ev_per_atom"]) < 0.5
    )
    assert {r["element"] for r in out["references"]} == {"Au", "Cu"}
    assert all(r["reference"] == "fcc crystal" for r in out["references"])
    assert out["pressure_gpa"] == pytest.approx(
        pressure_gpa(single["stress"]), rel=1e-6
    )


def test_formation_energy_of_an_element_is_zero(pw):
    relaxed, result, _ = engine.relax(
        engine.atoms_of(copper().as_dict()), SETTINGS, "pre", cell=True, fmax=0.001
    )
    doc = energetics.qe_energetics.original(
        engine.structure_of(relaxed), result["energy"], None, SETTINGS
    )
    assert normalize("energetics", doc)[
        "formation_energy_ev_per_atom"
    ] == pytest.approx(0.0, abs=0.01)


# --- catalog, plan and flow -----------------------------------------------------------


def test_new_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.post(
        "/api/v1/calculations/plan/",
        qe_req(mid, ["eos", "elastic", "formation_energy"]),
        format="json",
    ).json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == [
        "relax",
        "static",
        "eos",
        "elastic",
        "energetics",
    ]
    resp = submit(client, qe_req(mid, ["eos", "elastic", "formation_energy"]))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == [
        "relax",
        "eos",
        "elastic",
        "static",
        "energetics",
    ]


# --- phase 2: band analysis (any program) ---------------------------------------------


def _parabolic_bands(m_hole=0.5, m_electron=0.25, gap=1.0):
    """Si band structure with one parabolic valence and conduction band around Γ."""
    from pymatgen.core import Structure

    from backend.engines.workflow.adapters.qe import outputs

    structure = st.silicon().as_dict()
    kpts, labels = outputs.kpath(structure, 40)
    recip = Structure.from_dict(structure).lattice.reciprocal_lattice.matrix
    k2 = np.array([np.linalg.norm(np.asarray(k) @ recip) ** 2 for k in kpts])
    vb = -3.80998 * k2 / m_hole
    cb = gap + 3.80998 * k2 / m_electron
    eigen = np.array([np.stack([vb - 5, vb, cb, cb + 5], axis=1)])
    return outputs.band_structure(structure, kpts, labels, eigen, 0.5)


def test_band_analysis_finds_edges_and_masses():
    doc = {"qe_objects": {"bandstructure": _parabolic_bands()}}
    out = normalize("band_analysis", doc)
    assert out["band_gap_ev"] == pytest.approx(1.0, abs=1e-3) and out["direct"]
    assert (
        out["vbm"]["label"] == "Γ"
        and out["cbm"]["label"] == "Γ"
        and out["direct_gap_ev"] == pytest.approx(1.0)
    )
    electrons = [m["mass"] for m in out["effective_masses"]["electron"]]
    holes = [m["mass"] for m in out["effective_masses"]["hole"]]
    assert electrons and all(m == pytest.approx(0.25, rel=0.02) for m in electrons)
    assert holes and all(m == pytest.approx(0.5, rel=0.02) for m in holes)
    assert out["dispersion"]["valence_band_width_ev"] > 0


def test_dos_reports_states_at_the_fermi_level():
    from backend.engines.workflow.adapters.qe import outputs

    eigen = np.array([[[-1.0, 0.0, 1.0]] * 4])
    doc = {
        "qe_objects": {
            "dos": outputs.density_of_states(eigen, [1, 1, 1, 1], 0.0, sigma=0.1)
        }
    }
    assert normalize("dos", doc)["at_fermi"]["total"] > 0


# --- phase 2: projwfc.x, pp.x ---------------------------------------------------------

LOWDIN_LOG = """
 Lowdin Charges:

     Atom #   1: total charge =   3.6000, s =  1.2000, p =  2.4000,
     Atom #   2: total charge =   4.2000, s =  1.4000, p =  2.8000,
     Spilling Parameter:   0.0080

     JOB DONE.
"""


def _upf(path, z=4.0):
    r = np.linspace(0.0, 8.0, 200)
    rho = 4 * np.pi * r**2 * np.exp(-r)  # integrates to 8π ≈ a few electrons
    path.write_text(
        f'<UPF version="2.0.1">\n<PP_HEADER z_valence="{z:.1f}" pseudo_type="NC"/>\n'
        f"<PP_MESH><PP_R>{' '.join(map(str, r))}</PP_R></PP_MESH>\n"
        f"<PP_RHOATOM>{' '.join(map(str, rho))}</PP_RHOATOM>\n</UPF>\n"
    )


def test_pdos_and_lowdin_from_projwfc(pw, monkeypatch):
    from backend.engines.workflow.adapters.qe import electronic, tools

    _upf(pw.parent / "pseudo" / "SSSP_efficiency" / "Si.pbe-n.UPF")
    nscf = pw.parent / "nscf"
    (nscf / "out" / "mp.save").mkdir(parents=True)
    e = np.linspace(-5, 5, 11)

    def fake_run(name, text, stem, cwd=None):
        assert name == "projwfc.x" and "filpdos = 'mp'" in text
        np.savetxt(pw / "mp.pdos_tot", np.c_[e, np.ones(11) * 2, np.ones(11) * 2])
        for atom in (1, 2):
            np.savetxt(
                pw / f"mp.pdos_atm#{atom}(Si)_wfc#1(s)",
                np.c_[e, np.ones(11) * 0.4, np.ones(11) * 0.4],
            )
            np.savetxt(
                pw / f"mp.pdos_atm#{atom}(Si)_wfc#2(p)",
                np.c_[e, np.ones(11) * 0.6, *[np.ones(11) * 0.2] * 3],
            )
        (pw / f"{stem}.out").write_text(LOWDIN_LOG)
        return pw / f"{stem}.out"

    monkeypatch.setattr(tools, "run", fake_run)
    si2 = st.silicon().get_primitive_structure().as_dict()
    doc = electronic.qe_pdos.original(si2, SETTINGS, str(nscf), 0.0)
    dos = normalize("dos", doc)
    assert set(dos["elements"]) == {"Si"} and set(dos["orbitals"]) == {"s", "p"}
    # 2 atoms x (pz+px+py)
    assert dos["orbitals"]["p"]["up"][0] == pytest.approx(2 * 0.6, rel=1e-3)
    charges = normalize("charges", doc)
    assert [c["transfer"] for c in charges["sites"]] == [0.4, -0.2] and charges[
        "spilling"
    ] == 0.008


def test_charge_fields_difference_and_transfer(pw, monkeypatch):
    from ase.io.cube import write_cube

    from backend.engines.workflow.adapters.qe import electronic, tools

    _upf(pw.parent / "pseudo" / "SSSP_efficiency" / "Si.pbe-n.UPF")
    scf = pw.parent / "scf"
    (scf / "out" / "mp.save").mkdir(parents=True)
    si2 = st.silicon().get_primitive_structure().as_dict()
    atoms = engine.atoms_of(si2)
    grid = np.random.default_rng(0).random((12, 12, 12))

    def fake_run(name, text, stem, cwd=None):
        if name == "pp.x":
            if "plot_num = 8" in text:
                raise RuntimeError(
                    "pp.x failed (exit code 1). ELF not implemented with USPP"
                )
            cube = re.search(r"fileout = '([^']+)'", text).group(1)
            with open(pw / cube, "w") as fd:
                write_cube(fd, atoms, data=grid)
        else:
            (pw / f"{stem}.out").write_text(LOWDIN_LOG)
        return pw / f"{stem}.out"

    monkeypatch.setattr(tools, "run", fake_run)
    doc = electronic.qe_charge.original(si2, SETTINGS, str(scf), 6.2)
    out = normalize("charge_density", doc)
    assert set(out["fields"]) == {"density", "potential", "density_difference"}
    assert "elf" in out["warnings"][0] and (pw / "density_difference.cube").exists()
    assert len(out["fields"]["density"]["planar"]["c"]["value"]) == 12
    assert out["fields"]["potential"]["max"] == pytest.approx(
        grid.max() * electronic.RY_TO_EV, rel=1e-4
    )
    assert normalize("charges", doc)["sites"][0]["valence"] == 4.0


def test_missing_qe_program_is_named(monkeypatch, tmp_path):
    from backend.engines.workflow.adapters.qe import tools

    monkeypatch.setenv(tools.BIN_ENV, str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(tools.ToolMissing, match="projwfc.x was not found"):
        tools.executable("projwfc.x")
    text = tools.namelist("X", {"a": "mp", "b": True, "c": 0.5, "d": None})
    assert text == "&X\n  a = 'mp'\n  b = .true.\n  c = 0.5\n/\n"


# --- phase 2: magnetism ---------------------------------------------------------------


def nickel():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(3.52),
        ["Ni"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def test_magnetic_orderings(pw):
    from backend.engines.workflow.adapters.qe import magnetism

    (pw.parent / "pseudo" / "SSSP_efficiency" / "Ni_pbe_v1.4.uspp.F.UPF").write_text(
        "fake"
    )
    cands = magnetism.orderings(nickel())
    assert [c["name"] for c in cands] == [
        "AFM, alternating planes along a",
        "AFM, alternating planes along b",
        "AFM, alternating planes along c",
    ]
    assert all(sum(c["signs"]) == 0 for c in cands)
    doc = magnetism.qe_magnetic.original(nickel().as_dict(), SETTINGS)
    out = normalize("magnetism", doc)
    assert [c["name"] for c in out["configurations"]][:2] == [
        "Non-magnetic",
        "Ferromagnetic",
    ]
    assert out["configurations"][1]["relative_mev_per_magnetic_atom"] == 0.0
    afm_input = (pw / "pw_mag_afm1.in").read_text()
    assert re.search(r"starting_magnetization\(1\)\s*=\s*0\.6", afm_input)
    assert re.search(r"starting_magnetization\(2\)\s*=\s*-0\.6", afm_input)
    with pytest.raises(ValueError, match="no magnetic elements"):
        magnetism.qe_magnetic.original(st.silicon().as_dict(), SETTINGS)


def test_magnetic_anisotropy_needs_relativistic_pseudopotentials(pw):
    from backend.engines.workflow.adapters.qe import magnetism

    lib = pw.parent / "pseudo" / "FR"
    lib.mkdir()
    (lib / "Ni.rel-pbe.UPF").write_text("fake")
    with pytest.raises(ValueError, match="fr_pseudo_family"):
        magnetism.qe_magnetic_anisotropy.original(nickel().as_dict(), SETTINGS)
    doc = magnetism.qe_magnetic_anisotropy.original(
        nickel().as_dict(), {**SETTINGS, "fr_pseudo_family": "FR"}
    )
    out = normalize("magnetism", doc)["anisotropy"]
    assert [d["direction"] for d in out["directions"]] == [
        "[001]",
        "[100]",
        "[110]",
        "[111]",
    ]
    text = (pw / "pw_mae_111.in").read_text()
    assert "noncolin" in text and "lspinorb" in text and "nspin" not in text
    assert re.search(r"angle1\(1\)\s*=\s*54\.7356", text) and "atomic direction" in text


def test_spin_polarized_static_reports_moments():
    doc = {
        "output": {
            "structure": nickel().as_dict(),
            "magnetization": {
                "total_mu_b": 2.4,
                "absolute_mu_b": 2.5,
                "site_moments_mu_b": [0.6, 0.6, 0.6, 0.6],
            },
        }
    }
    out = normalize("magnetism", doc)
    assert (
        out["moments"]["total_mu_b"] == 2.4
        and out["moments"]["sites"][0]["species"] == "Ni"
    )
    assert normalize("magnetism", {"output": {"structure": nickel().as_dict()}}) is None


def test_phase2_properties_plan(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = ["pdos", "charge_density", "magnetism", "magnetic_anisotropy"]
    body = client.post(
        "/api/v1/calculations/plan/", qe_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == [
        "relax",
        "static",
        "magnetic",
        "magnetic_anisotropy",
        "nscf_uniform",
        "charge",
        "pdos",
    ]
    resp = submit(client, qe_req(mid, props))
    assert resp.status_code == 201, resp.json()
    assert [j.name for j in gateway.submissions[0][0].jobs] == [
        "relax",
        "magnetic",
        "magnetic_anisotropy",
        "static",
        "nscf_uniform",
        "pdos",
        "charge",
    ]


# --- phase 3: phonons, thermal, optics, infrared and Raman ----------------------------

PH_SETTINGS = {
    **SETTINGS,
    "phonon_min_length": 6.0,
    "thermal_t_max": 300.0,
    "qha_points": 5,
    "qha_strain": 0.03,
}


def copper_fcc():
    from pymatgen.core import Lattice, Structure

    return Structure(
        Lattice.cubic(3.61),
        ["Cu"] * 4,
        [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]],
    )


def test_supercell_matrix_reaches_min_length():
    from backend.engines.workflow.adapters.analysis.structures import (
        primitive,
        supercell_matrix,
        supercell_multiple,
    )

    prim = primitive(copper_fcc().as_dict())
    assert len(prim) == 1
    matrix = supercell_matrix(prim, 6.0)
    assert matrix == [[3, 0, 0], [0, 3, 0], [0, 0, 3]]  # fcc primitive widths 2.08 Å
    recip = tuple(prim.lattice.reciprocal_lattice.abc)
    assert supercell_multiple(recip, 6.0) == 27


def test_phonons_dispersion_dos_thermo_and_gamma_modes(pw):
    from backend.engines.workflow.adapters.qe import phonons

    doc = phonons.qe_phonons.original(copper_fcc().as_dict(), PH_SETTINGS)
    assert doc["stability"]["dynamically_stable"] and not doc["has_imaginary_modes"]
    assert [m["kind"] for m in doc["gamma_modes"]] == ["acoustic"] and doc[
        "gamma_modes"
    ][0]["degeneracy"] == 3
    assert (pw / "phonopy_params.yaml").exists() and (pw / "pw_ph_0001.in").exists()
    out = normalize("phonons", doc)
    assert (
        out["bands"]["segments"]
        and out["dos"]["frequencies"]
        and out["stability"]["dynamically_stable"]
    )
    assert "Γ" in out["bands"]["ticks"]["labels"]
    cv = out["thermo"]["heat_capacity"][-1]
    assert 20.0 < cv < 3 * 8.314462 + 0.1  # approaching 3R per atom at 300 K
    # THz
    assert (
        max(max(max(b) for b in seg["frequencies"]) for seg in out["bands"]["segments"])
        > 3.0
    )


def test_quasi_harmonic_thermal_expansion(pw):
    from backend.engines.workflow.adapters.qe import phonons

    doc = phonons.qe_qha.original(copper_fcc().as_dict(), PH_SETTINGS)
    t = normalize("thermal", doc)
    assert t["temperature_k"][0] == 0 and t["temperature_k"][-1] <= 300
    n = len(t["temperature_k"])
    assert all(
        len(t[k]) == n
        for k in (
            "gibbs_free_energy_ev",
            "volume_a3",
            "thermal_expansion_per_k",
            "bulk_modulus_gpa",
            "heat_capacity_p",
        )
    )
    assert (
        1e-5 < t["thermal_expansion_per_k"][-1] < 2e-4
        and t["volume_a3"][-1] > t["volume_a3"][1]
    )
    assert t["bulk_modulus_gpa"][-1] < t["bulk_modulus_gpa"][0]
    assert len(t["volumes_a3"]) == 5


def test_thermal_conductivity_needs_phono3py(pw):
    pytest.importorskip("phonopy")
    from backend.engines.workflow.adapters.qe import phonons, tools

    try:
        import phono3py  # noqa: F401

        pytest.skip("phono3py is installed")
    except ImportError:
        pass
    with pytest.raises(tools.ToolMissing, match="phono3py"):
        phonons.qe_thermal_conductivity.original(copper_fcc().as_dict(), PH_SETTINGS)


def test_optical_constants_and_transitions():
    from backend.engines.workflow.adapters.qe import optics

    c = optics.optical_constants([1.0, 2.0], [4.0, -1.0], [0.0, 0.0])
    assert c["refractive_index"][0] == pytest.approx(2.0) and c[
        "extinction_coefficient"
    ][0] == pytest.approx(0)
    assert c["reflectivity"][0] == pytest.approx(1 / 9) and c["reflectivity"][
        1
    ] == pytest.approx(1.0)
    c = optics.optical_constants([2.0], [0.0], [2.0])  # n = k = 1
    assert c["absorption_cm-1"][0] == pytest.approx(
        4 * np.pi * 2.0 / 1.23984198e-4, rel=1e-6
    )
    assert c["conductivity_s_per_cm"][0] == pytest.approx(
        8.8541878128e-12 * 2.0 / 6.582119569e-16 * 2.0 / 100
    )
    e = np.linspace(0, 10, 101)
    eps2 = np.exp(-((e - 3) ** 2) / 0.1) + 0.5 * np.exp(-((e - 6) ** 2) / 0.1)
    tr = optics.transitions(e, eps2)
    assert [p["energy_ev"] for p in tr["peaks"]] == [3.0, 6.0] and 1.5 < tr[
        "onset_ev"
    ] < 3.0


def _nc_library(pw, *elements):
    lib = pw.parent / "pseudo" / "NC"
    lib.mkdir(exist_ok=True)
    for el in elements:
        _upf(lib / f"{el}.upf")
    return {**SETTINGS, "nc_pseudo_family": "NC"}


def test_optics_from_epsilon_x(pw, monkeypatch):
    from backend.engines.workflow.adapters.qe import optics, pw_runner, tools

    with pytest.raises(ValueError, match="nc_pseudo_family"):
        optics.qe_optics.original(copper().as_dict(), SETTINGS)
    settings = _nc_library(pw, "Cu")
    nscf_inputs = []
    monkeypatch.setattr(
        pw_runner, "run_nscf", lambda path, log: nscf_inputs.append(path.read_text())
    )
    e = np.linspace(0, 20, 1001)

    def fake_run(name, text, stem, cwd=None):
        assert (
            name == "epsilon.x"
            and "calculation = 'eps'" in text
            and "nw = 1000" in text
        )
        np.savetxt(
            pw / "epsr_mp.dat",
            np.c_[e, *[4.0 - 0.1 * e] * 3],
            header="energy grid [eV] epsr_x  epsr_y  epsr_z",
        )
        np.savetxt(
            pw / "epsi_mp.dat",
            np.c_[e, *[np.exp(-((e - 5) ** 2))] * 3],
            header="energy grid [eV]",
        )
        (pw / f"{stem}.out").write_text("JOB DONE")
        return pw / f"{stem}.out"

    monkeypatch.setattr(tools, "run", fake_run)
    doc = optics.qe_optics.original(copper().as_dict(), settings)
    (nscf,) = nscf_inputs
    assert re.search(r"nosym\s*=\s*\.true\.", nscf) and re.search(
        r"calculation\s*=\s*'nscf'", nscf
    )
    assert "NC" in nscf and "nspin" not in nscf
    out = normalize("optics", doc)
    assert out["eps_static"]["average"] == pytest.approx(4.0) and out[
        "n_static"
    ] == pytest.approx(2.0)
    assert out["transitions"]["peaks"][0]["energy_ev"] == pytest.approx(5.0)
    for key in (
        "refractive_index",
        "extinction_coefficient",
        "reflectivity",
        "absorption_cm-1",
        "conductivity_s_per_cm",
    ):
        assert len(out[key]) == len(out["energy_ev"]) <= 1001, key
    assert "components" not in out


DYN_G = """Dynamical matrix file
     Dielectric Tensor:

         13.744216255010         -0.000000000000          0.000000000000
         -0.000000000000         13.744216255010         -0.000000000000
          0.000000000000          0.000000000000         13.744216255010

     Effective Charges E-U: Z_{alpha}{s,beta}

     atom #    1
         -0.073974000000          0.000000000000          0.000000000000
          0.000000000000         -0.073974000000          0.000000000000
          0.000000000000          0.000000000000         -0.073974000000
     atom #    2
         -0.074026000000          0.000000000000          0.000000000000
          0.000000000000         -0.074026000000          0.000000000000
          0.000000000000          0.000000000000         -0.074026000000

     Diagonalizing the dynamical matrix
"""
DYNMAT_OUT = """
 IR activities are in (D/A)^2/amu units
 Raman activities are in A^4/amu units
 multiply Raman by 0.5 to get Raman intensities

# mode   [cm-1]    [THz]      IR          Raman   depol.fact
    1      0.00    0.0000    0.0000         0.0000    0.0000
    2      0.00    0.0000    0.0000         0.0000    0.0000
    3      0.00    0.0000    0.0000         0.0000    0.0000
    4    508.24   15.2367    0.0000        34.3672    0.7500
    5    508.24   15.2367    0.0000        34.3672    0.7500
    6    508.24   15.2367    0.0000        34.3672    0.7500

   JOB DONE.
"""


def test_dfpt_parsers():
    from backend.engines.workflow.adapters.qe import dfpt

    modes = dfpt.activity(
        [
            {"mode": 1, "frequency_cm-1": 0.5, "ir_intensity": 0.0},
            {"mode": 2, "frequency_cm-1": -0.3, "ir_intensity": 0.0},
            {"mode": 3, "frequency_cm-1": 0.1, "ir_intensity": 0.0},
            {"mode": 4, "frequency_cm-1": 300.0, "ir_intensity": 2.0},
            {"mode": 5, "frequency_cm-1": 400.0, "ir_intensity": 0.0},
        ]
    )
    assert [m["ir_active"] for m in modes] == [False, False, False, True, False]
    assert [m["acoustic"] for m in modes] == [True, True, True, False, False]


def test_infrared_and_raman_from_ph_x(pw, monkeypatch):
    from backend.engines.workflow.adapters.qe import dfpt, tools

    settings = _nc_library(pw, "Cu")
    calls = []

    def fake_run(name, text, stem, cwd=None):
        calls.append((name, text))
        if name == "ph.x":
            assert (
                "lraman = .true." in text
                and "epsil = .true." in text
                and text.rstrip().endswith("0.0 0.0 0.0")
            )
            (pw / dfpt.DYN_FILE).write_text(DYN_G)
        else:
            assert "asr = 'crystal'" in text
        (pw / f"{stem}.out").write_text(
            DYNMAT_OUT if name == "dynmat.x" else "JOB DONE"
        )
        return pw / f"{stem}.out"

    monkeypatch.setattr(tools, "run", fake_run)
    doc = dfpt.qe_dfpt.original(copper().as_dict(), settings)
    assert [c[0] for c in calls] == ["ph.x", "dynmat.x"]
    scf = (pw / "pw_dfpt_scf.in").read_text()
    assert "smearing" not in scf and "NC" in scf
    spectra = normalize("vibrational_spectra", doc)
    assert spectra["raman"] and len(spectra["modes"]) == 6
    assert [m["raman_active"] for m in spectra["modes"]] == [False] * 3 + [True] * 3
    assert (
        spectra["modes"][3]["frequency_cm-1"] == 508.24
        and spectra["modes"][3]["depolarization"] == 0.75
    )
    diel = normalize("dielectric", doc)
    assert (
        diel["epsilon_electronic"][0][0] == pytest.approx(13.7442, abs=1e-3)
        and diel["epsilon_poly"] == 13.7442
    )
    z = np.asarray(diel["born_charges"])
    assert (
        z.shape == (2, 3, 3)
        and abs(z.sum(axis=0)).max() < 1e-6
        and diel["born_charges_raw"][0][0][0] == -0.074
    )

    # without norm-conserving pseudopotentials: infrared only
    ir_only = DYNMAT_OUT.replace("          Raman   depol.fact", "")
    ir_only = re.sub(
        r"^(\s+\d+\s+\S+\s+\S+\s+\S+)\s+\S+\s+\S+$", r"\1", ir_only, flags=re.MULTILINE
    )

    def ir_run(name, text, stem, cwd=None):
        if name == "ph.x":
            assert "lraman = .false." in text
            (pw / dfpt.DYN_FILE).write_text(DYN_G)
        (pw / f"{stem}.out").write_text(ir_only if name == "dynmat.x" else "JOB DONE")
        return pw / f"{stem}.out"

    monkeypatch.setattr(tools, "run", ir_run)
    spectra = dfpt.qe_dfpt.original(copper().as_dict(), SETTINGS)["vibrational_spectra"]
    assert not spectra["raman"] and "raman_activity" not in spectra["modes"][3]
    assert spectra["modes"][3]["ir_intensity"] == 0.0
    assert any("norm-conserving" in n for n in spectra["notes"])


def test_phase3_properties_plan(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = [
        "phonons",
        "thermal_expansion",
        "thermal_conductivity",
        "optics",
        "raman_ir",
    ]
    body = client.post(
        "/api/v1/calculations/plan/", qe_req(mid, props), format="json"
    ).json()
    assert body["valid"], body
    stages = {s["key"]: s for s in body["plan"]["stages"]}
    assert set(stages) == {
        "relax",
        "phonons",
        "qha",
        "thermal_conductivity",
        "optics",
        "dfpt",
    }
    assert stages["qha"]["core_hours"] > stages["phonons"]["core_hours"] > 0
    resp = submit(client, qe_req(mid, props))
    assert resp.status_code == 201, resp.json()
    assert [j.name for j in gateway.submissions[0][0].jobs] == [
        "relax",
        "phonons",
        "qha",
        "thermal_conductivity",
        "optics",
        "dfpt",
    ]


# --- phase 4: defects, migration, surfaces, transport ---------------------------------

DEF_SETTINGS = {
    **SETTINGS,
    "defect_min_length": 6.0,
    "defect_dopant": "Au",
    "defect_max_interstitials": 1,
    "neb_images": 3,
    "neb_fmax": 0.1,
    "surface_miller": "1 1 1",
    "slab_thickness": 6.0,
    "slab_vacuum": 10.0,
    "adsorbate": None,
    "transport_tau": 1e-14,
    "transport_t_max": 400.0,
}


def test_defect_helpers():
    from backend.engines.workflow.adapters.qe import defects

    sc = defects.supercell(copper_fcc().as_dict(), 6.0)
    assert len(sc) == 32
    (site,) = defects.inequivalent_sites(sc)
    assert site["species"] == "Cu" and site["multiplicity"] == 32
    (frac,) = defects.interstitial_sites(sc, 1)
    # octahedral hole: a/2 = 1.8 Å
    assert sc.lattice.get_all_distances([frac], sc.frac_coords).min() > 1.7
    (hop,) = defects.hops(sc)
    assert sc.get_distance(*hop) == pytest.approx(3.61 / np.sqrt(2), abs=1e-3)


def test_point_defect_formation_energies(pw):
    from backend.engines.workflow.adapters.qe import defects

    doc = defects.qe_defects.original(copper_fcc().as_dict(), DEF_SETTINGS)
    out = normalize("defects", doc)
    by = {d["label"]: d for d in out["defects"]}
    assert set(by) == {"V_Cu", "Au_Cu", "Cu_i1", "Au_i1"}
    assert 0.5 < by["V_Cu"]["formation_energy_ev"] < 2.0  # EMT Cu vacancy ~1.2 eV
    assert by["Cu_i1"]["formation_energy_ev"] > by["V_Cu"]["formation_energy_ev"]
    assert by["V_Cu"]["n_atoms"] == 31 and by["Cu_i1"]["n_atoms"] == 33
    assert {m["element"] for m in out["chemical_potentials"]} == {"Cu", "Au"}


def test_vacancy_migration_barrier(pw):
    from backend.engines.workflow.adapters.qe import defects

    out = normalize(
        "migration", defects.qe_migration.original(copper_fcc().as_dict(), DEF_SETTINGS)
    )
    (path,) = out["paths"]
    assert path["species"] == "Cu" and 0.2 < path["barrier_ev"] < 1.5
    assert len(path["energies_ev"]) == 5 and path["energies_ev"][0] == 0.0
    # symmetric hop
    assert path["reverse_barrier_ev"] == pytest.approx(path["barrier_ev"], abs=0.05)


def test_surface_energy_and_adsorption(pw):
    from backend.engines.workflow.adapters.qe import surfaces

    with pytest.raises(ValueError):
        surfaces.miller("0 0 0")
    (pw.parent / "pseudo" / "SSSP_efficiency" / "O.pbe-n-kjpaw.UPF").write_text("fake")
    doc = surfaces.qe_surface.original(
        copper_fcc().as_dict(), {**DEF_SETTINGS, "adsorbate": "O"}
    )
    out = normalize("surface", doc)
    assert out["miller"] == [1, 1, 1] and out["symmetric"] and not out["polar"]
    assert 0.3 < out["surface_energy_j_per_m2"] < 2.5
    assert (
        out["surface_energy_j_per_m2"]
        <= out["unrelaxed_surface_energy_j_per_m2"] + 1e-6
    )
    assert (
        any("work function" in w for w in out["warnings"])
        and "work_function_ev" not in out
    )
    ads = out["adsorption"]
    assert ads["adsorbate"] == "O" and {s["site"] for s in ads["sites"]} <= {
        "ontop",
        "bridge",
        "hollow",
    }
    assert ads["adsorption_energy_ev"] == min(
        s["adsorption_energy_ev"] for s in ads["sites"]
    )


def test_work_function_from_planar_potential(pw, monkeypatch):
    from ase import Atoms
    from ase.io.cube import write_cube

    from backend.engines.workflow.adapters.qe import electronic, surfaces

    data = np.zeros((4, 4, 40))
    data[:, :, :10] = -1.0  # slab region: low potential (Ry)
    data[:, :, 20:] = 0.5  # vacuum plateau 0.5 Ry = 6.80 eV

    def fake_pp(field, plot_num):
        assert plot_num == 11
        with open(pw / "potential.cube", "w") as fd:
            write_cube(fd, Atoms("Cu", cell=[3, 3, 30], pbc=True), data=data)
        return pw / "potential.cube"

    monkeypatch.setattr(electronic, "run_pp", fake_pp)
    wf = surfaces.work_function(2.0, [])
    assert wf["work_function_ev"] == pytest.approx(0.5 * 13.605693 - 2.0, abs=1e-3)


def test_transport_needs_boltztrap2(pw):
    from backend.engines.workflow.adapters.qe import tools, transport

    try:
        import BoltzTraP2  # noqa: F401

        pytest.skip("BoltzTraP2 is installed")
    except ImportError:
        pass
    with pytest.raises(tools.ToolMissing, match="BoltzTraP2"):
        transport.qe_transport.original(copper().as_dict(), DEF_SETTINGS, str(pw), 5.0)


def test_phase4_properties_plan(auth_client, catalog, gateway):
    from shared.enums import UserRole

    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    props = ["point_defects", "migration_barrier", "surfaces", "transport"]
    req = qe_req(mid, props, defect_dopant="P", adsorbate="H", surface_miller="1 0 0")
    body = client.post("/api/v1/calculations/plan/", req, format="json").json()
    assert body["valid"], body
    assert {s["key"] for s in body["plan"]["stages"]} == {
        "relax",
        "static",
        "nscf_uniform",
        "transport",
        "defects",
        "migration",
        "surface",
    }
    bad = {**req, "parameters": {**req["parameters"], "adsorbate": "Pt3"}}
    assert not client.post("/api/v1/calculations/plan/", bad, format="json").json()[
        "valid"
    ]
    resp = submit(client, req)
    assert resp.status_code == 201, resp.json()
    assert [j.name for j in gateway.submissions[0][0].jobs] == [
        "relax",
        "defects",
        "migration",
        "surface",
        "static",
        "nscf_uniform",
        "transport",
    ]
