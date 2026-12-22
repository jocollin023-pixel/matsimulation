"""GET /api/v1/services/: the services (and navigation entries) the current user can
see."""

from rest_framework.response import Response
from rest_framework.views import APIView

from backend.services.registry import visible_services


class ServicesView(APIView):
    def get(self, request):
        role = str(request.user.role)
        return Response(
            {"services": [s.to_public_dict(role) for s in visible_services(role)]}
        )
