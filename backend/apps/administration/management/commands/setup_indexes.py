"""One-shot, idempotent index setup for application collections (webapp.md 7).

    python backend/manage.py setup_indexes --dry-run   # inspect only
    python backend/manage.py setup_indexes

Only collections with the application prefix are touched; nothing is ever dropped.
"""

from django.core.management.base import BaseCommand

from backend.common.db import app_db, mongo_settings
from backend.integrations.mongodb.indexes import ensure_indexes, inspect_database


class Command(BaseCommand):
    help = (
        "Inspect the MongoDB database and create application indexes (never drops"
        " anything)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only report what exists and what would be created.",
        )

    def handle(self, *args, dry_run: bool = False, **options):
        prefix = mongo_settings().collection_prefix
        db = app_db()
        report = inspect_database(db, prefix)
        self.stdout.write(
            f"Database: {report.database}  (application prefix: {prefix!r})"
        )
        self.stdout.write(
            f"Existing application collections: {report.application_collections or '-'}"
        )
        self.stdout.write(
            "Application collections to create:"
            f" {report.planned_new_collections or '-'}"
        )
        self.stdout.write(
            f"Other collections (left untouched): {report.other_collections or '-'}"
        )
        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run: no changes made."))
            return
        created = ensure_indexes(db, prefix)
        for name, indexes in created.items():
            self.stdout.write(f"  {name}: {', '.join(indexes)}")
        self.stdout.write(self.style.SUCCESS("Application indexes are in place."))
