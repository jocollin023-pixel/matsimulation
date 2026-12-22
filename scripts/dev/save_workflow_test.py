"""Save finished calculations as workflow test records (generated inputs, program
outputs, analyzed results and measured resource usage) under
``examples/workflow-tests/<program>/<properties>-<calculation id>/``.

    .venv-backend/bin/python scripts/dev/save_workflow_test.py calc-1234abcd [calc-...] [--out DIR]

To submit new tests and save them when they finish, use ``manage.py run_workflow_tests``
instead.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("calculation_ids", nargs="+")
    parser.add_argument(
        "--out", type=Path, default=ROOT / "examples" / "workflow-tests"
    )
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    import django

    django.setup()
    from backend.apps.calculations.workflow_tests import save

    for calc_id in args.calculation_ids:
        print(save(calc_id, args.out))


if __name__ == "__main__":
    main()
