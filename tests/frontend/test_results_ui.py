"""Phase 4 frontend: result views, tab switching, results/files callbacks and the download proxy."""

import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import results as cb
from frontend.components import files as fv
from frontend.components import results as rv
from frontend.components import structure_viewer

from .conftest import USER, token_pair

BANDS = {"efermi_ev": 5.0, "zero_energy_ev": 4.8, "energy_reference": "valence-band maximum", "is_metal": False,
         "band_gap": {"energy_ev": 1.1, "direct": False, "transition": "Γ-X"}, "spin_polarized": False,
         "segments": [{"distances": [0, 0.5, 1.0], "energies": {"up": [[-1, -0.5, 0], [1.1, 1.5, 2]]}}],
         "ticks": {"distances": [0, 1.0], "labels": ["Γ", "X"]}}
DOS = {"efermi_ev": 5.0, "zero_energy_ev": 5.0, "energy_reference": "Fermi level", "energies_ev": [-1, 0, 1],
       "total": {"up": [1, 0, 2]}, "elements": {"Si": {"up": [1, 0, 2]}}, "orbitals": {"s": {"up": [0.5, 0, 1]}}}
OVERVIEW = {"status": "completed", "headline_stage": "static", "energy_ev": -43.4, "energy_per_atom_ev": -5.425,
            "band_gap": {"energy_ev": 1.1, "direct": False}, "is_metal": False, "efermi_ev": 5.0,
            "max_force_ev_per_angstrom": 0.01,
            "lattice": {"initial": {"a": 5.43, "b": 5.43, "c": 5.43, "alpha": 90, "beta": 90, "gamma": 90,
                                    "volume": 160.1, "density": 2.33},
                        "final": {"a": 5.47, "b": 5.47, "c": 5.47, "alpha": 90, "beta": 90, "gamma": 90,
                                  "volume": 163.7, "density": 2.28, "spacegroup": {"symbol": "Fd-3m"}}},
            "available": ["band_structure", "dos"], "errors": []}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder, ensure_ascii=False)


def test_summary_and_lattice():
    out = _render([rv.summary_cards(OVERVIEW), rv.lattice_table(OVERVIEW["lattice"]["initial"],
                                                                OVERVIEW["lattice"]["final"])])
    assert "-43.4000 eV" in out and "1.100 eV" in out and "indirect" in out and "Fd-3m" in out
    assert "+0.74 %" in out  # a: 5.43 -> 5.47


def test_band_structure_aligns_dos_to_band_zero():
    graph = rv.band_structure_view(BANDS, DOS).children[1]
    dos_trace = next(t for t in graph.figure.data if t.name == "Total")
    assert list(dos_trace.y) == pytest.approx([-0.8, 0.2, 1.2])   # DOS (Fermi level) shifted onto the VBM zero
    assert "Band gap 1.100 eV (indirect, Γ-X)" in _render(rv.band_structure_view(BANDS))


def test_other_views_render():
    phonons = {"has_imaginary_modes": True, "unit": "THz",
               "bands": {"segments": [{"distances": [0, 1], "frequencies": [[0, 5]]}],
                         "ticks": {"distances": [0, 1], "labels": ["Γ", "X"]}},
               "dos": {"frequencies": [0, 5], "densities": [0, 1]},
               "thermo": {"temperature_k": [0, 300], "free_energy": [100, -500], "entropy": [0, 30],
                          "heat_capacity": [0, 24], "internal_energy": [100, 200]}}
    assert "Imaginary modes" in _render(rv.phonon_view(phonons))
    elastic = {"voigt_gpa": [[168.4 if i == j else 0 for j in range(6)] for i in range(6)],
               "derived": {"k_vrh": 131.9, "y_mod": 144.7e9}, "warnings": []}
    out = _render(rv.elastic_view(elastic))
    assert "131.900 GPa" in out and "144.700 GPa" in out          # Young's modulus converted from Pa
    eos = {"datasets": {"relax": {"volume": [40, 46, 52], "energy_ev": [0.4, 0, 0.3], "fits": {
        "birch_murnaghan": {"b0_gpa": 133.4, "v0": 46.27, "e0": -0.03, "b1": 3.98,
                            "curve": {"volume": [40, 52], "energy_ev": [0.4, 0.3]}}}}}}
    assert "133.4" in _render(rv.eos_view(eos))
    diel = {"epsilon_electronic": [[11.9, 0, 0], [0, 11.9, 0], [0, 0, 11.9]], "epsilon_poly": 12.4,
            "born_charges": [[[1, 0, 0], [0, 1, 0], [0, 0, 1]]]}
    assert "12.400" in _render(rv.dielectric_view(diel))
    assert "Re ε(ω)" in _render(rv.optics_view({"energy_ev": [0, 1], "real": [12, 13], "imaginary": [0, 1]}))
    conv = {"step": [1, 2], "energy_ev": [-43.0, -43.4], "max_force_ev_per_angstrom": [0.3, 0.01]}
    assert "Max. force" in _render(rv.convergence_figure(conv))


def test_files_view_filters_and_links():
    listing = {"available": True, "files": [
        {"file_id": "a" * 32, "name": "OUTCAR", "category": "output", "stage": "static", "size": 2048, "modified": 0},
        {"file_id": "b" * 32, "name": "INCAR", "category": "input", "stage": "relax", "size": 10, "modified": 0}]}
    out = _render(fv.files_view("calc-1", listing))
    assert "/downloads/calculations/calc-1/files/" + "a" * 32 in out and "2.0 KB" in out
    assert "INCAR" not in _render(fv.files_view("calc-1", listing, ["output"]))
    assert "OUTCAR" not in _render(fv.files_view("calc-1", listing, None, "relax"))
    assert "not configured" in _render(fv.files_view("c", {"available": False, "reason": "not configured"}))


def test_tab_switch_keeps_inactive_panes_rendered():
    overview, results, files = cb.switch_tab("results")
    assert results == "calc-pane" and "offscreen" in overview and "offscreen" in files


def test_load_results_callback(app, fake_api):
    structure = {"@module": "pymatgen.core.structure", "@class": "Structure", "lattice": {}, "sites": []}
    fake_api({("GET", "/calculations/calc-1/results/"): (200, OVERVIEW),
              ("GET", "/calculations/calc-1/structures/"): (200, {"final": structure, "initial": structure}),
              ("GET", "/calculations/calc-1/results/band_structure/"): (200, {"items": [{"stage": "nscf_line",
                                                                                        "data": BANDS}]}),
              ("GET", "/calculations/calc-1/results/dos/"): (200, {"items": [{"stage": "nscf_uniform",
                                                                              "data": DOS}]})}, cb)
    with app.server.test_request_context("/calculations/calc-1"):
        auth_session.login_session(token_pair(), USER)
        summary, lattice, body, data, placeholder = cb.load_results("results", 0, 0, "calc-1")
        assert data == structure and placeholder == cb.HIDDEN
        out = _render(body)
        assert "Electronic band structure" in out and "Density of states" in out
        assert cb.load_results("overview", 0, 0, "calc-1")[0] is cb.no_update   # lazy: only on the Results tab


def test_result_viewer_has_its_own_ids():
    assert structure_viewer.data_id("result") != structure_viewer.data_id("material")
    assert structure_viewer.placeholder_id("result") == "result-structure-viewer-placeholder"


def test_download_proxy_streams_with_session_token(client, monkeypatch):
    from .test_security_and_pages import _login
    calls = {}

    class Upstream:
        headers = {"Content-Type": "text/plain", "Content-Disposition": 'attachment; filename="OUTCAR"',
                   "Content-Length": "5", "Set-Cookie": "must-not-be-forwarded"}

        def iter_content(self, chunk):
            yield b"hello"

        def close(self):
            calls["closed"] = True

    class Client:
        def open_file_download(self, cid, fid):
            calls["args"] = (cid, fid)
            return Upstream()

    import frontend.downloads as dl
    monkeypatch.setattr(dl, "session_client", lambda: Client())
    url = "/downloads/calculations/calc-1/files/" + "a" * 32
    assert client.get(url).status_code == 302                      # not logged in: sent to the login page
    _login(client)
    resp = client.get(url)
    assert resp.status_code == 200 and resp.data == b"hello" and calls["args"] == ("calc-1", "a" * 32)
    assert "attachment" in resp.headers["Content-Disposition"] and calls.get("closed")
    assert "must-not-be-forwarded" not in str(resp.headers)
    assert client.get("/downloads/calculations/calc-1/files/bad.id").status_code == 404


def test_download_proxy_maps_backend_errors(client, monkeypatch):
    from frontend.api_client import ApiError

    from .test_security_and_pages import _login

    class Client:
        def open_file_download(self, cid, fid):
            raise ApiError(404, "not_found", "File not found.")

    import frontend.downloads as dl
    monkeypatch.setattr(dl, "session_client", lambda: Client())
    _login(client)
    assert client.get("/downloads/calculations/calc-1/files/" + "a" * 32).status_code == 404
