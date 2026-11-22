from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.request_service import (
    CalculationRequestSerializer,
    estimate_request,
    validate_request,
)
from backend.apps.calculations.serializers import CalculationListQuerySerializer, calculation_summary
from backend.common.exceptions import NotFound


class CalculationListView(APIView):
    """GET /api/v1/calculations/ - searchable, filterable, paginated; ownership enforced."""

    def get(self, request):
        q = CalculationListQuerySerializer(data=request.query_params)
        q.is_valid(raise_exception=True)
        params = q.validated_data
        items, total = CalculationRepository().list_for_user(
            request.user.id,
            search=params["search"],
            status=params.get("status"),
            program_id=params.get("program"),
            page=params["page"],
            page_size=params["page_size"],
        )
        return Response(
            {
                "results": [calculation_summary(d) for d in items],
                "count": total,
                "page": params["page"],
                "page_size": params["page_size"],
            }
        )


class CalculationDetailView(APIView):
    """GET /api/v1/calculations/{id}/ - 404 (not 403) for calculations the user may not see."""

    def get(self, request, calculation_id: str):
        doc = CalculationRepository().get_visible(request.user.id, calculation_id)
        if doc is None:
            raise NotFound("Calculation not found.")
        return Response({"calculation": calculation_summary(doc)})


def _request_data(request) -> dict:
    s = CalculationRequestSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    return s.validated_data


class CalculationValidateView(APIView):
    """POST /api/v1/calculations/validate/ -> {valid, errors[], warnings[], request}."""

    def post(self, request):
        return Response(validate_request(request.user.id, _request_data(request)).to_dict())


class CalculationEstimateView(APIView):
    """POST /api/v1/calculations/estimate/ -> validation report plus resources, runtime and credits."""

    def post(self, request):
        return Response(estimate_request(request.user.id, _request_data(request)))
