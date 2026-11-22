from django.apps import AppConfig


class DashboardConfig(AppConfig):
    name = "backend.apps.dashboard"
    label = "dashboard"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
