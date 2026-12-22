"""Import structures from the external materials database by ID (next.md C4).

Each structure is fetched over HTTP (backend/integrations/materials_db), written out as
CIF and parsed by the same ``parse_structure`` as an upload, so every upload check
(size, sites, ordering, lattice, interatomic distances) applies. Identical structures
already owned by the user are reused, like duplicate uploads. The result is reported per
ID: one bad ID never fails the others.
"""

from __future__ import annotations

import warnings

from django.conf import settings
from rest_framework import status as http
from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.materials.repository import MaterialRepository, to_public
from backend.common.exceptions import AppError
from backend.engines.workflow.structures import StructureError, parse_structure
from backend.integrations.materials_db.client import (
    MaterialsDbError,
    MaterialsDbSettings,
    MaterialsDbUnavailable,
    get_client,
    valid_id,
)


class MaterialsDbDown(AppError):
    status_code = http.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "materials_db_unavailable"
    default_detail = "The materials database is not reachable. Please try again later."


class MaterialsDbBroken(AppError):
    status_code = http.HTTP_502_BAD_GATEWAY
    default_code = "materials_db_error"
    default_detail = "The materials database returned an unexpected answer."


def db_settings() -> MaterialsDbSettings:
    cfg = settings.MATERIALS_DB
    return MaterialsDbSettings(
        base_url=cfg["URL"],
        api_key=cfg["API_KEY"],
        timeout=cfg["TIMEOUT_SECONDS"],
        verify_tls=cfg["VERIFY_TLS"],
    )


def enabled() -> bool:
    return db_settings().configured


def _cif_text(structure: dict) -> str:
    from pymatgen.core import Structure
    from pymatgen.io.cif import CifWriter

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return str(CifWriter(Structure.from_dict(structure)))


def _clean_ids(ids) -> list[str]:
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise ValidationError({"ids": ["Give a non-empty list of database IDs."]})
    ids = list(dict.fromkeys(i.strip() for i in ids if i.strip()))
    limit = settings.MATERIALS_DB["MAX_IMPORT"]
    if len(ids) > limit:
        raise ValidationError({"ids": [f"Import at most {limit} structures at once."]})
    return ids


def import_by_ids(user, ids, *, limits) -> list[dict]:
    """Import structures for ``user``; returns one result per requested ID, in order."""
    ids = _clean_ids(ids)
    try:
        found, missing = get_client(db_settings()).get_structures(
            [i for i in ids if valid_id(i)]
        )
    except MaterialsDbUnavailable as exc:
        raise MaterialsDbDown(str(exc)) from exc
    except MaterialsDbError as exc:
        raise MaterialsDbBroken(str(exc)) from exc
    by_id = {s.id: s for s in found}
    repo = MaterialRepository()
    results = []
    for db_id in ids:
        entry = by_id.get(db_id)
        if not valid_id(db_id):
            results.append(
                {"db_id": db_id, "ok": False, "error": "Not a valid database ID."}
            )
            continue
        if entry is None or db_id in missing:
            results.append(
                {
                    "db_id": db_id,
                    "ok": False,
                    "error": "Not found in the materials database.",
                }
            )
            continue
        try:
            parsed = parse_structure(f"{db_id}.cif", _cif_text(entry.structure), limits)
        except StructureError as exc:
            results.append({"db_id": db_id, "ok": False, "error": str(exc)})
            continue
        # a malformed structure dict from the other side
        except Exception:  # noqa: BLE001
            results.append(
                {
                    "db_id": db_id,
                    "ok": False,
                    "error": "The stored structure could not be read.",
                }
            )
            continue
        existing = repo.find_duplicate(user.id, parsed.content_hash)
        if existing:
            results.append(
                {
                    "db_id": db_id,
                    "ok": True,
                    "duplicate": True,
                    "material": to_public(existing),
                }
            )
            continue
        doc = repo.create(
            user.id,
            parsed,
            name=f"{parsed.summary['reduced_formula']} ({db_id})",
            filename=f"{db_id}.cif",
            source={
                "type": "database",
                "db_id": db_id,
                "format": "cif",
                "db_source": entry.source,
                "db_updated_at": entry.updated_at,
            },
        )
        AuditLog().record(
            "material.imported",
            actor_id=user.id,
            target_type="material",
            target_id=doc["material_id"],
            details={"db_id": db_id, "formula": doc["formula"]},
        )
        results.append(
            {"db_id": db_id, "ok": True, "duplicate": False, "material": to_public(doc)}
        )
    return results
