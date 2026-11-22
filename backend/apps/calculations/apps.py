from django.apps import AppConfig


class CalculationsConfig(AppConfig):
    name = "backend.apps.calculations"
    label = "calculations"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
