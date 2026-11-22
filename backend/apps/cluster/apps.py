from django.apps import AppConfig


class ClusterConfig(AppConfig):
    name = "backend.apps.cluster"
    label = "cluster"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
