"""Platform statistics for administrators (GET /api/v1/admin/stats/?days=30).

Everything comes from the application's own MongoDB collections (no cluster accounting
needed), so the page works even when SLURM's ``sacct`` is unreachable. CPU-hours stay in
the usage report (operations.usage_report).
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from rest_framework.exceptions import ValidationError

from backend.apps.administration.users_admin import usernames
from backend.common.db import collection
from backend.common.timeutils import iso, utc_now
from backend.integrations.mongodb import collections as c
from shared.enums import DASHBOARD_STATUS_GROUPS, WorkflowStatus

PERIODS = (7, 30, 90, 365)
TOP = 8


def _group_of(status: str) -> str:
    for group, statuses in DASHBOARD_STATUS_GROUPS.items():
        if status in {str(s) for s in statuses}:
            return group
    return "other"  # cancelled, rejected


def _count(name: str, query: dict | None = None) -> int:
    return collection(name).count_documents(query or {})


def platform_stats(days: int) -> dict:
    if days not in PERIODS:
        raise ValidationError({"days": [f"One of {', '.join(map(str, PERIODS))}."]})
    now = utc_now()
    since = now - timedelta(days=days)
    calcs = collection(c.CALCULATIONS)

    # --- users ------------------------------------------------------------------------
    users = collection(c.USERS)
    by_role = {
        row["_id"]: row["n"]
        for row in users.aggregate([{"$group": {"_id": "$role", "n": {"$sum": 1}}}])
    }
    by_status = {
        row["_id"]: row["n"]
        for row in users.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])
    }
    submitters = calcs.distinct("owner_id", {"submitted_at": {"$gte": since}})
    user_stats = {
        "total": sum(by_role.values()),
        "by_role": by_role,
        "by_status": by_status,
        "new": users.count_documents({"created_at": {"$gte": since}}),
        "signed_in": users.count_documents({"last_login_at": {"$gte": since}}),
        "submitting": len(submitters),
    }

    # --- calculations in the period ---------------------------------------------------
    period = {"submitted_at": {"$gte": since}}
    status_counts = Counter(
        {
            row["_id"]: row["n"]
            for row in calcs.aggregate(
                [{"$match": period}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]
            )
        }
    )
    groups = Counter()
    for status, n in status_counts.items():
        groups[_group_of(status)] += n
    finished = groups["completed"] + groups["failed"]
    credits = next(
        iter(
            calcs.aggregate(
                [
                    {"$match": period},
                    {
                        "$group": {
                            "_id": None,
                            "estimated": {
                                "$sum": {"$ifNull": ["$credits.estimated", 0]}
                            },
                            "consumed": {"$sum": {"$ifNull": ["$credits.consumed", 0]}},
                        }
                    },
                ]
            )
        ),
        {},
    )
    runtime = next(
        iter(
            calcs.aggregate(
                [
                    {
                        "$match": {
                            **period,
                            "status": str(WorkflowStatus.COMPLETED),
                            "started_at": {"$ne": None},
                            "completed_at": {"$ne": None},
                        }
                    },
                    {
                        "$project": {
                            "s": {
                                "$divide": [
                                    {"$subtract": ["$completed_at", "$started_at"]},
                                    1000,
                                ]
                            }
                        }
                    },
                    {"$group": {"_id": None, "avg": {"$avg": "$s"}, "n": {"$sum": 1}}},
                ]
            )
        ),
        {},
    )

    def top(field: str, unwind: bool = False) -> list[dict]:
        pipeline = (
            [{"$match": period}]
            + ([{"$unwind": f"${field}"}] if unwind else [])
            + [
                {"$group": {"_id": f"${field}", "n": {"$sum": 1}}},
                {"$sort": {"n": -1, "_id": 1}},
                {"$limit": TOP},
            ]
        )
        return [
            {"name": row["_id"] or "—", "count": row["n"]}
            for row in calcs.aggregate(pipeline)
        ]

    # one row per day, oldest first; days without activity are zero
    day_keys = [(since + timedelta(days=i + 1)).date().isoformat() for i in range(days)]
    daily = {k: {"submitted": 0, "completed": 0, "failed": 0} for k in day_keys}
    fmt = {"$dateToString": {"format": "%Y-%m-%d", "date": "$submitted_at"}}
    for row in calcs.aggregate(
        [
            {"$match": period},
            {"$group": {"_id": {"d": fmt, "s": "$status"}, "n": {"$sum": 1}}},
        ]
    ):
        day = daily.get(row["_id"]["d"])
        if day is None:
            continue
        day["submitted"] += row["n"]
        group = _group_of(row["_id"]["s"])
        if group in ("completed", "failed"):
            day[group] += row["n"]

    owners = list(
        calcs.aggregate(
            [
                {"$match": period},
                {
                    "$group": {
                        "_id": "$owner_id",
                        "n": {"$sum": 1},
                        "completed": {
                            "$sum": {"$cond": [{"$eq": ["$status", "completed"]}, 1, 0]}
                        },
                        "credits": {
                            "$sum": {
                                "$ifNull": [
                                    "$credits.consumed",
                                    {"$ifNull": ["$credits.estimated", 0]},
                                ]
                            }
                        },
                    }
                },
                {"$sort": {"n": -1}},
                {"$limit": TOP},
            ]
        )
    )
    names = usernames([o["_id"] for o in owners])

    return {
        "days": days,
        "since": iso(since),
        "until": iso(now),
        "users": user_stats,
        "calculations": {
            "submitted": sum(status_counts.values()),
            "by_group": dict(groups),
            "by_status": dict(status_counts),
            "success_rate": (
                round(100 * groups["completed"] / finished, 1) if finished else None
            ),
            "credits": {
                "estimated": round(credits.get("estimated", 0) or 0, 1),
                "consumed": round(credits.get("consumed", 0) or 0, 1),
            },
            "avg_runtime_minutes": (
                round(runtime["avg"] / 60, 1) if runtime.get("avg") else None
            ),
            "by_program": top("program_id"),
            "by_property": top("properties", unwind=True),
            "daily": [{"date": k, **v} for k, v in daily.items()],
            "top_users": [
                {
                    "user_id": o["_id"],
                    "username": names.get(o["_id"], o["_id"]),
                    "count": o["n"],
                    "completed": o["completed"],
                    "credits": round(o["credits"] or 0, 1),
                }
                for o in owners
            ],
        },
        "now": {
            "pending_approvals": _count(
                c.CALCULATIONS, {"status": str(WorkflowStatus.PENDING_APPROVAL)}
            ),
            "running": _count(
                c.CALCULATIONS,
                {
                    "status": {
                        "$in": [str(s) for s in DASHBOARD_STATUS_GROUPS["running"]]
                    }
                },
            ),
            "queued": _count(
                c.CALCULATIONS,
                {
                    "status": {
                        "$in": [str(s) for s in DASHBOARD_STATUS_GROUPS["queued"]]
                    }
                },
            ),
        },
        "totals": {
            "calculations": _count(c.CALCULATIONS),
            "materials": _count(c.MATERIALS),
            "projects": _count(c.PROJECTS),
            "batches": _count(c.BATCHES),
            "notebooks": _count(c.PYLAB_NOTEBOOKS),
            "workflows": _count(c.CUSTOM_WORKFLOWS),
            "messages": _count(c.MESSAGES),
        },
    }
