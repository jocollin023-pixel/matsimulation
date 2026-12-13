# mpp-jupyterhub

JupyterHub integration of the Materials Simulation Platform:

* `mpp_jupyterhub.auth.MppAuthenticator`: users sign in **only through the platform**, which posts a single-use
  ticket to `/hub/mpp-login`. Only experts and administrators can sign in; platform admins are hub admins. Access
  is re-checked every 5 minutes, and a scoped platform token is handed to each JupyterLab.
* `mpp_jupyterhub.spawner.MppSlurmSpawner`: BatchSpawner's SlurmSpawner with these additions:
  * session sizes capped by the platform's lab policy and the node size;
  * an allow-list of partitions and QOS;
  * a check that the user's UID matches the account the platform created;
  * a batch script that starts JupyterLab from the shared Jupyter environment.

Build: `python -m build --wheel` (or `pip wheel --no-deps .`). Then publish the wheel to the private PyPI.
Configuration, installation and operations are covered in
[docs/project overview/lab-operations.md](../../docs/project%20overview/lab-operations.md) and `jupyter/config/jupyterhub_config.py.template`.
Tests: `tests/jupyter/test_hub.py`.
