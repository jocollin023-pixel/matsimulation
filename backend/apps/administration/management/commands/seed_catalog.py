"""Load the version-controlled default catalog into MongoDB (idempotent).

    python backend/manage.py seed_catalog            # insert missing entries only
    python backend/manage.py seed_catalog --update   # also overwrite existing entries
                                                     with code defaults
    python backend/manage.py seed_catalog --program qe --fields
    parameter_schema,estimation_model
        # refresh only these fields of the existing QE documents (new parameters and
        cost model); everything
        # else an administrator edited (enabled, exec_config, pricing, validation
        status) is kept

By default, existing documents are never modified, so administrator edits
(pricing, enabling, validation status) are kept.
"""

from django.core.management.base import BaseCommand, CommandError

from backend.apps.administration.audit import AuditLog
from backend.apps.modeling_programs.repository import CatalogRepository
from backend.engines.workflow.adapters.abinit import catalog as abinit_catalog
from backend.engines.workflow.adapters.aims import catalog as aims_catalog
from backend.engines.workflow.adapters.cp2k import catalog as cp2k_catalog
from backend.engines.workflow.adapters.forcefields import catalog as forcefields_catalog
from backend.engines.workflow.adapters.lammps import catalog as lammps_catalog
from backend.engines.workflow.adapters.qe import catalog as qe_catalog
from backend.engines.workflow.adapters.vasp import catalog as vasp_catalog
from backend.engines.workflow.parameters import validate_schema
from backend.integrations.mongodb.collections import (
    METHODS,
    MODELING_PROGRAMS,
    PROFILES,
    PROPERTIES,
)

CATALOGS = [
    vasp_catalog,
    qe_catalog,
    cp2k_catalog,
    abinit_catalog,
    aims_catalog,
    forcefields_catalog,
    lammps_catalog,
]


class Command(BaseCommand):
    help = (
        "Seed the modeling program catalog (programs, properties, methods, profiles)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--update",
            action="store_true",
            help="Overwrite existing entries with code defaults.",
        )
        parser.add_argument(
            "--program", help="Only this program's catalog (program id, e.g. qe)."
        )
        parser.add_argument(
            "--fields",
            help=(
                "Comma-separated fields to refresh in existing documents "
                "(e.g. parameter_schema,estimation_model); other fields are kept."
            ),
        )

    def handle(
        self,
        *args,
        update: bool = False,
        program: str | None = None,
        fields: str | None = None,
        **options,
    ):
        repo = CatalogRepository()
        counts: dict[str, int] = {}
        field_list = [f.strip() for f in (fields or "").split(",") if f.strip()] or None
        if field_list and update:
            raise CommandError(
                "Use either --update (whole documents) or --fields (selected fields),"
                " not both."
            )
        modules = [m for m in CATALOGS if program in (None, m.PROGRAM_ID)]
        if not modules:
            raise CommandError(
                f"Unknown program {program!r}; known: "
                + ", ".join(m.PROGRAM_ID for m in CATALOGS)
            )
        for module in modules:
            problems = validate_schema(module.PROGRAM["parameter_schema"])
            keys = {s["key"] for s in module.PROGRAM["parameter_schema"]}
            for profile in module.PROFILES:
                problems += [
                    f"profile {profile['profile_id']}: unknown parameter {k}"
                    for k in profile["defaults"]
                    if k not in keys
                ]
            if problems:
                raise CommandError(
                    f"{module.PROGRAM_ID} catalog is invalid: " + "; ".join(problems)
                )

            entries = [(MODELING_PROGRAMS, module.PROGRAM)]
            entries += [(PROPERTIES, d) for d in module.PROPERTIES]
            entries += [(METHODS, d) for d in module.METHODS]
            entries += [(PROFILES, d) for d in module.PROFILES]
            for name, doc in entries:
                outcome = repo.upsert(name, doc, overwrite=update, fields=field_list)
                counts[outcome] = counts.get(outcome, 0) + 1

        AuditLog().record(
            "catalog.seeded",
            actor_id=None,
            details={
                "update": update,
                "program": program,
                "fields": field_list,
                **counts,
            },
        )
        self.stdout.write(
            self.style.SUCCESS(
                "Catalog seeded: "
                + ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
            )
        )
