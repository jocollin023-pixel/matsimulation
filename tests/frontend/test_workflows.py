"""Custom workflow pages (next.md D)."""

import base64
import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import workflows as cb
from frontend.pages import workflows as pages

from .conftest import USER, token_pair

TEMPLATES = {
    "qe": {
        "files": {"pw.in": "&CONTROL\n/\n{{ATOMIC_POSITIONS}}\n"},
        "outputs": ["structure", "charge_density"],
        "consumes": ["structure", "charge_density"],
        "placeholders": ["ATOMIC_POSITIONS"],
    },
    "vasp": {
        "files": {"INCAR": "", "KPOINTS": "", "POSCAR": "{{POSCAR}}"},
        "outputs": ["structure", "charge_density", "wavefunction"],
        "consumes": ["structure", "charge_density", "wavefunction"],
        "placeholders": ["POSCAR"],
    },
}
STEPS = [
    {
        "key": "scf",
        "label": "SCF",
        "program_id": "qe",
        "files": {"pw.in": "scf input"},
        "uses": [],
        "resources": {"nodes": 1, "walltime_hours": 1},
    },
    {
        "key": "bands",
        "label": "Bands",
        "program_id": "qe",
        "files": {"pw.in": "bands input"},
        "uses": [{"step": "scf", "output": "charge_density"}],
        "resources": {"nodes": 2, "walltime_hours": 3},
    },
]
WORKFLOW = {
    "workflow_id": "wf-1",
    "name": "Si bands",
    "version": 2,
    "is_owner": True,
    "owner": "alice",
    "shared_with": [],
    "steps": STEPS,
    "programs": ["qe"],
    "n_steps": 2,
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/workflows"):
        auth_session.login_session(token_pair(), USER)
        yield


def states(steps):
    """The pattern-matching (ids, values) the editor's inputs would send for
    ``steps``."""
    field_ids, field_values, file_ids, file_values, uses_ids, uses_values = (
        [],
        [],
        [],
        [],
        [],
        [],
    )
    fname_ids, fname_values = [], []
    for i, s in enumerate(steps):
        for field, value in (
            ("key", s["key"]),
            ("label", s["label"]),
            ("nodes", s["resources"]["nodes"]),
            ("walltime", s["resources"]["walltime_hours"]),
        ):
            field_ids.append({"type": "wf-field", "index": i, "field": field})
            field_values.append(value)
        for name, text in s["files"].items():
            file_ids.append({"type": "wf-file", "index": i, "file": name})
            file_values.append(text)
            if name not in cb.REQUIRED[s["program_id"]]:
                fname_ids.append({"type": "wf-fname", "index": i, "file": name})
                fname_values.append(name)
        uses_ids.append({"type": "wf-uses", "index": i})
        uses_values.append([f"{u['step']}:{u['output']}" for u in s["uses"]])
    return (
        field_ids,
        field_values,
        file_ids,
        file_values,
        uses_ids,
        uses_values,
        fname_ids,
        fname_values,
    )


def test_layouts(logged_in):
    assert "wf-list-body" in _render(pages.list_layout())
    editor = _render(pages.editor_layout("new"))
    assert "wf-step-cards" in editor and "run as written" in editor


def test_add_generic_step_only_for_experts_and_admins(app):
    with app.server.test_request_context("/workflows/new"):
        auth_session.login_session(token_pair(), USER)
        assert "+ Add step" not in _render(pages.editor_layout("new"))
        for role in ("expert", "admin"):
            auth_session.login_session(token_pair(), {**USER, "role": role})
            editor = _render(pages.editor_layout("new"))
            assert "+ Add step" in editor and '"program": "generic"' in editor


GENERIC = {
    "key": "post",
    "label": "Post",
    "program_id": "generic",
    "files": {"run.sh": "my_code < input.in", "input.in": "x = 1"},
    "uses": [],
    "resources": {"nodes": 1, "walltime_hours": 1},
}


GENERIC_TEMPLATE = {
    "files": {"run.sh": "", "input.in": ""},
    "required": ["run.sh"],
    "outputs": ["structure"],
    "consumes": ["structure"],
    "placeholders": ["CIF"],
    "max_files": 10,
    "max_file_bytes": 100_000,
    "reserved": ["run.out", "submit.sh"],
}


def test_generic_step_card_and_file_rename():
    templates = {**TEMPLATES, "generic": GENERIC_TEMPLATE}
    out = _render(cb.render_cards([*STEPS[:1], GENERIC], templates))
    assert "Step 2 \\u00b7 Generic" in out and "output.cif" in out and "wf-fname" in out
    assert '"file": "input.in"' in out and "+ Add file" in out and "Upload files" in out
    *head, fname_ids, fname_values = states([GENERIC])
    renamed = cb.collect_steps([GENERIC], *head, fname_ids, ["cp2k.inp"])
    assert renamed[0]["files"] == {"run.sh": "my_code < input.in", "cp2k.inp": "x = 1"}
    # a clash with another file and empty names are ignored
    for bad in (
        "run.sh",
        "",
        None,
    ):
        kept = cb.collect_steps([GENERIC], *head, fname_ids, [bad])
        assert kept[0]["files"] == GENERIC["files"]


def test_every_step_lists_its_own_files_with_name_and_remove():
    step = {**STEPS[0], "files": {"pw.in": "scf", "notes.txt": "n", "extra.dat": "1"}}
    out = _render(cb.render_cards([step], TEMPLATES))
    # pw.in is fixed
    assert (
        out.count('"type": "wf-fname"') == 2 and out.count('"type": "wf-rmfile"') == 2
    )
    assert "3 of at most 10" in out
    *head, fname_ids, fname_values = states([step])
    swapped = cb.collect_steps([step], *head, fname_ids, ["extra.dat", "notes.txt"])
    # renaming onto another file's name is refused
    assert swapped[0]["files"] == step["files"]


def _ctx(monkeypatch, trigger, value=1):
    monkeypatch.setattr(
        cb,
        "ctx",
        type(
            "Ctx",
            (),
            {"triggered_id": trigger, "triggered": [{"prop_id": "x", "value": value}]},
        )(),
    )


def _data_url(text: bytes) -> str:
    return "data:text/plain;base64," + base64.b64encode(text).decode()


def test_add_upload_and_remove_files(monkeypatch):
    templates = {**TEMPLATES, "generic": GENERIC_TEMPLATE}
    steps = [{**GENERIC, "files": {"run.sh": "go", "input.in": "x"}}]
    typed = [{**GENERIC, "files": {"run.sh": "typed", "input.in": "x"}}]
    _ctx(monkeypatch, {"type": "wf-addfile", "index": 0})
    added, _ = cb.edit_files(
        [1],
        [0],
        [None],
        [None],
        [{"type": "wf-upload", "index": 0}],
        steps,
        templates,
        *states(typed),
    )
    assert added[0]["files"] == {"run.sh": "typed", "input.in": "x", "input2.in": ""}

    _ctx(monkeypatch, {"type": "wf-upload", "index": 0}, value=["c"])
    uploads = [
        _data_url(b"&input\n"),
        _data_url(b"\x00\x01bin"),
        _data_url(b"r"),
        _data_url(b"y" * 100_001),
        _data_url(b"new x"),
    ]
    names = ["C:\\data\\my file.inp", "WAVECAR", "submit.sh", "big.txt", "input.in"]
    uploaded, note = cb.edit_files(
        [0],
        [0],
        [uploads],
        [names],
        [{"type": "wf-upload", "index": 0}],
        steps,
        templates,
        *states(steps),
    )
    assert uploaded[0]["files"] == {
        "run.sh": "go",
        "input.in": "new x",
        "my_file.inp": "&input\n",
    }
    text = _render(note)
    assert (
        "added 2 files" in text
        and "not a text file" in text
        and "cannot be used" in text
        and "100 kB" in text
    )

    _ctx(monkeypatch, {"type": "wf-rmfile", "index": 0, "file": "input.in"})
    *head, fname_ids, _ = states(steps)
    removed, _ = cb.edit_files(
        [0], [1], [None], [None], [], steps, templates, *head, fname_ids, ["renamed.in"]
    )
    # removed although renamed in its box meanwhile
    assert removed[0]["files"] == {"run.sh": "go"}
    _ctx(monkeypatch, {"type": "wf-rmfile", "index": 0, "file": "run.sh"})
    kept, _ = cb.edit_files(
        [0], [1], [None], [None], [], steps, templates, *states(steps)
    )
    assert "run.sh" in kept[0]["files"]  # required files stay
    _ctx(monkeypatch, {"type": "wf-addfile", "index": 0}, value=0)
    assert (
        cb.edit_files([0], [0], [None], [None], [], steps, templates, *states(steps))[0]
        is cb.no_update
    )


def test_upload_respects_the_file_limit():
    step = {**GENERIC, "files": {"run.sh": "go", **{f"f{i}": "" for i in range(9)}}}
    problems = cb.add_uploads(
        step,
        [("a.in", _data_url(b"a")), ("f1", _data_url(b"replaced"))],
        {"generic": GENERIC_TEMPLATE},
    )
    assert (
        problems == ["a.in: a step has at most 10 files."]
        and step["files"]["f1"] == "replaced"
    )
    assert (
        cb.safe_file_name("../../etc/passwd") == "passwd"
        and cb.safe_file_name(".hidden rc") == "hidden_rc"
    )


def test_collect_steps_round_trips_the_cards():
    collected = cb.collect_steps(STEPS, *states(STEPS))
    assert [(s["key"], s["files"], s["uses"], s["resources"]) for s in collected] == [
        (s["key"], s["files"], s["uses"], s["resources"]) for s in STEPS
    ]


def test_cards_offer_only_compatible_uses():
    out = _render(cb.render_cards(STEPS, TEMPLATES))
    assert "charge density of scf" in out and "structure of scf" in out
    # only placeholders still in the files are listed
    assert "{{ATOMIC_POSITIONS}}" not in out
    template = _render(
        cb.render_cards([{**STEPS[0], "files": TEMPLATES["qe"]["files"]}], TEMPLATES)
    )
    assert (
        "Filled in on the compute node" in template
        and "{{ATOMIC_POSITIONS}}" in template
    )
    mixed = [
        *STEPS[:1],
        {**STEPS[1], "program_id": "vasp", "files": TEMPLATES["vasp"]["files"]},
    ]
    values = [o["value"] for o in cb.uses_options(mixed, 1, TEMPLATES)]
    # densities only between steps of one program
    assert values == [
        "scf:structure",
        "scf:files",
    ]
    assert "result files of scf" in out and "copied into this step" in out


def test_add_and_remove_keep_typed_values(monkeypatch):
    typed = [{**STEPS[0], "files": {"pw.in": "edited by hand"}}, STEPS[1]]
    monkeypatch.setattr(
        cb,
        "ctx",
        type("Ctx", (), {"triggered_id": {"type": "wf-add", "program": "vasp"}})(),
    )
    added = cb.add_or_remove([0, 1], [0, 0], STEPS, TEMPLATES, None, *states(typed))
    assert (
        added[0]["files"]["pw.in"] == "edited by hand"
        and added[2]["program_id"] == "vasp"
    )
    assert added[2]["files"] == TEMPLATES["vasp"]["files"]
    monkeypatch.setattr(
        cb,
        "ctx",
        type("Ctx", (), {"triggered_id": {"type": "wf-remove", "index": 0}})(),
    )
    removed = cb.add_or_remove([0, 0], [1, 0], STEPS, TEMPLATES, None, *states(STEPS))
    assert [s["key"] for s in removed] == ["bands"] and removed[0]["uses"] == []


def test_load_editor(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/workflows/templates/"): (200, {"programs": TEMPLATES}),
            ("GET", "/materials/"): (
                200,
                {"results": [{"material_id": "mat-1", "name": "Si", "formula": "Si2"}]},
            ),
            ("GET", "/workflows/wf-1/"): (200, {"workflow": WORKFLOW}),
            ("GET", "/workflows/wf-1/runs/"): (200, {"results": []}),
        },
        cb,
    )
    templates, steps, name, _desc, meta, options, key, runs = cb.load_editor("wf-1")
    assert (
        templates == TEMPLATES
        and steps == STEPS
        and name == "Si bands"
        and "Version 2" in meta
    )
    assert options[0]["value"] == "mat-1" and key and "No runs yet" in _render(runs)


def test_check_draws_the_graph_or_lists_errors(logged_in, fake_api, monkeypatch):
    plan = {
        "stages": [
            {
                "key": "scf",
                "label": "SCF",
                "properties": ["scf"],
                "position": [0, 0],
                "jobs": 1,
            },
            {
                "key": "bands",
                "label": "Bands",
                "properties": ["bands"],
                "position": [1, 0],
                "jobs": 1,
            },
        ],
        "edges": [["scf", "bands"]],
        "estimate": {"total_core_hours": 128},
    }
    fake_api(
        {
            ("POST", "/workflows/validate/"): (
                200,
                {"valid": True, "errors": [], "plan": plan},
            )
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": "wf-validate"})())
    graph, note = cb.check(1, STEPS, *states(STEPS))
    assert "Graph" in _render(graph) and "128 core-hours" in _render(note)
    fake_api(
        {
            ("POST", "/workflows/validate/"): (
                200,
                {"valid": False, "errors": ["Step a: missing pw.in."], "plan": None},
            )
        },
        cb,
    )
    _, note = cb.check(1, STEPS, *states(STEPS))
    assert "missing pw.in" in _render(note)


def test_save_creates_then_versions(logged_in, fake_api, monkeypatch):
    http = fake_api(
        {
            ("POST", "/workflows/"): (201, {"workflow": {**WORKFLOW, "version": 1}}),
            ("PUT", "/workflows/wf-1/"): (
                200,
                {"workflow": {**WORKFLOW, "version": 3}},
            ),
        },
        cb,
    )
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": "wf-save"})())
    alert_, href, _ = cb.save_or_duplicate(
        1, 0, None, "Si bands", "", STEPS, *states(STEPS)
    )
    assert (
        href == "/workflows/wf-1"
        and http.calls[-1][2]["json"]["steps"][1]["uses"] == STEPS[1]["uses"]
    )
    alert_, href, steps = cb.save_or_duplicate(
        2, 0, "wf-1", "Si bands", "", STEPS, *states(STEPS)
    )
    assert "version 3" in _render(alert_) and http.calls[-1][0] == "PUT"


def test_run_submits_with_a_key(logged_in, fake_api):
    http = fake_api(
        {
            ("POST", "/workflows/wf-1/runs/"): (
                201,
                {
                    "calculation": {
                        "calculation_id": "calc-9",
                        "status": "pending_approval",
                    }
                },
            )
        },
        cb,
    )
    assert "Choose a material" in _render(cb.run(1, "wf-1", None, "k" * 32))
    out = _render(cb.run(1, "wf-1", "mat-1", "k" * 32))
    assert "calc-9" in out and "pending approval" in out
    assert http.calls[-1][2]["json"] == {"material_id": "mat-1"}
    assert http.calls[-1][2]["headers"]["Idempotency-Key"].startswith("k" * 32)


SI = {
    "material_id": "mat-si",
    "name": "Si",
    "formula": "Si",
    "n_sites": 2,
    "spacegroup": {"symbol": "Fd-3m"},
}
IMPORTED = "&CONTROL\n/\nATOMIC_POSITIONS crystal\n  Si 0.0 0.0 0.0\n"


def test_step_fields_have_their_own_labels(logged_in):
    card = _render(cb.step_card(0, STEPS[0], STEPS, TEMPLATES))
    for label in ("Key", "Label", "Nodes", "Walltime (h)"):
        assert f'"children": "{label}"' in card, label
    assert "key · label · nodes" not in card and "Structure: imported" in card
    assert "choose or upload a material" in _render(
        cb.step_card(
            0, {**STEPS[0], "files": TEMPLATES["qe"]["files"]}, STEPS, TEMPLATES
        )
    )
    vasp = {**STEPS[0], "program_id": "vasp", "files": TEMPLATES["vasp"]["files"]}
    assert "import its species, lattice and positions" in _render(
        cb.step_card(0, vasp, [vasp], TEMPLATES)
    )
    written = "Si\n1.0\n5 0 0\n0 5 0\n0 0 5\nSi\n1\ndirect\n0 0 0\n"
    poscar = {**vasp, "files": {**vasp["files"], "POSCAR": written}}
    assert "are in POSCAR below" in _render(
        cb.step_card(0, poscar, [poscar], TEMPLATES)
    )
    assert "from step scf" in _render(
        cb.step_card(
            1,
            {**STEPS[1], "uses": [{"step": "scf", "output": "structure"}]},
            STEPS,
            TEMPLATES,
        )
    )


def test_editor_has_material_upload(logged_in):
    editor = _render(pages.editor_layout("new"))
    assert (
        "wf-material-upload" in editor
        and "wf-run-material" in editor
        and "wf-material-info" in editor
    )


def test_upload_selects_the_new_material(logged_in, fake_api):
    import base64

    http = fake_api(
        {
            ("POST", "/materials/upload/"): (201, {"material": SI}),
            ("GET", "/materials/"): (200, {"results": [SI]}),
        },
        cb,
    )
    contents = "data:text/plain;base64," + base64.b64encode(b"data_Si\n").decode()
    note, options, value = cb.upload_material(contents, "si.cif")
    assert (
        value == "mat-si"
        and options[0]["value"] == "mat-si"
        and "Uploaded Si" in _render(note)
    )
    assert http.calls[0][2]["json"]["filename"] == "si.cif"


def test_choosing_a_material_imports_it_into_qe_steps(logged_in, fake_api, monkeypatch):
    steps = [
        STEPS[0],
        {**STEPS[1], "uses": [{"step": "scf", "output": "structure"}]},
        {
            **STEPS[0],
            "key": "v",
            "program_id": "vasp",
            "files": {"POSCAR": "{{POSCAR}}"},
        },
    ]
    http = fake_api(
        {
            ("GET", "/materials/mat-si/"): (200, {"material": SI}),
            ("POST", "/workflows/import-structure/"): (
                200,
                {"files": {"pw.in": IMPORTED}},
            ),
        },
        cb,
    )
    new_steps, info = cb.choose_material("mat-si", steps, *states(steps))
    imports = [c for c in http.calls if c[1].endswith("/import-structure/")]
    # the QE scf step and the VASP step; not bands, which takes its structure from scf
    assert [c[2]["json"]["program_id"] for c in imports] == ["qe", "vasp"]
    assert imports[0][2]["json"]["material_id"] == "mat-si"
    assert (
        new_steps[0]["files"]["pw.in"] == IMPORTED
        and new_steps[1]["files"]["pw.in"] == "bands input"
    )
    assert "into 2 steps." in _render(info) and "Fd-3m" in _render(info)
    monkeypatch.setattr(
        cb,
        "ctx",
        type("Ctx", (), {"triggered_id": {"type": "wf-add", "program": "qe"}})(),
    )
    added = cb.add_or_remove([1, 0], [0, 0], STEPS, TEMPLATES, "mat-si", *states(STEPS))
    assert added[-1]["files"]["pw.in"] == IMPORTED  # new QE steps too
