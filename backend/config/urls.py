"""API routing: every feature app is mounted under /api/v1/ (one ``urls.py`` per app)."""

from django.urls import include, path

from backend.common.health import HealthView

urlpatterns = [
    path("api/v1/health/", HealthView.as_view(), name="health"),
    path("api/v1/auth/", include("backend.apps.authentication.urls")),
    path("api/v1/materials/", include("backend.apps.materials.urls")),
    path("api/v1/modeling-programs/", include("backend.apps.modeling_programs.urls")),
    path("api/v1/calculations/", include("backend.apps.calculations.urls")),
    path("api/v1/notifications/", include("backend.apps.notifications.urls")),
    path("api/v1/dashboard/", include("backend.apps.dashboard.urls")),
    path("api/v1/cluster/", include("backend.apps.cluster.urls")),
    path("api/v1/admin/", include("backend.apps.administration.urls")),
]
