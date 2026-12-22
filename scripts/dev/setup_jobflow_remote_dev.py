"""Create a DEVELOPMENT jobflow-remote project on the local MongoDB.

    .venv-backend\\Scripts\\python.exe scripts\\dev\\setup_jobflow_remote_dev.py

This writes ``<folder>/mp_dev.yaml`` and initializes the queue database
``jobflow_remote_dev``.
* Workers ``vasp_single`` and ``vasp_multi`` are local shell workers.
* Nothing actually runs, because no Runner is started on a development PC.
* This lets the backend submit flows and read their states for real.

Production uses the project generated on the HPC head node (``jf project generate``,
configured by the HPC administrator). Never run this script against a production
database.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

DEFAULT_FOLDER = (
    Path(os.environ.get("LOCALAPPDATA", Path.home()))
    / "materials_platform"
    / "jfremote"
)
PROJECT = "mp_dev"
DB = "jobflow_remote_dev"

TEMPLATE = """name: {project}
base_dir: {base}
log_level: info
workers:
  vasp_single:
    type: local
    scheduler_type: shell
    work_dir: {work}/single
    resources: {{}}
  vasp_multi:
    type: local
    scheduler_type: shell
    work_dir: {work}/multi
    resources: {{}}
queue:
  store:
    type: MongoStore
    host: {host}
    port: {port}
    database: {db}
    collection_name: jobs
  flows_collection: flows
  auxiliary_collection: jf_auxiliary
exec_config: {{}}
jobstore:
  docs_store:
    type: MongoStore
    host: {host}
    port: {port}
    database: {db}
    collection_name: outputs
  additional_stores:
    data:
      type: GridFSStore
      host: {host}
      port: {port}
      database: {db}
      collection_name: outputs_blobs
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=27017)
    args = parser.parse_args()

    folder: Path = args.folder.resolve()
    base = folder / "base"
    work = folder / "work"
    for d in (folder, base, work / "single", work / "multi"):
        d.mkdir(parents=True, exist_ok=True)
    yaml_path = folder / f"{PROJECT}.yaml"
    yaml_path.write_text(
        TEMPLATE.format(
            project=PROJECT,
            base=base.as_posix(),
            work=work.as_posix(),
            host=args.host,
            port=args.port,
            db=DB,
        ),
        encoding="utf-8",
    )

    os.environ["JFREMOTE_PROJECTS_FOLDER"] = str(folder)
    os.environ["JFREMOTE_PROJECT"] = PROJECT
    from jobflow_remote import JobController  # imported after the env vars are set

    jc = JobController.from_project_name(PROJECT)
    # hard guard: development database only
    if not DB.endswith("_dev") or jc.db.name != DB:
        print(
            f"Refusing to initialize unexpected database {jc.db.name!r}.",
            file=sys.stderr,
        )
        return 1
    if "jf_auxiliary" not in jc.db.list_collection_names():
        jc.reset(reset_output=False, max_limit=25)
        print(f"Initialized queue database {DB!r}.")
    else:
        print(f"Queue database {DB!r} already initialized.")
    print(f"Project file: {yaml_path}")
    print("Add to .env:")
    print(f"  JOBFLOW_REMOTE_PROJECTS_FOLDER={folder}")
    print(f"  JOBFLOW_REMOTE_PROJECT={PROJECT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
