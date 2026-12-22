"""Python Lab REST API. Thin views; the rules are in notebook_service. Experts and
administrators only.

Running cells and saving happen over the notebook's WebSocket (consumers.py);
``ticket/`` opens it.
"""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.pylab import notebook_service as svc
from backend.apps.pylab import packages
from backend.common.permissions import IsExpertOrAdmin


def _data(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class LabView(APIView):
    permission_classes = [IsExpertOrAdmin]


class EnvironmentView(LabView):
    def get(self, request):
        return Response({"environment": svc.environment()})


class NotebooksView(LabView):
    def get(self, request):
        return Response({"results": svc.list_for(request.user)})

    def post(self, request):
        doc = svc.create(request.user, _data(request))
        return Response({"notebook": svc.public(doc)}, status=status.HTTP_201_CREATED)


class NotebookView(LabView):
    def get(self, request, notebook_id: str):
        return Response(
            {"notebook": svc.public(svc.get_owned(request.user, notebook_id))}
        )

    def put(self, request, notebook_id: str):
        return Response(
            {
                "notebook": svc.public(
                    svc.save(request.user, notebook_id, _data(request))
                )
            }
        )

    def delete(self, request, notebook_id: str):
        svc.delete(request.user, notebook_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TicketView(LabView):
    """POST: a signed ticket (60 s) for the notebook's WebSocket,
    ``/ws/pylab/<notebook_id>/?ticket=``."""

    def post(self, request, notebook_id: str):
        return Response(svc.ticket(request.user, notebook_id))


class RestartView(LabView):
    """POST: stop the notebook's kernel (a fresh one starts when the notebook is
    opened again)."""

    def post(self, request, notebook_id: str):
        return Response({"kernel": svc.restart(request.user, notebook_id)})


class KernelView(LabView):
    def get(self, request, notebook_id: str):
        return Response({"kernel": svc.kernel_status(request.user, notebook_id)})


class FilesView(LabView):
    """GET: the project's notebooks and files. POST {path, content_base64}: upload.
    DELETE ?path=: remove."""

    def get(self, request, notebook_id: str):
        return Response(svc.files(request.user, notebook_id))

    def post(self, request, notebook_id: str):
        return Response(
            svc.upload(request.user, notebook_id, _data(request)),
            status=status.HTTP_201_CREATED,
        )

    def delete(self, request, notebook_id: str):
        return Response(
            svc.delete_file(
                request.user, notebook_id, request.query_params.get("path", "")
            )
        )


class ConnectView(LabView):
    """POST {calculation_id}: connect a completed calculation and copy its results to
    data/; null disconnects."""

    def post(self, request, notebook_id: str):
        doc = svc.connect(
            request.user, notebook_id, _data(request).get("calculation_id")
        )
        return Response({"notebook": svc.public(doc)})


class ExportView(LabView):
    """GET: the notebook as last saved, as Jupyter .ipynb (nbformat 4) JSON."""

    def get(self, request, notebook_id: str):
        name, content = svc.export_ipynb(request.user, notebook_id)
        return Response({"filename": name, "content": content})


class PackagesView(LabView):
    """The notebook's project environment (Package Manager).

    GET: environment status and installed packages. POST {op, packages: [{name,
    version}]}: start ``create``, ``install``, ``remove``, ``sync``, ``check`` or
    ``delete``; returns ``op_id`` (poll ``ops/<op_id>/``).
    """

    def get(self, request, notebook_id: str):
        return Response(packages.status(request.user, notebook_id))

    def post(self, request, notebook_id: str):
        return Response(
            packages.start(request.user, notebook_id, _data(request)),
            status=status.HTTP_202_ACCEPTED,
        )


class PackageOperationView(LabView):
    """GET: an operation's state, progress {percent, phase} and log."""

    def get(self, request, notebook_id: str, op_id: str):
        return Response(packages.operation(request.user, notebook_id, op_id))


class PackageIndexView(LabView):
    """GET ?q=&offset=&limit=: browse or search the private package index (A-Z when q
    is empty)."""

    def get(self, request):
        params = request.query_params
        try:
            offset, limit = int(params.get("offset", 0)), int(params.get("limit", 25))
        except ValueError:
            offset, limit = 0, 25
        return Response(packages.search(params.get("q", ""), offset, limit))


class PackageVersionsView(LabView):
    """GET: a package's versions on the index, marked installable for the
    environments' Python."""

    def get(self, request, name: str):
        return Response(packages.versions(name))
