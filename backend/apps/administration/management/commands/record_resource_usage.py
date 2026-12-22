"""manage.py record_resource_usage: store the measured resources of finished jobs now.

The status sync records jobs as calculations finish. This command backfills calculations
synced before resource recording existed, or after files became readable again.
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        "Record measured resources (mpp_usage.json, job times) of finished jobs into"
        " resource_usage."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=500, help="newest calculations to check"
        )

    def handle(self, *args, **options):
        from backend.apps.calculations import resource_usage

        result = resource_usage.backfill(limit=options["limit"])
        self.stdout.write(
            f"checked {result['checked']} calculations, recorded {result['recorded']}"
            " jobs"
        )
