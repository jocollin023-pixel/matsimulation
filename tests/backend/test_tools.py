"""Tools: structure editor and plotter (next.md E)."""

import json

import numpy as np
import pytest

from backend.common.db import collection
from backend.integrations.mongodb.collections import MATERIALS

from . import structures as st
from .helpers import band_structure, complete_dos

T = "/api/v1/tools"


def transform(client, structure, ops):
    return client.post(
        f"{T}/structure/transform/",
        {"structure": structure.as_dict(), "ops": ops},
        format="json",
    )


@pytest.fixture
def client(auth_client):
    return auth_client()[0]


def test_substitution_changes_composition(client):
    body = transform(
        client, st.rocksalt(), [{"type": "substitute", "from": "Na", "to": "K"}]
    ).json()
    assert body["summary"]["reduced_formula"] == "KCl"
    half = transform(
        client,
        st.rocksalt(),
        [{"type": "substitute", "from": "Cl", "to": "Br", "fraction": 0.5}],
    ).json()
    assert half["summary"]["formula"].replace(" ", "") in ("Na4Br2Cl2", "Na4Cl2Br2")


def test_supercell_with_vacancy_and_defects(client):
    ops = [
        {"type": "supercell", "matrix": [2, 2, 2]},
        {"type": "vacancy", "site": 0},
        {"type": "substitution_defect", "site": 1, "species": "Ge"},
        # (1/2, 1/2, 1/2) of the conventional cell: the empty tetrahedral site of
        # diamond
        {"type": "interstitial", "species": "H", "frac_coords": [0.25, 0.25, 0.25]},
    ]
    body = transform(client, st.silicon(), ops)
    assert body.status_code == 200, body.json()
    summary = body.json()["summary"]
    assert summary["n_sites"] == 8 * 8 - 1 + 1
    assert "Ge" in summary["formula"] and "H" in summary["formula"]


@pytest.mark.parametrize(
    "ops, message",
    [
        ([{"type": "explode"}], "Use substitute"),
        ([{"type": "substitute", "from": "Xx", "to": "K"}], "not an element"),
        ([{"type": "substitute", "from": "Fe", "to": "K"}], "has no Fe"),
        ([{"type": "vacancy", "site": 99}], "does not exist"),
        ([{"type": "supercell", "matrix": [0, 1, 1]}], "integer matrix"),
        (
            [{"type": "interstitial", "species": "H", "frac_coords": [0, 0]}],
            "three fractional",
        ),
        # an interstitial on top of an atom is refused by the normal upload checks
        (
            [{"type": "interstitial", "species": "H", "frac_coords": [0, 0, 0.001]}],
            "apart",
        ),
    ],
)
def test_invalid_operations_are_explained(client, ops, message):
    resp = transform(client, st.silicon(), ops)
    assert resp.status_code == 400 and message in str(resp.json()), resp.json()


def test_size_limit_applies(client, monkeypatch):
    from django.conf import settings

    monkeypatch.setitem(settings.MATERIALS, "MAX_SITES", 50)
    resp = transform(client, st.silicon(), [{"type": "supercell", "matrix": [3, 3, 3]}])
    assert resp.status_code == 400


@pytest.mark.parametrize(
    "fmt, marker",
    [("cif", b"_cell_length_a"), ("poscar", b"direct"), ("json", b"Structure")],
)
def test_export(client, fmt, marker):
    resp = client.post(
        f"{T}/structure/export/",
        {"structure": st.silicon().as_dict(), "format": fmt},
        format="json",
    )
    assert resp.status_code == 200
    content = resp.content.lower() if fmt == "poscar" else resp.content
    assert marker in content and "attachment" in resp["Content-Disposition"]


def test_save_as_material(client):
    resp = client.post(
        f"{T}/structure/save/",
        {"structure": st.rocksalt().as_dict(), "name": "My NaCl"},
        format="json",
    )
    assert resp.status_code == 201 and resp.json()["material"]["name"] == "My NaCl"
    again = client.post(
        f"{T}/structure/save/", {"structure": st.rocksalt().as_dict()}, format="json"
    )
    assert again.status_code == 200 and again.json()["duplicate"]
    assert (
        collection(MATERIALS).find_one({"name": "My NaCl"})["source"]["type"]
        == "editor"
    )


def test_plot_band_structure_and_dos_json(client):
    bs = band_structure(st.silicon())
    body = client.post(
        f"{T}/plot/parse/", {"content": json.dumps(bs.as_dict())}, format="json"
    ).json()
    assert body["kind"] == "band_structure" and body["data"]["segments"]
    dos = complete_dos(st.silicon())
    body = client.post(
        f"{T}/plot/parse/", {"content": json.dumps(dos.as_dict())}, format="json"
    ).json()
    assert body["kind"] == "dos" and body["data"]["energies_ev"]


def test_plot_phonon_dos_json(client):
    from pymatgen.phonon.dos import PhononDos

    freqs = np.linspace(0, 15, 200)
    pdos = PhononDos(freqs, np.exp(-((freqs - 8) ** 2)))
    body = client.post(
        f"{T}/plot/parse/", {"content": json.dumps(pdos.as_dict())}, format="json"
    ).json()
    assert body["kind"] == "phonons" and len(body["data"]["dos"]["frequencies"]) > 10


@pytest.mark.parametrize(
    "content, message",
    [
        ("", "Upload a JSON"),
        ("{not json", "not valid JSON"),
        (json.dumps({"@class": "Molecule"}), "Expected a pymatgen"),
        (json.dumps({"@class": "Dos", "broken": True}), "could not be read"),
    ],
)
def test_plot_errors(client, content, message):
    resp = client.post(f"{T}/plot/parse/", {"content": content}, format="json")
    assert resp.status_code == 400 and message in str(resp.json())


def test_tools_is_a_service(client):
    assert "tools" in {
        s["id"] for s in client.get("/api/v1/services/").json()["services"]
    }
