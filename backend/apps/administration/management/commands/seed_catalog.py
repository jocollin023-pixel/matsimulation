"""Load the version-controlled default catalog into MongoDB (idempotent).

    python backend/manage.py seed_catalog            # insert missing entries only
    python backend/manage.py seed_catalog --update   # also overwrite existing entries with code defaults

By default, existing documents are never modified, so administrator edits
(pricing, enabling, validation status) are kept.
"""

from django.core.management.base import BaseCommand, CommandError

from backend.apps.administration.audit import AuditLog
from backend.apps.modeling_programs.repository import CatalogRepository
from backend.integrations.mongodb.collections import METHODS, MODELING_PROGRAMS, PROFILES, PROPERTIES
from backend.engines.workflow.adapters.abinit import catalog as abinit_catalog
from backend.engines.workflow.adapters.aims import catalog as aims_catalog
from backend.engines.workflow.adapters.cp2k import catalog as cp2k_catalog
from backend.engines.workflow.adapters.forcefields import catalog as forcefields_catalog
from backend.engines.workflow.adapters.qe import catalog as qe_catalog
from backend.engines.workflow.adapters.vasp import catalog as vasp_catalog
from backend.engines.workflow.parameters import validate_schema

CATALOGS = [vasp_catalog, qe_catalog, cp2k_catalog, abinit_catalog, aims_catalog, forcefields_catalog]


class Command(BaseCommand):
    help = "Seed the modeling program catalog (programs, properties, methods, profiles)."

    def add_arguments(self, parser):
        parser.add_argument("--update", action="store_true", help="Overwrite existing entries with code defaults.")

    def handle(self, *args, update: bool = False, **options):
        repo = CatalogRepository()
        counts: dict[str, int] = {}
        for module in CATALOGS:
            problems = validate_schema(module.PROGRAM["parameter_schema"])
            keys = {s["key"] for s in module.PROGRAM["parameter_schema"]}
            for profile in module.PROFILES:
                problems += [f"profile {profile['profile_id']}: unknown parameter {k}"
                             for k in profile["defaults"] if k not in keys]
            if problems:
                raise CommandError(f"{module.PROGRAM_ID} catalog is invalid: " + "; ".join(problems))

            entries = [(MODELING_PROGRAMS, module.PROGRAM)]
            entries += [(PROPERTIES, d) for d in module.PROPERTIES]
            entries += [(METHODS, d) for d in module.METHODS]
            entries += [(PROFILES, d) for d in module.PROFILES]
            for name, doc in entries:
                outcome = repo.upsert(name, doc, overwrite=update)
                counts[outcome] = counts.get(outcome, 0) + 1

        AuditLog().record("catalog.seeded", actor_id=None, details={"update": update, **counts})
        self.stdout.write(self.style.SUCCESS(
            "Catalog seeded: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))))
