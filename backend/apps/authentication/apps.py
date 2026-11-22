from django.apps import AppConfig


class AuthenticationConfig(AppConfig):
    name = "backend.apps.authentication"
    label = "authentication"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
