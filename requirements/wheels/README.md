# Offline package bundles

Every pinned package as a wheel, so the platform installs without internet access. Rebuild with

```bash
python scripts/deploy/download_wheels.py            # both platforms (or: linux | windows)
```

after changing `backend.lock`, `frontend.lock`, `worker.txt`, `dev.txt`, `jupyter-singleuser.txt` or
`jupyter-hub.txt`.

Both platforms are in **one folder, `linux/`** (the name is older than the merge). Pure-Python wheels are stored
once; a compiled package has its `manylinux` and its `win_amd64` wheel side by side, and pip installs the one that
matches the machine. Copy the folder to the target machine with the checkout.

| Platform | For | Requirements |
|---|---|---|
| Linux | head node, HPC workers, JupyterHub and the shared Jupyter environment: x86_64, CPython 3.12, glibc 2.28 or newer (RHEL/Rocky 8+, Ubuntu 20.04+) | backend.lock, frontend.lock, worker.txt, dev.txt, jupyter-singleuser.txt, jupyter-hub.txt, gunicorn |
| Windows | Windows backend/frontend: win_amd64, CPython 3.12 | backend.lock, frontend.lock, dev.txt, jupyter-singleuser.txt, jupyter-hub.txt, waitress |

Dependencies are resolved for the target platform (pip would otherwise judge markers such as
`sys_platform == "win32"` by the machine that downloads). Packages published only as source
(bibtexparser) are built once as pure-Python wheels and included.

## Install

Linux (in the checkout):

```bash
python3.12 -m venv .venv-backend
.venv-backend/bin/pip install --no-index --find-links requirements/wheels/linux -r requirements/backend.lock gunicorn
python3.12 -m venv .venv-frontend
.venv-frontend/bin/pip install --no-index --find-links requirements/wheels/linux -r requirements/frontend.lock gunicorn
# HPC workers:
python3.12 -m venv <worker-env>
<worker-env>/bin/pip install --no-index --find-links requirements/wheels/linux -r requirements/worker.txt
```

Windows (PowerShell, in the checkout):

```powershell
py -3.12 -m venv .venv-backend
.\.venv-backend\Scripts\pip install --no-index --find-links requirements\wheels\linux -r requirements\backend.lock waitress
py -3.12 -m venv .venv-frontend
.\.venv-frontend\Scripts\pip install --no-index --find-links requirements\wheels\linux -r requirements\frontend.lock waitress
```

Add `-r requirements/dev.txt` to run the tests.
