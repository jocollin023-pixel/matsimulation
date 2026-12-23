"""GET /api/v1/dashboard/summary/ - everything the user dashboard needs in one call
(webapp.md 4.2)."""

from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.calculations import submission_service
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.serializers import calculation_summary
from backend.apps.notifications.repository import NotificationRepository, to_public


class DashboardSummaryView(APIView):
    def get(self, request):
        user_id = request.user.id
        # queued and running calculations follow the workflow manager
        submission_service.sync_active(user_id)
        calcs = CalculationRepository()
        notes = NotificationRepository()
        credits_enabled = settings.FEATURES["CREDITS_ENABLED"]
        return Response(
            {
                "counts": calcs.status_counts(user_id),
                # Credit accounts arrive in Phase 5; until then the dashboard shows "not
                # enabled".
                "credits": {"enabled": credits_enabled, "available": None},
                "recent_activity": [
                    calculation_summary(d) for d in calcs.recent_activity(user_id)
                ],
                "recent_results": [
                    calculation_summary(d) for d in calcs.recent_results(user_id)
                ],
                "notifications": [
                    to_public(d) for d in notes.list_for_user(user_id, limit=5)
                ],
                "unread_notifications": notes.unread_count(user_id),
            }
        )
