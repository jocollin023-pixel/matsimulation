"""Uploaded materials (``<prefix>materials``). Owner-only access.

Document::

    {material_id, owner_id, name, formula, reduced_formula, content_hash,
     summary: {...}, facts: {...}, structure: <pymatgen Structure.as_dict()>,
     source: {type: "upload", filename, format}, created_at}
"""

from __future__ import annotations

import re
import uuid

from pymongo import DESCENDING

from backend.common.db import collection
from backend.common.timeutils import iso, utc_now
from backend.engines.workflow.structures import ParsedStructure, facts_to_dict
from backend.integrations.mongodb.collections import MATERIALS

LIST_PROJECTION = {"_id": 0, "structure": 0}


def _source_public(source: dict) -> dict:
    public = {k: source.get(k) for k in ("type", "filename", "format")}
    if source.get("db_id"):  # imported from the materials database (next.md C4)
        public["db_id"] = source["db_id"]
    return public


def to_public(doc: dict) -> dict:
    summary = doc.get("summary") or {}
    return {
        "material_id": doc["material_id"],
        "name": doc.get("name"),
        "formula": doc.get("formula"),
        "reduced_formula": doc.get("reduced_formula"),
        "n_sites": summary.get("n_sites"),
        "elements": summary.get("elements"),
        "lattice": summary.get("lattice"),
        "density": summary.get("density"),
        "spacegroup": summary.get("spacegroup"),
        "source": _source_public(doc.get("source") or {}),
        "created_at": iso(doc.get("created_at")),
    }


class MaterialRepository:
    def __init__(self) -> None:
        self.col = collection(MATERIALS)

    def find_duplicate(self, owner_id: str, content_hash: str) -> dict | None:
        return self.col.find_one(
            {"owner_id": owner_id, "content_hash": content_hash}, LIST_PROJECTION
        )

    def create(
        self,
        owner_id: str,
        parsed: ParsedStructure,
        *,
        name: str,
        filename: str,
        source: dict | None = None,
    ) -> dict:
        doc = {
            "material_id": "mat-" + uuid.uuid4().hex[:16],
            "owner_id": owner_id,
            "name": name,
            "formula": parsed.summary["formula"],
            "reduced_formula": parsed.summary["reduced_formula"],
            "content_hash": parsed.content_hash,
            "summary": parsed.summary,
            "facts": facts_to_dict(parsed.facts),
            "structure": parsed.structure.as_dict(),
            "source": (
                source
                or {
                    "type": "upload",
                    "filename": filename[:255],
                    "format": parsed.file_format,
                }
            ),
            "created_at": utc_now(),
        }
        self.col.insert_one(doc)
        doc.pop("_id", None)
        return doc

    def list_for_owner(
        self, owner_id: str, *, search: str = "", page: int = 1, page_size: int = 25
    ) -> tuple[list[dict], int]:
        query: dict = {"owner_id": owner_id}
        if search:
            pattern = re.compile(re.escape(search.strip()), re.IGNORECASE)
            query["$or"] = [
                {"name": pattern},
                {"formula": pattern},
                {"reduced_formula": pattern},
                {"material_id": pattern},
            ]
        total = self.col.count_documents(query)
        cursor = (
            self.col.find(query, LIST_PROJECTION)
            .sort("created_at", DESCENDING)
            .skip((max(1, page) - 1) * page_size)
            .limit(page_size)
        )
        return list(cursor), total

    def get_owned(
        self, owner_id: str, material_id: str, *, with_structure: bool = False
    ) -> dict | None:
        projection = {"_id": 0} if with_structure else LIST_PROJECTION
        return self.col.find_one(
            {"material_id": material_id, "owner_id": owner_id}, projection
        )
