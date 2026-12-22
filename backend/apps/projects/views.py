"""Project endpoints (mounted at /api/v1/projects/ by the calculations service)."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.projects import project_service as svc


def _data(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class ProjectListView(APIView):
    """GET: the user's projects with job counts. POST {name, description?}: create
    one."""

    def get(self, request):
        return Response({"results": svc.list_projects(request.user)})

    def post(self, request):
        return Response(
            {"project": svc.create(request.user, _data(request))},
            status=status.HTTP_201_CREATED,
        )


class ProjectDetailView(APIView):
    """GET, PATCH {name?, description?}, DELETE (its jobs move to the default
    project)."""

    def get(self, request, project_id: str):
        return Response({"project": svc.detail(request.user, project_id)})

    def patch(self, request, project_id: str):
        return Response(
            {"project": svc.update(request.user, project_id, _data(request))}
        )

    def delete(self, request, project_id: str):
        return Response(svc.delete(request.user, project_id))


class ProjectJobsView(APIView):
    """POST {calculation_ids: [...]}: move the user's own calculations into the
    project."""

    def post(self, request, project_id: str):
        return Response(
            svc.move_jobs(
                request.user, project_id, _data(request).get("calculation_ids")
            )
        )
