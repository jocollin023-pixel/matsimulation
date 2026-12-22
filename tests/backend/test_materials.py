import pytest
from django.conf import settings
from pymatgen.core import Lattice, Structure

from backend.integrations.mongodb.collections import MATERIALS

from . import structures as st
from .helpers import upload


def test_upload_cif_and_read_back(auth_client):
    client, _ = auth_client()
    resp = upload(client, "si.cif", st.cif(st.silicon()))
    assert resp.status_code == 201, resp.json()
    mat = resp.json()["material"]
    assert mat["formula"] == "Si8" and mat["name"] == "Si" and mat["n_sites"] == 8
    assert (
        mat["spacegroup"]["number"] == 227
        and mat["spacegroup"]["crystal_system"] == "cubic"
    )
    assert mat["lattice"]["a"] == pytest.approx(5.43)
    assert mat["source"] == {"type": "upload", "filename": "si.cif", "format": "cif"}

    mid = mat["material_id"]
    assert (
        client.get(f"/api/v1/materials/{mid}/").json()["material"]["formula"] == "Si8"
    )
    structure = client.get(f"/api/v1/materials/{mid}/structure/").json()["structure"]
    assert len(Structure.from_dict(structure)) == 8
    listing = client.get("/api/v1/materials/").json()
    assert listing["count"] == 1 and "structure" not in listing["results"][0]


@pytest.mark.parametrize(
    "filename", ["POSCAR", "CONTCAR", "nacl.vasp", "POSCAR_relaxed", "nacl.poscar"]
)
def test_upload_poscar_variants(auth_client, filename):
    client, _ = auth_client()
    resp = upload(client, filename, st.poscar(st.rocksalt()), name="Rock salt")
    assert resp.status_code == 201, resp.json()
    mat = resp.json()["material"]
    assert (
        mat["reduced_formula"] == "NaCl"
        and mat["name"] == "Rock salt"
        and mat["source"]["format"] == "poscar"
    )


def test_duplicate_upload_returns_existing(auth_client):
    client, _ = auth_client()
    first = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    # same structure, other format
    resp = upload(client, "POSCAR", st.poscar(st.silicon()))
    assert resp.status_code == 200 and resp.json()["duplicate"] is True
    assert resp.json()["material"]["material_id"] == first


def test_same_formula_different_structure_is_not_duplicate(auth_client):
    client, _ = auth_client()
    upload(client, "si.cif", st.cif(st.silicon()))
    strained = st.silicon()
    strained.apply_strain(0.01)
    resp = upload(client, "si2.cif", st.cif(strained))
    assert resp.status_code == 201 and resp.json()["duplicate"] is False


def test_materials_are_private(auth_client, col):
    alice, _ = auth_client("alice")
    bob, _ = auth_client("bob")
    mid = upload(alice, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    for path in ("", "structure/"):
        assert bob.get(f"/api/v1/materials/{mid}/{path}").status_code == 404
    assert bob.get("/api/v1/materials/").json()["count"] == 0
    assert col(MATERIALS).count_documents({}) == 1


def test_structure_endpoint_returns_pymatgen_dict(auth_client):
    client, _ = auth_client()
    mid = upload(client, "si.cif", st.cif(st.silicon())).json()["material"][
        "material_id"
    ]
    body = client.get(f"/api/v1/materials/{mid}/structure/").json()
    # what the Crystal Toolkit viewer receives
    structure = Structure.from_dict(body["structure"])
    assert (
        body["structure"]["@class"] == "Structure"
        and structure.composition.reduced_formula == "Si"
    )


@pytest.mark.parametrize(
    "filename,content,fragment",
    [
        ("si.xyz", "whatever", "Unsupported file type"),
        ("si.cif", "this is not a cif", "could not be read"),
        ("POSCAR", "garbage\n1.0\n", "could not be read"),
        ("x.cif", st.DISORDERED_CIF, "partial occupancies"),
    ],
)
def test_upload_rejects_bad_files(auth_client, filename, content, fragment):
    client, _ = auth_client()
    resp = upload(client, filename, content)
    assert resp.status_code == 400
    messages = resp.json()["error"]["details"]["file"]
    assert any(fragment in m for m in messages), messages


def test_upload_rejects_binary_content(auth_client):
    client, _ = auth_client()
    resp = upload(client, "POSCAR", "binary\x00data")
    # DRF rejects NUL bytes
    assert resp.status_code == 400 and "content" in resp.json()["error"]["details"]


def test_upload_rejects_overlapping_atoms(auth_client):
    client, _ = auth_client()
    s = Structure(Lattice.cubic(4.0), ["Si", "Si"], [[0, 0, 0], [0.01, 0, 0]])
    resp = upload(client, "POSCAR", st.poscar(s))
    assert (
        resp.status_code == 400
        and "apart" in resp.json()["error"]["details"]["file"][0]
    )


def test_upload_rejects_unphysical_lattice(auth_client):
    client, _ = auth_client()
    resp = upload(
        client,
        "POSCAR",
        st.poscar(Structure(Lattice.cubic(150.0), ["Si"], [[0, 0, 0]])),
    )
    assert (
        resp.status_code == 400
        and "Lattice lengths" in resp.json()["error"]["details"]["file"][0]
    )


def test_upload_limits(auth_client, monkeypatch):
    client, _ = auth_client()
    monkeypatch.setitem(settings.MATERIALS, "MAX_SITES", 4)
    resp = upload(client, "si.cif", st.cif(st.silicon()))
    assert (
        resp.status_code == 400
        and "maximum is 4" in resp.json()["error"]["details"]["file"][0]
    )
    monkeypatch.setitem(settings.MATERIALS, "MAX_UPLOAD_BYTES", 100)
    resp = upload(client, "si.cif", st.cif(st.silicon()))
    assert (
        resp.status_code == 400
        and "larger than" in resp.json()["error"]["details"]["file"][0]
    )


def test_upload_requires_auth(api):
    assert upload(api, "si.cif", st.cif(st.silicon())).status_code == 401
