"""Real workflow tests on the cluster (opt-in): one calculation per program through the
whole platform.

Skipped unless ``MPP_REAL_WORKFLOW_USER`` names an administrator of a deployed platform.
Run from the checkout of that deployment, with its backend environment and .env:

    MPP_REAL_WORKFLOW_USER=admin .venv-backend/bin/python -m pytest tests/real -v
    MPP_REAL_WORKFLOW_USER=admin MPP_REAL_WORKFLOW_PROGRAMS=qe,cp2k
    MPP_REAL_WORKFLOW_PROPERTIES=static,dos \\
        .venv-backend/bin/python -m pytest tests/real -v

Each test submits the calculation, waits (``MPP_REAL_WORKFLOW_TIMEOUT_HOURS``, default
3) and saves the inputs, outputs, analyzed results and measured usage under
examples/workflow-tests/ (see backend/apps/calculations/workflow_tests.py). Tests run
one at a time so each job has the node to itself.
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
USER = os.environ.get("MPP_REAL_WORKFLOW_USER")
PROGRAMS = [
    p
    for p in os.environ.get("MPP_REAL_WORKFLOW_PROGRAMS", "qe,abinit,cp2k").split(",")
    if p
]
PROPERTIES = [
    p for p in os.environ.get("MPP_REAL_WORKFLOW_PROPERTIES", "static").split(",") if p
]
TIMEOUT_S = float(os.environ.get("MPP_REAL_WORKFLOW_TIMEOUT_HOURS", "3")) * 3600
OUT = Path(
    os.environ.get("MPP_REAL_WORKFLOW_OUT", ROOT / "examples" / "workflow-tests")
)

pytestmark = pytest.mark.skipif(
    not USER, reason="MPP_REAL_WORKFLOW_USER not set (real cluster tests are opt-in)"
)


@pytest.fixture(scope="module")
def platform():
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    import django

    django.setup()
    from backend.apps.calculations import workflow_tests
    from backend.apps.users.repository import UserRepository

    user = UserRepository().get_by_username(USER)
    assert user is not None and user.is_admin, f"{USER!r} must be an administrator"
    material = workflow_tests.ensure_test_material(user)
    cases = []
    yield workflow_tests, user, material, cases
    workflow_tests.write_report(cases, OUT)


@pytest.mark.parametrize(
    "program_id,prop", [(p, q) for p in PROGRAMS for q in PROPERTIES]
)
def test_workflow_completes_and_is_saved(platform, program_id, prop):
    workflow_tests, user, material, cases = platform
    case = workflow_tests.submit(user, material["material_id"], program_id, [prop])
    cases.append(case)
    if case.status in ("skipped", "invalid"):
        pytest.skip(f"{program_id} {prop}: {case.note}")
    workflow_tests.wait(case, timeout_s=TIMEOUT_S)
    case.saved_to = workflow_tests.save(case.calculation_id, OUT)
    assert (
        case.status == "completed"
    ), f"{program_id} {prop}: {case.status} {case.note} (files: {case.saved_to})"
    usage = __import__("json").loads(
        (case.saved_to / "resource_usage.json").read_text()
    )
    assert any(
        r.get("role") == "compute" and r.get("state") == "COMPLETED" for r in usage
    ), "no usage recorded"
