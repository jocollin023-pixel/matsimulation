from django.apps import AppConfig


class AdministrationConfig(AppConfig):
    name = "backend.apps.administration"
    label = "administration"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
