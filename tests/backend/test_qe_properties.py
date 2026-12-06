"""Quantum ESPRESSO property engines (qe/engine.py, mechanics.py, energetics.py) with pw.x replaced.

ASE's EMT potential stands in for pw.x (as in test_qe_adapter.py): it gives physically sensible energies,
forces and stresses for Cu, Au, Al, Ni, ... so the engines' numerics (fits, stress-strain, references) are
tested for real. The pw.x input files are still written with the real pseudopotential lookup.
"""

import numpy as np
import pytest

from backend.engines.workflow.adapters.qe import energetics, engine, inputs, mechanics, qepy_runner
from backend.engines.workflow.results.geometry import analyze
from backend.engines.workflow.results.normalize import normalize

from . import structures as st
from .test_materials import upload
from .test_qe_adapter import copper, qe_req
from .test_submission import gateway, no_sync_throttle, submit  # noqa: F401  (fixtures)

SETTINGS = inputs.qe_settings({"ecutwfc": 40, "kspacing": 0.5, "relax_fmax": 0.02, "relax_steps": 200,
                               "eos_points": 7, "eos_strain": 0.06, "elastic_strain": 0.01,
                               "reference_box": 9.0}, {"pseudo_family": "SSSP_efficiency"})


@pytest.fixture
def pw(tmp_path, monkeypatch):
    """EMT in place of pw.x, pseudopotentials for Cu and Au, the job running in tmp_path."""
    from ase.calculators.emt import EMT
    lib = tmp_path / "pseudo" / "SSSP_efficiency"
    lib.mkdir(parents=True)
    for name in ("Cu_pbe_v1.2.uspp.F.UPF", "Au_ONCV_PBE-1.0.upf"):
        (lib / name).write_text("fake")
    monkeypatch.setenv(inputs.PSEUDO_ENV, str(tmp_path / "pseudo"))
    monkeypatch.setattr(qepy_runner, "calculator", lambda input_path, log_path: EMT())
    work = tmp_path / "job"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def cu3au():
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(3.75), ["Au", "Cu", "Cu", "Cu"],
                     [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])


# --- structure analysis (any program) ----------------------------------------------------------

def test_structure_analysis_of_silicon():
    a = analyze(st.silicon().as_dict())
    assert a["spacegroup"]["number"] == 227 and a["lattice"]["alpha"] == 90.0
    (bond,) = a["bonds"]
    assert bond["pair"] == "Si–Si" and bond["min"] == pytest.approx(2.35, abs=0.02) and bond["count"] == 16
    assert a["coordination"][0]["cn"] == 4 and a["coordination"][0]["neighbors"] == "4 Si"
    assert a["angles"][0]["values"] == [109.5]
    assert len(a["sites"]) == 8 and len(a["sites"][0]["frac"]) == 3


def test_structure_analysis_result_of_a_task():
    doc = {"output": {"structure": st.rocksalt().as_dict()}}
    out = normalize("structure_analysis", doc)
    assert {b["pair"] for b in out["bonds"]} == {"Cl–Na"}
    assert {c["cn"] for c in out["coordination"]} == {6}


# --- engine ------------------------------------------------------------------------------------

def test_single_point_writes_pw_input_and_reads_magnetization(pw):
    result = engine.single_point(engine.atoms_of(copper().as_dict()), SETTINGS, "probe")
    assert (pw / "pw_probe.in").exists() and result["energy"] is not None and len(result["stress"]) == 3
    (pw / "pw_spin.out").write_text("     total magnetization       =     2.10 Bohr mag/cell\n"
                                    "     absolute magnetization    =     2.30 Bohr mag/cell\n"
                                    "     atom    1 (R=0.200)  charge= 7.1234  magn= 2.0500  constr=  0.0000\n")
    assert engine.magnetization(pw / "pw_spin.out") == {"total_mu_b": 2.1, "absolute_mu_b": 2.3,
                                                        "site_moments_mu_b": [2.05]}


def test_spin_polarized_runs_start_magnetic(pw):
    atoms = engine.atoms_of(copper().as_dict())
    engine.pw_calculator(atoms, {**SETTINGS, "spin_polarized": True}, "spin")
    text = (pw / "pw_spin.in").read_text()
    assert "nspin" in text and "starting_magnetization(1)" in text and "= 0.0\n" not in text.split("nspin")[0][-40:]


# --- mechanics -------------------------------------------------------------------------------

def test_equation_of_state(pw):
    doc = mechanics.qe_eos.original(copper().as_dict(), SETTINGS)
    out = normalize("eos", doc)
    fit = out["datasets"]["relax"]["fits"]["birch_murnaghan"]
    assert 80 < fit["b0_gpa"] < 250 and len(out["datasets"]["relax"]["volume"]) == 7
    p = out["pressure"]["pressure_gpa"]
    assert p[0] > 0 > p[-1]                                 # compressed cells push outwards
    assert abs(out["equilibrium"]["pressure_gpa"]) < 2 and out["equilibrium"]["lattice"]["a"] > 3.5


def test_elastic_constants(pw):
    relaxed, _, _ = engine.relax(engine.atoms_of(copper().as_dict()), SETTINGS, "pre", cell=True, fmax=0.001)
    doc = mechanics.qe_elastic.original(engine.structure_of(relaxed), SETTINGS)
    out = normalize("elastic", doc)
    c = np.asarray(out["voigt_gpa"])
    assert c[0, 0] > c[0, 1] > 0 and c[3, 3] > 0
    assert c[0, 0] == pytest.approx(c[1, 1], rel=0.02) and abs(c[0, 3]) < 2
    assert out["mechanical_stability"]["stable"] and 0.2 < out["derived"]["homogeneous_poisson"] < 0.45
    assert out["derived"]["k_vrh"] == pytest.approx((c[0, 0] + 2 * c[0, 1]) / 3, rel=0.02)


# --- energetics ------------------------------------------------------------------------------

def test_formation_and_cohesive_energy(pw):
    single = engine.single_point(engine.atoms_of(cu3au().as_dict()), SETTINGS, "material")
    stress_kbar = (np.asarray(single["stress"]) * 1602.1766208).tolist()
    doc = energetics.qe_energetics.original(cu3au().as_dict(), single["energy"], stress_kbar, SETTINGS)
    out = normalize("energetics", doc)
    assert out["formula"] == "Cu3Au" and out["cohesive_energy_ev_per_atom"] > 0
    assert out["formation_energy_ev_per_atom"] is not None and abs(out["formation_energy_ev_per_atom"]) < 0.5
    assert {r["element"] for r in out["references"]} == {"Au", "Cu"}
    assert all(r["reference"] == "fcc crystal" for r in out["references"])
    assert out["pressure_gpa"] == pytest.approx(engine.pressure_gpa(single["stress"]), rel=1e-6)


def test_formation_energy_of_an_element_is_zero(pw):
    relaxed, result, _ = engine.relax(engine.atoms_of(copper().as_dict()), SETTINGS, "pre", cell=True, fmax=0.001)
    doc = energetics.qe_energetics.original(engine.structure_of(relaxed), result["energy"], None, SETTINGS)
    assert normalize("energetics", doc)["formation_energy_ev_per_atom"] == pytest.approx(0.0, abs=0.01)


# --- catalog, plan and flow --------------------------------------------------------------------

def test_new_properties_plan_and_build(auth_client, catalog, gateway):
    from shared.enums import UserRole
    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    body = client.post("/api/v1/calculations/plan/", qe_req(mid, ["eos", "elastic", "formation_energy"]),
                       format="json").json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == ["relax", "static", "eos", "elastic", "energetics"]
    resp = submit(client, qe_req(mid, ["eos", "elastic", "formation_energy"]))
    assert resp.status_code == 201, resp.json()
    flow, _ = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == ["relax", "eos", "elastic", "static", "energetics"]
