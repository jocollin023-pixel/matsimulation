#!/usr/bin/env python
"""Django management entry point. Run from anywhere: ``python backend/manage.py <command>``."""

import os
import sys
from pathlib import Path


def main() -> None:
    # Project root on sys.path so `backend` (with its integrations and workflow_engine) and `shared` import as packages.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
