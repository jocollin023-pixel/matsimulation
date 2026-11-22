from rest_framework import serializers

from backend.apps.calculations.repository import MAX_PAGE_SIZE
from backend.common.timeutils import iso
from shared.enums import WorkflowStatus


class CalculationListQuerySerializer(serializers.Serializer):
    search = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(choices=[s.value for s in WorkflowStatus], required=False)
    program = serializers.RegexField(r"^[a-z0-9_\-]{1,64}$", required=False)
    page = serializers.IntegerField(min_value=1, required=False, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=MAX_PAGE_SIZE, required=False, default=25)


def calculation_summary(doc: dict) -> dict:
    """Row for the calculation table (webapp.md 4.2)."""
    material = doc.get("material") or {}
    credits = doc.get("credits") or {}
    return {
        "calculation_id": doc.get("calculation_id"),
        "material": material.get("formula") or material.get("name"),
        "program": doc.get("program_id"),
        "properties": list(doc.get("properties") or []),
        "method": doc.get("method"),
        "status": doc.get("status"),
        "outcome": doc.get("outcome"),
        "submitted_at": iso(doc.get("submitted_at")),
        "completed_at": iso(doc.get("completed_at")),
        "updated_at": iso(doc.get("updated_at")),
        "credits": credits.get("consumed", credits.get("estimated")),
    }
