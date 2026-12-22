"""mpp-jupyterhub: JupyterHub integration of the Materials Simulation Platform.

* :class:`mpp_jupyterhub.auth.MppAuthenticator`: sign-in only through the platform
  (single-use tickets), experts and administrators only, platform admins are hub admins,
  access re-checked regularly.
* :class:`mpp_jupyterhub.spawner.MppSlurmSpawner`: BatchSpawner's SlurmSpawner with
  session profiles capped by the platform's lab policy, an allow-list of partitions/QOS,
  and an identity check (the job always runs as the user's own Unix account, with the
  UID the platform created).

See docs/project overview/lab-operations.md.
"""

import os

__version__ = "0.1.0"
TEMPLATES = os.path.join(os.path.dirname(__file__), "templates")
BATCH_SCRIPT = os.path.join(os.path.dirname(__file__), "batch_script.sh.j2")
