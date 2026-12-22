"""API helpers shared by the backend tests (plain functions; the fixtures are in
conftest.py)."""

import base64
import io
import uuid
import zipfile

UPLOAD = "/api/v1/materials/upload/"
MATERIALS = "/api/v1/materials"
SUBMIT = "/api/v1/calculations/submit/"
BATCHES = "/api/v1/calculations/batches"


# --- materials ------------------------------------------------------------------------


def upload(client, filename, content, name=""):
    """POST one structure file; returns the response."""
    return client.post(
        UPLOAD, {"filename": filename, "content": content, "name": name}, format="json"
    )


def add_structures(client, **payload):
    """POST a bulk upload (files and/or a base64 zip); returns the per-file results."""
    resp = client.post(f"{MATERIALS}/bulk/", payload, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()["results"]


def zip_of(files: dict) -> str:
    """Base64 zip archive of {name: text}."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return base64.b64encode(buffer.getvalue()).decode()


# --- calculation requests -------------------------------------------------------------


def req(
    material_id,
    properties=("band_structure",),
    method="pbe",
    profile="standard",
    **params,
):
    """A VASP calculation request body."""
    return {
        "material_id": material_id,
        "program_id": "vasp",
        "properties": list(properties),
        "method_id": method,
        "profile_id": profile,
        "parameters": params,
    }


def submit(client, payload, key=None):
    """POST a submission with an idempotency key (a fresh one unless given); returns
    the response."""
    return client.post(
        SUBMIT, payload, format="json", HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex
    )


def submitted(client, payload):
    """Submit and return the created calculation (asserts 201)."""
    resp = submit(client, payload)
    assert resp.status_code == 201, resp.json()
    return resp.json()["calculation"]


def detail(client, calc_id):
    """The calculation document of the detail endpoint (asserts 200)."""
    resp = client.get(f"/api/v1/calculations/{calc_id}/")
    assert resp.status_code == 200, resp.json()
    return resp.json()["calculation"]


# --- batches --------------------------------------------------------------------------


def batch_config():
    """The shared request of a batch (a static VASP calculation, no material)."""
    body = req("unused", ["static"])
    body.pop("material_id")
    return body


def submit_batch(client, material_ids, key=None, **extra):
    """POST a batch over ``material_ids``; returns the response."""
    return client.post(
        f"{BATCHES}/",
        {"config": batch_config(), "material_ids": material_ids, **extra},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
    )


# --- result documents (atomate2 TaskDoc layout built from real pymatgen objects) ------


def band_structure(structure):
    """A pymatgen BandStructureSymmLine with 4 valence and 4 conduction bands, Fermi
    level 5 eV."""
    import numpy as np
    from pymatgen.electronic_structure.bandstructure import BandStructureSymmLine
    from pymatgen.electronic_structure.core import Spin
    from pymatgen.symmetry.bandstructure import HighSymmKpath

    kpath = HighSymmKpath(structure)
    kpts, labels = kpath.get_kpoints(line_density=10, coords_are_cartesian=False)
    rec = structure.lattice.reciprocal_lattice
    k = np.linalg.norm(rec.get_cartesian_coords(np.asarray(kpts)), axis=1)
    valence = [-12 + 2 * i - 0.5 * k for i in range(4)]
    conduction = [6.2 + 1.5 * i + 0.8 * k for i in range(4)]
    eig = np.array(valence + conduction) + 5.0
    labels_dict = {lbl: kp for lbl, kp in zip(labels, kpts) if lbl}
    return BandStructureSymmLine(
        kpts,
        {Spin.up: eig},
        rec,
        efermi=5.0,
        labels_dict=labels_dict,
        structure=structure,
    )


def complete_dos(structure):
    """A pymatgen CompleteDos: two Gaussian peaks, s and p projections on every site."""
    import numpy as np
    from pymatgen.electronic_structure.core import Orbital, Spin
    from pymatgen.electronic_structure.dos import CompleteDos, Dos

    energies = np.linspace(-20, 25, 4501)
    total = np.exp(-((energies - 2.0) ** 2)) + np.exp(-((energies - 9.0) ** 2))
    pdos = {
        site: {Orbital.s: {Spin.up: total / 4}, Orbital.px: {Spin.up: total / 8}}
        for site in structure
    }
    return CompleteDos(structure, Dos(5.0, energies, {Spin.up: total}), pdos)


def vasp_task(structure, *, objects_key="vasp_objects", bs_key="bandstructure"):
    """A VASP-like task document with output, two ionic steps, a band structure and a
    DOS."""
    return {
        "output": {
            "energy": -43.4,
            "energy_per_atom": -5.425,
            "bandgap": 0.6,
            "structure": structure.as_dict(),
            "forces": [[0.0, 0.0, 0.01]] * len(structure),
            "stress": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        },
        "calcs_reversed": [
            {
                "output": {
                    "efermi": 5.0,
                    "is_metal": False,
                    "is_gap_direct": False,
                    "bandgap": 0.6,
                    "ionic_steps": [
                        {"e_0_energy": -43.0, "forces": [[0, 0, 0.3]] * 8},
                        {"e_0_energy": -43.4, "forces": [[0, 0, 0.01]] * 8},
                    ],
                }
            }
        ],
        objects_key: {
            bs_key: band_structure(structure).as_dict(),
            "dos": complete_dos(structure).as_dict(),
        },
        "dir_name": "node1:/scratch/run_1",
    }


def complete_flow(gateway, outputs_by_name, run_dir=None):
    """Mark the gateway's only flow completed, with ``outputs_by_name`` as the jobs'
    outputs."""
    flow = gateway.only_flow()
    gateway.set_jobs(flow, lambda j: True, "COMPLETED")
    gateway.set_flow(flow, "COMPLETED")
    for name, output in outputs_by_name.items():
        gateway.set_output(flow, lambda j, n=name: j.name == n, output, run_dir=run_dir)
    return flow
