"""Administrator password reset (no email exists, so there is no self-service reset).

    python backend/manage.py reset_password --username alice

Sets a new password and signs the user out everywhere. The password is read
interactively, or from ADMIN_PASSWORD for non-interactive use. Administrators can
also do this in the web interface (Admin > Users).
"""

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError

from backend.apps.administration.audit import AuditLog
from backend.apps.administration.management.commands.create_admin import (
    check_password_rules,
    read_new_password,
)
from backend.apps.authentication.jwt_tokens import SessionRepository
from backend.apps.users.repository import UserRepository


class Command(BaseCommand):
    help = "Set a new password for a user and revoke all of their sessions."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)

    def handle(self, *args, username: str, **options):
        users = UserRepository()
        user = users.get_by_username(username)
        if user is None:
            raise CommandError(f"No user named {username!r}.")
        password = read_new_password()
        check_password_rules(password, user.username, user.full_name)
        users.set_password_hash(user.id, make_password(password))
        revoked = SessionRepository().revoke_all_for_user(user.id)
        from backend.apps.labhub import tokens as lab_tokens

        lab_revoked = lab_tokens.revoke_for_user(user.id, "password reset")
        AuditLog().record(
            "user.password_reset",
            actor_id=None,
            target_type="user",
            target_id=user.id,
            details={
                "via": "reset_password command",
                "sessions_revoked": revoked,
                "lab_tokens_revoked": lab_revoked,
            },
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Password reset for {user.username}; {revoked} session(s) revoked."
            )
        )
