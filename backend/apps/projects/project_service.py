"""Projects: group calculations (jobs) by research question, like folders.

Rules:
* Projects are private to their owner. A calculation shared with you stays in its
  owner's project.
* Every user has one **default project** ("Default project"), created on first use. It
  holds calculations submitted without a project and those of a deleted project; it
  cannot be deleted.
* Names are unique per owner (case-insensitive), 1-100 characters; descriptions up to
  2000.
* Deleting a project never deletes calculations: they move to the default project.
* Moving calculations between projects is allowed for the owner's own calculations only.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import uuid

from pymongo.errors import DuplicateKeyError
from rest_framework import status as http
from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.projects.repository import ProjectRepository
from backend.common.exceptions import AppError, NotFound
from backend.common.timeutils import iso, utc_now

DEFAULT_NAME = "Default project"
MAX_NAME = 100
MAX_DESCRIPTION = 2000
MAX_MOVE = 500
_CALC_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


class ProjectNameTaken(AppError):
    status_code = http.HTTP_409_CONFLICT
    default_code = "project_name_taken"
    default_detail = "You already have a project with this name."


class DefaultProjectLocked(AppError):
    status_code = http.HTTP_409_CONFLICT
    default_code = "default_project"
    default_detail = "The default project cannot be deleted."


def _normalize(name: str) -> str:
    return " ".join(name.split()).casefold()


def _clean_name(value) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise ValidationError({"name": ["A project needs a name."]})
    if len(name) > MAX_NAME:
        raise ValidationError({"name": [f"At most {MAX_NAME} characters."]})
    return name


def _clean_description(value) -> str:
    text = str(value or "").strip()
    if len(text) > MAX_DESCRIPTION:
        raise ValidationError(
            {"description": [f"At most {MAX_DESCRIPTION} characters."]}
        )
    return text


def _default_id(owner_id: str) -> str:
    """Fixed id of the owner's default project: the unique project_id index makes it
    exist only once."""
    return "proj-d" + hashlib.sha256(str(owner_id).encode()).hexdigest()[:16]


def _new_doc(owner_id: str, name: str, description: str, *, is_default: bool) -> dict:
    now = utc_now()
    project_id = (
        _default_id(owner_id) if is_default else "proj-" + uuid.uuid4().hex[:12]
    )
    return {
        "project_id": project_id,
        "owner_id": owner_id,
        "name": name,
        "name_normalized": _normalize(name),
        "description": description,
        "is_default": is_default,
        "created_at": now,
        "updated_at": now,
    }


def ensure_default(owner_id: str) -> dict:
    """The owner's default project, created on first use (safe under concurrent
    requests)."""
    repo = ProjectRepository()
    found = repo.default_for(owner_id)
    if found:
        return found
    name = DEFAULT_NAME
    if repo.by_name(owner_id, _normalize(name)):  # a user project already took the name
        name = f"{DEFAULT_NAME} ({uuid.uuid4().hex[:4]})"
    with contextlib.suppress(DuplicateKeyError):  # else created by a concurrent request
        repo.insert(
            _new_doc(
                owner_id,
                name,
                "Calculations submitted without a project.",
                is_default=True,
            )
        )
    return repo.default_for(owner_id)


def public(doc: dict, counts: dict | None = None) -> dict:
    counts = counts or {}
    return {
        "project_id": doc["project_id"],
        "name": doc["name"],
        "description": doc.get("description") or "",
        "is_default": bool(doc.get("is_default")),
        "created_at": iso(doc.get("created_at")),
        "updated_at": iso(doc.get("updated_at")),
        "jobs": {
            k: counts.get(k, 0)
            for k in ("total", "pending", "queued", "running", "completed", "failed")
        },
        "last_submitted_at": iso(counts.get("last_submitted_at")),
    }


def list_projects(user) -> list[dict]:
    default = ensure_default(user.id)
    repo = ProjectRepository()
    counts = repo.counts(user.id, default["project_id"])
    return [
        public(p, counts.get(p["project_id"])) for p in repo.list_for_owner(user.id)
    ]


def get(user, project_id: str) -> dict:
    """The user's project (404 for anyone else's)."""
    ensure_default(user.id)
    doc = ProjectRepository().get_owned(user.id, str(project_id))
    if doc is None:
        raise NotFound("Project not found.")
    return doc


def detail(user, project_id: str) -> dict:
    doc = get(user, project_id)
    default = ensure_default(user.id)
    counts = ProjectRepository().counts(user.id, default["project_id"])
    return public(doc, counts.get(doc["project_id"]))


def create(user, data: dict) -> dict:
    ensure_default(user.id)
    name, description = _clean_name(data.get("name")), _clean_description(
        data.get("description")
    )
    repo = ProjectRepository()
    if repo.by_name(user.id, _normalize(name)):
        raise ProjectNameTaken()
    doc = _new_doc(user.id, name, description, is_default=False)
    try:
        repo.insert(doc)
    except DuplicateKeyError:
        raise ProjectNameTaken() from None
    AuditLog().record(
        "project.created",
        actor_id=user.id,
        target_type="project",
        target_id=doc["project_id"],
        details={"name": name},
    )
    return public(doc)


def update(user, project_id: str, data: dict) -> dict:
    doc = get(user, project_id)
    fields: dict = {}
    if "name" in data:
        name = _clean_name(data.get("name"))
        other = ProjectRepository().by_name(user.id, _normalize(name))
        if other and other["project_id"] != doc["project_id"]:
            raise ProjectNameTaken()
        fields.update(name=name, name_normalized=_normalize(name))
    if "description" in data:
        fields["description"] = _clean_description(data.get("description"))
    if fields:
        fields["updated_at"] = utc_now()
        try:
            ProjectRepository().update(user.id, doc["project_id"], fields)
        except DuplicateKeyError:
            raise ProjectNameTaken() from None
        AuditLog().record(
            "project.updated",
            actor_id=user.id,
            target_type="project",
            target_id=doc["project_id"],
            details={k: v for k, v in fields.items() if k in ("name",)},
        )
    return detail(user, doc["project_id"])


def delete(user, project_id: str) -> dict:
    doc = get(user, project_id)
    if doc.get("is_default"):
        raise DefaultProjectLocked()
    repo = ProjectRepository()
    default = ensure_default(user.id)
    moved = repo.move_all(doc, default["project_id"])
    repo.delete(user.id, doc["project_id"])
    AuditLog().record(
        "project.deleted",
        actor_id=user.id,
        target_type="project",
        target_id=doc["project_id"],
        details={"name": doc["name"], "jobs_moved_to_default": moved},
    )
    return {
        "deleted": doc["project_id"],
        "moved_to": default["project_id"],
        "moved": moved,
    }


def move_jobs(user, project_id: str, calculation_ids) -> dict:
    """Move the user's own calculations into the project."""
    doc = get(user, project_id)
    if not isinstance(calculation_ids, list) or not calculation_ids:
        raise ValidationError(
            {"calculation_ids": ["Give a non-empty list of calculation ids."]}
        )
    if len(calculation_ids) > MAX_MOVE or not all(
        isinstance(c, str) and _CALC_ID.match(c) for c in calculation_ids
    ):
        raise ValidationError(
            {"calculation_ids": [f"At most {MAX_MOVE} valid calculation ids."]}
        )
    moved = ProjectRepository().move_jobs(
        user.id, list(dict.fromkeys(calculation_ids)), doc["project_id"]
    )
    AuditLog().record(
        "project.jobs_moved",
        actor_id=user.id,
        target_type="project",
        target_id=doc["project_id"],
        details={"count": moved},
    )
    return {"moved": moved, "project": detail(user, doc["project_id"])}


def resolve_for_submit(user, project_id) -> str:
    """The project a new calculation goes into: the given one (must be the user's) or
    the default."""
    if project_id in (None, ""):
        return ensure_default(user.id)["project_id"]
    if not isinstance(project_id, str):
        raise ValidationError({"project_id": ["Must be a project id."]})
    try:
        return get(user, project_id)["project_id"]
    except NotFound:
        raise ValidationError({"project_id": ["Project not found."]}) from None


def jobs_filter(user, project_id: str) -> dict:
    """Calculation filter for the project's jobs (raises 404 for a project that is
    not the user's)."""
    return ProjectRepository.jobs_filter(get(user, project_id))
