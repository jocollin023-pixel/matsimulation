# JupyterLab 4 Python Lab: branding and extensions (phases 2–3)

The Python Lab is **standard JupyterLab 4**. Its notebook editor, terminal, file browser, kernels and settings are
left exactly as they ship. The platform adds one package, `mpp-jupyterlab` (`jupyter/lab-extension/`), which
contains two parts:

| Part | What it adds |
|------|--------------|
| frontend (federated, prebuilt) | themes **MPP Light** / **MPP Dark**, a logo in the top bar, the scientific sidebar, a "Materials Platform" launcher category and palette entries, plus six panels (below) |
| server extension `mpp_jupyterlab` | REST API under `<base_url>/mpp/api/`, which runs **as the user** inside their single-user server |

Each frontend plugin can be switched off on its own, without rebuilding:
`jupyter labextension disable mpp-jupyterlab:themes` (also `:branding`, `:panels`).

## Panels

| Panel | Purpose | Backed by |
|-------|---------|-----------|
| Projects | create and open projects (`project.json`, `notebooks/`, `data/`, `results/`, `envs/`) from templates | `projects.py` |
| Package Manager | browse every package on the private index (A–Z, 25 per page, filter by name or description), see which are installed or outdated, install the newest compatible version in one click or choose a version, with a progress bar (phase, current file, MB downloaded; pip log on demand); per-project virtual environment: upgrade, remove, sync from lock, `pip check`, delete; read-only list of shared environments | `envs.py`, `package_index.py` |
| Materials Studio | browse platform materials; insert a loading snippet into the active notebook | platform proxy |
| HPC Monitor | cluster summary from the platform + the user's own Slurm jobs (`squeue -u $USER`) | `hpc.py`, platform proxy |
| Simulation Center | plan and submit multi-node calculations **through the platform** (all platform policies apply; `Idempotency-Key`) | platform proxy |
| Results Explorer | import a calculation's results (`summary.json`, `dos.csv`, `bands.csv`) into `results/<calc>/` | `results.py`, platform proxy |

## Server API (`/mpp/api/`)

All routes require JupyterLab's own authentication (the hub's token/cookie). Errors return JSON with
400/404/409/503 status codes, never a traceback.

| Method and path | Purpose |
|---|---|
| `GET health`, `GET config` | liveness; where projects live, index URL, Python, platform connection state |
| `GET/POST projects` | list / create (`{name, template}`) |
| `GET/POST projects/<p>/env` | environment status / start an operation `{op: create\|install\|remove\|sync\|check\|delete, packages: [{name, version}]}` |
| `GET projects/<p>/env/ops/<id>` | operation state and log |
| `GET projects/<p>/env/installed` | installed distributions |
| `POST projects/<p>/results/<calc>` | import a calculation's results |
| `POST projects/<p>/submit` | submit through the platform (`Idempotency-Key` header) |
| `GET packages/search?q=&offset=&limit=`, `GET packages/<name>` | browse or search the index feed (`{total, offset, results}`, at most 200 per page; empty `q` lists all A–Z); versions compatible with the env's Python and platform |
| `GET shared-environments`, `GET hpc/jobs` | shared envs; the user's own Slurm jobs |
| `GET/POST platform/<path>` | allow-listed proxy to the platform API (see below) |

## Package Manager: security model

* pip always runs as an **argv list** (`<env>/python -m pip …`), never through a shell.
* `--index-url` is **only** the private index (`MppLab.index_url`). `PIP_CONFIG_FILE` points to the null device,
  and `PIP_INDEX_URL` / `PIP_EXTRA_INDEX_URL` / `PIP_FIND_LINKS` / `PIP_NO_INDEX` are removed from the
  environment. Together these prevent dependency confusion with public PyPI.
* Package names and versions are validated against the index's `simple/packages.json` before pip runs. Versions are
  filtered by `requires-python` and wheel tags for the environment's interpreter.
* Each environment keeps `requirements.in` (what the user asked for) and `requirements.lock` (exact pins with
  sha256 hashes). "Sync from lock" reinstalls with `--require-hashes`.
* Progress: pip runs with `--progress-bar raw` when the environment's pip is 24.1 or newer. Its `Progress <done> of
  <total>` lines go to `envs/.mpp/ops/<id>.progress` instead of the log, and the operation status adds
  `progress: {percent, phase}`, estimated from the log (collecting, downloading N of M, installing, lock,
  pip check). With an older pip the bar still follows those phases.
* One operation per environment at a time, using an `mkdir` lock that is safe on NFS. Operations run in the
  background; their logs and state live in `<project>/envs/.mpp/ops/`.
* There is a size quota (`max_env_mb`) and a timeout (`op_timeout`). Every operation is audited to `~/.mpp/audit.log`
  and, when connected, sent to the platform (`lab/audit/`).
* Each environment is registered as a kernel `mpp-<project>` ("Python 3 (<project>)").
* `pip check` runs after every change; any problem is shown in the panel.
* Plain `pip install` in a JupyterLab terminal, and `%pip install` in a notebook, also use the private index.
  When `MppLab.index_url` is set, the server extension sets `PIP_INDEX_URL` (and `PIP_TRUSTED_HOST` for plain
  http) and removes `PIP_EXTRA_INDEX_URL`, `PIP_FIND_LINKS` and `PIP_NO_INDEX` before any terminal or kernel
  starts. Each project environment also gets `<env>/pip.conf` (`pip.ini` on Windows) with the same index, so
  pip in that environment uses it from any shell. Packages installed this way are not added to
  `requirements.in`; use the Package Manager to keep them in the project's lock file.
  pip also reads the user's own `~/.config/pip/pip.conf`: an `extra-index-url` written there still applies.
  On the cluster, compute nodes without internet access cannot reach public PyPI anyway.
* JupyterLab's own Extension Manager (the puzzle-piece icon) is set to **read-only**
  (`c.LabApp.extension_manager = "readonly"` in `jupyter_server_config.py`). It still lists the installed
  extensions, but it does not search or install from public pypi.org. New JupyterLab extensions are installed by an
  administrator into the shared Jupyter environment.

## Platform credential

The hub puts `MPP_PLATFORM_API_URL` and a short-lived, scoped `MPP_PLATFORM_TOKEN` into the server's
environment. The server extension **pops** the token out of `os.environ` on start, so kernels and terminals never
see it. The browser only ever calls `/mpp/api/platform/<path>`. That proxy allows a fixed list of
(method, path) pairs: calculation read/plan/submit, materials, modeling programs, cluster summary and lab audit.
Every other path gets 404 ("not available from JupyterLab").

## Configuration

`jupyter/config/jupyter_server_config.py`, installed as `<env>/etc/jupyter/jupyter_server_config.py`:

| Trait | Env var | Default |
|---|---|---|
| `MppLab.projects_root` | `MPP_PROJECTS_ROOT` | `~/mpp/projects` |
| `MppLab.index_url` | `MPP_INDEX_URL` | *(none: Package Manager shows "not configured")* |
| `MppLab.shared_envs_root` | `MPP_SHARED_ENVS` | *(none)* |
| `MppLab.base_python` | `MPP_BASE_PYTHON` | the server's interpreter; on the cluster this must be the same path on every node |
| `MppLab.max_env_mb` / `op_timeout` | | 4096 MB / 1200 s |
| `MppLab.slurm_bin` | | `/usr/bin` |
| `MppLab.platform_web_url` | `MPP_PLATFORM_WEB_URL` | link target for the top-bar logo |

The other two files in `jupyter/config/`:

* `overrides.json` → `<env>/share/jupyter/lab/settings/overrides.json`: default theme MPP Light; no Jupyter news
  fetch or update check (compute nodes need no internet access). Users can still change these.
* `page_config.json` → `<env>/etc/jupyter/labconfig/page_config.json`: hides JupyterLab's own logo, because the
  platform logo replaces it.

JupyterLab reads `overrides.json` when it starts, so restart the servers after changing it.

## Build and install

You need Node 18–22 LTS (newer versions work but JupyterLab 4 does not test them) and access to the npm registry or
a mirror on the **build** machine only. The resulting wheel contains the prebuilt frontend, so the cluster needs no
Node.

```bash
cd jupyter/lab-extension
python -m venv .venv && . .venv/bin/activate
pip install "jupyterlab>=4.4,<5" build hatch-jupyter-builder
jlpm install && jlpm build:prod
python -m build --wheel                      # dist/mpp_jupyterlab-0.1.0-py3-none-any.whl
```

Publish the wheel to the private PyPI with `scripts/deploy/publish_to_private_pypi.py` (dry run by default; the
real copy needs `--apply` and approval). Then, in the shared Jupyter environment:

```bash
pip install --index-url http://<pypi-host>:<port>/simple/ mpp-jupyterlab==0.1.0
cp jupyter/config/overrides.json   <env>/share/jupyter/lab/settings/
cp jupyter/config/page_config.json <env>/etc/jupyter/labconfig/
cp jupyter/config/jupyter_server_config.py <env>/etc/jupyter/
jupyter labextension list        # mpp-jupyterlab v0.1.0 enabled OK
jupyter server extension list    # mpp_jupyterlab enabled, OK
```

## Testing

```bash
# server extension, projects, index client, environments, proxy allow-list, results, squeue parser
.venv-lab/Scripts/python -m pytest tests/jupyter          # Linux: .venv-lab/bin/python
```

`test_lab_server.py` includes an end-to-end environment test (create → install `six==1.17.0` → `pip check` →
remove → delete) against the **virtual PyPI**. The test serves the index itself on a random local port. It is
skipped when the virtual PyPI has not been built:

```bash
python hpc/dev/build_virtual_pypi.py
python jupyter/pypi_index/mpp_simple_index.py --root requirements/virtual-pypi
python -m pytest tests/jupyter
```

Manual check. Serve the index first: `python -m http.server 8765 --bind 127.0.0.1 --directory requirements/virtual-pypi`.
`MPP_INDEX_URL` in `.env` names it (`http://127.0.0.1:8765/simple/`, as in `.env.example`). Then start JupyterLab with
`.venv-lab/Scripts/python scripts/dev/start_jupyterlab.py` (Linux: `.venv-lab/bin/python`). It reads `MPP_INDEX_URL`
from the environment or `.env`, checks that the index answers, and uses `jupyter/config/jupyter_server_config.py`;
`--projects` and `--port` change the defaults (`~/mpp/projects`, 8888). Then confirm the following:

* The launcher shows the six "Materials Platform" cards and the sidebar is present.
* In **Package Manager**, choosing a project and "Create environment" builds the env.
* Searching for `yaml` and choosing PyYAML shows a version picker. Install succeeds and the log ends with
  "No broken requirements found."
* A new notebook can use the kernel "Python 3 (<project>)".

On Windows, keep the projects folder on a short path: debugpy's vendored files exceed the 260-character path limit
unless long paths are enabled. Linux nodes are not affected.
