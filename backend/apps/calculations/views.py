"""Calculation endpoints: list, validate, estimate, plan, submit, detail, cancel, retry.

Views stay thin: they check visibility (404 for calculations the user may not see) and
call ``request_service`` (validation, estimates) or ``submission_service`` (everything
that touches the workflow queue). Results and files are in ``results_views.py``.
"""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from backend.apps.calculations import batch_service, sharing_service, submission_service
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.request_service import (
    CalculationRequestSerializer,
    estimate_request,
    validate_request,
)
from backend.apps.calculations.serializers import (
    CalculationListQuerySerializer,
    calculation_detail,
    calculation_summary,
    viewer_actions,
)
from backend.apps.projects import project_service
from backend.common.exceptions import NotFound
from backend.common.throttling import SubmitThrottle, UserRateThrottle


class CalculationListView(APIView):
    """GET /api/v1/calculations/ - searchable, filterable, paginated; ownership
    enforced."""

    def get(self, request):
        q = CalculationListQuerySerializer(data=request.query_params)
        q.is_valid(raise_exception=True)
        params = q.validated_data
        submission_service.sync_active(request.user.id)
        scope = (
            project_service.jobs_filter(request.user, params["project"])
            if params.get("project")
            else None
        )
        items, total = CalculationRepository().list_for_user(
            request.user.id,
            scope=scope,
            search=params["search"],
            status=params.get("status"),
            program_id=params.get("program"),
            page=params["page"],
            page_size=params["page_size"],
        )
        return Response(
            {
                "results": [
                    {
                        **calculation_summary(d),
                        **viewer_actions(
                            d,
                            viewer_id=request.user.id,
                            viewer_is_admin=request.user.is_admin,
                        ),
                    }
                    for d in items
                ],
                "count": total,
                "page": params["page"],
                "page_size": params["page_size"],
            }
        )


class CalculationDetailView(APIView):
    """GET /api/v1/calculations/{id}/ - synchronizes status on demand (webapp.md 2.3).

    Returns 404 (not 403) for calculations the user may not see. Administrators see all.
    """

    def get(self, request, calculation_id: str):
        repo = CalculationRepository()
        doc = (
            repo.get(calculation_id)
            if request.user.is_admin
            else repo.get_visible(request.user.id, calculation_id)
        )
        if doc is None:
            raise NotFound("Calculation not found.")
        doc = submission_service.sync(doc)
        return Response(
            {
                "calculation": calculation_detail(
                    doc,
                    viewer_id=request.user.id,
                    viewer_is_admin=request.user.is_admin,
                )
            }
        )


class CalculationPlanView(APIView):
    """POST /api/v1/calculations/plan/ -> validation report, workflow DAG, reuse
    candidates, estimate."""

    def post(self, request):
        return Response(
            submission_service.plan_request(
                request.user.id,
                _request_data(request),
                project_id=_project_id(request),
            )
        )


class CalculationSubmitView(APIView):
    """POST /api/v1/calculations/submit/ with an ``Idempotency-Key`` header.

    201 for a new calculation, 200 when the same key and request are replayed.
    """

    throttle_classes = [SubmitThrottle]

    def post(self, request):
        doc, created = submission_service.submit(
            request.user,
            _request_data(request),
            request.headers.get("Idempotency-Key"),
            project_id=_project_id(request),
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


class CalculationCancelView(APIView):
    def post(self, request, calculation_id: str):
        doc = submission_service.cancel(request.user, calculation_id)
        return Response(
            {
                "calculation": calculation_detail(
                    doc,
                    viewer_id=request.user.id,
                    viewer_is_admin=request.user.is_admin,
                )
            }
        )


class CalculationRetryView(APIView):
    def post(self, request, calculation_id: str):
        doc = submission_service.retry(request.user, calculation_id)
        return Response(
            {
                "calculation": calculation_detail(
                    doc,
                    viewer_id=request.user.id,
                    viewer_is_admin=request.user.is_admin,
                )
            }
        )


def _project_id(request):
    """The project named in the request body (validated by the services)."""
    return request.data.get("project_id") if isinstance(request.data, dict) else None


def _request_data(request) -> dict:
    s = CalculationRequestSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    return s.validated_data


class CalculationValidateView(APIView):
    """POST /api/v1/calculations/validate/ -> {valid, errors[], warnings[], request}."""

    def post(self, request):
        return Response(
            validate_request(request.user.id, _request_data(request)).to_dict()
        )


class CalculationEstimateView(APIView):
    """POST /api/v1/calculations/estimate/ -> validation report plus resources,
    runtime and credits."""

    def post(self, request):
        return Response(estimate_request(request.user.id, _request_data(request)))


class CalculationShareView(APIView):
    """GET: experts the calculation is shared with. POST/DELETE ``{"usernames":
    [...]}``: share/unshare."""

    def _usernames(self, request):
        return request.data.get("usernames") if isinstance(request.data, dict) else None

    def get(self, request, calculation_id: str):
        return Response(
            {"shared_with": sharing_service.list_shares(request.user, calculation_id)}
        )

    def post(self, request, calculation_id: str):
        return Response(
            {
                "shared_with": sharing_service.share(
                    request.user,
                    calculation_id,
                    self._usernames(request),
                    ip=BaseThrottle().get_ident(request),
                )
            }
        )

    def delete(self, request, calculation_id: str):
        return Response(
            {
                "shared_with": sharing_service.unshare(
                    request.user,
                    calculation_id,
                    self._usernames(request),
                    ip=BaseThrottle().get_ident(request),
                )
            }
        )


# --- batches (next.md C3) -------------------------------------------------------------


def _data(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class BatchValidateView(APIView):
    """POST {config, material_ids} -> per-structure validation and estimate; creates
    nothing."""

    def post(self, request):
        data = _data(request)
        return Response(
            batch_service.validate(
                request.user, data.get("config"), data.get("material_ids")
            )
        )


class BatchListView(APIView):
    """GET: the user's batches. POST {name?, config, material_ids} with an
    Idempotency-Key: submit a batch."""

    def get(self, request):
        q = request.query_params
        return Response(
            batch_service.list_batches(request.user, page=int(q.get("page", 1) or 1))
        )

    def post(self, request):
        doc, created = batch_service.submit(
            request.user, _data(request), request.headers.get("Idempotency-Key")
        )
        body = {
            "batch": batch_service.batch_public(doc, request.user, with_children=True),
            "created": created,
        }
        return Response(
            body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )

    def get_throttles(self):
        # Submitting counts against the submission rate; listing only against the
        # general one.
        return (
            [UserRateThrottle(), SubmitThrottle()]
            if self.request.method == "POST"
            else [UserRateThrottle()]
        )


class BatchDetailView(APIView):
    def get(self, request, batch_id: str):
        return Response({"batch": batch_service.detail(request.user, batch_id)})


class BatchCancelView(APIView):
    def post(self, request, batch_id: str):
        return Response(batch_service.cancel(request.user, batch_id))


class BatchRetryView(APIView):
    def post(self, request, batch_id: str):
        return Response(batch_service.retry(request.user, batch_id))
