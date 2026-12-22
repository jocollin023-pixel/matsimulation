#!/usr/bin/env python3
"""Small read-only queries the setup scripts need (prints one word or number).

    .venv-backend/bin/python scripts/setup/platform_state.py admins   # number of
    administrator accounts
    <worker-env>/bin/python  scripts/setup/platform_state.py queue    # "ready" or
                             "empty" (jobflow-remote queue)

`queue` reads the project from JFREMOTE_PROJECTS_FOLDER / JFREMOTE_PROJECT (runner.env
sets both).
"""

from __future__ import annotations

import os
import sys
import warnings
from pathlib import Path

APP = Path(__file__).resolve().parents[2]


def admins() -> int:
    sys.path.insert(0, str(APP))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    import django

    django.setup()  # settings load <checkout>/.env themselves
    from backend.common.db import collection
    from backend.integrations.mongodb.collections import USERS

    return collection(USERS).count_documents({"role": "admin"})


def queue() -> str:
    from jobflow_remote.config import ConfigManager

    store = (
        ConfigManager()
        .get_project(os.environ.get("JFREMOTE_PROJECT", "mp_prod"))
        .get_queue_store()
    )
    store.connect()
    return (
        "ready"
        if "jf_auxiliary" in store._collection.database.list_collection_names()
        else "empty"
    )


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "admins":
        print(admins())
    elif what == "queue":
        print(queue())
    else:
        sys.exit(__doc__)
