"""Create the first administrator, or promote an existing user to administrator.

    python backend/manage.py create_admin --username admin --full-name "Site Admin"

The password is read interactively, or from ADMIN_PASSWORD for non-interactive use.
"""

import getpass
import os

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.authentication.services import validate_new_password
from backend.apps.users.domain import is_valid_username
from backend.apps.users.repository import UserRepository
from shared.enums import AccountStatus, UserRole


def read_new_password() -> str:
    password = os.environ.get("ADMIN_PASSWORD")
    if password:
        return password
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        raise CommandError("Passwords do not match.")
    return password


def check_password_rules(password: str, username: str, full_name: str) -> None:
    try:
        validate_new_password(password, username=username, full_name=full_name)
    except ValidationError as exc:
        raise CommandError(
            " ".join(str(m) for msgs in exc.detail.values() for m in msgs)
        ) from exc


class Command(BaseCommand):
    help = "Create an administrator account or promote an existing user."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--full-name", default="Administrator")
        parser.add_argument("--company", default="")
        parser.add_argument("--position", default="")

    def handle(
        self,
        *args,
        username: str,
        full_name: str,
        company: str,
        position: str,
        **options,
    ):
        users = UserRepository()
        audit = AuditLog()
        existing = users.get_by_username(username)
        if existing:
            users.set_role(existing.id, UserRole.ADMIN)
            audit.record(
                "user.role_changed",
                actor_id=None,
                target_type="user",
                target_id=existing.id,
                details={"role": "admin", "via": "create_admin command"},
            )
            self.stdout.write(
                self.style.SUCCESS(f"Promoted {existing.username} to administrator.")
            )
            return

        if not is_valid_username(username):
            raise CommandError(
                "Invalid username: 3-32 letters, digits, '.', '_' or '-'."
            )
        password = read_new_password()
        check_password_rules(password, username, full_name)
        user = users.create(
            username=username,
            password_hash=make_password(password),
            full_name=full_name,
            company=company,
            position=position,
            role=UserRole.ADMIN,
            status=AccountStatus.ACTIVE,
        )
        audit.record(
            "user.created",
            actor_id=None,
            target_type="user",
            target_id=user.id,
            details={"role": "admin", "via": "create_admin command"},
        )
        self.stdout.write(self.style.SUCCESS(f"Created administrator {user.username}."))
