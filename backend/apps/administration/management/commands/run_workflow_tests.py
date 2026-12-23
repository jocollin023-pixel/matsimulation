"""Run real workflow tests on the cluster: submit the easiest calculation of each
program, wait, save the files.

    python backend/manage.py run_workflow_tests --user admin                      # qe, abinit, cp2k: static on Si
    python backend/manage.py run_workflow_tests --user admin --programs qe --properties static,band_structure
    python backend/manage.py run_workflow_tests --user admin --programs vasp --properties all --timeout-hours 12
    python backend/manage.py run_workflow_tests --user admin --programs qe --cores 2   # one node, 2 cores

The user must be an administrator to run properties that are still ``testing`` in the
catalog (test runs). Everything goes through the normal submission path, so the measured
resource usage of every job is recorded and improves later estimates. See
``backend/apps/calculations/workflow_tests.py`` for what is saved.
"""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from backend.apps.calculations import workflow_tests
from backend.apps.calculations.request_service import override_cluster_limits


class Command(BaseCommand):
    help = (
        "Submit a real test calculation per program/property, wait for it and save"
        " inputs, outputs and results."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--user",
            required=True,
            help="Username that submits the tests (an administrator).",
        )
        parser.add_argument(
            "--programs",
            default=",".join(workflow_tests.DEFAULT_PROGRAMS),
            help="Comma-separated program ids (default: %(default)s).",
        )
        parser.add_argument(
            "--properties",
            default=",".join(workflow_tests.DEFAULT_PROPERTIES),
            help="Comma-separated property ids, or 'all' (default: %(default)s).",
        )
        parser.add_argument(
            "--profile",
            default="quick",
            help="Parameter profile (default: %(default)s).",
        )
        parser.add_argument(
            "--structure",
            type=Path,
            help="Structure file to test with (default: 2-atom Si).",
        )
        parser.add_argument(
            "--out",
            type=Path,
            default=Path(settings.ROOT_DIR) / "examples" / "workflow-tests",
            help="Output folder (default: examples/workflow-tests in the checkout).",
        )
        parser.add_argument(
            "--timeout-hours",
            type=float,
            default=3.0,
            help="Wait per test (default: %(default)s).",
        )
        parser.add_argument(
            "--cores",
            type=int,
            help=(
                "Run every job on one node with this many cores (this run only; the"
                " stored policy is not changed). Default: the policy's cores per node."
            ),
        )
        parser.add_argument(
            "--parallel",
            action="store_true",
            help=(
                "Submit everything first, then wait (faster; usage measured under"
                " contention)."
            ),
        )

    def handle(self, *args, **opts):
        from backend.apps.users.repository import UserRepository

        user = UserRepository().get_by_username(opts["user"])
        if user is None:
            raise CommandError(f"No user {opts['user']!r}.")
        if not user.is_admin:
            self.stderr.write(
                "Note: not an administrator, so properties that are not validated are"
                " skipped."
            )
        limit_changes = {}
        if opts["cores"] is not None:
            if opts["cores"] < 1:
                raise CommandError("--cores must be at least 1.")
            limit_changes = {"cores_per_node": opts["cores"], "max_nodes": 1}
        with override_cluster_limits(**limit_changes):
            cases = workflow_tests.run(
                user,
                [p.strip() for p in opts["programs"].split(",") if p.strip()],
                [p.strip() for p in opts["properties"].split(",") if p.strip()],
                out=opts["out"],
                profile=opts["profile"],
                structure_file=opts["structure"],
                timeout_s=opts["timeout_hours"] * 3600,
                parallel=opts["parallel"],
                log=self.stdout.write,
            )
        failed = [c for c in cases if c.status not in ("completed",)]
        if failed:
            raise CommandError(
                f"{len(failed)} of {len(cases)} workflow tests did not complete; see"
                " REPORT.md."
            )
