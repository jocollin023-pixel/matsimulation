"""Administrator APIs (webapp.md 5). Phase 3: calculation reconciliation."""

from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import submission_service
from backend.common.permissions import IsAdmin


class ReconcileCalculationsView(APIView):
    """POST /api/v1/admin/calculations/reconcile/ - synchronize every non-terminal calculation (one bounded batch)."""

    permission_classes = [IsAdmin]

    def post(self, request):
        result = submission_service.reconcile_all()
        AuditLog().record("calculation.reconcile", actor_id=request.user.id, details=result)
        return Response(result)
