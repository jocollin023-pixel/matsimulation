"""Catalog collections: modeling programs, properties, methods, profiles (webapp.md
5.2-5.3).

Every document belongs to one program (``program_id``). Parameter schemas live
on the program, so one program's parameters never apply to another program.
"""

from __future__ import annotations

from pymongo import ASCENDING

from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.integrations.mongodb.collections import (
    METHODS,
    MODELING_PROGRAMS,
    PROFILES,
    PROPERTIES,
)

_NO_ID = {"_id": 0}
_KEYS = {
    MODELING_PROGRAMS: ("program_id",),
    PROPERTIES: ("program_id", "property_id"),
    METHODS: ("program_id", "method_id"),
    PROFILES: ("program_id", "profile_id"),
}


class CatalogRepository:
    def programs(self) -> list[dict]:
        order = [("order", ASCENDING), ("program_id", ASCENDING)]
        return list(collection(MODELING_PROGRAMS).find({}, _NO_ID).sort(order))

    def program(self, program_id: str) -> dict | None:
        return collection(MODELING_PROGRAMS).find_one(
            {"program_id": program_id}, _NO_ID
        )

    def _for_program(self, name: str, program_id: str) -> list[dict]:
        return list(
            collection(name)
            .find({"program_id": program_id}, _NO_ID)
            .sort("order", ASCENDING)
        )

    def properties(self, program_id: str) -> list[dict]:
        return self._for_program(PROPERTIES, program_id)

    def methods(self, program_id: str) -> list[dict]:
        return self._for_program(METHODS, program_id)

    def profiles(self, program_id: str) -> list[dict]:
        return self._for_program(PROFILES, program_id)

    def upsert(
        self, name: str, doc: dict, *, overwrite: bool, fields: list[str] | None = None
    ) -> str:
        """Insert a seed document. Existing documents are kept unless ``overwrite``
        (admin edits win); with ``fields``, only those fields of an existing document
        are replaced by the code defaults.
        """
        key = {k: doc[k] for k in _KEYS[name]}
        now = utc_now()
        if fields:
            values = {k: doc[k] for k in fields if k in doc}
            rest = {k: v for k, v in doc.items() if k not in values}
            update = {"$setOnInsert": {**rest, "created_at": now}}
            if values:
                update["$set"] = {**values, "updated_at": now}
            else:
                update["$setOnInsert"]["updated_at"] = now
            result = collection(name).update_one(key, update, upsert=True)
        elif overwrite:
            result = collection(name).update_one(
                key,
                {
                    "$set": {**doc, "updated_at": now},
                    "$setOnInsert": {"created_at": now},
                },
                upsert=True,
            )
        else:
            result = collection(name).update_one(
                key,
                {"$setOnInsert": {**doc, "created_at": now, "updated_at": now}},
                upsert=True,
            )
        if result.upserted_id is not None:
            return "created"
        return (
            "updated"
            if (overwrite or fields) and result.modified_count
            else "unchanged"
        )
