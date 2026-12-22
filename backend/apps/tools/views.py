"""Tools API (next.md E): structure editor and plotter."""

from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.materials.views import structure_limits
from backend.apps.tools import tools_service as svc


def _data(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class ParseView(APIView):
    """POST {filename, content} -> {structure, summary} (nothing is saved)."""

    def post(self, request):
        data = _data(request)
        return Response(
            svc.parse_file(
                data.get("filename"), data.get("content"), limits=structure_limits()
            )
        )


class TransformView(APIView):
    """POST {structure, ops: [...]} -> {structure, summary}."""

    def post(self, request):
        data = _data(request)
        return Response(
            svc.transform(
                data.get("structure"), data.get("ops") or [], limits=structure_limits()
            )
        )


class ExportView(APIView):
    """POST {structure, format: cif|poscar|json} -> the file."""

    def post(self, request):
        data = _data(request)
        item = svc.export(
            data.get("structure"), data.get("format"), limits=structure_limits()
        )
        response = HttpResponse(item.content, content_type=item.content_type)
        response["Content-Disposition"] = f'attachment; filename="{item.filename}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response


class SaveMaterialView(APIView):
    """POST {structure, name?} -> a new material of the user (for "Use in
    calculation")."""

    def post(self, request):
        data = _data(request)
        body = svc.save_material(
            request.user,
            data.get("structure"),
            data.get("name"),
            limits=structure_limits(),
        )
        return Response(
            body,
            status=status.HTTP_200_OK if body["duplicate"] else status.HTTP_201_CREATED,
        )


class PlotParseView(APIView):
    """POST {content: <JSON text>} -> {kind: band_structure|dos|phonons, data:
    <normalized>}."""

    def post(self, request):
        return Response(svc.parse_plot(_data(request).get("content")))
