"""API routing.

Core platform APIs are mounted here directly. Feature services (calculations, cluster, ...)
come from the service registry (settings.PLATFORM_SERVICES, backend/services).
"""

from django.urls import include, path

from backend.common.health import HealthView
from backend.services.registry import service_urlpatterns
from backend.services.views import ServicesView

urlpatterns = [
    path("api/v1/health/", HealthView.as_view(), name="health"),
    path("api/v1/services/", ServicesView.as_view(), name="services"),
    path("api/v1/auth/", include("backend.apps.authentication.urls")),
    path("api/v1/notifications/", include("backend.apps.notifications.urls")),
    path("api/v1/dashboard/", include("backend.apps.dashboard.urls")),
    path("api/v1/admin/", include("backend.apps.administration.urls")),
    *service_urlpatterns(),
]
