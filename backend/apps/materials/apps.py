from django.apps import AppConfig


class MaterialsConfig(AppConfig):
    name = "backend.apps.materials"
    label = "materials"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
