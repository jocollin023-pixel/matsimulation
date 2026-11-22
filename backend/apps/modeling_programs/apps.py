from django.apps import AppConfig


class ModelingProgramsConfig(AppConfig):
    name = "backend.apps.modeling_programs"
    label = "modeling_programs"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
