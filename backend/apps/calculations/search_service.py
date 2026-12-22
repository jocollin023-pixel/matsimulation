"""Results browser: search calculations and their headline results (next.md C1).

Scope: users see their own calculations and those shared with them, experts the same
(shared calculations are how they see users' work), administrators everything. Filters:
formula or name, elements (all of), program, property, status, owner, submission date
range, and "has results". Rows carry the cached ``result_summary`` (results_service),
which is filled the first time a calculation's results are read;
``backfill_search_fields --results`` fills it for older records.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta

from rest_framework.exceptions import ValidationError

from backend.apps.calculations.repository import CalculationRepository, visible_to
from backend.apps.calculations.serializers import calculation_summary, viewer_actions
from backend.apps.users.repository import UserRepository
from backend.common.params import int_param

ELEMENT = re.compile(r"^[A-Z][a-z]?$")


def _date(value: str | None, field: str):
    if not value:
        return None
    try:
        return datetime.combine(date.fromisoformat(value), time.min, tzinfo=UTC)
    except ValueError:
        raise ValidationError({field: ["Use YYYY-MM-DD."]}) from None


def _elements(value: str | None) -> list[str]:
    if not value:
        return []
    items = [e.strip() for e in value.replace(" ", ",").split(",") if e.strip()]
    items = [e[:1].upper() + e[1:].lower() for e in items]
    bad = [e for e in items if not ELEMENT.match(e)]
    if bad:
        raise ValidationError({"elements": [f"Not element symbols: {', '.join(bad)}."]})
    return sorted(set(items))


def search(user, params) -> dict:
    scope = {} if user.is_admin else visible_to(user.id)
    owner_ids = None
    if params.get("owner"):
        owner = UserRepository().get_by_username(params["owner"])
        owner_ids = [owner.id] if owner else []
    if params.get("mine") in ("1", "true", "yes"):
        owner_ids = [user.id]
    to = _date(params.get("to"), "to")
    page, page_size = int_param(params.get("page"), 1), int_param(
        params.get("page_size"), 25
    )
    docs, total = CalculationRepository().search(
        scope,
        formula=(params.get("formula") or "")[:100],
        elements=_elements(params.get("elements")),
        program_id=params.get("program") or None,
        property_id=params.get("property") or None,
        status=params.get("status") or None,
        owner_ids=owner_ids,
        submitted_from=_date(params.get("from"), "from"),
        submitted_to=to + timedelta(days=1) if to else None,
        has_results=params.get("has_results") in ("1", "true", "yes"),
        page=page,
        page_size=page_size,
    )
    users = UserRepository()
    names: dict[str, str | None] = {}
    rows = []
    for d in docs:
        oid = d["owner_id"]
        if oid not in names:
            u = users.get_by_id(oid)
            names[oid] = u.username if u else None
        rows.append(
            {
                **calculation_summary(d),
                **viewer_actions(d, viewer_id=user.id, viewer_is_admin=user.is_admin),
                "formula": (d.get("material") or {}).get("formula"),
                "elements": (d.get("material") or {}).get("elements") or [],
                "owner": names[oid],
                "is_owner": oid == user.id,
                "result_summary": d.get("result_summary"),
            }
        )
    return {
        "results": rows,
        "count": total,
        "page": max(1, page),
        "page_size": page_size,
    }
