"""GET /api/v1/health/: liveness and MongoDB reachability, for proxies and the check
scripts."""

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.common.db import app_db


class HealthView(APIView):
    """Liveness/readiness probe. Reveals no configuration details."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []

    def get(self, request):
        try:
            app_db().command("ping")
            mongo = "ok"
        except Exception:  # noqa: BLE001 - any failure means "unavailable"
            mongo = "unavailable"
        status_code = 200 if mongo == "ok" else 503
        return Response(
            {"status": "ok" if mongo == "ok" else "degraded", "mongodb": mongo},
            status=status_code,
        )
