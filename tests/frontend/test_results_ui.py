"""Phase 4 frontend: result views, tab switching, results/files callbacks and the
download proxy."""

import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import results as cb
from frontend.components import files as fv
from frontend.components import results as rv
from frontend.components import structure_viewer

from .conftest import USER, token_pair

BANDS = {
    "efermi_ev": 5.0,
    "zero_energy_ev": 4.8,
    "energy_reference": "valence-band maximum",
    "is_metal": False,
    "band_gap": {"energy_ev": 1.1, "direct": False, "transition": "Γ-X"},
    "spin_polarized": False,
    "segments": [
        {"distances": [0, 0.5, 1.0], "energies": {"up": [[-1, -0.5, 0], [1.1, 1.5, 2]]}}
    ],
    "ticks": {"distances": [0, 1.0], "labels": ["Γ", "X"]},
}
DOS = {
    "efermi_ev": 5.0,
    "zero_energy_ev": 5.0,
    "energy_reference": "Fermi level",
    "energies_ev": [-1, 0, 1],
    "total": {"up": [1, 0, 2]},
    "elements": {"Si": {"up": [1, 0, 2]}},
    "orbitals": {"s": {"up": [0.5, 0, 1]}},
}
OVERVIEW = {
    "status": "completed",
    "headline_stage": "static",
    "energy_ev": -43.4,
    "energy_per_atom_ev": -5.425,
    "band_gap": {"energy_ev": 1.1, "direct": False},
    "is_metal": False,
    "efermi_ev": 5.0,
    "max_force_ev_per_angstrom": 0.01,
    "lattice": {
        "initial": {
            "a": 5.43,
            "b": 5.43,
            "c": 5.43,
            "alpha": 90,
            "beta": 90,
            "gamma": 90,
            "volume": 160.1,
            "density": 2.33,
        },
        "final": {
            "a": 5.47,
            "b": 5.47,
            "c": 5.47,
            "alpha": 90,
            "beta": 90,
            "gamma": 90,
            "volume": 163.7,
            "density": 2.28,
            "spacegroup": {"symbol": "Fd-3m"},
        },
    },
    "available": ["band_structure", "dos"],
    "errors": [],
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder, ensure_ascii=False)


def test_summary_and_lattice():
    out = _render(
        [
            rv.summary_cards(OVERVIEW),
            rv.lattice_table(
                OVERVIEW["lattice"]["initial"], OVERVIEW["lattice"]["final"]
            ),
        ]
    )
    assert (
        "-43.4000 eV" in out
        and "1.100 eV" in out
        and "indirect" in out
        and "Fd-3m" in out
    )
    assert "+0.74 %" in out  # a: 5.43 -> 5.47


def test_band_structure_aligns_dos_to_band_zero():
    graph = rv.band_structure_view(BANDS, DOS).children[1]
    dos_trace = next(t for t in graph.figure.data if t.name == "Total")
    # DOS (Fermi level) shifted onto the VBM zero
    assert list(dos_trace.y) == pytest.approx([-0.8, 0.2, 1.2])
    assert "Band gap 1.100 eV (indirect, Γ-X)" in _render(rv.band_structure_view(BANDS))


def test_other_views_render():
    phonons = {
        "has_imaginary_modes": True,
        "unit": "THz",
        "bands": {
            "segments": [{"distances": [0, 1], "frequencies": [[0, 5]]}],
            "ticks": {"distances": [0, 1], "labels": ["Γ", "X"]},
        },
        "dos": {"frequencies": [0, 5], "densities": [0, 1]},
        "thermo": {
            "temperature_k": [0, 300],
            "free_energy": [100, -500],
            "entropy": [0, 30],
            "heat_capacity": [0, 24],
            "internal_energy": [100, 200],
        },
    }
    assert "Imaginary modes" in _render(rv.phonon_view(phonons))
    elastic = {
        "voigt_gpa": [[168.4 if i == j else 0 for j in range(6)] for i in range(6)],
        "derived": {"k_vrh": 131.9, "y_mod": 144.7e9},
        "warnings": [],
    }
    out = _render(rv.elastic_view(elastic))
    # Young's modulus converted from Pa
    assert "131.900 GPa" in out and "144.700 GPa" in out
    eos = {
        "datasets": {
            "relax": {
                "volume": [40, 46, 52],
                "energy_ev": [0.4, 0, 0.3],
                "fits": {
                    "birch_murnaghan": {
                        "b0_gpa": 133.4,
                        "v0": 46.27,
                        "e0": -0.03,
                        "b1": 3.98,
                        "curve": {"volume": [40, 52], "energy_ev": [0.4, 0.3]},
                    }
                },
            }
        }
    }
    assert "133.4" in _render(rv.eos_view(eos))
    diel = {
        "epsilon_electronic": [[11.9, 0, 0], [0, 11.9, 0], [0, 0, 11.9]],
        "epsilon_poly": 12.4,
        "born_charges": [[[1, 0, 0], [0, 1, 0], [0, 0, 1]]],
    }
    assert "12.400" in _render(rv.dielectric_view(diel))
    assert "Re ε(ω)" in _render(
        rv.optics_view({"energy_ev": [0, 1], "real": [12, 13], "imaginary": [0, 1]})
    )
    conv = {
        "step": [1, 2],
        "energy_ev": [-43.0, -43.4],
        "max_force_ev_per_angstrom": [0.3, 0.01],
    }
    assert "Max. force" in _render(rv.convergence_figure(conv))


def test_files_view_filters_and_links():
    listing = {
        "available": True,
        "files": [
            {
                "file_id": "a" * 32,
                "name": "OUTCAR",
                "category": "output",
                "stage": "static",
                "size": 2048,
                "modified": 0,
            },
            {
                "file_id": "b" * 32,
                "name": "INCAR",
                "category": "input",
                "stage": "relax",
                "size": 10,
                "modified": 0,
            },
        ],
    }
    out = _render(fv.files_view("calc-1", listing))
    assert "/downloads/calculations/calc-1/files/" + "a" * 32 in out and "2.0 KB" in out
    assert "INCAR" not in _render(fv.files_view("calc-1", listing, ["output"]))
    assert "OUTCAR" not in _render(fv.files_view("calc-1", listing, None, "relax"))
    assert "not configured" in _render(
        fv.files_view("c", {"available": False, "reason": "not configured"})
    )


def test_tab_switch_keeps_inactive_panes_rendered():
    overview, results, files = cb.switch_tab("results")
    assert results == "calc-pane" and "offscreen" in overview and "offscreen" in files


def test_load_results_callback(app, fake_api):
    structure = {
        "@module": "pymatgen.core.structure",
        "@class": "Structure",
        "lattice": {},
        "sites": [],
    }
    fake_api(
        {
            ("GET", "/calculations/calc-1/results/"): (200, OVERVIEW),
            ("GET", "/calculations/calc-1/structures/"): (
                200,
                {"final": structure, "initial": structure},
            ),
            ("GET", "/calculations/calc-1/results/band_structure/"): (
                200,
                {"items": [{"stage": "nscf_line", "data": BANDS}]},
            ),
            ("GET", "/calculations/calc-1/results/dos/"): (
                200,
                {"items": [{"stage": "nscf_uniform", "data": DOS}]},
            ),
        },
        cb,
    )
    with app.server.test_request_context("/calculations/calc-1"):
        auth_session.login_session(token_pair(), USER)
        summary, lattice, body, data, placeholder = cb.load_results(
            "results", 0, 0, "calc-1"
        )
        assert data == structure and placeholder == cb.HIDDEN
        out = _render(body)
        assert "Electronic band structure" in out and "Density of states" in out
        # lazy: only on the Results tab
        assert cb.load_results("overview", 0, 0, "calc-1")[0] is cb.no_update


def test_result_viewer_has_its_own_ids():
    assert structure_viewer.data_id("result") != structure_viewer.data_id("material")
    assert (
        structure_viewer.placeholder_id("result")
        == "result-structure-viewer-placeholder"
    )


def test_download_proxy_streams_with_session_token(client, monkeypatch):
    from .test_security_and_pages import _login

    calls = {}

    class Upstream:
        headers = {
            "Content-Type": "text/plain",
            "Content-Disposition": 'attachment; filename="OUTCAR"',
            "Content-Length": "5",
            "Set-Cookie": "must-not-be-forwarded",
        }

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
    assert client.get(url).status_code == 302  # not logged in: sent to the login page
    _login(client)
    resp = client.get(url)
    assert (
        resp.status_code == 200
        and resp.data == b"hello"
        and calls["args"] == ("calc-1", "a" * 32)
    )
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
    assert (
        client.get("/downloads/calculations/calc-1/files/" + "a" * 32).status_code
        == 404
    )


GEOMETRY = {
    "formula": "Si",
    "spacegroup": {"symbol": "Fd-3m", "number": 227, "crystal_system": "cubic"},
    "lattice": {
        "a": 5.43,
        "b": 5.43,
        "c": 5.43,
        "alpha": 90,
        "beta": 90,
        "gamma": 90,
        "volume": 160.1,
        "volume_per_atom": 20.01,
        "density": 2.33,
    },
    "sites": [
        {
            "index": 1,
            "species": "Si",
            "wyckoff": "8a",
            "frac": [0, 0, 0],
            "cart": [0, 0, 0],
        }
    ],
    "n_sites": 8,
    "sites_truncated": False,
    "bonds": [
        {"pair": "Si–Si", "count": 16, "min": 2.3512, "mean": 2.3512, "max": 2.3512}
    ],
    "angles": [{"triplet": "Si–Si–Si", "count": 48, "values": [109.5], "more": 0}],
    "coordination": [
        {
            "site": 1,
            "species": "Si",
            "multiplicity": 8,
            "wyckoff": "8a",
            "cn": 4,
            "neighbors": "4 Si",
        }
    ],
}
ENERGETICS = {
    "total_energy_ev": -14.0,
    "energy_per_atom_ev": -3.5,
    "n_atoms": 4,
    "formula": "Cu3Au",
    "pressure_gpa": 0.12,
    "cohesive_energy_ev_per_atom": 3.9,
    "formation_energy_ev_per_atom": -0.07,
    "stability": {
        "stable_vs_elements": True,
        "note": "Compared with the elemental phases only.",
    },
    "references": [
        {
            "element": "Au",
            "count": 1,
            "atom_energy_ev": 0.0,
            "mu_ev_per_atom": -3.8,
            "reference": "fcc crystal",
        }
    ],
    "warnings": [],
    "method": "Same settings.",
}


def test_structure_analysis_and_energetics_views():
    geo = _render(rv.structure_analysis_view(GEOMETRY))
    assert (
        "Si–Si" in geo
        and "2.3512" in geo
        and "109.5" in geo
        and "4 Si" in geo
        and "Fd-3m" in geo
    )
    en = _render(rv.energetics_view(ENERGETICS))
    for text in (
        "Cohesive energy",
        "3.900 eV/atom",
        "-0.070 eV/atom",
        "stable",
        "fcc crystal",
        "0.12 GPa",
    ):
        assert text in en, text


def test_eos_and_elastic_extras():
    eos = {
        "datasets": {
            "relax": {
                "volume": [10, 11, 12],
                "energy_ev": [-3.4, -3.5, -3.45],
                "fits": {
                    "birch_murnaghan": {
                        "b0_gpa": 140,
                        "v0": 11.1,
                        "e0": -3.5,
                        "b1": 4.8,
                    }
                },
            }
        },
        "pressure": {"volume": [10, 11, 12], "pressure_gpa": [12.0, 0.5, -8.0]},
        "equilibrium": {
            "volume": 11.1,
            "energy_ev": -3.5,
            "pressure_gpa": 0.01,
            "lattice": {
                "a": 3.6,
                "b": 3.6,
                "c": 3.6,
                "alpha": 90,
                "beta": 90,
                "gamma": 90,
            },
        },
        "warnings": ["outside the sampled range"],
    }
    out = _render(rv.eos_view(eos))
    assert (
        "Pressure (GPa)" in out
        and "Equilibrium structure" in out
        and "outside the sampled range" in out
    )
    el = {
        "voigt_gpa": [[170, 120, 120, 0, 0, 0]] * 6,
        "derived": {"k_vrh": 140},
        "mechanical_stability": {
            "stable": False,
            "eigenvalues_gpa": [-3.0, 50.0],
            "criterion": "Born.",
        },
    }
    assert "Mechanically unstable" in _render(
        rv.elastic_view(el)
    ) and "-3.0 GPa" in _render(rv.elastic_view(el))


def test_band_analysis_view():
    semi = {
        "is_metal": False,
        "band_gap_ev": 0.61,
        "direct": False,
        "transition": "Γ-X",
        "direct_gap_ev": 2.55,
        "direct_gap_kpoint": {"label": "Γ", "frac": [0, 0, 0]},
        "vbm": {"energy_ev": 6.2, "label": "Γ", "frac": [0, 0, 0]},
        "cbm": {"energy_ev": 6.81, "label": None, "frac": [0.42, 0, 0.42]},
        "effective_masses": {
            "electron": [{"direction": "Δ→X", "mass": 0.92, "spin": "up"}],
            "hole": [
                {"direction": "Γ→X", "mass": -0.27, "spin": "up", "nonparabolic": False}
            ],
        },
        "dispersion": {"valence_band_width_ev": 3.1},
        "notes": ["parabolic fits"],
    }
    out = _render(rv.band_analysis_view(semi))
    for text in (
        "0.610 eV",
        "indirect",
        "2.550 eV",
        "Γ (0, 0, 0)",
        "(0.42, 0, 0.42)",
        "Δ→X",
        "0.920",
        "-0.270",
        "Valence band width",
        "parabolic fits",
    ):
        assert text in out, text
    metal = _render(
        rv.band_analysis_view(
            {"is_metal": True, "efermi_ev": 7.1, "bands_crossing_fermi": 2}
        )
    )
    assert "metal" in metal and "7.100 eV" in metal


def test_charges_charge_density_and_magnetism_views():
    ch = {
        "sites": [
            {
                "site": 1,
                "species": "Na",
                "valence": 9.0,
                "charge": 8.2,
                "transfer": 0.8,
                "orbitals": {"s": 2.1, "p": 6.1},
            }
        ],
        "spilling": 0.0123,
        "method": "Löwdin.",
    }
    out = _render(rv.charges_view(ch))
    assert "Na1" in out and "0.8000" in out and "s 2.100" in out and "0.0123" in out
    profile = {"position_angstrom": [0, 1, 2], "value": [0.1, 0.3, 0.1]}
    cd = {
        "fields": {
            "density": {
                "unit": "e/bohr³",
                "min": 0.001,
                "max": 0.31,
                "cube": "density.cube",
                "planar": {"a": profile, "b": profile, "c": profile},
            },
            "elf": {
                "unit": "",
                "min": 0.0,
                "max": 0.95,
                "cube": "elf.cube",
                "planar": {"c": profile},
            },
        },
        "warnings": ["Löwdin charges: projwfc.x not found"],
    }
    out = _render(rv.charge_density_view(cd))
    for text in (
        "Electron density",
        "Electron localization function",
        "density.cube",
        "along a",
        "projwfc.x not found",
    ):
        assert text in out, text
    mag = {
        "configurations": [
            {
                "name": "Non-magnetic",
                "n_atoms": 2,
                "relative_mev_per_magnetic_atom": 250.0,
            },
            {
                "name": "Ferromagnetic",
                "n_atoms": 2,
                "relative_mev_per_magnetic_atom": 0.0,
                "total_magnetization_mu_b": 4.4,
                "absolute_magnetization_mu_b": 4.6,
            },
            {
                "name": "AFM, alternating planes along c",
                "n_atoms": 2,
                "relative_mev_per_magnetic_atom": 120.5,
                "note": "converged to a ferrimagnetic or ferromagnetic state",
            },
        ],
        "ground_state": "Ferromagnetic",
        "afm_minus_fm_mev_per_magnetic_atom": 120.5,
        "magnetic_species": ["Fe"],
        "anisotropy": {
            "directions": [
                {
                    "direction": "[001]",
                    "theta_deg": 0,
                    "phi_deg": 0,
                    "relative_mev_per_magnetic_atom": 0.0,
                },
                {
                    "direction": "[111]",
                    "theta_deg": 54.7356,
                    "phi_deg": 45,
                    "relative_mev_per_magnetic_atom": 0.0412,
                },
            ],
            "easy_axis": "[001]",
            "hard_axis": "[111]",
            "mae_mev_per_magnetic_atom": 0.0412,
        },
        "moments": {
            "total_mu_b": 2.2,
            "absolute_mu_b": 2.3,
            "sites": [{"site": 1, "species": "Fe", "moment_mu_b": 2.2}],
        },
    }
    out = _render(rv.magnetism_view(mag))
    for text in (
        "Ferromagnetic",
        "120.50 meV",
        "AFM, alternating planes along c",
        "ferrimagnetic",
        "Easy axis",
        "[111]",
        "0.041 meV",
        "Fe1",
        "2.200",
    ):
        assert text in out, text


def test_results_views_register_phase2_kinds():
    for kind in ("band_analysis", "charges", "charge_density", "magnetism"):
        assert kind in cb.KIND_ORDER and kind in cb.KIND_TITLES

    class Client:
        def calculation_result(self, calc_id, kind):
            data = {
                "dos": {**DOS, "at_fermi": {"up": 0.4, "total": 0.4}},
                "magnetism": {
                    "moments": {"total_mu_b": 1.0, "absolute_mu_b": 1.1, "sites": []}
                },
            }[kind]
            return [{"data": data, "stage_label": "Static"}]

    out = _render(cb.results_views(Client(), "c1", {"available": ["dos", "magnetism"]}))
    assert "N(E_F) = 0.400 states/eV" in out and "Magnetic properties" in out


def test_phase3_views():
    ph = {
        "has_imaginary_modes": False,
        "unit": "THz",
        "dos": {"frequencies": [0, 5], "densities": [0, 1]},
        "stability": {
            "dynamically_stable": True,
            "min_frequency_thz": -0.002,
            "tolerance_thz": 0.1,
        },
        "supercell_matrix": [[3, 0, 0], [0, 3, 0], [0, 0, 3]],
        "gamma_modes": [
            {
                "modes": "1-3",
                "degeneracy": 3,
                "frequency_thz": 0.0,
                "frequency_cm-1": 0.0,
                "kind": "acoustic",
            }
        ],
    }
    out = _render(rv.phonon_view(ph))
    assert (
        "Dynamically stable" in out
        and "3x3x3" in out
        and "Modes at Γ" in out
        and "acoustic" in out
    )
    temps = [0, 100, 300]
    th = {
        "temperature_k": temps,
        "gibbs_free_energy_ev": [-3.5, -3.51, -3.6],
        "volume_a3": [11.6, 11.61, 11.7],
        "thermal_expansion_per_k": [0, 3e-5, 5e-5],
        "linear_thermal_expansion_per_k": [0, 1e-5, 1.67e-5],
        "bulk_modulus_gpa": [140.0, 139.0, 135.0],
        "heat_capacity_p": [0, 16, 24.5],
        "n_atoms": 1,
        "method": "QHA.",
    }
    out = _render(rv.thermal_view(th))
    assert (
        "16.70 ×10⁻⁶ K⁻¹" in out
        and "135.0 GPa" in out
        and "140.0 GPa at 0 K" in out
        and "Cp at 300 K" in out
    )
    k = {
        "temperature_k": [100, 300],
        "kappa_w_per_mk": [[300, 300, 300, 0, 0, 0], [100, 100, 100, 0, 0, 0]],
        "kappa_average_w_per_mk": [300, 100],
        "components": ["xx", "yy", "zz", "yz", "xz", "xy"],
        "q_mesh": [11, 11, 11],
        "n_displacements": 222,
    }
    out = _render(rv.thermal_conductivity_view(k))
    assert "κ at 300 K" in out and "100.00 W/(m·K)" in out and "11x11x11" in out
    sp = {
        "modes": [
            {"mode": 1, "frequency_cm-1": 0.0, "frequency_thz": 0.0, "acoustic": True},
            {
                "mode": 4,
                "frequency_cm-1": 508.24,
                "frequency_thz": 15.24,
                "ir_intensity": 0.0,
                "raman_activity": 34.4,
                "depolarization": 0.75,
                "acoustic": False,
                "ir_active": False,
                "raman_active": True,
            },
        ],
        "raman": True,
        "ir_units": "(D/Å)²/amu",
        "raman_units": "Å⁴/amu",
        "notes": ["Γ-point"],
    }
    out = _render(rv.spectra_view(sp))
    assert (
        "Raman activity" in out
        and "508.24" in out
        and '"Raman"' in out
        and "Γ-point" in out
    )
    e = [0, 1, 2]
    op = {
        "energy_ev": e,
        "real": [4, 4.1, 4.3],
        "imaginary": [0, 0.1, 1],
        "refractive_index": [2, 2.0, 2.1],
        "extinction_coefficient": [0, 0.02, 0.2],
        "reflectivity": [0.11, 0.11, 0.13],
        "conductivity_s_per_cm": [0, 10, 200],
        "eps_static": {"xx": 4, "yy": 4, "zz": 4, "average": 4.0},
        "n_static": 2.0,
        "transitions": {"onset_ev": 0.8, "peaks": [{"energy_ev": 2.0, "eps2": 1}]},
        "method": "epsilon.x",
    }
    out = _render(rv.optics_view(op))
    for text in (
        "Refractive index n",
        "Reflectivity",
        "Optical conductivity",
        "0.80 eV",
        "2.00",
        "epsilon.x",
    ):
        assert text in out, text
    for kind in ("thermal", "thermal_conductivity", "vibrational_spectra"):
        assert kind in cb.KIND_ORDER and kind in cb.KIND_TITLES


def test_phase4_views():
    d = {
        "defects": [
            {
                "type": "vacancy",
                "species": "Cu",
                "label": "V_Cu",
                "wyckoff": "4a",
                "formation_energy_ev": 1.2,
                "relaxation_energy_ev": 0.05,
                "n_atoms": 31,
            },
            {
                "type": "interstitial",
                "species": "Cu",
                "label": "Cu_i1",
                "position_frac": [0.5, 0, 0],
                "formation_energy_ev": 3.1,
                "relaxation_energy_ev": 0.4,
                "n_atoms": 33,
            },
        ],
        "supercell_atoms": 32,
        "chemical_potentials": [
            {"element": "Cu", "mu_ev_per_atom": -3.7, "reference": "fcc"}
        ],
        "notes": ["Neutral defects."],
    }
    out = _render(rv.defects_view(d))
    assert (
        "V_Cu" in out
        and "1.200" in out
        and "(0.5, 0, 0)" in out
        and "Neutral defects." in out
    )
    m = {
        "paths": [
            {
                "species": "Cu",
                "hop": "Cu2 → vacancy at site 1",
                "distance_angstrom": 2.55,
                "barrier_ev": 0.7,
                "reverse_barrier_ev": 0.7,
                "reaction_coordinate_angstrom": [0, 1, 2],
                "energies_ev": [0, 0.7, 0],
                "converged": True,
            }
        ],
        "method": "CI-NEB",
    }
    out = _render(rv.migration_view(m))
    assert "Cu: 0.70 eV" in out and "Reaction coordinate" in out and "CI-NEB" in out
    s = {
        "miller": [1, 1, 1],
        "n_atoms": 12,
        "area_a2": 5.6,
        "surface_energy_j_per_m2": 1.31,
        "unrelaxed_surface_energy_j_per_m2": 1.35,
        "symmetric": True,
        "work_function_ev": 4.8,
        "vacuum_level_ev": 9.8,
        "fermi_ev": 5.0,
        "planar_potential": {"position_angstrom": [0, 1], "value": [-5, 9.8]},
        "adsorption": {
            "adsorbate": "O",
            "reference": "½ O2 molecule",
            "preferred_site": "hollow",
            "adsorption_energy_ev": -1.9,
            "sites": [{"site": "hollow", "adsorption_energy_ev": -1.9}],
        },
        "warnings": ["polar"],
    }
    out = _render(rv.surface_view(s))
    for text in (
        "Surface energy (111)",
        "1.310 J/m²",
        "4.800 eV",
        "Adsorption of O",
        "hollow site",
        "½ O2",
    ):
        assert text in out, text
    t = {
        "temperature_k": [100, 300],
        "mu_ev": [-0.1, 0, 0.1],
        "reference_temperature_k": 300,
        "tau_s": 1e-14,
        "vs_temperature": {
            "conductivity_s_per_m": [1e5, 2e5],
            "seebeck_uv_per_k": [-20, -55.5],
            "kappa_e_w_per_mk": [1, 2],
            "power_factor_uw_per_cmk2": [1, 6],
            "mobility_cm2_per_vs": [None, 150.0],
        },
        "vs_mu": {
            "conductivity_s_per_m": [1, 2, 3],
            "seebeck_uv_per_k": [100, 0, -100],
        },
        "notes": ["τ constant"],
    }
    out = _render(rv.transport_view(t))
    assert (
        "2e+05 S/m" in out
        and "-55.5 μV/K" in out
        and "150 cm²/(V·s)" in out
        and "τ = 10 fs" in out
    )
    for kind in ("transport", "defects", "migration", "surface"):
        assert kind in cb.KIND_ORDER and kind in cb.KIND_TITLES


def test_abinit_dfpt_fields_render():
    """ABINIT DFPT results: polarization, zero-point energy, QHA curves with missing
    end points."""
    diel = {
        "epsilon_electronic": [[9.2, 0, 0], [0, 9.2, 0], [0, 0, 9.2]],
        "polarization_c_per_m2": [0.1234, 0, 0],
        "polarization_quantum_c_per_m2": [0.85, 0.85, 0.85],
        "method": "DFPT (ABINIT)",
    }
    out = _render(rv.dielectric_view(diel))
    assert "0.12340" in out and "0.8500" in out and "DFPT (ABINIT)" in out
    th = {
        "temperature_k": [10, 20, 30],
        "volume_a3": [40.0, 40.1, 40.2],
        "bulk_modulus_gpa": [90, 89, 88],
        "heat_capacity_p": [1.0, 2.0, 3.0],
        "heat_capacity_v": [1.0, 1.9, 2.8],
        "entropy_j_per_kmol": [0.1, 0.5, 1],
        "enthalpy_ev": [-10.8, -10.79, None],
        "linear_thermal_expansion_per_k": [None, 1e-6, None],
        "n_atoms": 2,
    }
    out = _render(rv.thermal_view(th))
    assert "Entropy S" in out and "Enthalpy H" in out and "Cv (J/(K·mol))" in out
    ph = {
        "dos": {"frequencies": [0, 5, 10], "densities": [0, 1, 0]},
        "zero_point_energy_ev": 0.1044,
        "q_mesh": [4, 4, 4],
    }
    assert "Zero-point energy 0.1044 eV/cell" in _render(rv.phonon_view(ph))


def test_abinit_phase3_views_render():
    so = {
        "bandgap_soc_ev": 0.95,
        "bandgap_scalar_relativistic_ev": 1.1,
        "gap_change_ev": -0.15,
        "method": "spinors",
    }
    out = _render(rv.spin_orbit_view(so))
    assert "0.950 eV" in out and "-0.150 eV" in out
    mag = {
        "configurations": [],
        "exchange": [
            {
                "ordering": "AFM, alternating planes along a",
                "z_opposite": 8,
                "spin": 0.3,
                "j1_mev": 13.889,
            }
        ],
        "spin_density": {
            "unit": "e/Å³",
            "min": -0.01,
            "max": 0.2,
            "cube": "spin_density.cube",
        },
    }
    out = _render(rv.magnetism_view(mag))
    assert "Exchange coupling" in out and "13.889" in out and "spin_density.cube" in out
    opt = {
        "energy_ev": [1, 2],
        "real": [10, 9],
        "imaginary": [0, 1],
        "eels": [0.0, 0.012],
    }
    assert "EELS" in _render(rv.optics_view(opt))
    assert "spin_orbit" in cb.KIND_ORDER and cb.KIND_TITLES["spin_orbit"]


def test_abinit_charged_defects_render():
    states = [
        {
            "charge": 0,
            "formation_energy_vbm_ev": 2.0,
            "correction_ev": 0.0,
            "alignment_ev": 0.0,
            "relaxation_energy_ev": 0.1,
            "kohn_sham_levels_ev": {"highest_occupied": 0.4, "lowest_empty": 1.6},
            "levels_in_gap": True,
            "density_difference": {"cube": "defect_01_density_difference.cube"},
        },
        {
            "charge": 1,
            "formation_energy_vbm_ev": 1.0,
            "correction_ev": 0.25,
            "alignment_ev": -0.05,
            "relaxation_energy_ev": 0.2,
        },
    ]
    vacancy = {
        "label": "V_Ga",
        "type": "vacancy",
        "wyckoff": "4a",
        "formation_energy_ev": 2.0,
        "relaxation_energy_ev": 0.1,
        "n_atoms": 63,
        "magnetic_moment_mu_b": 1.0,
        "charge_states": states,
        "vs_fermi": {
            "fermi_ev": [0, 1, 2],
            "formation_energy_ev": [1.0, 2.0, 2.0],
            "stable_charge": [1, 0, 0],
        },
        "transition_levels": [
            {"charges": [1, 0], "label": "ε(+1/+0)", "level_ev": 1.0}
        ],
        "optical_transitions": [
            {
                "from_charge": 1,
                "to_charge": 0,
                "optical_level_ev": 1.3,
                "thermodynamic_level_ev": 1.0,
                "franck_condon_shift_ev": 0.3,
            }
        ],
    }
    pair = {
        "label": "Zn_Ga+V_As",
        "type": "complex",
        "parts": ["Zn_Ga", "V_As"],
        "formation_energy_ev": 3.0,
        "relaxation_energy_ev": 0.3,
        "n_atoms": 63,
        "binding_energy_ev": 0.42,
        "charge_states": [
            {
                "charge": 0,
                "formation_energy_vbm_ev": 3.0,
                "correction_ev": 0.0,
                "alignment_ev": 0.0,
            }
        ],
    }
    d = {
        "defects": [vacancy, pair],
        "supercell_atoms": 64,
        "host_gap_ev": 2.0,
        "dielectric_constant": 12.9,
        "chemical_potentials": [],
        "warnings": ["no potential alignment"],
        "notes": ["Charged defects: ..."],
    }
    out = _render(rv.defects_view(d))
    for text in (
        "Charge states",
        "ε(+1/+0)",
        "Franck-Condon",
        "0.300",
        "Dopant-vacancy pair",
        "0.420",
        "Moment (μB)",
        "ε = 12.9",
        "no potential alignment",
        "V_Ga",
    ):
        assert text in out, text


def test_abinit_excited_state_views_render():
    gw = {
        "qp_gap_ev": 1.21,
        "ks_gap_ev": 0.52,
        "gap_correction_ev": 0.69,
        "vbm_shift_ev": -0.3,
        "cbm_shift_ev": 0.39,
        "qp_direct_gap_ev": 3.2,
        "ks_direct_gap_ev": 2.55,
        "quasiparticles": [
            {
                "kpoint": [0, 0, 0],
                "band": 4,
                "e_ks_ev": 5.6,
                "e_qp_ev": 5.3,
                "correction_ev": -0.3,
                "z": 0.78,
            }
        ],
        "qp_bands": {
            "distance": [0, 1],
            "labels": [{"distance": 0, "label": "Γ"}, {"distance": 1, "label": "X"}],
            "bands_ev": [[0, -1], [1.2, 1.5]],
            "first_band": 4,
            "reference": "quasiparticle VBM",
        },
        "warnings": [],
        "method": "One-shot G₀W₀",
    }
    out = _render(rv.gw_view(gw))
    assert (
        "1.210 eV" in out
        and "0.690 eV" in out
        and "+-0.300" not in out
        and "-0.300" in out
    )
    bse = {
        "energy_ev": [1, 2, 3],
        "imaginary": [0, 5, 1],
        "first_peak_ev": 3.1,
        "exciton_binding_ev": 0.08,
        "eps_static": 12.4,
        "epsinf_model": 12,
        "scissor_ev": 0.8,
        "band_range": [1, 8],
        "qp_rpa": {"energy_ev": [1, 2], "imaginary": [0, 3]},
        "warnings": ["No scissor"],
    }
    out = _render(rv.excitons_view(bse))
    assert (
        "3.100 eV" in out and "0.080 eV" in out and "No scissor" in out and "1–8" in out
    )
    hu = {
        "u_ev": 6.0,
        "j_ev": 1.0,
        "u_eff_ev": 5.0,
        "shells": [{"element": "Ni", "l": "d"}],
        "gga": {"bandgap_ev": 0.4, "site_moments": [1.1, -1.1]},
        "gga_plus_u": {"bandgap_ev": 2.9, "site_moments": [1.6, -1.6]},
        "gap_change_ev": 2.5,
    }
    out = _render(rv.hubbard_view(hu))
    assert "5.00 eV" in out and "Ni d" in out and "2.500 eV" in out and "1.600" in out
    for kind in ("gw", "excitons", "hubbard"):
        assert kind in cb.KIND_ORDER and cb.KIND_TITLES[kind]


def test_molecular_dynamics_view():
    md = {
        "ensemble": "NPT_I",
        "target_temperature_k": 600.0,
        "target_pressure_gpa": 1.5,
        "timestep_fs": 1.0,
        "n_steps": 1000,
        "n_atoms": 32,
        "simulated_time_ps": 1.0,
        "equilibration_ps": 0.2,
        "time_ps": [0, 0.5, 1.0],
        "temperature_k": [600, 590, 610],
        "potential_energy_ev": [-100, -99, -99.5],
        "conserved_energy_ev": [-90, -90, -90],
        "volume_a3": [530, 532, 531],
        "volume_time_ps": [0, 0.5, 1.0],
        "averages": {
            "temperature_k": 601.2,
            "temperature_std_k": 12.3,
            "density_g_cm3": 2.6871,
            "volume_a3": 531.0,
            "conserved_drift_mev_per_atom_ps": 0.012,
        },
        "rdf": {
            "r_a": [2.0, 2.9, 3.5],
            "pairs": [
                {
                    "pair": "Al-Al",
                    "g": [0, 3.1, 0.4],
                    "first_peak_a": 2.9,
                    "first_minimum_a": 3.5,
                    "coordination": 11.8,
                },
                {
                    "pair": "all",
                    "g": [0, 3.1, 0.4],
                    "first_peak_a": 2.9,
                    "first_minimum_a": 3.5,
                    "coordination": 11.8,
                },
            ],
        },
        "msd": {"Al": {"time_ps": [0.1, 0.2], "msd_a2": [0.1, 0.2]}},
        "diffusion": [
            {
                "element": "Al",
                "count": 32,
                "diffusion_cm2_per_s": 1.23e-5,
                "fit_r2": 0.991,
                "msd_final_a2": 0.2,
            }
        ],
        "method": "Born-Oppenheimer MD",
    }
    out = _render(rv.md_view(md))
    assert (
        "601.2 K" in out
        and "± 12.3 K" in out
        and "P = 1.5 GPa" in out
        and "2.6871 g/cm³" in out
    )
    assert (
        "11.80" in out
        and "1.230e-05" in out
        and "Cell volume" in out
        and "Born-Oppenheimer MD" in out
    )
    assert "md" in cb.KIND_ORDER and cb.KIND_TITLES["md"] == "Molecular dynamics"
    no_npt = _render(rv.md_view({**md, "ensemble": "NVT", "target_pressure_gpa": None}))
    assert "Cell volume" not in no_npt


def test_dielectric_view_shows_warnings_and_piezo_note():
    d = {
        "epsilon_electronic": [[4, 0, 0], [0, 4, 0], [0, 0, 4]],
        "piezo_note": "Centrosymmetric structure",
        "warnings": ["Γ mode 4 is unstable"],
    }
    out = _render(rv.dielectric_view(d))
    assert "Centrosymmetric structure" in out and "Γ mode 4 is unstable" in out


def test_optics_view_lists_tddft_excitations():
    o = {
        "energy_ev": [0, 1, 2],
        "real": [2, 2.1, 2.3],
        "imaginary": [0, 0.1, 0.5],
        "transitions": {"peaks": []},
        "excitations": [
            {"state": 1, "energy_ev": 3.2, "oscillator_strength": 1e-6},
            {"state": 2, "energy_ev": 3.5, "oscillator_strength": 0.021},
        ],
        "optical_gap_ev": 3.5,
        "kohn_sham_gap_ev": 2.9,
    }
    out = _render(rv.optics_view(o))
    assert (
        "Excitations (TDDFT)" in out
        and "optical gap 3.500 eV" in out
        and "0.021" in out
        and "3.200" in out
    )
