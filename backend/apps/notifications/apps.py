from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    name = "backend.apps.notifications"
    label = "notifications"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
