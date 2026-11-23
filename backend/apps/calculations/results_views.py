"""Results and files API (webapp.md 8: Results and Files).

    GET results/                      headline results and the list of available result kinds
    GET results/<kind>/               one normalized result kind (summary, convergence, band_structure,
                                      dos, phonons, elastic, eos, dielectric, optics)
    GET structures/                   initial and calculated structures (pymatgen dicts)
    GET bands/, dos/                  shortcuts for results/band_structure/ and results/dos/
    GET files/                        job files (run directories), grouped by stage
    GET files/<file_id>/download/     stream one listed file

Visibility is the same as for the calculation itself: owners (and users it is shared
with) and administrators; everyone else gets 404.
"""

from __future__ import annotations

import mimetypes

from django.http import FileResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import files_service, results_service, submission_service
from backend.apps.calculations.repository import CalculationRepository
from backend.common.exceptions import FileTooLarge, NotFound


def visible_calculation(request, calculation_id: str, *, sync: bool = True) -> dict:
    repo = CalculationRepository()
    doc = repo.get(calculation_id) if request.user.is_admin else repo.get_visible(request.user.id, calculation_id)
    if doc is None:
        raise NotFound("Calculation not found.")
    return submission_service.sync(doc) if sync else doc


class ResultsOverviewView(APIView):
    def get(self, request, calculation_id: str):
        doc = visible_calculation(request, calculation_id)
        return Response({"calculation_id": calculation_id, **results_service.overview(doc)})


class ResultKindView(APIView):
    kind: str | None = None

    def get(self, request, calculation_id: str, kind: str | None = None):
        kind = self.kind or kind
        if kind not in results_service.RESULT_KINDS:
            raise NotFound("Unknown result type.")
        doc = visible_calculation(request, calculation_id)
        return Response({"calculation_id": calculation_id, "kind": kind,
                         "items": results_service.kind_results(doc, kind)})


class StructuresView(APIView):
    def get(self, request, calculation_id: str):
        doc = visible_calculation(request, calculation_id)
        return Response({"calculation_id": calculation_id, **results_service.structures(doc)})


class FilesView(APIView):
    def get(self, request, calculation_id: str):
        doc = visible_calculation(request, calculation_id)
        listing = files_service.list_files(doc)
        return Response({"calculation_id": calculation_id, "available": listing["available"],
                         "reason": listing.get("reason"), "note": listing.get("note"),
                         "files": [f.public() for f in listing["files"]]})


class FileDownloadView(APIView):
    def get(self, request, calculation_id: str, file_id: str):
        if not file_id.isalnum() or len(file_id) > 64:
            raise NotFound("File not found.")
        doc = visible_calculation(request, calculation_id, sync=False)
        found = files_service.find_file(doc, file_id)
        if found is None:
            raise NotFound("File not found.")
        if found.size > files_service.max_download_bytes():
            raise FileTooLarge()
        AuditLog().record("calculation.file_downloaded", actor_id=request.user.id, target_type="calculation",
                          target_id=calculation_id, details={"file": found.relpath, "stage": found.stage,
                                                             "size": found.size})
        content_type = mimetypes.guess_type(found.relpath)[0] or "application/octet-stream"
        response = FileResponse(open(found.path, "rb"), as_attachment=True,
                                filename=found.relpath.replace("/", "_"), content_type=content_type)
        response["Content-Length"] = str(found.size)
        response["X-Content-Type-Options"] = "nosniff"
        return response
