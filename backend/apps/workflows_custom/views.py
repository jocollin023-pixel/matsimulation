"""Custom workflows API (next.md D). Thin views; the rules are in workflow_service
and run_service."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.calculations.serializers import calculation_detail
from backend.apps.workflows_custom import run_service
from backend.apps.workflows_custom import workflow_service as svc
from backend.common.throttling import SubmitThrottle, UserRateThrottle


def _data(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class WorkflowsView(APIView):
    def get(self, request):
        return Response({"results": svc.list_for(request.user)})

    def post(self, request):
        doc = svc.create(request.user, _data(request))
        return Response(
            {"workflow": svc.public(doc, request.user)}, status=status.HTTP_201_CREATED
        )


class TemplatesView(APIView):
    def get(self, request):
        return Response({"programs": svc.templates(request.user)})


class ImportStructureView(APIView):
    """POST {program_id, material_id, files} -> {files, material}: a material's
    structure written into the step's input (species, cell, atomic positions) for the
    editor."""

    def post(self, request):
        data = _data(request)
        return Response(
            svc.import_structure(
                request.user,
                data.get("program_id"),
                data.get("material_id"),
                data.get("files"),
            )
        )


class ValidateView(APIView):
    """POST {steps} -> {valid, errors, plan}: check a definition without saving it.
    ``plan`` (the DAG layout and the resource estimate) is drawn by the editor's
    preview."""

    def post(self, request):
        steps = _data(request).get("steps")
        errors = svc.check(steps, request.user)
        plan = None
        if not errors:
            from backend.apps.calculations.request_service import cluster_limits
            from backend.engines.workflow.custom.builder import build_plan

            plan = build_plan(
                steps,
                structure_hash="preview",
                cores_per_node=cluster_limits().cores_per_node,
            ).to_dict()
        return Response({"valid": not errors, "errors": errors, "plan": plan})


class WorkflowView(APIView):
    def get(self, request, workflow_id: str):
        return Response(
            {
                "workflow": svc.public(
                    svc.get_visible(request.user, workflow_id), request.user
                )
            }
        )

    def put(self, request, workflow_id: str):
        return Response(
            {
                "workflow": svc.public(
                    svc.save(request.user, workflow_id, _data(request)), request.user
                )
            }
        )

    def delete(self, request, workflow_id: str):
        svc.delete(request.user, workflow_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DuplicateView(APIView):
    def post(self, request, workflow_id: str):
        doc = svc.duplicate(request.user, workflow_id)
        return Response(
            {"workflow": svc.public(doc, request.user)}, status=status.HTTP_201_CREATED
        )


class ShareView(APIView):
    def post(self, request, workflow_id: str):
        doc = svc.share(request.user, workflow_id, _data(request).get("usernames"))
        return Response({"workflow": svc.public(doc, request.user)})

    def delete(self, request, workflow_id: str):
        doc = svc.share(
            request.user, workflow_id, _data(request).get("usernames"), remove=True
        )
        return Response({"workflow": svc.public(doc, request.user)})


class RunView(APIView):
    """GET: this user's runs of the workflow. POST {material_id, version?} with an
    Idempotency-Key: run it."""

    def get_throttles(self):
        return (
            [UserRateThrottle(), SubmitThrottle()]
            if self.request.method == "POST"
            else [UserRateThrottle()]
        )

    def get(self, request, workflow_id: str):
        return Response({"results": run_service.runs_of(request.user, workflow_id)})

    def post(self, request, workflow_id: str):
        doc, created = run_service.run(
            request.user,
            workflow_id,
            _data(request),
            request.headers.get("Idempotency-Key"),
        )
        body = {
            "calculation": calculation_detail(
                doc, viewer_id=request.user.id, viewer_is_admin=request.user.is_admin
            ),
            "created": created,
        }
        return Response(
            body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )
