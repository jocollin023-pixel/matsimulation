"""Modeling program catalog API (webapp.md 8: /api/v1/modeling-programs/...)."""

from __future__ import annotations

import re

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.modeling_programs.service import CatalogService, program_public

_ID = re.compile(r"^[a-z0-9_\-]{1,64}$")


def _id_list(raw: str | None, field: str = "properties") -> list[str]:
    if not raw:
        return []
    items = [x.strip() for x in raw.split(",") if x.strip()]
    if len(items) > 20 or any(not _ID.match(x) for x in items):
        raise ValidationError(
            {field: ["Must be a comma-separated list of identifiers."]}
        )
    return list(dict.fromkeys(items))


def _optional_id(raw: str | None, field: str) -> str | None:
    if raw in (None, ""):
        return None
    if not _ID.match(raw):
        raise ValidationError({field: ["Invalid identifier."]})
    return raw


class ProgramListView(APIView):
    def get(self, request):
        return Response(
            {"results": CatalogService.for_user(request.user).list_programs()}
        )


class ProgramDetailView(APIView):
    def get(self, request, program_id: str):
        service = CatalogService.for_user(request.user)
        program = service.get_program(program_id)
        return Response(
            {
                "program": program_public(
                    program, len(service.visible_properties(program_id))
                )
            }
        )


class ProgramPropertiesView(APIView):
    def get(self, request, program_id: str):
        return Response(
            {
                "results": CatalogService.for_user(request.user).list_properties(
                    program_id
                )
            }
        )


class ProgramMethodsView(APIView):
    """?properties=a,b limits the list to methods that support all of them."""

    def get(self, request, program_id: str):
        props = _id_list(request.query_params.get("properties"))
        return Response(
            {
                "results": (
                    CatalogService.for_user(request.user).list_methods(
                        program_id, props
                    )
                )
            }
        )


class ProgramProfilesView(APIView):
    def get(self, request, program_id: str):
        return Response(
            {"results": CatalogService.for_user(request.user).list_profiles(program_id)}
        )


class ProgramParametersView(APIView):
    """Merged schema for several properties: ?properties=a,b&profile=standard."""

    def get(self, request, program_id: str):
        props = _id_list(request.query_params.get("properties"))
        if not props:
            raise ValidationError({"properties": ["Select at least one property."]})
        profile = _optional_id(request.query_params.get("profile"), "profile")
        return Response(
            CatalogService.for_user(request.user).parameter_schema(
                program_id, props, profile
            )
        )


class PropertyParametersView(APIView):
    """GET /modeling-programs/{program_id}/parameters/{property_id}/?profile=standard
    (webapp.md 8)."""

    def get(self, request, program_id: str, property_id: str):
        profile = _optional_id(request.query_params.get("profile"), "profile")
        return Response(
            CatalogService.for_user(request.user).parameter_schema(
                program_id, [property_id], profile
            )
        )
