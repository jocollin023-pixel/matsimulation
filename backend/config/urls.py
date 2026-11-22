from django.urls import include, path

from backend.common.health import HealthView

urlpatterns = [
    path("api/v1/health/", HealthView.as_view(), name="health"),
    path("api/v1/auth/", include("backend.apps.authentication.urls")),
    path("api/v1/calculations/", include("backend.apps.calculations.urls")),
    path("api/v1/notifications/", include("backend.apps.notifications.urls")),
    path("api/v1/dashboard/", include("backend.apps.dashboard.urls")),
]
