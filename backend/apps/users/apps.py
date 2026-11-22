from django.apps import AppConfig


class UsersConfig(AppConfig):
    name = "backend.apps.users"
    label = "users"
    default_auto_field = "django.db.models.AutoField"  # unused: no ORM models
