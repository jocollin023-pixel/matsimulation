"""Read access to application calculation records (``<prefix>calculations``).

Phase 1 only reads. Records are created by the submission pipeline in Phase 3.
Document shape (integration contract, see docs/integration-contracts.md)::

    {
      calculation_id, owner_id, shared_with: [user_id, ...],
      material: {name, formula}, program_id, properties: [...], method, profile,
      status, outcome, submitted_at, completed_at, updated_at,
      credits: {estimated, consumed}
    }
"""

from __future__ import annotations

import re

from pymongo import DESCENDING

from backend.common.db import collection
from backend.integrations.mongodb.collections import CALCULATIONS
from shared.enums import DASHBOARD_STATUS_GROUPS, WorkflowStatus

MAX_PAGE_SIZE = 100


def visible_to(user_id: str) -> dict:
    """Ownership filter: users only see calculations they own or were explicitly shared (webapp.md 4.2)."""
    return {"$or": [{"owner_id": user_id}, {"shared_with": user_id}]}


class CalculationRepository:
    def __init__(self) -> None:
        self.col = collection(CALCULATIONS)

    def list_for_user(
        self,
        user_id: str,
        *,
        search: str = "",
        status: str | None = None,
        program_id: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[dict], int]:
        clauses: list[dict] = [visible_to(user_id)]
        if status:
            clauses.append({"status": status})
        if program_id:
            clauses.append({"program_id": program_id})
        if search:
            pattern = re.compile(re.escape(search.strip()), re.IGNORECASE)
            clauses.append(
                {"$or": [{"calculation_id": pattern}, {"material.formula": pattern}, {"material.name": pattern}]}
            )
        query = {"$and": clauses}
        page_size = max(1, min(page_size, MAX_PAGE_SIZE))
        page = max(1, page)
        total = self.col.count_documents(query)
        cursor = (
            self.col.find(query, {"_id": 0})
            .sort([("submitted_at", DESCENDING), ("calculation_id", DESCENDING)])
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        return list(cursor), total

    def get_visible(self, user_id: str, calculation_id: str) -> dict | None:
        return self.col.find_one({"$and": [{"calculation_id": calculation_id}, visible_to(user_id)]}, {"_id": 0})

    def status_counts(self, user_id: str) -> dict[str, int]:
        pipeline = [{"$match": visible_to(user_id)}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]
        by_status = {row["_id"]: row["n"] for row in self.col.aggregate(pipeline)}
        counts = {"total": sum(by_status.values())}
        for group, statuses in DASHBOARD_STATUS_GROUPS.items():
            counts[group] = sum(by_status.get(str(st), 0) for st in statuses)
        return counts

    def recent_activity(self, user_id: str, limit: int = 5) -> list[dict]:
        return list(self.col.find(visible_to(user_id), {"_id": 0}).sort("updated_at", DESCENDING).limit(limit))

    def recent_results(self, user_id: str, limit: int = 5) -> list[dict]:
        query = {"$and": [visible_to(user_id), {"status": str(WorkflowStatus.COMPLETED)}]}
        return list(self.col.find(query, {"_id": 0}).sort("completed_at", DESCENDING).limit(limit))

    # --- Phase 3: submission records ---------------------------------------------
    def insert(self, doc: dict) -> None:
        self.col.insert_one(doc)
        doc.pop("_id", None)

    def get(self, calculation_id: str) -> dict | None:
        return self.col.find_one({"calculation_id": calculation_id}, {"_id": 0})

    def update_if(self, calculation_id: str, expected: dict, fields: dict, push: dict | None = None) -> bool:
        """Conditional atomic update: applies only if the document still matches ``expected``."""
        update: dict = {"$set": fields}
        if push:
            update["$push"] = push
        return self.col.update_one({"calculation_id": calculation_id, **expected}, update).modified_count == 1

    def find_completed_stage(self, owner_id: str, fingerprint: str) -> str | None:
        doc = self.col.find_one({"owner_id": owner_id,
                                 "stages": {"$elemMatch": {"fingerprint": fingerprint, "state": "completed"}}},
                                {"calculation_id": 1}, sort=[("completed_at", DESCENDING)])
        return doc["calculation_id"] if doc else None

    def non_terminal(self, statuses: list[str], limit: int) -> list[dict]:
        return list(self.col.find({"status": {"$nin": statuses}}, {"_id": 0}).sort("updated_at", 1).limit(limit))
