"""Materials API (webapp.md 8: /api/v1/materials/...). Users only ever see their own
materials."""

from __future__ import annotations

from django.conf import settings
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.administration.audit import AuditLog
from backend.apps.materials import bulk_service, import_service
from backend.apps.materials.repository import MaterialRepository, to_public
from backend.common.exceptions import NotFound
from backend.engines.workflow.structures import (
    StructureError,
    StructureLimits,
    parse_structure,
)


def structure_limits() -> StructureLimits:
    cfg = settings.MATERIALS
    return StructureLimits(
        max_bytes=cfg["MAX_UPLOAD_BYTES"],
        max_sites=cfg["MAX_SITES"],
        min_interatomic_distance=cfg["MIN_INTERATOMIC_DISTANCE"],
        symprec=cfg["SYMPREC"],
    )


class UploadSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255)
    content = serializers.CharField(trim_whitespace=False)
    name = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )


class ListQuerySerializer(serializers.Serializer):
    search = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default=""
    )
    page = serializers.IntegerField(min_value=1, required=False, default=1)
    page_size = serializers.IntegerField(
        min_value=1, max_value=100, required=False, default=25
    )


def _owned_or_404(request, material_id: str, *, with_structure: bool = False) -> dict:
    doc = MaterialRepository().get_owned(
        request.user.id, material_id, with_structure=with_structure
    )
    if doc is None:
        raise NotFound("Material not found.")
    return doc


class MaterialUploadView(APIView):
    """POST /api/v1/materials/upload/ - CIF or POSCAR/CONTCAR text. Identical uploads
    are de-duplicated."""

    def post(self, request):
        s = UploadSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        try:
            parsed = parse_structure(
                data["filename"], data["content"], structure_limits()
            )
        except StructureError as exc:
            raise ValidationError({"file": [str(exc)]}) from exc

        repo = MaterialRepository()
        existing = repo.find_duplicate(request.user.id, parsed.content_hash)
        if existing:
            return Response({"material": to_public(existing), "duplicate": True})
        name = data["name"].strip() or parsed.summary["reduced_formula"]
        doc = repo.create(request.user.id, parsed, name=name, filename=data["filename"])
        AuditLog().record(
            "material.uploaded",
            actor_id=request.user.id,
            target_type="material",
            target_id=doc["material_id"],
            details={"formula": doc["formula"]},
        )
        return Response(
            {"material": to_public(doc), "duplicate": False},
            status=status.HTTP_201_CREATED,
        )


class MaterialListView(APIView):
    def get(self, request):
        q = ListQuerySerializer(data=request.query_params)
        q.is_valid(raise_exception=True)
        p = q.validated_data
        items, total = MaterialRepository().list_for_owner(
            request.user.id,
            search=p["search"],
            page=p["page"],
            page_size=p["page_size"],
        )
        return Response(
            {
                "results": [to_public(d) for d in items],
                "count": total,
                "page": p["page"],
                "page_size": p["page_size"],
            }
        )


class MaterialDetailView(APIView):
    def get(self, request, material_id: str):
        return Response({"material": to_public(_owned_or_404(request, material_id))})


class MaterialStructureView(APIView):
    def get(self, request, material_id: str):
        doc = _owned_or_404(request, material_id, with_structure=True)
        return Response(
            {
                "material_id": material_id,
                "structure": doc["structure"],
                "summary": doc["summary"],
            }
        )


class MaterialImportView(APIView):
    """POST /api/v1/materials/import/ {"ids": [...]} - import from the external
    materials database (next.md C4). GET tells the frontend whether import is
    configured."""

    def get(self, request):
        return Response({"enabled": import_service.enabled()})

    def post(self, request):
        ids = request.data.get("ids") if isinstance(request.data, dict) else None
        results = import_service.import_by_ids(
            request.user, ids, limits=structure_limits()
        )
        return Response(
            {"results": results, "imported": sum(1 for r in results if r["ok"])}
        )


class MaterialBulkView(APIView):
    """POST /api/v1/materials/bulk/ {files: [{filename, content}], zip: <base64>,
    db_ids: [...]} -> one result per structure (next.md C3). Structures go through the
    normal upload checks.
    """

    def post(self, request):
        from backend.apps.administration import policies

        data = request.data if isinstance(request.data, dict) else {}
        results = bulk_service.add_structures(
            request.user,
            data,
            limits=structure_limits(),
            max_items=int(policies.current()["max_batch_size"]),
        )
        return Response(
            {"results": results, "added": sum(1 for r in results if r["ok"])}
        )
