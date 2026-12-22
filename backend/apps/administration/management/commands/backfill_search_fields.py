"""Fill the results-browser search fields on calculations created before they existed
(next.md C1).

    python backend/manage.py backfill_search_fields            # material.elements /
    reduced_formula
    python backend/manage.py backfill_search_fields --results  # also result_summary of
    finished calculations

Idempotent. ``--results`` reads job outputs through jobflow-remote (like opening the
Results tab), so it needs the queue database and can take a while.
"""

from django.core.management.base import BaseCommand

from backend.apps.calculations import results_service
from backend.apps.calculations.repository import CalculationRepository
from backend.apps.calculations.submission_service import material_fields
from backend.apps.materials.repository import MaterialRepository


class Command(BaseCommand):
    help = (
        "Add material elements and result summaries to older calculations for search"
        " and export."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--results",
            action="store_true",
            help="Also fill result_summary (reads job outputs).",
        )

    def handle(self, *args, results: bool = False, **options):
        calcs = CalculationRepository().col
        materials = MaterialRepository()
        fixed = 0
        for doc in calcs.find(
            {"material.elements": {"$exists": False}},
            {"_id": 0, "calculation_id": 1, "owner_id": 1, "material": 1},
        ):
            material = materials.get_owned(
                doc["owner_id"], (doc.get("material") or {}).get("material_id")
            )
            if material:
                calcs.update_one(
                    {"calculation_id": doc["calculation_id"]},
                    {"$set": {"material": material_fields(material)}},
                )
                fixed += 1
        self.stdout.write(f"Search fields added to {fixed} calculation(s).")
        if results:
            done = 0
            for doc in calcs.find(
                {
                    "status": {"$in": ["completed", "partially_completed"]},
                    "result_summary": {"$exists": False},
                },
                {"_id": 0},
            ):
                results_service.overview(doc)
                done += 1
            self.stdout.write(f"Result summaries computed for {done} calculation(s).")
        self.stdout.write(self.style.SUCCESS("Done."))
