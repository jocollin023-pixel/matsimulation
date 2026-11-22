import base64
import json

import plotly
import pytest
from dash_mp_components import CrystalToolkitScene

from frontend import session as auth_session
from frontend.callbacks import submission as cb
from frontend.components.submission import EMPTY_SCENE, parameter_form
from frontend.pages import submit

from .conftest import USER, token_pair

MAT = {"material_id": "mat-1", "name": "Si", "formula": "Si8", "reduced_formula": "Si", "n_sites": 8,
       "elements": ["Si"], "lattice": {"a": 5.43, "b": 5.43, "c": 5.43, "alpha": 90, "beta": 90, "gamma": 90,
                                       "volume": 160.1}, "density": 2.33,
       "spacegroup": {"symbol": "Fd-3m", "number": 227, "crystal_system": "cubic"},
       "source": {"type": "upload", "filename": "si.cif", "format": "cif"}, "created_at": None}
PROPS = [{"property_id": "band_structure", "name": "Band structure", "category": "electronic", "validated": False,
          "description": "Bands"},
         {"property_id": "dos", "name": "Density of states", "category": "electronic", "validated": True,
          "description": "DOS"}]
PROFILES = [{"profile_id": "standard", "name": "Standard", "editable": False, "defaults": {}},
            {"profile_id": "custom", "name": "Custom", "editable": True, "defaults": {}}]
SCHEMA = {"editable": True, "parameters": [
    {"key": "encut", "label": "Plane-wave cutoff", "type": "float", "unit": "eV", "min": 300, "max": 1000,
     "default": 520, "recommended": 520, "description": "Cutoff", "program_key": "ENCUT"},
    {"key": "ispin", "label": "Spin", "type": "choice", "default": 2, "recommended": 2, "description": "",
     "choices": [{"value": 1, "label": "Off"}, {"value": 2, "label": "On"}]},
    {"key": "relax_first", "label": "Relax first", "type": "bool", "default": True, "recommended": True,
     "description": ""},
]}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/submit"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_submit_page_layout(logged_in, fake_api):
    fake_api({("GET", "/materials/"): (200, {"results": [MAT], "count": 1}),
              ("GET", "/modeling-programs/"): (200, {"results": [{"program_id": "vasp", "name": "VASP"}]})}, submit)
    rendered = _render(submit.layout())
    for cid in ("material-upload", "material-select", "material-scene", "program-select", "property-select",
                "method-select", "profile-select", "parameter-form", "estimate-button", "submit-button"):
        assert cid in rendered
    assert "Fd-3m" in rendered and '"value": "vasp"' in rendered  # single program preselected


def test_decode_upload():
    text = "data_Si\n_cell_length_a 5.43\n"
    contents = "data:application/octet-stream;base64," + base64.b64encode(text.encode()).decode()
    assert cb.decode_upload(contents) == text
    with pytest.raises(ValueError):
        cb.decode_upload("data:x;base64,!!!notbase64")


def test_upload_material_callback(logged_in, fake_api):
    http = fake_api({("POST", "/materials/upload/"): (201, {"material": MAT, "duplicate": False}),
                     ("GET", "/materials/"): (200, {"results": [MAT]})}, cb)
    contents = "data:;base64," + base64.b64encode(b"cif text").decode()
    alert_, options, value = cb.upload_material(contents, "si.cif", " My Si ")
    assert value == "mat-1" and options[0]["value"] == "mat-1" and "Uploaded Si8" in _render(alert_)
    assert http.calls[0][2]["json"] == {"filename": "si.cif", "content": "cif text", "name": "My Si"}


def test_upload_material_shows_validation_error(logged_in, fake_api):
    body = {"error": {"code": "validation_error", "message": "Invalid input.",
                      "details": {"file": ["The structure has partial occupancies (disorder)."]}}}
    fake_api({("POST", "/materials/upload/"): (400, body)}, cb)
    contents = "data:;base64," + base64.b64encode(b"x").decode()
    alert_, options, value = cb.upload_material(contents, "x.cif", "")
    assert "partial occupancies" in _render(alert_)


def test_show_material_loads_summary_and_scene(logged_in, fake_api):
    scene = {"name": "Si", "contents": [{"name": "atoms", "contents": []}]}
    fake_api({("GET", "/materials/mat-1/"): (200, {"material": MAT}),
              ("GET", "/materials/mat-1/scene/"): (200, {"scene": scene})}, cb)
    summary, data = cb.show_material("mat-1")
    assert data == scene and "Fd-3m" in _render(summary) and "5.4300" in _render(summary)
    assert cb.show_material(None) == (None, EMPTY_SCENE)


def test_program_change_clears_incompatible_properties(logged_in, fake_api):
    fake_api({("GET", "/modeling-programs/vasp/properties/"): (200, {"results": PROPS}),
              ("GET", "/modeling-programs/vasp/profiles/"): (200, {"results": PROFILES})}, cb)
    options, value, hint, profile_opts, profile = cb.load_program("vasp", ["dos", "phonons_from_other_program"],
                                                                  None)
    assert value == ["dos"] and profile == "standard"
    assert [o["value"] for o in options] == ["band_structure", "dos"]
    assert "not validated" in _render(options[0]["label"]) and "not validated" not in _render(options[1]["label"])
    assert cb.load_program(None, ["dos"], "custom") == ([], [], "Select a program first.", [], None)


def test_methods_reload_and_keep_valid_selection(logged_in, fake_api):
    methods = [{"method_id": "pbe", "name": "PBE", "category": "GGA", "cost_factor": 1},
               {"method_id": "r2scan", "name": "r2SCAN", "category": "meta-GGA", "cost_factor": 3}]
    http = fake_api({("GET", "/modeling-programs/vasp/methods/"): (200, {"results": methods})}, cb)
    _, value = cb.load_methods("vasp", ["phonons"], "r2scan")
    assert value == "r2scan"
    _, value = cb.load_methods("vasp", ["phonons"], "hse06")  # no longer offered -> default
    assert value == "pbe"
    assert http.calls[0][2]["params"] == {"properties": "phonons"}


def test_parameter_form_editable_and_readonly():
    editable = _render(parameter_form(SCHEMA))
    assert "Recommended 520" in editable and "Allowed: 300" in editable and "ENCUT" in editable
    assert '"disabled": true' not in editable
    readonly = _render(parameter_form({**SCHEMA, "editable": False}))
    assert '"disabled": true' in readonly and "Custom profile" in readonly


def test_collect_parameters_types():
    ids = [{"type": "param", "key": k} for k in ("encut", "ispin", "relax_first")]
    assert cb.collect_parameters(SCHEMA, ids, [600, "1", False]) == {"encut": 600, "ispin": 1, "relax_first": False}
    assert cb.collect_parameters({**SCHEMA, "editable": False}, ids, [600, "1", False]) == {}
    assert cb.collect_parameters(None, ids, [1, 2, 3]) == {}


def test_estimate_requires_selections(logged_in):
    out = cb.estimate(1, None, "vasp", [], "pbe", "standard", None, [], [])
    assert "material" in _render(out) and "at least one property" in _render(out)


def test_estimate_renders_result(logged_in, fake_api):
    body = {"valid": True, "errors": [], "warnings": [{"field": "properties", "message": "Not yet validated"}],
            "request": {}, "estimate": {
                "stages": [{"key": "static", "label": "Static SCF", "properties": ["band_structure", "dos"],
                            "depends_on": ["relax"], "jobs": 1, "core_hours_per_job": 2.0, "nodes": 1, "cores": 32,
                            "walltime_hours_per_job": 0.25, "core_hours": 2.0}],
                "total_core_hours": 2.0, "estimated_runtime_hours": 0.5, "credits": 6.0, "notes": ["Approximate"],
                "credits_enabled": False}}
    http = fake_api({("POST", "/calculations/estimate/"): (200, body)}, cb)
    ids = [{"type": "param", "key": "encut"}]
    out = _render(cb.estimate(1, "mat-1", "vasp", ["band_structure", "dos"], "pbe", "custom", SCHEMA, ids, [600]))
    assert "Static SCF" in out and "Not yet validated" in out and "credits not enabled" in out
    assert http.calls[0][2]["json"]["parameters"] == {"encut": 600}


def test_estimate_renders_errors(logged_in, fake_api):
    body = {"valid": False, "errors": [{"field": "parameters.encut", "message": "must be ≤ 1000 eV"}],
            "warnings": [], "request": None, "estimate": None}
    fake_api({("POST", "/calculations/estimate/"): (200, body)}, cb)
    out = _render(cb.estimate(1, "mat-1", "vasp", ["dos"], "pbe", "standard", None, [], []))
    assert "parameters.encut" in out and "valid." not in out


def test_submit_page_embeds_scene_viewer(logged_in, fake_api):
    fake_api({("GET", "/materials/"): (200, {"results": []}),
              ("GET", "/modeling-programs/"): (200, {"results": []})}, submit)
    page = submit.layout()
    viewers = [c for c in _walk(page) if isinstance(c, CrystalToolkitScene)]
    assert len(viewers) == 1 and viewers[0].data == EMPTY_SCENE


def _walk(component):
    yield component
    children = getattr(component, "children", None)
    for child in children if isinstance(children, (list, tuple)) else [children]:
        if child is not None and hasattr(child, "to_plotly_json"):
            yield from _walk(child)
