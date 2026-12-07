"""Quantum ESPRESSO through QEpy (next.md C5).

QEpy needs a Quantum ESPRESSO build, which test machines don't have. Its only module
(``qepy_runner``) is replaced here: ASE's EMT calculator stands in for pw.x in the SCF and
relaxation jobs, and canned eigenvalues for the non-SCF runs. Everything around it (catalog,
planning, flow wiring, inputs, pseudopotentials, output documents and their normalization) runs
for real.
"""

from pathlib import Path

import numpy as np
import pytest

from backend.common.db import collection
from backend.engines.workflow.adapters.qe import inputs, jobs, outputs, qepy_runner
from backend.engines.workflow.adapters.qe.inputs import PseudopotentialError
from backend.engines.workflow.results.normalize import normalize
from backend.integrations.mongodb.collections import CALCULATIONS

from . import structures as st
from .test_materials import upload
from .test_submission import gateway, no_sync_throttle, submit  # noqa: F401  (fixtures)


def copper():
    from pymatgen.core import Lattice, Structure
    return Structure(Lattice.cubic(3.65), ["Cu"] * 4, [[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])


SETTINGS = inputs.qe_settings({"ecutwfc": 40, "kspacing": 0.4, "relax_fmax": 0.05, "relax_steps": 60,
                               "band_line_density": 5, "dos_kspacing": 0.4}, {"pseudo_family": "SSSP_efficiency"})


@pytest.fixture
def pseudo_root(tmp_path, monkeypatch):
    lib = tmp_path / "pseudo" / "SSSP_efficiency"
    lib.mkdir(parents=True)
    for name in ("Cu_pbe_v1.2.uspp.F.UPF", "si_pbe_v1.uspp.F.UPF", "Si.extra.txt"):
        (lib / name).write_text("fake")
    monkeypatch.setenv(inputs.PSEUDO_ENV, str(tmp_path / "pseudo"))
    return lib


# --- catalog and planning --------------------------------------------------------------------

def qe_req(mid, properties, **params):
    return {"material_id": mid, "program_id": "qe", "properties": properties, "method_id": "pbe",
            "profile_id": "custom" if params else "standard", "parameters": params}


def test_catalog_is_seeded_and_plans(auth_client, catalog):
    client, _ = auth_client()
    programs = {p["program_id"] for p in client.get("/api/v1/modeling-programs/").json()["results"]}
    assert "qe" in programs
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    body = client.post("/api/v1/calculations/plan/", qe_req(mid, ["band_structure", "dos"]), format="json").json()
    assert body["valid"], body
    assert [s["key"] for s in body["plan"]["stages"]] == ["relax", "static", "nscf_line", "nscf_uniform"]
    assert body["plan"]["estimate"]["total_core_hours"] > 0


def test_ecutrho_must_be_four_times_ecutwfc(auth_client, catalog):
    client, _ = auth_client()
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    body = client.post("/api/v1/calculations/validate/", qe_req(mid, ["static"], ecutwfc=60, ecutrho=120),
                       format="json").json()
    assert not body["valid"] and "4 x ecutwfc" in str(body["errors"])


def test_submitting_builds_a_wired_flow(auth_client, catalog, gateway):
    from shared.enums import UserRole
    client, _ = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"]["material_id"]
    resp = submit(client, qe_req(mid, ["band_structure", "dos"]))
    assert resp.status_code == 201, resp.json()
    flow, spec = gateway.submissions[0]
    names = [j.name for j in flow.jobs]
    assert names == ["relax", "static", "nscf_line", "nscf_uniform"]
    bands = flow.jobs[2]
    scf_uuid = flow.jobs[1].uuid
    # the non-SCF jobs read the SCF job's directory and Fermi level at run time
    refs = [a for a in bands.function_args if hasattr(a, "uuid")]
    assert {r.uuid for r in refs} == {scf_uuid}
    stored = collection(CALCULATIONS).find_one({"calculation_id": resp.json()["calculation"]["calculation_id"]})
    assert stored["workflow"]["job_stages"] == {j.uuid: j.name for j in flow.jobs}


# --- inputs ----------------------------------------------------------------------------------

def test_pseudopotentials_are_matched_by_element(pseudo_root):
    assert inputs.pseudopotentials(["Cu", "Si"], pseudo_root) == {"Cu": "Cu_pbe_v1.2.uspp.F.UPF",
                                                                 "Si": "si_pbe_v1.uspp.F.UPF"}
    with pytest.raises(PseudopotentialError, match="Ga"):
        inputs.pseudopotentials(["Ga"], pseudo_root)
    with pytest.raises(PseudopotentialError, match="not found"):
        inputs.pseudo_dir("SSSP_precision")


def test_pw_input_with_explicit_band_path(tmp_path, pseudo_root):
    atoms = jobs._atoms(st.silicon().as_dict())
    data = inputs.input_data(SETTINGS, "bands", pseudo_directory=pseudo_root, nbnd=16)
    path = inputs.write_pw_input(tmp_path / "pw.in", atoms, data, {"Si": "si_pbe_v1.uspp.F.UPF"},
                                 explicit_kpoints=[[0, 0, 0], [0.5, 0, 0.5]])
    text = path.read_text()
    assert "calculation" in text and "'bands'" in text
    assert "K_POINTS crystal\n2\n0.0000000000 0.0000000000 0.0000000000 1.0" in text
    assert "nbnd" in text and "occupations" in text


# --- outputs feed the normalizers --------------------------------------------------------------

def test_band_structure_and_dos_documents_normalize():
    structure = st.silicon().as_dict()
    kpts, labels = outputs.kpath(structure, 5)
    n = len(kpts)
    eigen = np.stack([np.linspace(-6, -1, n), np.linspace(1, 4, n)], axis=1)[None, :, :]  # 1 spin, gap 2 eV
    bs = outputs.band_structure(structure, kpts, labels, eigen, efermi=0.0)
    doc = outputs.task_document(structure=structure, energy=None, forces=None, stress=None, efermi=0.0,
                                bandgap=outputs.band_gap(eigen, 0.0), objects={"bandstructure": bs})
    bands = normalize("band_structure", doc)
    assert not bands["is_metal"] and bands["band_gap"]["energy_ev"] == pytest.approx(2.0, abs=1e-6)
    dos_doc = outputs.task_document(structure=structure, energy=None, forces=None, stress=None, efermi=0.0,
                                    objects={"dos": outputs.density_of_states(eigen, [1.0] * n, 0.0)})
    dos = normalize("dos", dos_doc)
    assert len(dos["energies_ev"]) > 10 and max(dos["total"]["up"]) > 0


def test_band_gap_detects_metals():
    crossing = np.array([[[-1.0, 1.0], [0.5, 2.0]]])       # band 0 crosses the Fermi level
    assert outputs.band_gap(crossing, 0.0) == 0.0


# --- jobs with QEpy replaced ---------------------------------------------------------------

@pytest.fixture
def fake_qepy(monkeypatch):
    from ase.calculators.emt import EMT
    monkeypatch.setattr(qepy_runner, "calculator", lambda input_path, log_path: EMT())
    return monkeypatch


def test_scf_job_document(tmp_path, pseudo_root, fake_qepy, monkeypatch):
    monkeypatch.chdir(tmp_path)
    doc = jobs.qe_scf.original(copper().as_dict(), SETTINGS)
    assert (tmp_path / "pw_scf.in").exists()
    summary = normalize("summary", doc)
    assert summary["energy_ev"] is not None and summary["lattice"]["formula"] == "Cu"
    assert doc["dir_name"] == str(tmp_path) and doc["program"] == "qe"


def test_relax_job_records_steps(tmp_path, pseudo_root, fake_qepy, monkeypatch):
    monkeypatch.chdir(tmp_path)
    strained = copper()
    strained.apply_strain(0.03)
    doc = jobs.qe_relax.original(strained.as_dict(), SETTINGS)
    steps = normalize("convergence", doc)
    assert len(steps["energy_ev"]) >= 2 and steps["energy_ev"][-1] <= steps["energy_ev"][0]
    assert normalize("summary", doc)["lattice"]["a"] < strained.lattice.a


def test_relax_that_does_not_converge_fails_readably(tmp_path, pseudo_root, fake_qepy, monkeypatch):
    from backend.engines.workflow.error_messages import explain_failure
    from backend.engines.workflow.status import classify_failure
    monkeypatch.chdir(tmp_path)
    strained = copper()
    strained.apply_strain(0.08)
    with pytest.raises(RuntimeError) as err:
        jobs.qe_relax.original(strained.as_dict(), {**SETTINGS, "relax_steps": 1, "relax_fmax": 1e-6})
    outcome = classify_failure([str(err.value)])
    assert explain_failure(outcome, [str(err.value)])["title"] == "Geometry optimization did not converge"


class FakeCalc:
    def __init__(self, eigen, weights):
        self.eigen, self.weights = eigen, weights

    def get_eigenvalues(self, kpt, spin):
        return self.eigen[spin][kpt]

    def get_k_point_weights(self):
        return self.weights

    def get_fermi_level(self):
        return 0.0


def test_nscf_jobs(tmp_path, pseudo_root, monkeypatch):
    scf_dir = tmp_path / "scf"
    (scf_dir / "out" / "mp.save").mkdir(parents=True)
    (scf_dir / "pw_scf.out").write_text("     number of electrons       =         8.00\n")
    work = tmp_path / "nscf"
    work.mkdir()
    monkeypatch.chdir(work)
    calls = []

    def fake_run(input_path, log_path):
        calls.append(Path(input_path).read_text())

    structure = st.silicon().as_dict()
    n_path = len(outputs.kpath(structure, SETTINGS["band_line_density"])[0])
    monkeypatch.setattr(qepy_runner, "run_nscf", fake_run)
    monkeypatch.setattr(qepy_runner, "read_log", lambda p: type("A", (), {"calc": FakeCalc(
        [[[-3.0, -1.0, 1.5, 3.0]] * max(n_path, 4)], [1.0] * max(n_path, 4))})())
    bands = jobs.qe_nscf_bands.original(structure, SETTINGS, str(scf_dir), 0.2)
    assert (work / "out" / "mp.save").is_dir()            # the SCF charge density was copied
    assert "nbnd" in calls[0] and "K_POINTS crystal" in calls[0]
    assert normalize("band_structure", bands)["band_gap"]["energy_ev"] == pytest.approx(2.5)
    dos = jobs.qe_nscf_dos.original(structure, SETTINGS, str(scf_dir), None)
    assert normalize("dos", dos)["efermi_ev"] == 0.0


def test_nscf_without_scf_density_fails_clearly(tmp_path, pseudo_root, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError, match="SCF charge density"):
        jobs.qe_nscf_dos.original(st.silicon().as_dict(), SETTINGS, str(tmp_path / "missing"), None)


def test_qepy_is_never_imported_by_the_backend():
    import sys
    assert "qepy" not in sys.modules
