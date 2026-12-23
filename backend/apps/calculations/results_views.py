"""Results and files API (webapp.md 8: Results and Files).

    GET results/                      headline results and the list of available result kinds
    GET results/<kind>/               one normalized result kind (summary, convergence, band_structure,
                                      dos, phonons, elastic, eos, dielectric, optics)
    GET structures/                   initial and calculated structures (pymatgen dicts)
    GET bands/, dos/                  shortcuts for results/band_structure/ and results/dos/
    GET files/                        job files (run directories), grouped by stage
    GET files/<file_id>/download/     stream one listed file
    DELETE files/<file_id>/           remove one listed file (owner or administrator,
                                      finished calculations only)
    DELETE files/<file_id>/folder/?path=<folder>
                                      remove a folder of that file's run directory

Visibility is the same as for the calculation itself: owners (and users it is shared
with) and administrators; everyone else gets 404.
"""

from __future__ import annotations

import mimetypes

from django.http import FileResponse, HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import (
    export_service,
    files_service,
    results_service,
    search_service,
    submission_service,
)
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.serializers import viewer_actions
from backend.common.exceptions import FileTooLarge, NotFound


def visible_calculation(request, calculation_id: str, *, sync: bool = True) -> dict:
    repo = CalculationRepository()
    doc = (
        repo.get(calculation_id)
        if request.user.is_admin
        else repo.get_visible(request.user.id, calculation_id)
    )
    if doc is None:
        raise NotFound("Calculation not found.")
    return submission_service.sync(doc) if sync else doc


class ResultsOverviewView(APIView):
    def get(self, request, calculation_id: str):
        doc = visible_calculation(request, calculation_id)
        return Response(
            {"calculation_id": calculation_id, **results_service.overview(doc)}
        )


class ResultKindView(APIView):
    kind: str | None = None

    def get(self, request, calculation_id: str, kind: str | None = None):
        kind = self.kind or kind
        if kind not in results_service.RESULT_KINDS:
            raise NotFound("Unknown result type.")
        doc = visible_calculation(request, calculation_id)
        return Response(
            {
                "calculation_id": calculation_id,
                "kind": kind,
                "items": results_service.kind_results(doc, kind),
            }
        )


class StructuresView(APIView):
    def get(self, request, calculation_id: str):
        doc = visible_calculation(request, calculation_id)
        return Response(
            {"calculation_id": calculation_id, **results_service.structures(doc)}
        )


class FilesView(APIView):
    def get(self, request, calculation_id: str):
        doc = visible_calculation(request, calculation_id)
        listing = files_service.list_files(doc)
        return Response(
            {
                "calculation_id": calculation_id,
                "available": listing["available"],
                "reason": listing.get("reason"),
                "note": listing.get("note"),
                "files": [f.public() for f in listing["files"]],
                "can_delete": viewer_actions(
                    doc,
                    viewer_id=request.user.id,
                    viewer_is_admin=request.user.is_admin,
                )["can_delete_files"],
            }
        )


def _listed_file(doc: dict, file_id: str) -> files_service.JobFile:
    found = files_service.find_file(doc, file_id)
    if found is None:
        raise NotFound("File not found.")
    return found


def _check_file_id(file_id: str) -> None:
    if not file_id.isalnum() or len(file_id) > 64:
        raise NotFound("File not found.")


def _deletable_file(request, calculation_id: str, file_id: str):
    """(calculation, listed file) when the viewer may delete the calculation's files
    (owner or administrator, finished calculation)."""
    _check_file_id(file_id)
    doc = visible_calculation(request, calculation_id, sync=False)
    actions = viewer_actions(
        doc, viewer_id=request.user.id, viewer_is_admin=request.user.is_admin
    )
    if not actions["can_delete_files"]:
        raise submission_service.ActionNotAllowed(
            "Files can be deleted only by the owner, once the calculation has finished."
        )
    return doc, _listed_file(doc, file_id)


class FileDetailView(APIView):
    def delete(self, request, calculation_id: str, file_id: str):
        _, found = _deletable_file(request, calculation_id, file_id)
        try:
            files_service.delete_file(found)
        except FileNotFoundError as exc:
            raise NotFound("File not found.") from exc
        AuditLog().record(
            "calculation.file_deleted",
            actor_id=request.user.id,
            target_type="calculation",
            target_id=calculation_id,
            details={"file": found.relpath, "stage": found.stage, "size": found.size},
        )
        return Response({"deleted": found.relpath, "stage": found.stage})


class FolderDeleteView(APIView):
    """DELETE files/<file_id>/folder/?path=<folder>: remove a folder of the run
    directory holding the listed file (the file names the job and proves the folder
    is one the viewer can see)."""

    def delete(self, request, calculation_id: str, file_id: str):
        doc, found = _deletable_file(request, calculation_id, file_id)
        folder = files_service.folder_of(found, request.query_params.get("path", ""))
        if folder is None:
            raise NotFound("Folder not found.")
        listed = [
            f
            for f in files_service.list_files(doc)["files"]
            if f.job_uuid == found.job_uuid
            and f.job_index == found.job_index
            and f.relpath.startswith(folder + "/")
        ]
        try:
            files_service.delete_folder(found, folder)
        except FileNotFoundError as exc:
            raise NotFound("Folder not found.") from exc
        AuditLog().record(
            "calculation.folder_deleted",
            actor_id=request.user.id,
            target_type="calculation",
            target_id=calculation_id,
            details={
                "folder": folder,
                "stage": found.stage,
                "files": len(listed),
                "size": sum(f.size for f in listed),
            },
        )
        return Response({"deleted": folder, "stage": found.stage, "files": len(listed)})


class FileDownloadView(APIView):
    def get(self, request, calculation_id: str, file_id: str):
        _check_file_id(file_id)
        doc = visible_calculation(request, calculation_id, sync=False)
        found = _listed_file(doc, file_id)
        if found.size > files_service.max_download_bytes():
            raise FileTooLarge()
        AuditLog().record(
            "calculation.file_downloaded",
            actor_id=request.user.id,
            target_type="calculation",
            target_id=calculation_id,
            details={"file": found.relpath, "stage": found.stage, "size": found.size},
        )
        content_type = (
            mimetypes.guess_type(found.relpath)[0] or "application/octet-stream"
        )
        response = FileResponse(
            open(found.path, "rb"),  # noqa: SIM115
            as_attachment=True,
            filename=found.relpath.replace("/", "_"),
            content_type=content_type,
        )
        response["Content-Length"] = str(found.size)
        response["X-Content-Type-Options"] = "nosniff"
        return response


# --- search and export (next.md C1) ---------------------------------------------------


def _download(item) -> HttpResponse:
    response = HttpResponse(item.content, content_type=item.content_type)
    response["Content-Disposition"] = f'attachment; filename="{item.filename}"'
    response["Content-Length"] = str(len(item.content))
    response["X-Content-Type-Options"] = "nosniff"
    return response


class SearchView(APIView):
    """GET /api/v1/calculations/search/ - the results browser."""

    def get(self, request):
        return Response(search_service.search(request.user, request.query_params))


class ExportOneView(APIView):
    """GET /api/v1/calculations/<id>/export/?as=json|cif|csv (not ?format=: DRF
    reserves it for content negotiation)"""

    def get(self, request, calculation_id: str):
        return _download(
            export_service.export_one(
                request.user, calculation_id, request.query_params.get("as")
            )
        )


class ExportManyView(APIView):
    """POST /api/v1/calculations/export/ {"ids": [...], "format": "json|cif|csv"}"""

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        return _download(
            export_service.export_many(
                request.user, data.get("ids"), data.get("format")
            )
        )
