"""Custom (manual) workflows: definitions, versions, sharing and runs (next.md D)."""

import shutil
import uuid

import pytest

from backend.engines.workflow.custom import runners
from backend.engines.workflow.custom.builder import run_custom_step
from backend.engines.workflow.results.normalize import normalize
from shared.enums import UserRole

from . import structures as st
from .helpers import upload

W = "/api/v1/workflows"
QE = runners.QeRawRunner()


def qe_step(key, uses=(), calculation="scf", nodes=1):
    files = QE.template()
    files["pw.in"] = files["pw.in"].replace(
        "calculation = 'scf'", f"calculation = '{calculation}'"
    )
    return {
        "key": key,
        "label": key.upper(),
        "program_id": "qe",
        "method_id": "pbe",
        "files": files,
        "uses": [{"step": s, "output": o} for s, o in uses],
        "resources": {"nodes": nodes, "walltime_hours": 1},
    }


def two_steps():
    return [
        qe_step("scf"),
        qe_step(
            "bands",
            uses=[("scf", "structure"), ("scf", "charge_density")],
            calculation="bands",
        ),
    ]


@pytest.fixture
def expert(auth_client, catalog, gateway):
    client, user = auth_client("erin", role=UserRole.EXPERT)
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    return client, user, mid


def create(client, steps=None, name="Si bands"):
    return client.post(
        f"{W}/",
        {"name": name, "steps": two_steps() if steps is None else steps},
        format="json",
    )


def run(client, wf_id, mid, key=None, **extra):
    return client.post(
        f"{W}/{wf_id}/runs/",
        {"material_id": mid, **extra},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
    )


def generic_step(key, script="echo done\n", files=None, uses=()):
    return {
        "key": key,
        "label": key,
        "program_id": "generic",
        "method_id": None,
        "files": {
            "run.sh": script,
            **(files if files is not None else {"input.in": ""}),
        },
        "uses": [{"step": s, "output": o} for s, o in uses],
        "resources": {"nodes": 1, "walltime_hours": 1},
    }


def test_templates(expert, auth_client):
    client, *_ = expert
    programs = client.get(f"{W}/templates/").json()["programs"]
    assert (
        set(programs) == {"qe", "vasp", "generic"}
        and "{{ATOMIC_POSITIONS}}" in programs["qe"]["files"]["pw.in"]
    )
    assert programs["vasp"]["files"]["POSCAR"].strip() == "{{POSCAR}}"
    assert set(programs["generic"]["files"]) == {"run.sh", "input.in"} and programs[
        "generic"
    ]["required"] == ["run.sh"]
    assert (
        programs["qe"]["required"] == ["pw.in"]
        and programs["qe"]["max_files"] == runners.MAX_FILES
    )
    assert (
        "pw.out" in programs["qe"]["reserved"]
        and "jfremote_in.json" in programs["vasp"]["reserved"]
    )
    researcher, _ = auth_client("rita")
    assert set(researcher.get(f"{W}/templates/").json()["programs"]) == {"qe", "vasp"}


# --- generic (script) steps: experts and administrators only --------------------------


def test_generic_steps_for_experts_and_admins_only(expert, auth_client):
    client, *_ = expert
    steps = [
        qe_step("scf"),
        generic_step("post", files={"in.inp": "{{CIF}}"}, uses=[("scf", "structure")]),
    ]
    assert client.post(f"{W}/validate/", {"steps": steps}, format="json").json()[
        "valid"
    ]
    wf = create(client, steps).json()["workflow"]
    assert (
        wf["programs"] == ["generic", "qe"]
        and wf["steps"][1]["files"]["in.inp"] == "{{CIF}}"
    )
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    assert create(admin, steps).status_code == 201
    researcher, _ = auth_client("rita")
    for resp in (
        create(researcher, steps),
        researcher.post(f"{W}/validate/", {"steps": steps}, format="json"),
    ):
        assert "only be saved and run by experts and administrators" in str(resp.json())
    assert create(researcher, steps).status_code == 400


@pytest.mark.parametrize(
    "files, message",
    [
        ({}, "missing run.sh"),
        ({"run.sh": "", "input.in": ""}, "missing run.sh"),
        ({"run.sh": "x", "../evil": ""}, "invalid file name"),
        ({"run.sh": "x", "run.out": ""}, "invalid file name"),
        ({"run.sh": "x", **{f"f{i}": "" for i in range(10)}}, "at most 10 files"),
        ({"run.sh": "x", "submit.sh": ""}, "invalid file name"),
        (
            {"run.sh": "x", **{f"f{i}": "x" * 90_000 for i in range(5)}},
            "together are larger than",
        ),
    ],
)
def test_generic_step_files_are_checked(expert, files, message):
    client, *_ = expert
    step = {**generic_step("g"), "files": files}
    body = client.post(f"{W}/validate/", {"steps": [step]}, format="json").json()
    assert not body["valid"] and message in str(body["errors"]), body


@pytest.mark.parametrize(
    "steps, message",
    [
        ([], "at least one step"),
        (
            [
                qe_step("a", uses=[("b", "structure")]),
                qe_step("b", uses=[("a", "structure")]),
            ],
            "cycle",
        ),
        ([{**qe_step("a"), "program_id": "siesta"}], "cannot run hand-edited inputs"),
        ([{**qe_step("a"), "files": {}}], "missing pw.in"),
        ([qe_step("a", uses=[("zzz", "structure")])], "unknown step"),
        (
            [qe_step("a"), qe_step("b", uses=[("a", "wavefunction")])],
            "cannot use the wavefunction",
        ),
        ([qe_step("a", calculation="vc-relax")], "not supported in custom steps"),
        ([qe_step("Bad Key")], "key must be"),
        ([qe_step("a", nodes=999)], "nodes must be between"),
        ([qe_step("a"), qe_step("a")], "unique"),
    ],
)
def test_invalid_definitions_are_explained(expert, steps, message):
    client, *_ = expert
    resp = create(client, steps)
    assert resp.status_code == 400 and message in str(resp.json()), resp.json()
    check = client.post(f"{W}/validate/", {"steps": steps}, format="json").json()
    assert check["valid"] is False


def test_every_step_takes_several_input_files(expert):
    client, *_ = expert
    vasp = {
        "key": "v",
        "program_id": "vasp",
        "files": {**runners.VaspRawRunner().template(), "ICONST": "R 1 2 0\n"},
        "uses": [],
        "resources": {"nodes": 1, "walltime_hours": 1},
    }
    qe = qe_step("q")
    qe["files"].update({"notes.txt": "{{NAT}} atoms", "extra.dat": "1 2 3"})
    body = client.post(f"{W}/validate/", {"steps": [vasp, qe]}, format="json").json()
    assert body["valid"], body
    wf = create(client, [vasp, qe]).json()["workflow"]
    assert set(wf["steps"][1]["files"]) == {"pw.in", "notes.txt", "extra.dat"}
    bad = qe_step("b")
    bad["files"]["pw.out"] = ""
    body = client.post(f"{W}/validate/", {"steps": [bad]}, format="json").json()
    assert not body["valid"] and "invalid file name(s) pw.out" in str(body["errors"])


def test_result_files_pass_between_any_programs(expert):
    client, *_ = expert
    vasp = {
        "key": "v",
        "program_id": "vasp",
        "files": runners.VaspRawRunner().template(),
        "uses": [],
        "resources": {"nodes": 1, "walltime_hours": 1},
    }
    steps = [vasp, qe_step("q", uses=[("v", "files")])]
    body = client.post(f"{W}/validate/", {"steps": steps}, format="json").json()
    assert body["valid"] and body["plan"]["edges"] == [["v", "q"]], body
    wf = create(client, steps).json()["workflow"]
    assert wf["steps"][1]["uses"] == [{"step": "v", "output": "files"}]
    body = client.post(
        f"{W}/validate/",
        {"steps": [qe_step("q", uses=[("q", "files")])]},
        format="json",
    ).json()
    assert not body["valid"] and "unknown step" in str(body["errors"])


def test_copy_result_files_skips_bookkeeping_and_regenerated_outputs(tmp_path):
    a, b, work = tmp_path / "a", tmp_path / "b", tmp_path / "work"
    for d in (a, b, work):
        d.mkdir()
    (a / "CONTCAR").write_text("from a")
    (a / "shared.txt").write_text("a")
    (a / "jfremote_out.json").write_text("{}")
    (a / "output.cif").write_text("stale")
    (a / "sub").mkdir()
    (a / "sub" / "output.cif").write_text("nested is kept")
    (b / "shared.txt").write_text("b")
    upstream = {
        "charge_density": str(b),
        "files:a": str(a),
        "files:b": str(b),
        "_after_x": str(b),
    }
    assert runners.copy_result_files(upstream, work, runners.GenericScriptRunner()) == [
        "a",
        "b",
    ]
    assert (work / "CONTCAR").read_text() == "from a" and (
        work / "shared.txt"
    ).read_text() == "b"
    assert (
        not (work / "jfremote_out.json").exists() and not (work / "output.cif").exists()
    )
    assert (work / "sub" / "output.cif").read_text() == "nested is kept"
    with pytest.raises(FileNotFoundError, match="result files of step gone"):
        runners.copy_result_files(
            {"files:gone": str(tmp_path / "nope")}, work, runners.QeRawRunner()
        )


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_step_job_gets_result_files_and_its_inputs_win(tmp_path, monkeypatch):
    prev, work = tmp_path / "prev", tmp_path / "work"
    prev.mkdir()
    work.mkdir()
    (prev / "result.dat").write_text("42")
    (prev / "input.in").write_text("old")
    monkeypatch.chdir(work)
    files = {
        "run.sh": "cat result.dat input.in extra.in > seen.txt\n",
        "input.in": "new",
        "extra.in": "!",
    }
    run_custom_step.original(
        "generic", files, st.silicon().as_dict(), {"files:prev": str(prev)}, {}
    )
    assert (work / "seen.txt").read_text() == "42new!"


def test_built_flow_passes_result_file_directories(expert):
    from backend.engines.workflow.custom.builder import build_custom_workflow

    steps = [
        generic_step("a"),
        generic_step("b"),
        generic_step("c", uses=[("a", "files"), ("b", "files")]),
    ]
    built = build_custom_workflow(steps, st.silicon(), "wf", {})
    upstream = built.compute_jobs["c"][0].function_args[3]
    assert list(upstream) == ["files:a", "files:b"]


def test_charge_density_only_between_same_program(expert):
    client, *_ = expert
    vasp = {
        "key": "v",
        "program_id": "vasp",
        "files": runners.VaspRawRunner().template(),
        "uses": [],
        "resources": {"nodes": 1, "walltime_hours": 1},
    }
    resp = create(client, [vasp, qe_step("q", uses=[("v", "charge_density")])])
    assert resp.status_code == 400 and "same program" in str(resp.json())


def test_create_save_versions_duplicate_and_share(expert, auth_client):
    client, _, _ = expert
    wf = create(client).json()["workflow"]
    assert wf["version"] == 1 and wf["n_steps"] == 2 and wf["programs"] == ["qe"]
    steps = two_steps()
    steps[1]["label"] = "Band structure"
    saved = client.put(
        f"{W}/{wf['workflow_id']}/",
        {"steps": steps, "name": "Si bands v2"},
        format="json",
    ).json()
    assert saved["workflow"]["version"] == 2 and [
        v["version"] for v in saved["workflow"]["versions"]
    ] == [1, 2]
    copy = client.post(f"{W}/{wf['workflow_id']}/duplicate/").json()["workflow"]
    assert copy["name"] == "Si bands v2 (copy)" and copy["version"] == 1
    assert {w["workflow_id"] for w in client.get(f"{W}/").json()["results"]} == {
        wf["workflow_id"],
        copy["workflow_id"],
    }

    other, _ = auth_client("evan", role=UserRole.EXPERT)
    user, _ = auth_client("ursula")
    assert other.get(f"{W}/{wf['workflow_id']}/").status_code == 404
    assert (
        client.post(
            f"{W}/{wf['workflow_id']}/share/", {"usernames": ["ursula"]}, format="json"
        ).status_code
        == 400
    )
    client.post(
        f"{W}/{wf['workflow_id']}/share/", {"usernames": ["evan"]}, format="json"
    )
    assert (
        other.get(f"{W}/{wf['workflow_id']}/").json()["workflow"]["is_owner"] is False
    )
    assert (
        other.put(
            f"{W}/{wf['workflow_id']}/", {"steps": steps}, format="json"
        ).status_code
        == 404
    )
    assert user.get(f"{W}/{wf['workflow_id']}/").status_code == 404


def test_run_queues_a_wired_flow(expert, gateway):
    client, _, mid = expert
    wf = create(client).json()["workflow"]
    key = uuid.uuid4().hex
    resp = run(client, wf["workflow_id"], mid, key)
    assert resp.status_code == 201, resp.json()
    calc = resp.json()["calculation"]
    assert calc["status"] == "queued" and calc["kind"] == "custom" and calc["warnings"]
    assert calc["custom_workflow"] == {
        "workflow_id": wf["workflow_id"],
        "name": "Si bands",
        "version": 1,
    }
    flow, spec = gateway.submissions[0]
    assert [j.name for j in flow.jobs] == ["scf", "bands"]
    scf, bands = flow.jobs
    refs = [a for a in bands.function_args if hasattr(a, "uuid")] + [
        v for v in bands.function_args[3].values() if hasattr(v, "uuid")
    ]
    # structure and charge density come from scf
    assert {r.uuid for r in refs} == {scf.uuid}
    assert all(res["worker_kind"] == "single" for _, res in spec.job_resources)
    # replay: same calculation, nothing submitted twice
    again = run(client, wf["workflow_id"], mid, key)
    assert again.status_code == 200 and len(gateway.submissions) == 1
    assert (
        client.get(f"{W}/{wf['workflow_id']}/runs/").json()["results"][0][
            "calculation_id"
        ]
        == calc["calculation_id"]
    )


def test_users_runs_wait_for_approval(auth_client, catalog, gateway):
    client, _ = auth_client("ursula")
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    wf = create(client).json()["workflow"]
    calc = run(client, wf["workflow_id"], mid).json()["calculation"]
    assert calc["status"] == "pending_approval" and gateway.submissions == []
    admin, _ = auth_client("root", role=UserRole.ADMIN)
    resp = admin.post(f"/api/v1/admin/approvals/{calc['calculation_id']}/approve/")
    assert resp.status_code == 200 and resp.json()["calculation"]["status"] == "queued"
    assert [j.name for j in gateway.submissions[0][0].jobs] == ["scf", "bands"]


def test_run_needs_own_material_and_a_kept_version(expert, auth_client):
    client, _, mid = expert
    wf = create(client).json()["workflow"]
    assert run(client, wf["workflow_id"], "mat-nope").status_code == 400
    assert run(client, wf["workflow_id"], mid, version=7).status_code == 400
    stranger, _ = auth_client("evan", role=UserRole.EXPERT)
    assert run(stranger, wf["workflow_id"], mid).status_code == 404


def test_status_and_results_of_a_custom_run(expert, gateway):
    client, _, mid = expert
    wf = create(client).json()["workflow"]
    calc = run(client, wf["workflow_id"], mid).json()["calculation"]
    flow_uuid = next(iter(gateway.flows))
    gateway.set_jobs(flow_uuid, lambda j: True, "COMPLETED")
    gateway.set_flow(flow_uuid, "COMPLETED")
    from backend.engines.workflow.adapters.qe.outputs import task_document

    gateway.set_output(
        flow_uuid,
        lambda j: j.name == "scf",
        task_document(
            structure=st.silicon().as_dict(),
            energy=-310.5,
            forces=None,
            stress=None,
            efermi=6.1,
        ),
    )
    detail = client.get(f"/api/v1/calculations/{calc['calculation_id']}/").json()[
        "calculation"
    ]
    assert detail["status"] == "completed" and set(detail["completed_properties"]) == {
        "scf",
        "bands",
    }
    results = client.get(
        f"/api/v1/calculations/{calc['calculation_id']}/results/"
    ).json()
    assert results["stages"]["scf"]["energy_ev"] == -310.5


# --- runners --------------------------------------------------------------------------


def test_qe_runner_fills_placeholders():
    filled = QE.fill(
        QE.template(), st.silicon().as_dict(), "/pseudo/SSSP", {"Si": "Si.upf"}
    )["pw.in"]
    assert (
        "{{" not in filled
        and "nat = 8" in filled
        and "ATOMIC_SPECIES\n  Si 28.0855 Si.upf" in filled
    )
    assert "CELL_PARAMETERS angstrom" in filled and "ATOMIC_POSITIONS crystal" in filled
    with pytest.raises(runners.StepInputError, match="Unknown placeholder"):
        QE.fill({"pw.in": "{{NOPE}}"}, st.silicon().as_dict(), "/p", {"Si": "Si.upf"})


def test_qe_step_job_with_pw_replaced(tmp_path, pseudo_root, monkeypatch):
    from ase.calculators.emt import EMT

    from backend.engines.workflow.adapters.qe import pw_runner

    from .test_qe_adapter import copper

    lib = pseudo_root
    (lib / "Cu.pbe.UPF").write_text("fake")
    monkeypatch.setattr(pw_runner, "calculator", lambda input_path, log_path: EMT())
    monkeypatch.chdir(tmp_path)
    doc = run_custom_step.original(
        "qe",
        QE.template(),
        copper().as_dict(),
        {},
        {"pseudo_family": "SSSP_efficiency"},
    )
    assert "{{" not in (tmp_path / "pw.in").read_text()
    assert normalize("summary", doc)["energy_ev"] is not None


def test_vasp_runner_fills_poscar():
    vasp = runners.VaspRawRunner()
    filled = vasp.fill(vasp.template(), st.silicon().as_dict())
    assert "Si" in filled["POSCAR"] and "{{" not in filled["POSCAR"]
    assert vasp.check({"POTCAR": "x"})


def test_generic_runner_fills_placeholders():
    g = runners.GenericScriptRunner()
    filled = g.fill(
        {
            "run.sh": "echo {{FORMULA}} {{NAT}}",
            "a.cif": "{{CIF}}",
            "p": "{{POSCAR}}",
            "x": "{{XYZ}}",
        },
        st.silicon().as_dict(),
    )
    assert filled["run.sh"] == "echo Si 8" and "_cell_length_a" in filled["a.cif"]
    assert "Si" in filled["p"] and filled["x"].startswith("8")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_generic_step_job_runs_the_script(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = "set -e\ncp in.cif output.cif\necho hi\n"
    doc = run_custom_step.original(
        "generic",
        {"run.sh": script, "in.cif": "{{CIF}}"},
        st.silicon().as_dict(),
        {},
        {},
    )
    assert (tmp_path / "run.out").read_text().strip() == "hi"
    assert len(doc["output"]["structure"]["sites"]) == 8 and doc["dir_name"] == str(
        tmp_path
    )
    with pytest.raises(RuntimeError, match="exited with status 3"):
        run_custom_step.original(
            "generic",
            {"run.sh": "echo boom >&2; exit 3"},
            st.silicon().as_dict(),
            {},
            {},
        )


def test_validate_returns_a_plan_preview(expert):
    client, *_ = expert
    body = client.post(f"{W}/validate/", {"steps": two_steps()}, format="json").json()
    assert body["valid"] and body["plan"]["edges"] == [["scf", "bands"]]
    assert body["plan"]["estimate"]["total_core_hours"] > 0


def test_qe_structure_import_writes_species_and_positions():
    imported = QE.import_structure(QE.template(), st.rocksalt().as_dict())["pw.in"]
    assert "{{ATOMIC_POSITIONS}}" not in imported and "{{NAT}}" not in imported
    assert (
        "ATOMIC_SPECIES\n  Cl 35.4530 {{PSEUDO_CL}}\n  Na 22.9898 {{PSEUDO_NA}}"
        in imported
    )
    assert (
        "ATOMIC_POSITIONS crystal\n  Na 0.0000000000" in imported
        and "ibrav = 0" in imported
    )
    assert imported.index("ATOMIC_POSITIONS") < imported.index("K_POINTS")
    # replaces, not appends
    again = QE.import_structure({"pw.in": imported}, st.silicon().as_dict())["pw.in"]
    assert (
        again.count("ATOMIC_POSITIONS") == 1
        and "Na" not in again
        and "nat = 8" in again
    )
    assert (
        QE.written_species({"pw.in": again}) == ["Si"] * 8
        and QE.written_species(QE.template()) is None
    )
    filled = QE.fill({"pw.in": again}, st.silicon().as_dict(), "/p", {"Si": "Si.upf"})[
        "pw.in"
    ]
    assert "{{" not in filled and "Si 28.0855 Si.upf" in filled
    # imported Na/Cl, but the run is silicon
    with pytest.raises(runners.StepInputError):
        QE.fill({"pw.in": imported}, st.silicon().as_dict(), "/p", {"Si": "Si.upf"})


def test_import_structure_endpoint_and_run_check(expert, auth_client):
    client, _, mid = expert
    resp = client.post(
        f"{W}/import-structure/",
        {"program_id": "qe", "material_id": mid, "files": QE.template()},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    body = resp.json()
    assert body["material"]["species"] == [{"element": "Si", "count": 8}]
    assert "Si 0.0000000000" in body["files"]["pw.in"]
    assert (
        client.post(
            f"{W}/import-structure/",
            {"program_id": "generic", "material_id": mid, "files": {}},
            format="json",
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"{W}/import-structure/",
            {"program_id": "qe", "material_id": "mat-nope", "files": {}},
            format="json",
        ).status_code
        == 400
    )
    # a step with the imported structure runs on that material, and is refused on
    # another one
    step = {**qe_step("scf"), "files": body["files"]}
    wf = create(client, [step]).json()["workflow"]
    assert run(client, wf["workflow_id"], mid).status_code == 201
    salt = upload(client, "nacl.cif", st.cif(st.rocksalt())).json()["material"][
        "material_id"
    ]
    refused = run(client, wf["workflow_id"], salt)
    assert refused.status_code == 400 and "different structure" in str(refused.json())
    # a step that takes its structure from an earlier one must keep the placeholder
    bad = [
        qe_step("scf"),
        {
            **qe_step("bands", uses=[("scf", "structure")], calculation="bands"),
            "files": body["files"],
        },
    ]
    assert "placeholder" in str(create(client, bad).json())


def test_vasp_structure_import_writes_poscar(expert):
    vasp = runners.VaspRawRunner()
    imported = vasp.import_structure(vasp.template(), st.rocksalt().as_dict())
    assert (
        imported["INCAR"] == vasp.template()["INCAR"]
        and "{{POSCAR}}" not in imported["POSCAR"]
    )
    lines = imported["POSCAR"].splitlines()
    assert (
        lines[5].split() == ["Na", "Cl"]
        and vasp.written_species(imported) == ["Na"] * 4 + ["Cl"] * 4
    )
    again = vasp.import_structure(imported, st.silicon().as_dict())
    assert (
        vasp.written_species(again) == ["Si"] * 8
        and vasp.written_species(vasp.template()) is None
    )
    # run as written
    assert vasp.fill(again, st.silicon().as_dict())["POSCAR"] == again["POSCAR"]
    client, _, mid = expert
    body = client.post(
        f"{W}/import-structure/",
        {"program_id": "vasp", "material_id": mid, "files": vasp.template()},
        format="json",
    ).json()
    step = {
        "key": "static",
        "label": "Static",
        "program_id": "vasp",
        "method_id": None,
        "files": body["files"],
        "uses": [],
        "resources": {"nodes": 1, "walltime_hours": 1},
    }
    wf = create(client, [step]).json()["workflow"]
    assert run(client, wf["workflow_id"], mid).status_code == 201
    salt = upload(client, "nacl.cif", st.cif(st.rocksalt())).json()["material"][
        "material_id"
    ]
    refused = run(client, wf["workflow_id"], salt)
    assert refused.status_code == 400 and "POSCAR holds a different structure" in str(
        refused.json()
    )
    chained = [
        {**step, "key": "relax"},
        {**step, "uses": [{"step": "relax", "output": "structure"}]},
    ]
    assert "POSCAR must keep" in str(create(client, chained).json())
