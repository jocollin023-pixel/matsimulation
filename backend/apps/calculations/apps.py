from django.apps import AppConfig


class CalculationsConfig(AppConfig):
    name = "backend.apps.calculations"
    label = "calculations"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models

    def ready(self) -> None:
        # Estimates use the measured resources of finished jobs
        # (backend/apps/calculations/resource_usage.py).
        from backend.apps.calculations import resource_usage

        resource_usage.install()
