"""Saved custom workflows (next.md D): create, save new versions, duplicate, share,
list.

Document (``<prefix>custom_workflows``)::

    {workflow_id, owner_id, name, description, version, steps, versions: [{version,
    steps, saved_at}],
     shared_with: [user_id], created_at, updated_at}

Every save creates a new, immutable version (runs record which version they used); the
last ``MAX_VERSIONS`` are kept. Owners can share a workflow with experts, who may view,
duplicate and run it.
"""

from __future__ import annotations

import copy
import uuid

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations.request_service import cluster_limits
from backend.apps.users.repository import UserRepository
from backend.common.db import collection
from backend.common.exceptions import NotFound
from backend.common.timeutils import iso, utc_now
from backend.engines.workflow.custom.runners import (
    EXPERT_ONLY,
    MAX_FILE_BYTES,
    MAX_FILES,
    RUNNERS,
    reserved_names,
)
from backend.engines.workflow.custom.validate import validate_steps
from backend.integrations.mongodb.collections import CUSTOM_WORKFLOWS
from shared.enums import UserRole

MAX_VERSIONS = 50
MAX_NAME = 200


def _col():
    return collection(CUSTOM_WORKFLOWS)


def allowed_programs(user) -> set[str] | None:
    """Programs ``user`` may put in a workflow: generic script steps run arbitrary
    commands on the cluster, so only experts and administrators may use them. None: no
    user to check (queue side).
    """
    if user is None or user.is_admin or user.is_expert:
        return None
    return set(RUNNERS) - EXPERT_ONLY


def check(steps, user=None) -> list[str]:
    limits = cluster_limits()
    return validate_steps(
        steps,
        max_nodes=limits.max_nodes,
        max_walltime_hours=limits.max_walltime_hours,
        allowed_programs=allowed_programs(user),
    )


def _clean_steps(steps, user) -> list[dict]:
    errors = check(steps, user)
    if errors:
        raise ValidationError({"steps": errors})
    return [
        {
            "key": s["key"],
            "label": str(s.get("label") or s["key"])[:100],
            "program_id": s["program_id"],
            "method_id": s.get("method_id") or None,
            "files": dict(s["files"]),
            "uses": [
                {"step": u["step"], "output": u["output"]} for u in s.get("uses") or []
            ],
            "resources": {
                "nodes": int((s.get("resources") or {}).get("nodes", 1)),
                "walltime_hours": float(
                    (s.get("resources") or {}).get("walltime_hours", 1)
                ),
            },
        }
        for s in steps
    ]


def _name(value) -> str:
    name = str(value or "").strip()[:MAX_NAME]
    if not name:
        raise ValidationError({"name": ["Give the workflow a name."]})
    return name


def public(doc: dict, user, *, full: bool = True) -> dict:
    body = {
        "workflow_id": doc["workflow_id"],
        "name": doc["name"],
        "description": doc.get("description", ""),
        "version": doc["version"],
        "is_owner": doc["owner_id"] == user.id,
        "programs": sorted({s["program_id"] for s in doc["steps"]}),
        "n_steps": len(doc["steps"]),
        "created_at": iso(doc.get("created_at")),
        "updated_at": iso(doc.get("updated_at")),
    }
    if full:
        users = UserRepository()
        body["steps"] = doc["steps"]
        body["versions"] = [
            {"version": v["version"], "saved_at": iso(v.get("saved_at"))}
            for v in doc["versions"]
        ]
        body["shared_with"] = [
            u.username
            for uid in doc.get("shared_with", [])
            if (u := users.get_by_id(uid))
        ]
        owner = users.get_by_id(doc["owner_id"])
        body["owner"] = owner.username if owner else None
    return body


def get_visible(user, workflow_id: str) -> dict:
    doc = _col().find_one({"workflow_id": workflow_id}, {"_id": 0})
    if doc is None or not (
        user.is_admin
        or doc["owner_id"] == user.id
        or user.id in doc.get("shared_with", [])
    ):
        raise NotFound("Workflow not found.")
    return doc


def _owned(user, workflow_id: str) -> dict:
    doc = get_visible(user, workflow_id)
    if doc["owner_id"] != user.id and not user.is_admin:
        raise NotFound("Workflow not found.")
    return doc


def list_for(user) -> list[dict]:
    query = {"$or": [{"owner_id": user.id}, {"shared_with": user.id}]}
    return [
        public(d, user, full=False)
        for d in _col().find(query, {"_id": 0}).sort("updated_at", -1).limit(200)
    ]


def create(user, data: dict) -> dict:
    steps = _clean_steps(data.get("steps"), user)
    now = utc_now()
    doc = {
        "workflow_id": "wf-" + uuid.uuid4().hex[:12],
        "owner_id": user.id,
        "name": _name(data.get("name")),
        "description": str(data.get("description") or "")[:2000],
        "version": 1,
        "steps": steps,
        "versions": [{"version": 1, "steps": steps, "saved_at": now}],
        "shared_with": [],
        "created_at": now,
        "updated_at": now,
    }
    _col().insert_one(dict(doc))
    AuditLog().record(
        "workflow_custom.created",
        actor_id=user.id,
        target_type="custom_workflow",
        target_id=doc["workflow_id"],
        details={"name": doc["name"], "steps": len(steps)},
    )
    return doc


def save(user, workflow_id: str, data: dict) -> dict:
    """Save a new version (and optionally rename)."""
    doc = _owned(user, workflow_id)
    steps = _clean_steps(data.get("steps", doc["steps"]), user)
    now = utc_now()
    version = doc["version"] + 1
    versions = (
        doc["versions"] + [{"version": version, "steps": steps, "saved_at": now}]
    )[-MAX_VERSIONS:]
    changes = {
        "steps": steps,
        "version": version,
        "versions": versions,
        "updated_at": now,
        "name": _name(data.get("name", doc["name"])),
        "description": str(data.get("description", doc.get("description", "")))[:2000],
    }
    _col().update_one(
        {"workflow_id": workflow_id, "version": doc["version"]}, {"$set": changes}
    )
    return _col().find_one({"workflow_id": workflow_id}, {"_id": 0})


def version_steps(doc: dict, version: int | None) -> tuple[int, list[dict]]:
    if version in (None, "", doc["version"]):
        return doc["version"], doc["steps"]
    try:
        wanted = int(version)
    except (TypeError, ValueError):
        raise ValidationError({"version": ["Must be a version number."]}) from None
    match = next((v for v in doc["versions"] if v["version"] == wanted), None)
    if match is None:
        raise ValidationError({"version": [f"Version {wanted} is not kept any more."]})
    return wanted, match["steps"]


def duplicate(user, workflow_id: str) -> dict:
    source = get_visible(user, workflow_id)
    return create(
        user,
        {
            "name": f"{source['name']} (copy)"[:MAX_NAME],
            "description": source.get("description"),
            "steps": copy.deepcopy(source["steps"]),
        },
    )


def delete(user, workflow_id: str) -> None:
    _owned(user, workflow_id)
    _col().delete_one({"workflow_id": workflow_id})
    AuditLog().record(
        "workflow_custom.deleted",
        actor_id=user.id,
        target_type="custom_workflow",
        target_id=workflow_id,
    )


def share(user, workflow_id: str, usernames, *, remove: bool = False) -> dict:
    doc = _owned(user, workflow_id)
    if (
        not isinstance(usernames, list)
        or not usernames
        or not all(isinstance(u, str) for u in usernames)
    ):
        raise ValidationError({"usernames": ["Give a non-empty list of usernames."]})
    users = UserRepository()
    ids, errors = [], []
    for name in usernames:
        u = users.get_by_username(name.strip())
        if u is None or (not remove and u.role != UserRole.EXPERT):
            errors.append(f"'{name}' is not an expert.")
        else:
            ids.append(u.id)
    if errors:
        raise ValidationError({"usernames": errors})
    op = (
        {"$pull": {"shared_with": {"$in": ids}}}
        if remove
        else {"$addToSet": {"shared_with": {"$each": ids}}}
    )
    _col().update_one({"workflow_id": workflow_id}, op)
    return _col().find_one({"workflow_id": doc["workflow_id"]}, {"_id": 0})


def templates(user=None) -> dict:
    """Starting files per program the user may use, which of them are required, the file
    limits, and what each program can pass on (for the editor). Every step can also take
    the result files of any earlier step.
    """
    allowed = allowed_programs(user)
    return {
        pid: {
            "files": r.template(),
            "required": list(r.files),
            "outputs": list(r.outputs),
            "consumes": list(r.consumes),
            "placeholders": list(r.placeholders),
            "max_files": MAX_FILES,
            "max_file_bytes": MAX_FILE_BYTES,
            "reserved": sorted(reserved_names(r)),
        }
        for pid, r in RUNNERS.items()
        if allowed is None or pid in allowed
    }


def _material_structure(user, material_id) -> tuple[dict, dict]:
    from backend.apps.materials.repository import MaterialRepository

    material = (
        MaterialRepository().get_owned(user.id, material_id, with_structure=True)
        if isinstance(material_id, str)
        else None
    )
    if material is None or not material.get("structure"):
        raise ValidationError({"material_id": ["Material not found."]})
    return material, material["structure"]


def import_structure(user, program_id, material_id, files) -> dict:
    """POST import-structure/: write a material's species, cell and atomic positions
    into a step's input files (Quantum ESPRESSO: pw.in cards; VASP: POSCAR. Generic
    steps use placeholders)."""
    runner = RUNNERS.get(program_id)
    if runner is None or not hasattr(runner, "import_structure"):
        raise ValidationError(
            {
                "program_id": [
                    "Structure import is available for Quantum ESPRESSO and VASP steps."
                ]
            }
        )
    if not isinstance(files, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in files.items()
    ):
        raise ValidationError({"files": ["Give the step's files as {name: text}."]})
    material, structure = _material_structure(user, material_id)
    from collections import Counter

    from backend.engines.workflow.custom.runners import _structure

    s = _structure(structure)
    counts = Counter(site.specie.symbol for site in s)
    return {
        "files": runner.import_structure(files or runner.template(), structure),
        "material": {
            "material_id": material["material_id"],
            "name": material.get("name"),
            "formula": s.composition.reduced_formula,
            "nat": len(s),
            "species": [
                {"element": el, "count": n} for el, n in sorted(counts.items())
            ],
        },
    }


STRUCTURE_FILE = {"qe": "pw.in", "vasp": "POSCAR"}


def structure_mismatches(steps: list[dict], material_id: str, user) -> list[str]:
    """Steps whose written-out structure is not the run's material (same atoms,
    element by element)."""
    from collections import Counter

    from backend.engines.workflow.custom.runners import _structure

    written = [
        (s, RUNNERS[s["program_id"]].written_species(s.get("files") or {}))
        for s in steps
        if hasattr(RUNNERS.get(s["program_id"]), "written_species")
    ]
    written = [(s, w) for s, w in written if w is not None]
    if not written:
        return []
    _, structure = _material_structure(user, material_id)
    atoms = Counter(site.specie.symbol for site in _structure(structure))
    return [
        f"Step {s['key']}: {STRUCTURE_FILE[s['program_id']]} holds a different"
        f" structure ({len(w)} atoms) than this material ({sum(atoms.values())} atoms)."
        " Import the material's structure into the step, or run it on the material it"
        " was imported from."
        for s, w in written
        if Counter(w) != atoms
    ]
