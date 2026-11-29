from django.apps import AppConfig


class WorkflowsCustomConfig(AppConfig):
    name = "backend.apps.workflows_custom"
    label = "workflows_custom"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
