"""Phase 4: result normalization (real atomate2 outputs + pymatgen-built DFT
documents), result retrieval and caching through the API, and the job file browser."""

import contextlib
import gzip
import json
from pathlib import Path

import numpy as np
import pytest
from django.conf import settings

from backend.common.db import collection
from backend.engines.workflow.results import normalize as nz
from backend.integrations.mongodb.collections import AUDIT_LOGS, RESULTS
from shared.enums import UserRole

from . import structures as st
from .helpers import complete_flow, detail, req, submitted, vasp_task

DATA = Path(__file__).parent / "data"


def fixture(name: str) -> dict:
    """Real atomate2 0.1.7 outputs (Cu, ASE EMT force field), trimmed; see
    tests/backend/data."""
    with gzip.open(DATA / f"{name}.json.gz", "rt", encoding="utf8") as fh:
        return json.load(fh)


# --- normalization --------------------------------------------------------------------


def test_force_field_relaxation_summary_and_convergence():
    doc = fixture("ff_relax")
    summary = nz.normalize("summary", doc)
    assert summary["energy_ev"] == pytest.approx(-0.02766, abs=1e-4)
    assert summary["lattice"]["a"] == pytest.approx(3.596, abs=1e-3)
    assert (
        summary["lattice"]["spacegroup"]["symbol"] == "Fm-3m"
        and summary["program"] == "EMT"
    )
    conv = nz.normalize("convergence", doc)
    assert (
        conv["step"][0] == 1
        and len(conv["energy_ev"]) == len(conv["max_force_ev_per_angstrom"]) >= 2
    )
    # fcc Cu: forces vanish by symmetry, the cell relaxes
    assert conv["energy_ev"][-1] <= conv["energy_ev"][0]


def test_elastic_from_real_atomate2_document():
    e = nz.normalize("elastic", fixture("ff_elastic"))
    c = np.asarray(e["voigt_gpa"])
    assert (
        c.shape == (6, 6)
        and c[0, 0] == pytest.approx(168.4, abs=0.5)
        and c[3, 3] == pytest.approx(87.2, abs=0.5)
    )
    assert e["derived"]["k_vrh"] == pytest.approx(131.9, abs=0.5)


def test_eos_from_real_atomate2_document():
    e = nz.normalize("eos", fixture("ff_eos"))["datasets"]["relax"]
    assert len(e["volume"]) == 6 and e["volume"] == sorted(e["volume"])
    bm = e["fits"]["birch_murnaghan"]
    assert (
        bm["b0_gpa"] == pytest.approx(133.4, abs=0.5)
        and len(bm["curve"]["volume"]) == 100
    )


def test_phonons_from_real_atomate2_document():
    p = nz.normalize("phonons", fixture("ff_phonons"))
    assert p["has_imaginary_modes"] is False and p["unit"] == "THz"
    assert "Γ" in p["bands"]["ticks"]["labels"]
    fmax = max(
        max(max(b) for b in seg["frequencies"]) for seg in p["bands"]["segments"]
    )
    assert 7 < fmax < 9
    assert len(p["dos"]["frequencies"]) == len(p["dos"]["densities"])
    assert len(p["thermo"]["temperature_k"]) == len(p["thermo"]["heat_capacity"]) > 10


@pytest.mark.parametrize(
    "objects_key,bs_key",
    [
        ("vasp_objects", "bandstructure"),
        ("cp2k_objects", "band_structure"),
        ("aims_objects", "band_structure"),
    ],
)
def test_band_structure_and_dos_for_each_program_layout(objects_key, bs_key):
    doc = vasp_task(st.silicon(), objects_key=objects_key, bs_key=bs_key)
    bs = nz.normalize("band_structure", doc)
    assert (
        bs["efermi_ev"] == 5.0
        and bs["is_metal"] is False
        and bs["band_gap"]["energy_ev"] > 0
    )
    assert bs["segments"] and all(seg["energies"]["up"] for seg in bs["segments"])
    lo, hi = nz.ENERGY_WINDOW_EV
    for seg in bs["segments"]:
        for band in seg["energies"]["up"]:
            # bands outside the window are dropped
            assert max(band) >= lo and min(band) <= hi
    assert "Γ" in bs["ticks"]["labels"]
    d = nz.normalize("dos", doc)
    assert len(d["energies_ev"]) <= nz.MAX_DOS_POINTS and min(d["energies_ev"]) >= lo
    assert set(d["elements"]) == {"Si"} and {"s", "p"} <= set(d["orbitals"])


def test_task_summary_reads_calculation_output():
    s = nz.normalize("summary", vasp_task(st.silicon()))
    assert (
        s["energy_ev"] == -43.4
        and s["bandgap_ev"] == 0.6
        and s["efermi_ev"] == 5.0
        and s["is_metal"] is False
    )
    assert s["max_force_ev_per_angstrom"] == pytest.approx(0.01)
    assert nz.normalize("convergence", vasp_task(st.silicon()))["energy_ev"] == [
        -43.0,
        -43.4,
    ]


def test_dielectric_and_optics():
    eps_e = [[11.9, 0, 0], [0, 11.9, 0], [0, 0, 11.9]]
    eps_i = [[0.5, 0, 0], [0, 0.5, 0], [0, 0, 0.5]]
    doc = {
        "calcs_reversed": [
            {
                "output": {
                    "epsilon_static": eps_e,
                    "epsilon_ionic": eps_i,
                    "outcar": {"born": [[[1, 0, 0], [0, 1, 0], [0, 0, 1]]] * 2},
                    "frequency_dependent_dielectric": {
                        "energy": [0.0, 1.0, 2.0],
                        "real": [[11.9] * 6, [12.5] * 6, [14.0] * 6],
                        "imaginary": [[0.0] * 6, [0.1] * 6, [2.0] * 6],
                    },
                }
            }
        ]
    }
    d = nz.normalize("dielectric", doc)
    assert d["epsilon_total"][0][0] == pytest.approx(12.4) and d[
        "epsilon_poly"
    ] == pytest.approx(12.4)
    assert len(d["born_charges"]) == 2
    o = nz.normalize("optics", doc)
    assert (
        o["energy_ev"] == [0.0, 1.0, 2.0]
        and o["real"][2] == 14.0
        and o["imaginary"][1] == 0.1
    )


def test_missing_data_raises_normalization_error():
    with pytest.raises(nz.NormalizationError):
        nz.normalize("band_structure", {"output": {}})
    with pytest.raises(nz.NormalizationError):
        nz.normalize("eos", {"relax": {}})


# --- retrieval through the API --------------------------------------------------------


def test_results_are_normalized_once_and_cached(setup, gateway):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["band_structure", "dos"]))
    complete_flow(
        gateway,
        {
            "relax": vasp_task(st.silicon()),
            "static": vasp_task(st.silicon()),
            "nscf_line": vasp_task(st.silicon()),
            "nscf_uniform": vasp_task(st.silicon()),
        },
    )
    assert detail(client, calc["calculation_id"])["status"] == "completed"
    url = f"/api/v1/calculations/{calc['calculation_id']}"
    body = client.get(f"{url}/results/").json()
    assert body["headline_stage"] == "static" and body["energy_ev"] == -43.4
    assert body["band_gap"]["energy_ev"] > 0 and body["errors"] == []
    assert {"band_structure", "dos", "convergence"} <= set(body["available"])
    assert body["lattice"]["initial"]["a"] == pytest.approx(5.43, abs=0.01)
    loads = gateway.calls["output"]
    client.get(f"{url}/results/")
    assert gateway.calls["output"] == loads  # cached: no second jobstore read
    bands = client.get(f"{url}/bands/").json()
    assert (
        bands["kind"] == "band_structure" and bands["items"][0]["stage"] == "nscf_line"
    )
    assert client.get(f"{url}/dos/").json()["items"][0]["data"]["elements"]
    assert "dir_name" not in json.dumps(client.get(f"{url}/results/summary/").json())
    structures = client.get(f"{url}/structures/").json()
    assert (
        structures["initial"]["@class"] == "Structure"
        and structures["final_stage"] == "relax"
    )
    assert client.get(f"{url}/results/nonsense/").status_code == 404


def test_retried_job_is_read_again(setup, gateway):
    """A failed job that is rerun gets a new run index; its new output must be read."""
    client, _, mid = setup
    calc = submitted(
        client, req(mid, ["band_structure"], profile="custom", relax_first=False)
    )
    cid = calc["calculation_id"]
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: j.name == "static", "COMPLETED")
    gateway.set_jobs(
        flow, lambda j: j.name == "nscf_line", "FAILED", error="EDDDAV error"
    )
    gateway.set_flow(flow, "FAILED")
    gateway.set_output(flow, lambda j: j.name == "static", vasp_task(st.silicon()))
    assert detail(client, cid)["status"] in ("failed", "partially_completed")
    assert (
        "band_structure"
        not in client.get(f"/api/v1/calculations/{cid}/results/").json()["available"]
    )

    assert client.post(f"/api/v1/calculations/{cid}/retry/").status_code == 200
    job = next(j for j in gateway.flows[flow]["jobs"].values() if j.name == "nscf_line")
    job.index = 2
    gateway.set_jobs(flow, lambda j: j.name == "nscf_line", "COMPLETED")
    gateway.set_flow(flow, "COMPLETED")
    gateway.outputs[job.uuid, 2] = vasp_task(st.silicon())
    assert detail(client, cid)["status"] == "completed"
    body = client.get(f"/api/v1/calculations/{cid}/results/").json()
    assert "band_structure" in body["available"] and body["errors"] == []
    source = collection(RESULTS).find_one(
        {"calculation_id": cid, "kind": "band_structure"}
    )["source"]
    assert source == {"uuid": job.uuid, "index": 2}


def test_broken_output_is_reported_not_raised(setup, gateway):
    client, _, mid = setup
    calc = submitted(
        client, req(mid, ["band_structure"], profile="custom", relax_first=False)
    )
    complete_flow(
        gateway, {"static": vasp_task(st.silicon()), "nscf_line": {"output": {}}}
    )
    detail(client, calc["calculation_id"])
    body = client.get(f"/api/v1/calculations/{calc['calculation_id']}/results/").json()
    assert any(e["kind"] == "band_structure" for e in body["errors"])
    assert (
        collection(RESULTS).count_documents({"calculation_id": calc["calculation_id"]})
        >= 2
    )


def test_results_hidden_from_other_users(setup, gateway, auth_client):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"]))
    other, _ = auth_client("mallory")
    for path in (
        "results/",
        "results/dos/",
        "structures/",
        "files/",
        "files/abc/download/",
    ):
        assert (
            other.get(
                f"/api/v1/calculations/{calc['calculation_id']}/{path}"
            ).status_code
            == 404
        )


# --- files ----------------------------------------------------------------------------


@pytest.fixture
def run_dirs(tmp_path, gateway, monkeypatch):
    root = tmp_path / "work"
    run = root / "ab" / "cd" / "job_1"
    (run / "sub").mkdir(parents=True)
    (run / "INCAR").write_bytes(b"ENCUT = 520\n")
    (run / "OUTCAR").write_bytes(b"free energy TOTEN = -43.4 eV\n")
    (run / "vasprun.xml.gz").write_bytes(b"\x1f\x8b fake")
    (run / "POTCAR").write_text("licensed")
    (run / "POTCAR.spec").write_text("Si")
    (run / "queue.err").write_text("")
    (run / "sub" / "custodian.json").write_text("[]")
    (run / ".hidden").write_text("x")
    outside = tmp_path / "secret.txt"
    outside.write_text("do not serve")
    with contextlib.suppress(OSError):  # symlinks may need privileges on Windows
        (run / "escape.txt").symlink_to(outside)
    gateway.roots = [str(root)]
    monkeypatch.setitem(settings.RESULTS, "FILE_ROOTS", [])
    return run


def test_file_listing_and_download(setup, gateway, run_dirs):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    complete_flow(gateway, {"static": vasp_task(st.silicon())}, run_dir=run_dirs)
    detail(client, calc["calculation_id"])
    url = f"/api/v1/calculations/{calc['calculation_id']}/files/"
    body = client.get(url).json()
    names = {f["name"]: f for f in body["files"]}
    assert body["available"] is True
    assert {
        "INCAR",
        "OUTCAR",
        "vasprun.xml.gz",
        "queue.err",
        "sub/custodian.json",
    } <= set(names)
    # licensed, hidden, outside
    assert not {"POTCAR", "POTCAR.spec", ".hidden", "escape.txt"} & set(names)
    assert (
        names["INCAR"]["category"] == "input"
        and names["OUTCAR"]["category"] == "output"
    )
    assert (
        names["queue.err"]["category"] == "log"
        and names["sub/custodian.json"]["category"] == "log"
    )
    assert str(run_dirs) not in json.dumps(body)
    resp = client.get(f"{url}{names['OUTCAR']['file_id']}/download/")
    assert (
        resp.status_code == 200
        and b"".join(resp.streaming_content) == b"free energy TOTEN = -43.4 eV\n"
    )
    assert "attachment" in resp["Content-Disposition"]
    assert client.get(f"{url}{'f' * 32}/download/").status_code == 404


def test_run_dirs_outside_allowed_roots_are_not_listed(
    setup, gateway, run_dirs, tmp_path
):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    gateway.roots = [str(tmp_path / "elsewhere")]
    (tmp_path / "elsewhere").mkdir()
    complete_flow(gateway, {"static": vasp_task(st.silicon())}, run_dir=run_dirs)
    detail(client, calc["calculation_id"])
    body = client.get(f"/api/v1/calculations/{calc['calculation_id']}/files/").json()
    assert body["files"] == [] and "not accessible" in body["note"]


def test_large_files_are_refused(setup, gateway, run_dirs, monkeypatch):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    complete_flow(gateway, {"static": vasp_task(st.silicon())}, run_dir=run_dirs)
    detail(client, calc["calculation_id"])
    monkeypatch.setitem(settings.RESULTS, "MAX_DOWNLOAD_BYTES", 5)
    url = f"/api/v1/calculations/{calc['calculation_id']}/files/"
    fid = next(
        f["file_id"] for f in client.get(url).json()["files"] if f["name"] == "OUTCAR"
    )
    assert client.get(f"{url}{fid}/download/").status_code == 413


def _listed(client, url):
    return {f["name"]: f for f in client.get(url).json()["files"]}


def test_owner_deletes_files_of_a_finished_calculation(
    setup, gateway, run_dirs, auth_client, tmp_path
):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    calc_id = calc["calculation_id"]
    complete_flow(gateway, {"static": vasp_task(st.silicon())}, run_dir=run_dirs)
    detail(client, calc_id)
    url = f"/api/v1/calculations/{calc_id}/files/"
    assert client.get(url).json()["can_delete"] is True
    names = _listed(client, url)

    resp = client.delete(f"{url}{names['OUTCAR']['file_id']}/")
    assert resp.status_code == 200 and resp.json()["deleted"] == "OUTCAR"
    assert not (run_dirs / "OUTCAR").exists() and (run_dirs / "INCAR").exists()
    assert "OUTCAR" not in _listed(client, url)
    # gone, unknown or malformed ids are 404
    assert client.delete(f"{url}{names['OUTCAR']['file_id']}/").status_code == 404
    assert client.delete(f"{url}{'f' * 32}/").status_code == 404
    assert client.delete(f"{url}..%2Fx/").status_code == 404
    audit = collection(AUDIT_LOGS).find_one({"action": "calculation.file_deleted"})
    assert audit["details"]["file"] == "OUTCAR"

    # a user it is shared with may look but not delete; strangers get 404
    reader, _ = auth_client("erin", role=UserRole.EXPERT)
    client.post(
        f"/api/v1/calculations/{calc_id}/share/",
        {"usernames": ["erin"]},
        format="json",
    )
    assert reader.get(url).json()["can_delete"] is False
    incar = names["INCAR"]["file_id"]
    assert reader.delete(f"{url}{incar}/").status_code == 409
    stranger, _ = auth_client("mallory")
    assert stranger.delete(f"{url}{incar}/").status_code == 404
    assert (run_dirs / "INCAR").exists()


def test_deleting_a_symlinked_file_keeps_its_target(setup, gateway, run_dirs):
    client, _, mid = setup
    target = run_dirs / "sub" / "custodian.json"
    link = run_dirs / "linked.json"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks are not available")
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    complete_flow(gateway, {"static": vasp_task(st.silicon())}, run_dir=run_dirs)
    detail(client, calc["calculation_id"])
    url = f"/api/v1/calculations/{calc['calculation_id']}/files/"
    fid = _listed(client, url)["linked.json"]["file_id"]
    assert client.delete(f"{url}{fid}/").status_code == 200
    assert not link.is_symlink() and target.exists()


def test_files_of_a_running_calculation_cannot_be_deleted(setup, gateway, run_dirs):
    client, _, mid = setup
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: True, "RUNNING")
    gateway.set_output(flow, lambda j: True, {}, run_dir=run_dirs)
    gateway.set_flow(flow, "RUNNING")
    assert detail(client, calc["calculation_id"])["status"] == "running"
    url = f"/api/v1/calculations/{calc['calculation_id']}/files/"
    listing = client.get(url).json()
    assert listing["can_delete"] is False
    fid = next(f["file_id"] for f in listing["files"] if f["name"] == "OUTCAR")
    assert client.delete(f"{url}{fid}/").status_code == 409
    assert (run_dirs / "OUTCAR").exists()


def test_owner_deletes_a_folder_of_a_run_directory(
    setup, gateway, run_dirs, auth_client, tmp_path
):
    client, _, mid = setup
    (run_dirs / "sub" / "deeper").mkdir()
    (run_dirs / "sub" / "deeper" / "wfc1.dat").write_bytes(b"x" * 10)
    outside = tmp_path / "keep"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep")
    (run_dirs / "sub" / "link-out").symlink_to(outside)
    calc = submitted(client, req(mid, ["static"], profile="custom", relax_first=False))
    calc_id = calc["calculation_id"]
    complete_flow(gateway, {"static": vasp_task(st.silicon())}, run_dir=run_dirs)
    detail(client, calc_id)
    url = f"/api/v1/calculations/{calc_id}/files/"
    names = _listed(client, url)
    deep = names["sub/deeper/wfc1.dat"]["file_id"]

    # only folders above the named file, inside the run directory
    for bad in ("", "..", "sub/deeper/wfc1.dat", "INCAR", "../ab", "sub/../sub", ".x"):
        resp = client.delete(f"{url}{deep}/folder/", QUERY_STRING=f"path={bad}")
        assert resp.status_code == 404, bad
    reader, _ = auth_client("erin", role=UserRole.EXPERT)
    client.post(
        f"/api/v1/calculations/{calc_id}/share/", {"usernames": ["erin"]}, format="json"
    )
    assert (
        reader.delete(f"{url}{deep}/folder/", QUERY_STRING="path=sub").status_code
        == 409
    )

    resp = client.delete(f"{url}{deep}/folder/", QUERY_STRING="path=sub/")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": "sub", "stage": "static", "files": 2}
    assert not (run_dirs / "sub").exists() and (run_dirs / "INCAR").exists()
    assert (outside / "precious.txt").exists()  # links inside are not followed
    assert not any(n.startswith("sub/") for n in _listed(client, url))
    audit = collection(AUDIT_LOGS).find_one({"action": "calculation.folder_deleted"})
    assert audit["details"]["folder"] == "sub" and audit["details"]["files"] == 2
    # the file (and so its folder) is gone now
    assert (
        client.delete(f"{url}{deep}/folder/", QUERY_STRING="path=sub").status_code
        == 404
    )
