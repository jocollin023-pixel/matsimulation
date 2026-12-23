import base64
import json

import plotly
import pytest
from dash import no_update

from frontend import session as auth_session
from frontend.callbacks import submission as cb
from frontend.components import structure_viewer
from frontend.components.submission import parameter_form
from frontend.pages import submit

from .conftest import USER, token_pair

MAT = {
    "material_id": "mat-1",
    "name": "Si",
    "formula": "Si8",
    "reduced_formula": "Si",
    "n_sites": 8,
    "elements": ["Si"],
    "lattice": {
        "a": 5.43,
        "b": 5.43,
        "c": 5.43,
        "alpha": 90,
        "beta": 90,
        "gamma": 90,
        "volume": 160.1,
    },
    "density": 2.33,
    "spacegroup": {"symbol": "Fd-3m", "number": 227, "crystal_system": "cubic"},
    "source": {"type": "upload", "filename": "si.cif", "format": "cif"},
    "created_at": None,
}
PROPS = [
    {
        "property_id": "band_structure",
        "name": "Band structure",
        "category": "electronic",
        "validated": False,
        "description": "Bands",
    },
    {
        "property_id": "dos",
        "name": "Density of states",
        "category": "electronic",
        "validated": True,
        "description": "DOS",
    },
]
PROFILES = [
    {"profile_id": "standard", "name": "Standard", "editable": False, "defaults": {}},
    {"profile_id": "custom", "name": "Custom", "editable": True, "defaults": {}},
]
SCHEMA = {
    "editable": True,
    "parameters": [
        {
            "key": "encut",
            "label": "Plane-wave cutoff",
            "type": "float",
            "unit": "eV",
            "min": 300,
            "max": 1000,
            "default": 520,
            "recommended": 520,
            "description": "Cutoff",
            "program_key": "ENCUT",
        },
        {
            "key": "ispin",
            "label": "Spin",
            "type": "choice",
            "default": 2,
            "recommended": 2,
            "description": "",
            "choices": [{"value": 1, "label": "Off"}, {"value": 2, "label": "On"}],
        },
        {
            "key": "relax_first",
            "label": "Relax first",
            "type": "bool",
            "default": True,
            "recommended": True,
            "description": "",
        },
    ],
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/submit"):
        auth_session.login_session(token_pair(), USER)
        yield


def _triggered(monkeypatch, component_id: str) -> None:
    """Run the next callback as if ``component_id`` had fired."""
    monkeypatch.setattr(cb, "ctx", type("Ctx", (), {"triggered_id": component_id})())


@pytest.fixture(autouse=True)
def preview_clicked(monkeypatch):
    _triggered(monkeypatch, "estimate-button")


def test_submit_page_layout(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/materials/"): (200, {"results": [MAT], "count": 1}),
            ("GET", "/modeling-programs/"): (
                200,
                {"results": [{"program_id": "vasp", "name": "VASP"}]},
            ),
        },
        submit,
    )
    rendered = _render(submit.layout())
    for cid in (
        "material-upload",
        "material-select",
        "structure-viewer",
        "program-select",
        "property-select",
        "method-select",
        "profile-select",
        "parameter-form",
        "estimate-button",
        "submit-button",
    ):
        assert cid in rendered
    # single program preselected
    assert "Fd-3m" in rendered and '"value": "vasp"' in rendered
    # scopes the coloured card headers (20-modern.css) to this page
    assert "msp-submit-page" in rendered


def test_decode_upload():
    text = "data_Si\n_cell_length_a 5.43\n"
    contents = (
        "data:application/octet-stream;base64,"
        + base64.b64encode(text.encode()).decode()
    )
    assert cb.decode_upload(contents) == text
    with pytest.raises(ValueError):
        cb.decode_upload("data:x;base64,!!!notbase64")


def test_upload_material_callback(logged_in, fake_api):
    http = fake_api(
        {
            ("POST", "/materials/upload/"): (
                201,
                {"material": MAT, "duplicate": False},
            ),
            ("GET", "/materials/"): (200, {"results": [MAT]}),
        },
        cb,
    )
    contents = "data:;base64," + base64.b64encode(b"cif text").decode()
    alert_, options, value = cb.upload_material(contents, "si.cif", " My Si ")
    assert (
        value == "mat-1"
        and options[0]["value"] == "mat-1"
        and "Uploaded Si8" in _render(alert_)
    )
    assert http.calls[0][2]["json"] == {
        "filename": "si.cif",
        "content": "cif text",
        "name": "My Si",
    }


def test_upload_material_shows_validation_error(logged_in, fake_api):
    body = {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"file": ["The structure has partial occupancies (disorder)."]},
        }
    }
    fake_api({("POST", "/materials/upload/"): (400, body)}, cb)
    contents = "data:;base64," + base64.b64encode(b"x").decode()
    alert_, options, value = cb.upload_material(contents, "x.cif", "")
    assert "partial occupancies" in _render(alert_)


def test_show_material_loads_summary_and_structure(logged_in, fake_api):
    structure = {
        "@module": "pymatgen.core.structure",
        "@class": "Structure",
        "lattice": {},
        "sites": [],
    }
    fake_api(
        {
            ("GET", "/materials/mat-1/"): (200, {"material": MAT}),
            ("GET", "/materials/mat-1/structure/"): (200, {"structure": structure}),
        },
        cb,
    )
    summary, data, placeholder = cb.show_material("mat-1")
    assert data == structure and placeholder == cb.HIDDEN
    assert "Fd-3m" in _render(summary) and "5.4300" in _render(summary)
    summary, data, placeholder = cb.show_material(None)
    assert summary is None and data is no_update and placeholder == cb.SHOWN


def test_show_material_hides_viewer_on_error(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/materials/mat-1/"): (
                404,
                {"error": {"code": "not_found", "message": "Material not found."}},
            )
        },
        cb,
    )
    summary, data, placeholder = cb.show_material("mat-1")
    assert (
        "Material not found" in _render(summary)
        and data is no_update
        and placeholder == cb.SHOWN
    )


def test_program_change_clears_incompatible_properties(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/modeling-programs/vasp/properties/"): (200, {"results": PROPS}),
            ("GET", "/modeling-programs/vasp/profiles/"): (200, {"results": PROFILES}),
        },
        cb,
    )
    cards, value, hint, profile_opts, profile = cb.load_program(
        "vasp", ["dos", "phonons_from_other_program"], None
    )
    assert value == ["dos"] and profile == "standard"
    assert len(cards) == 1
    checklist = cards[0].children.children[1].children[1]
    assert checklist.id == {"type": "property-group", "group": "electronic"}
    assert [o["value"] for o in checklist.options] == [
        "band_structure",
        "dos",
    ] and checklist.value == ["dos"]
    assert "Electronic properties" in _render(cards[0])
    assert "not validated" in _render(checklist.options[0]["label"])
    assert "not validated" not in _render(checklist.options[1]["label"])
    assert cb.load_program(None, ["dos"], "custom") == (
        [],
        [],
        "Select a program first.",
        [],
        None,
    )


def test_properties_are_grouped_by_category():
    from frontend.components.submission import grouped_properties

    props = [
        {"property_id": pid, "name": pid, "category": cat, "validated": True}
        for pid, cat in [
            ("phonons", "vibrational"),
            ("relaxation", "structural"),
            ("elastic", "structural"),
            ("optics", "advanced"),
            ("band_structure", "electronic"),
            ("static", "electronic"),
            ("magnetism", "magnetic"),
            ("surfaces", "surfaces"),
            ("point_defects", "defects"),
            ("transport", "transport"),
            ("odd", "new"),
        ]
    ]
    groups = [
        (key, [p["property_id"] for p in ps])
        for key, _, ps in grouped_properties(props)
    ]
    assert groups == [
        ("structural", ["relaxation", "static"]),
        ("electronic", ["band_structure"]),
        ("magnetic", ["magnetism"]),
        ("optical", ["optics"]),
        ("vibrational", ["phonons"]),
        ("mechanical", ["elastic"]),
        ("transport", ["transport"]),
        ("defects", ["surfaces", "point_defects"]),
        ("other", ["odd"]),
    ]


def test_group_ticks_are_merged_in_card_order():
    ids = [
        {"type": "property-group", "group": g}
        for g in ("vibrational", "structural", "electronic")
    ]
    assert cb.select_properties([["phonons"], ["relaxation", "eos"], None], ids) == [
        "relaxation",
        "eos",
        "phonons",
    ]
    assert cb.select_properties([], []) == []


def test_program_options_show_logos(tmp_path, monkeypatch):
    from frontend.components import submission as sub

    programs = [
        {"program_id": "qe", "name": "Quantum ESPRESSO", "description": "pw.x"},
        {"program_id": "newcode", "name": "Newcode", "description": ""},
    ]
    # shipped logo for QE, monogram otherwise
    out = _render(sub.program_options(programs))
    assert "/assets/logos/programs/qe.png" in out and '"New"' in out
    for pid in ("vasp", "qe", "cp2k", "abinit", "aims"):
        assert any(
            (sub.LOGO_DIR / f"{pid}.{ext}").is_file() for ext in ("svg", "png")
        ), pid
    monkeypatch.setattr(sub, "LOGO_DIR", tmp_path)
    out = _render(sub.program_options(programs))
    assert '"QE"' in out and "/assets/logos/programs/qe" not in out
    (tmp_path / "qe.svg").write_text("<svg/>")
    out = _render(sub.program_options(programs))
    assert "/assets/logos/programs/qe.svg" in out and "Quantum ESPRESSO logo" in out


def test_methods_reload_and_keep_valid_selection(logged_in, fake_api):
    methods = [
        {"method_id": "pbe", "name": "PBE", "category": "GGA", "cost_factor": 1},
        {
            "method_id": "r2scan",
            "name": "r2SCAN",
            "category": "meta-GGA",
            "cost_factor": 3,
        },
    ]
    http = fake_api(
        {("GET", "/modeling-programs/vasp/methods/"): (200, {"results": methods})}, cb
    )
    _, value = cb.load_methods("vasp", ["phonons"], "r2scan")
    assert value == "r2scan"
    # no longer offered -> default
    _, value = cb.load_methods("vasp", ["phonons"], "hse06")
    assert value == "pbe"
    assert http.calls[0][2]["params"] == {"properties": "phonons"}


def test_parameter_form_editable_and_readonly():
    editable = _render(parameter_form(SCHEMA))
    assert (
        "Recommended 520" in editable
        and "Allowed: 300" in editable
        and "ENCUT" in editable
    )
    assert '"disabled": true' not in editable
    readonly = _render(parameter_form({**SCHEMA, "editable": False}))
    assert '"disabled": true' in readonly and "Custom profile" in readonly


def test_collect_parameters_types():
    ids = [{"type": "param", "key": k} for k in ("encut", "ispin", "relax_first")]
    assert cb.collect_parameters(SCHEMA, ids, [600, "1", False]) == {
        "encut": 600,
        "ispin": 1,
        "relax_first": False,
    }
    assert (
        cb.collect_parameters({**SCHEMA, "editable": False}, ids, [600, "1", False])
        == {}
    )
    assert cb.collect_parameters(None, ids, [1, 2, 3]) == {}


def test_estimate_requires_selections(logged_in):
    out = cb.estimate(1, None, None, None, "vasp", [], "pbe", "standard", None, [], [])
    assert "material" in _render(out) and "at least one property" in _render(out)


STAGE = {
    "key": "static",
    "label": "Static SCF",
    "properties": ["band_structure", "dos"],
    "depends_on": ["relax"],
    "jobs": 1,
    "core_hours_per_job": 2.0,
    "nodes": 1,
    "cores": 32,
    "walltime_hours_per_job": 0.25,
    "core_hours": 2.0,
}
PLAN = {
    "program_id": "vasp",
    "workflow_version": "v1",
    "edges": [["relax", "static"]],
    "property_stages": {"band_structure": ["relax", "static"]},
    "stages": [
        {
            **STAGE,
            "key": "relax",
            "label": "Geometry optimization",
            "depends_on": [],
            "shared": True,
            "fingerprint": "a",
            "reusable_from": "calc-old",
            "position": [0, 0],
        },
        {
            **STAGE,
            "shared": True,
            "fingerprint": "b",
            "reusable_from": None,
            "position": [1, 0],
        },
    ],
    "estimate": {
        "stages": [STAGE],
        "total_core_hours": 2.0,
        "estimated_runtime_hours": 0.5,
        "credits": 6.0,
        "notes": ["Approximate"],
    },
}
PLAN_BODY = {
    "valid": True,
    "errors": [],
    "warnings": [{"field": "properties", "message": "Not yet validated"}],
    "request": {
        "program_id": "vasp",
        "properties": ["band_structure", "dos"],
        "method_id": "pbe",
        "profile_id": "custom",
        "parameters": {"encut": 600},
    },
    "plan": PLAN,
    "submission_allowed": True,
}


def test_preview_renders_dag_review_and_enables_submit(logged_in, fake_api):
    http = fake_api({("POST", "/calculations/plan/"): (200, PLAN_BODY)}, cb)
    ids = [{"type": "param", "key": "encut"}]
    view, disabled, payload, key, hint, *_ = cb.estimate(
        1,
        None,
        None,
        "mat-1",
        "vasp",
        ["band_structure", "dos"],
        "pbe",
        "custom",
        SCHEMA,
        ids,
        [600],
    )
    out = _render(view)
    assert (
        "Static SCF" in out
        and "Not yet validated" in out
        and "calc-old" in out
        and "encut=600" in out
    )
    assert '"type": "Graph"' in out
    assert (
        disabled is False and payload["parameters"] == {"encut": 600} and len(key) == 32
    )
    assert http.calls[0][2]["json"]["parameters"] == {"encut": 600}
    _, _, _, key2, *_ = cb.estimate(
        1,
        None,
        None,
        "mat-1",
        "vasp",
        ["band_structure", "dos"],
        "pbe",
        "custom",
        SCHEMA,
        ids,
        [600],
    )
    assert key2 != key  # every preview gets a fresh idempotency key


def test_preview_blocks_submit_when_not_allowed(logged_in, fake_api):
    fake_api(
        {
            ("POST", "/calculations/plan/"): (
                200,
                {**PLAN_BODY, "submission_allowed": False},
            )
        },
        cb,
    )
    view, disabled, payload, key, *_ = cb.estimate(
        1, None, None, "mat-1", "vasp", ["dos"], "pbe", "standard", None, [], []
    )
    assert disabled is True and payload is None and "not yet validated" in _render(view)


def test_preview_renders_errors(logged_in, fake_api):
    body = {
        "valid": False,
        "errors": [{"field": "parameters.encut", "message": "must be ≤ 1000 eV"}],
        "warnings": [],
        "request": None,
        "plan": None,
        "submission_allowed": False,
    }
    fake_api({("POST", "/calculations/plan/"): (200, body)}, cb)
    view, disabled, *_ = cb.estimate(
        1, None, None, "mat-1", "vasp", ["dos"], "pbe", "standard", None, [], []
    )
    assert "parameters.encut" in _render(view) and disabled is True


REQUEST = ("mat-1", "vasp", ["band_structure"], "pbe", "standard", None, [], [])
CANDIDATE = {"calculation_id": "calc-old", "selected": False, "core_hours": 3.5}


def test_preview_asks_whether_to_reuse_the_optimized_geometry(
    logged_in, fake_api, monkeypatch
):
    asked_body = {**PLAN_BODY, "reuse_candidate": CANDIDATE}
    reused_plan = {
        **PLAN,
        "edges": [],
        "stages": [{**PLAN["stages"][1], "depends_on": []}],
        "reused_stages": [
            {
                "key": "relax",
                "label": "Geometry optimization",
                "calculation_id": "calc-old",
            }
        ],
    }
    reused_body = {
        **PLAN_BODY,
        "plan": reused_plan,
        "reuse_candidate": {"calculation_id": "calc-old", "selected": True},
    }
    http = fake_api({("POST", "/calculations/plan/"): (200, asked_body)}, cb)

    # the preview asks first: submission waits for the answer
    out = cb.estimate(1, None, None, *REQUEST, "proj-1")
    view, disabled, payload, key, hint, hidden, question, choice, candidate = out
    assert disabled is True and payload is None and "optimized geometry" in hint
    assert hidden is False and choice is None and candidate == CANDIDATE
    assert "calc-old" in _render(question) and "3.5 core-hours" in _render(question)
    sent = http.calls[0][2]["json"]
    assert "reuse_relax_from" not in sent and sent["project_id"] == "proj-1"

    # "yes" re-plans with the earlier job's geometry and enables submission
    http.routes[("POST", "/calculations/plan/")] = (200, reused_body)
    _triggered(monkeypatch, "reuse-relax-choice")
    out = cb.estimate(1, "reuse", CANDIDATE, *REQUEST, "proj-1")
    view, disabled, payload, key, hint, *question_outputs = out
    assert disabled is False and payload["reuse_relax_from"] == "calc-old"
    assert http.calls[-1][2]["json"]["reuse_relax_from"] == "calc-old"
    assert question_outputs == [cb.no_update] * 4  # the answer stays visible
    assert "Starts from the optimized geometry of" in _render(view)

    # "no" plans every stage
    http.routes[("POST", "/calculations/plan/")] = (200, asked_body)
    out = cb.estimate(1, "rerun", CANDIDATE, *REQUEST, "proj-1")
    assert out[1] is False and "reuse_relax_from" not in out[2]


def test_a_new_preview_hides_an_old_reuse_question(logged_in, fake_api):
    fake_api({("POST", "/calculations/plan/"): (200, PLAN_BODY)}, cb)
    out = cb.estimate(2, "reuse", CANDIDATE, *REQUEST)
    disabled, payload, hidden, choice = out[1], out[2], out[5], out[7]
    assert disabled is False and "reuse_relax_from" not in payload
    assert hidden is True and choice is None


def test_submit_sends_idempotency_key_and_redirects(logged_in, fake_api):
    http = fake_api(
        {
            ("POST", "/calculations/submit/"): (
                201,
                {"calculation": {"calculation_id": "calc-abc"}, "created": True},
            )
        },
        cb,
    )
    href, alert_ = cb.submit_calculation(1, {"material_id": "mat-1"}, "k" * 32)
    assert href == "/jobs/calc-abc" and alert_ is None
    assert http.calls[0][2]["headers"]["Idempotency-Key"] == "k" * 32


def test_submit_shows_conflict(logged_in, fake_api):
    fake_api(
        {
            ("POST", "/calculations/submit/"): (
                409,
                {
                    "error": {
                        "code": "property_not_validated",
                        "message": "Not validated.",
                    }
                },
            )
        },
        cb,
    )
    href, alert_ = cb.submit_calculation(1, {"material_id": "mat-1"}, "k" * 32)
    assert "Not validated" in _render(alert_)
    assert cb.submit_calculation(1, None, None)[1] is not None


def test_submit_page_embeds_crystal_toolkit_viewer(logged_in, fake_api):
    fake_api(
        {
            ("GET", "/materials/"): (200, {"results": []}),
            ("GET", "/modeling-programs/"): (200, {"results": []}),
        },
        submit,
    )
    ids = {getattr(c, "id", None) for c in _walk(submit.layout())}
    viewer = structure_viewer.viewer()
    assert (
        "structure-viewer" in ids
        and viewer.id("scene") in ids
        and structure_viewer.PLACEHOLDER_ID in ids
    )
    # display options live inside the scene (gear button)
    assert viewer.id("bonding_algorithm") in ids
    page_ids = [
        i
        for i in (getattr(c, "id", None) for c in _walk(submit.layout()))
        if isinstance(i, str)
    ]
    assert len(page_ids) == len(set(page_ids)), "duplicate component ids"
    style = getattr(
        next(
            c
            for c in _walk(submit.layout())
            if getattr(c, "id", None) == "structure-viewer"
        ),
        "style",
        None,
    )
    # the 3D scene must never start hidden
    assert not style or style.get("display") != "none"


def _walk(component):
    yield component
    children = getattr(component, "children", None)
    for child in children if isinstance(children, (list, tuple)) else [children]:
        if child is not None and hasattr(child, "to_plotly_json"):
            yield from _walk(child)


# --- import by ID from the materials database (next.md C4) ----------------------------


def test_import_panel_only_when_enabled(app, fake_api):
    from frontend.pages import submit as submit_page

    base = {
        ("GET", "/materials/"): (200, {"results": []}),
        ("GET", "/modeling-programs/"): (200, {"results": []}),
    }
    with app.server.test_request_context("/submit"):
        auth_session.login_session(token_pair(), USER)
        fake_api(
            {**base, ("GET", "/materials/import/"): (200, {"enabled": True})},
            submit_page,
        )
        assert "material-db-import" in _render(submit_page.layout())
        fake_api(
            {**base, ("GET", "/materials/import/"): (200, {"enabled": False})},
            submit_page,
        )
        assert "material-db-import" not in _render(submit_page.layout())


def test_import_material_selects_it(app, fake_api):
    material = {"material_id": "mat-1", "name": "Si (mp-149)", "formula": "Si2"}
    http = fake_api(
        {
            ("POST", "/materials/import/"): (
                200,
                {
                    "results": [
                        {
                            "db_id": "mp-149",
                            "ok": True,
                            "duplicate": False,
                            "material": material,
                        }
                    ],
                    "imported": 1,
                },
            ),
            ("GET", "/materials/"): (200, {"results": [material]}),
        },
        cb,
    )
    with app.server.test_request_context("/submit"):
        auth_session.login_session(token_pair(), USER)
        assert "Enter a database ID" in _render(cb.import_material(1, " ")[0])
        alert_, options, value = cb.import_material(1, " mp-149 ")
        assert (
            "Imported Si2" in _render(alert_)
            and value == "mat-1"
            and options[0]["value"] == "mat-1"
        )
        assert http.calls[0][2]["json"] == {"ids": ["mp-149"]}


def test_import_material_shows_per_id_error(app, fake_api):
    fake_api(
        {
            ("POST", "/materials/import/"): (
                200,
                {
                    "results": [
                        {
                            "db_id": "mp-404",
                            "ok": False,
                            "error": "Not found in the materials database.",
                        }
                    ],
                    "imported": 0,
                },
            )
        },
        cb,
    )
    with app.server.test_request_context("/submit"):
        auth_session.login_session(token_pair(), USER)
        alert_, options, value = cb.import_material(1, "mp-404")
        assert "Not found" in _render(alert_) and value is cb.no_update


def test_property_groups_are_cards_with_images_and_descriptions_show_when_ticked():
    from frontend.components.submission import (
        FIGURE_DIR,
        PROPERTY_GROUPS,
        property_cards,
    )

    props = [
        {
            "property_id": "relaxation",
            "name": "Geometry optimization",
            "category": "structural",
            "validated": True,
            "description": "Relax the cell.",
        },
        {
            "property_id": "magnetism",
            "name": "Magnetic ordering",
            "category": "magnetic",
            "validated": True,
            "description": "FM and AFM.",
        },
    ]
    cards = property_cards(props, ["magnetism"])
    first, second = _render(cards[0]), _render(cards[1])
    assert (
        "figures/categories/structural.jpg" in first
        and "Structural properties" in first
    )
    assert "figures/categories/magnetic.jpg" in second and "cat-magnetic" in second
    assert "msp-prop-desc" in first and "Relax the cell." in first
    assert cards[0].children.children[1].children[1].value == []
    assert cards[1].children.children[1].children[1].value == ["magnetism"]
    for key, _ in PROPERTY_GROUPS:  # every group has its image in the assets
        assert (FIGURE_DIR / f"{key}.jpg").is_file(), key
