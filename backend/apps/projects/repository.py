"""Projects (``<prefix>projects``): named groups of a user's calculations (jobs).

Document shape::

    {project_id, owner_id, name, name_normalized, description, is_default, created_at, updated_at}

A calculation belongs to a project through its ``project_id``. Calculations submitted
before projects existed have no ``project_id``; they belong to the owner's default
project.
"""

from __future__ import annotations

from pymongo import ASCENDING

from backend.common.db import collection
from backend.integrations.mongodb.collections import CALCULATIONS, PROJECTS
from shared.enums import DASHBOARD_STATUS_GROUPS


class ProjectRepository:
    def __init__(self) -> None:
        self.col = collection(PROJECTS)
        self.calcs = collection(CALCULATIONS)

    def list_for_owner(self, owner_id: str) -> list[dict]:
        return list(
            self.col.find({"owner_id": owner_id}, {"_id": 0}).sort(
                [("is_default", -1), ("name_normalized", ASCENDING)]
            )
        )

    def get_owned(self, owner_id: str, project_id: str) -> dict | None:
        return self.col.find_one(
            {"owner_id": owner_id, "project_id": project_id}, {"_id": 0}
        )

    def default_for(self, owner_id: str) -> dict | None:
        return self.col.find_one({"owner_id": owner_id, "is_default": True}, {"_id": 0})

    def by_name(self, owner_id: str, name_normalized: str) -> dict | None:
        return self.col.find_one(
            {"owner_id": owner_id, "name_normalized": name_normalized}, {"_id": 0}
        )

    def insert(self, doc: dict) -> None:
        self.col.insert_one(dict(doc))

    def update(self, owner_id: str, project_id: str, fields: dict) -> None:
        self.col.update_one(
            {"owner_id": owner_id, "project_id": project_id}, {"$set": fields}
        )

    def delete(self, owner_id: str, project_id: str) -> None:
        self.col.delete_one(
            {"owner_id": owner_id, "project_id": project_id, "is_default": False}
        )

    # --- the jobs of a project --------------------------------------------------------

    @staticmethod
    def jobs_filter(project: dict) -> dict:
        """Calculations of ``project`` (the default project also holds the owner's
        unassigned ones)."""
        ids = (
            [project["project_id"], None]
            if project.get("is_default")
            else [project["project_id"]]
        )
        return {"owner_id": project["owner_id"], "project_id": {"$in": ids}}

    def counts(self, owner_id: str, default_id: str) -> dict[str, dict]:
        """{project_id: {total, pending, queued, running, completed, failed,
        last_submitted_at}}."""
        pipeline = [
            {"$match": {"owner_id": owner_id}},
            {
                "$group": {
                    "_id": {
                        "p": {"$ifNull": ["$project_id", default_id]},
                        "s": "$status",
                    },
                    "n": {"$sum": 1},
                    "last": {"$max": "$submitted_at"},
                }
            },
        ]
        out: dict[str, dict] = {}
        for row in self.calcs.aggregate(pipeline):
            entry = out.setdefault(
                row["_id"]["p"],
                {"total": 0, "by_status": {}, "last_submitted_at": None},
            )
            entry["total"] += row["n"]
            entry["by_status"][row["_id"]["s"]] = row["n"]
            if row["last"] and (
                entry["last_submitted_at"] is None
                or row["last"] > entry["last_submitted_at"]
            ):
                entry["last_submitted_at"] = row["last"]
        for entry in out.values():
            by_status = entry.pop("by_status")
            for group, statuses in DASHBOARD_STATUS_GROUPS.items():
                entry[group] = sum(by_status.get(str(s), 0) for s in statuses)
        return out

    def move_jobs(
        self, owner_id: str, calculation_ids: list[str], project_id: str
    ) -> int:
        result = self.calcs.update_many(
            {"owner_id": owner_id, "calculation_id": {"$in": calculation_ids}},
            {"$set": {"project_id": project_id}},
        )
        return result.modified_count

    def move_all(self, project: dict, to_project_id: str) -> int:
        return self.calcs.update_many(
            self.jobs_filter(project), {"$set": {"project_id": to_project_id}}
        ).modified_count
