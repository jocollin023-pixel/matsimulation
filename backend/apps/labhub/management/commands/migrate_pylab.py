"""Export the old Python Lab's notebooks for JupyterLab on the cluster (read-only on the
sources).

    python backend/manage.py migrate_pylab                       # dry run: what would
    be exported
    python backend/manage.py migrate_pylab --user alice          # only some users
    (repeatable)
    python backend/manage.py migrate_pylab --export /srv/mpp/pylab-export-2026-12-06

Each user's bundle is then imported by that user (as their Unix account) with
hpc/admin/import_pylab_bundle.py. See docs/project overview/lab-operations.md, section
8.
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from backend.apps.administration.audit import AuditLog
from backend.apps.labhub.pylab_migration import MigrationError, build_plan
from backend.apps.labhub.pylab_migration import export as export_bundles


class Command(BaseCommand):
    help = (
        "Export Python Lab notebooks and project data as per-user bundles (dry run by"
        " default)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--user",
            action="append",
            dest="users",
            help="platform username (repeatable)",
        )
        parser.add_argument(
            "--export", metavar="DIR", help="write the bundles into this new folder"
        )

    def handle(self, *args, users=None, export=None, **options):
        plans = build_plan(users)
        if not plans:
            self.stdout.write("Nothing to migrate.")
            return
        for plan in plans:
            account = plan.unix_username or "no Unix account yet"
            self.stdout.write(
                f"{plan.username} ({account}): {len(plan.projects)} project(s),"
                f" {plan.notebooks} notebook(s), {len(plan.files) - plan.notebooks}"
                " data file(s)"
            )
            for problem in plan.problems:
                self.stdout.write(self.style.WARNING(f"  ! {problem}"))
        if not export:
            self.stdout.write(
                self.style.NOTICE(
                    "Dry run: nothing written. Use --export DIR to write the bundles."
                )
            )
            return
        try:
            summary = export_bundles(plans, Path(export))
        except MigrationError as exc:
            raise CommandError(str(exc)) from None
        AuditLog().record(
            "pylab.exported",
            actor_id=None,
            details={"folder": export, "users": summary},
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Bundles written to {export} for {len(summary)} user(s)."
            )
        )
