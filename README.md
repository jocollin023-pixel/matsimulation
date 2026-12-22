# Materials Modeling Platform

A web platform for submitting, monitoring and analysing computational materials
calculations on an existing HPC cluster. The specification is in
[webapp.md](webapp.md). Integration contracts and assumptions are in
[docs/project overview/integration-contracts.md](docs/project%20overview/integration-contracts.md).

To understand the code, start with [docs/project overview/architecture.md](docs/project%20overview/architecture.md): the layers,
where things are, and the life of a calculation from upload to results.

- **Developer documentation** ([docs/developer/](docs/developer/README.md)): the architecture, a code
  reference generated from every file, measured resource estimation, and production operations.
- **User documentation** ([docs/user/](docs/user/)): using the site, DFT background, and the input
  parameters of each program.

**Status: Phases 1–4 and 6 done, plus Revision Spec v2 ([next.md](next.md)).** Phase 5 (credits and
subscriptions) has not been started.

- **Revision v2** (details in [docs/project overview/architecture.md](docs/project%20overview/architecture.md)):
  - A2: pluggable services and engines; the navbar is built from `GET /api/v1/services/`
    ([docs/project overview/adding-a-service.md](docs/project%20overview/adding-a-service.md))
  - B: roles user / expert / admin, sharing calculations with experts, administrator approval of
    users' calculations (`approval_required` policy), messaging between users, experts and admins
  - C:
    - readable errors and a My jobs page
    - a Results browser with search and JSON/CIF/CSV export
    - import by ID from the external materials database
    - batch calculations
    - Quantum ESPRESSO (pw.x and its post-processing programs)
  - D: custom workflows built from hand-edited QE/VASP inputs, versioned, shareable and runnable
  - E: a Tools page with a structure editor (composition, supercells, defects, export) and a
    band/DOS/phonon plotter for stored results or uploaded JSON
  - Needs the cluster before production:
    - the pw.x runner (`backend/engines/workflow/adapters/qe/pw_runner.py`) and the custom-step
      runners have not been run against real QE or VASP here (tests replace them); follow the
      smoke test in [HPC-environment.md](HPC-environment.md)
    - the materials-database contract must be implemented by the database project
      ([docs/project overview/integration-contracts.md](docs/project%20overview/integration-contracts.md))

- **Phase 6 (administration):** an Admin section in the navbar, shown to administrators only:
  - users: search, details and activity, role changes, enable/disable (signs the user out), password reset
  - catalog: programs, properties (publication), methods, profiles, parameter schemas, prices and
    estimation coefficients; workflow code, stages and parameter keys stay in version-controlled adapters
  - workflows: stages, dependencies and execution history per implementation
  - calculations: all calculations with filters, reconcile now
  - policies: walltime, node and concurrency limits, per-user submission limits (enforced at submission)
  - cluster: health, nodes, full queue linked to platform jobs, platform usage report (`sacct`),
    utilization (`sreport`); all read-only
  - audit log with filters
  - not done: credit balances and credit adjustments, which need Phase 5

- **Phase 4:**
  - result retrieval from the jobflow jobstore, normalized and cached in `app_results` when a calculation is viewed
  - normalizers for energy and structure summaries, relaxation convergence, band structure, DOS/PDOS,
    phonons with thermodynamics, elastic tensor, EOS fits, dielectric tensors and optics, the same for every program
  - Results tab: headline values, calculated structure (Crystal Toolkit), lattice comparison and Plotly plots
  - Files tab: read-only browser of job run directories with downloads; POTCAR files are never listed

- **Phase 3:**
  - a workflow planner that builds a DAG with shared stages and stage fingerprints
  - atomate2 VASP flows: relax → static → band-structure line mode / uniform DOS, and phonons
  - idempotent submission through jobflow-remote, with durable intent and request-driven recovery
  - status updates fetched when a calculation is viewed, cancel and retry, and admin reconcile
  - the calculation detail page
  - read-only SLURM monitoring and the cluster status page
- **Programs** (atomate2 0.1.7; the full table is in webapp.md 6.3):
  - VASP: relaxation, static, band structure, DOS, phonons, elastic tensor, equation of state,
    dielectric/piezoelectric (DFPT), optics
  - CP2K and ABINIT: relaxation, static, band structure, DOS
  - FHI-aims: relaxation, static, band structure, phonons, elastic tensor, equation of state
  - ML force fields (MACE-MP-0, CHGNet, M3GNet): relaxation, static, phonons, elastic tensor,
    equation of state

Earlier phases:

- **Phase 1:**
  - MongoDB-only persistence
  - JWT authentication with username login, revocable sessions and refresh-token rotation
  - a profile with full name, company and position
  - rate limiting and the audit log
  - a dashboard and an account page
- **Phase 2:**
  - structure upload (CIF and POSCAR/CONTCAR), with validation and a 3D preview
  - the VASP program, property, method and profile catalog
  - schema-driven parameters
  - request validation, and resource, runtime and credit estimates

Workflow submission to the cluster is Phase 3. No email addresses are stored,
so there is no self-service password reset; administrators reset passwords.

## Layout

```text
backend/        Django + DRF API (no ORM, DATABASES = {})
  config/       settings, URLs, WSGI
  common/       env helpers, Mongo access, permissions, throttling, password validation, errors
  apps/         authentication (JWT), users, calculations, notifications, dashboard, administration
  integrations/ framework-independent integrations: mongodb/, jobflow_remote/ (gateway),
                slurm_monitoring/ (read-only queries)
  services/     service registry (which features are mounted, their engines and navigation)
  engines/      execution engines, one package each (contracts in base.py, registry.py):
    workflow/       planner + DAG, status mapping, parameter rules, structures, results normalization,
                    custom workflows, adapters/<program>/ (catalog, checks, estimation, input mapping,
                    atomate2 flow builder)
    jobflow_remote/ runs jobflow flows on the SLURM cluster
    echo/           in-memory example task engine (tests and docs)
frontend/       Dash 3 UI with Crystal Toolkit (talks only to the REST API)
  app.py        app factory; pages are registered explicitly
  pages/ callbacks/ components/ layouts/ api_client/ assets/
shared/         stdlib-only code used by both (enums)
scripts/dev/    development helpers (portable MongoDB start script)
scripts/deploy/ deployment helpers: check scripts, worker requirements export, MongoDB tunnel (Windows)
deploy/         configuration templates for the HPC head node (jobflow-remote, atomate2, pymatgen, Runner)
tests/          backend/ and frontend/ suites (run in their own venvs)
requirements/   backend.txt, frontend.txt, dev.txt (+ .lock files)
docs/           integration contracts
```

The frontend and backend use **separate virtual environments** (webapp.md 2.4).

## Setup

```bash
# Backend
python3.12 -m venv .venv-backend
.venv-backend/bin/pip install -r requirements/backend.lock -r requirements/dev.txt

# Frontend
python3.12 -m venv .venv-frontend
.venv-frontend/bin/pip install -r requirements/frontend.lock -r requirements/dev.txt

cp .env.example .env   # then edit it
```

Ubuntu (22.04/24.04 LTS) is the main platform. A production installation is one script:
[docs/setup-single-node.md](docs/setup-single-node.md) for one machine (server and Slurm node at once), or
[docs/setup-cluster.md](docs/setup-cluster.md) for a head node with compute nodes and a shared folder. The
step-by-step manual installation, from system packages to systemd and nginx with HTTPS, is in
[docs/ubuntu-setup.md](docs/ubuntu-setup.md). Windows is supported for
development and for running the backend off-cluster ([docs/windows-backend.md](docs/windows-backend.md)).
A cluster without a scheduler gets Slurm from [docs/slurm-head-node.md](docs/slurm-head-node.md) and
[docs/slurm-client-node.md](docs/slurm-client-node.md).
On Windows, use `.venv-backend\Scripts\python.exe` instead of `.venv-backend/bin/...`.
The `.lock` files were generated on Windows. Regenerate them on the Linux head
node before going to production (`pip freeze > requirements/backend.lock` in a fresh venv).

## Local MongoDB (development, Ubuntu)

Install MongoDB Community 8.0 from the official `mongodb-org` apt repository, then run a
development instance (localhost only, no authentication) in its own terminal:

```bash
scripts/dev/start_mongodb.sh            # data in ~/.local/share/mongodb, Ctrl+C to stop
```

Then start the backend and frontend (each in its own terminal):

```bash
scripts/dev/start_backend.sh --init     # --init only needed once (indexes + catalog)
scripts/dev/start_frontend.sh           # http://127.0.0.1:8050
```

For production on the head node, systemd user units are in [deploy/systemd/](deploy/systemd/)
(backend, frontend and the jobflow-remote Runner).

## Local MongoDB (development, Windows)

A portable MongoDB 8.0 is unpacked under `%LOCALAPPDATA%\mongodb` and needs no
admin rights. It listens on localhost only and has no authentication, so use it
for development only. Start it in its own terminal and stop it with Ctrl+C:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev\start_mongodb.ps1
```

Data is kept in `%LOCALAPPDATA%\mongodb\data` and the log in
`%LOCALAPPDATA%\mongodb\log\mongod.log`.

`mongod.exe` needs the Microsoft Visual C++ runtime. If it exits immediately
with code `-1073741515` (DLL not found), do one of the following:
- Run the bundled `vc_redist.x64.exe` from the MongoDB `bin` folder. This needs admin rights.
- Copy Microsoft-signed `msvcp140.dll`, `msvcp140_1.dll`, `vcruntime140.dll` and
  `vcruntime140_1.dll` into that `bin` folder. This is how this PC is set up. MongoDB 8.0 is used because PyMongo
4.10, the driver version jobflow-remote allows, officially supports servers up
to 8.0.

## First run (against MongoDB)

```bash
# 1. Inspect the database: lists existing collections, changes nothing.
.venv-backend/bin/python backend/manage.py setup_indexes --dry-run
# 2. Create the application indexes (idempotent; only app_* collections).
.venv-backend/bin/python backend/manage.py setup_indexes
# 3. Load the default program catalog (idempotent; keeps admin edits unless --update).
#    After upgrading the code, run it with --update to load new programs and properties
#    (this overwrites admin edits to the default entries).
.venv-backend/bin/python backend/manage.py seed_catalog
# 4. Create the first administrator.
.venv-backend/bin/python backend/manage.py create_admin --username admin --full-name "Admin" --company "HPC Center"
```

To reset a user's password (this also signs them out everywhere):

```bash
.venv-backend/bin/python backend/manage.py reset_password --username alice
```

Both commands prompt for the password, or read it from `ADMIN_PASSWORD` when
run non-interactively.

## jobflow-remote (development)

Calculations are submitted through jobflow-remote. On a development PC, create a
local project once, using its own `jobflow_remote_dev` database:

```powershell
.\.venv-backend\Scripts\python.exe scripts\dev\setup_jobflow_remote_dev.py
```

`start_backend.ps1` uses this project automatically. There is no SLURM here, so
submitted calculations stay **queued** unless you run them with the development runner:

```powershell
.\.venv-backend\Scripts\python.exe scripts\dev\dev_runner.py            # run queued jobs until idle
.\.venv-backend\Scripts\python.exe scripts\dev\dev_runner.py --forever  # keep polling
```

It runs jobs one at a time on this PC with jobflow-remote's own Runner steps (the `jf` CLI
does not work on Windows). Only cheap jobs succeed here, for example force-field jobs;
VASP, CP2K, ABINIT and FHI-aims are not installed. It refuses any queue database that
does not end in `_dev`.

On the HPC head node, set `JOBFLOW_REMOTE_PROJECT` and
`JOBFLOW_REMOTE_PROJECTS_FOLDER` to the project the HPC administrator generated
with `jf project generate`. The Runner runs there and submits the jobs to SLURM.
The workflow packages (atomate2, jobflow, jobflow-remote, pymatgen, phonopy)
must have exactly the same versions in the backend and in the HPC workflow environment.

## Run (development)

On Windows, start MongoDB and then the backend with the helper scripts:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev\start_mongodb.ps1         # terminal 1
powershell -ExecutionPolicy Bypass -File scripts\dev\start_backend.ps1 -Init   # terminal 2 (-Init only needed once)
```

`start_backend.ps1` checks that MongoDB is reachable before starting. It accepts
`-Port` (default 8000) and `-BindHost` (default 127.0.0.1). Or run the servers directly:

```bash
.venv-backend/bin/python backend/manage.py runserver 127.0.0.1:8000
.venv-frontend/bin/python -m frontend.app        # http://127.0.0.1:8050
```

The 3D structure viewer on the Submit page is Crystal Toolkit's
`StructureMoleculeComponent`. Crystal Toolkit requires Dash 3, so the frontend
uses Dash 3.x (webapp.md 2.4). The first start takes longer while it is imported.

## Run (production, head node)

`scripts/setup/setup_single_node.sh` and `scripts/setup/setup_cluster.sh` install everything
([docs/setup-single-node.md](docs/setup-single-node.md), [docs/setup-cluster.md](docs/setup-cluster.md)).
All site values live in `site/site.conf`; `scripts/setup/configure.py` generates the jobflow-remote
project, the program environments and the services from it, and `scripts/setup/prepare_data.py` puts the
pseudopotentials and basis sets into `data/` ([docs/programs-and-data.md](docs/programs-and-data.md)).
How the connection works (jobflow-remote project, Runner, SLURM) is in
[docs/hpc-connection.md](docs/hpc-connection.md); the templates are in [deploy/](deploy/README.md). Collect the values listed in
[docs/project overview/deployment-variables.md](docs/project%20overview/deployment-variables.md), then run
`scripts/deploy/check_head_node.py` on the head node until it reports no failures.

If the backend must run on a Windows PC, with only the jobs on the cluster, follow
[docs/windows-backend.md](docs/windows-backend.md) instead. The Files tab and cluster monitoring
are not available in that setup.

Run both services from the project root, behind the site-approved HTTPS reverse
proxy. Set `APP_ENV=production` and provide the required secrets.

```bash
.venv-backend/bin/gunicorn -c deploy/gunicorn/backend.conf.py backend.config.wsgi:application
.venv-frontend/bin/gunicorn -c deploy/gunicorn/frontend.conf.py frontend.wsgi:application
```

The setup scripts install these as systemd user services. Worker counts and threads are sized from the
machine; see [docs/developer/production-operations.md](docs/developer/production-operations.md).

Production refuses to start unless:
- `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY` and `MONGODB_URI` are set
- `JWT_SIGNING_KEY` is at least 32 bytes and different from `DJANGO_SECRET_KEY`
- `FRONTEND_SECRET_KEY` is set
- `DJANGO_DEBUG` and `FRONTEND_DEBUG` are off

Neither service starts background workers. All work happens inside requests
(webapp.md 2.3).

## Tests

```bash
.venv-backend/bin/python -m pytest tests/backend     # MongoDB replaced by mongomock
.venv-frontend/bin/python -m pytest tests/frontend   # backend replaced by a fake HTTP layer
# Optional: also run against a real MongoDB (uses and drops a throwaway mp_test_* database)
MONGODB_TEST_URI=mongodb://127.0.0.1:27017 .venv-backend/bin/python -m pytest tests/backend/test_real_mongodb.py
# Optional: round trip against the dev jobflow-remote project (creates and deletes its own flows)
JOBFLOW_REMOTE_TEST_PROJECT=mp_dev JFREMOTE_PROJECTS_FOLDER=<folder> .venv-backend/bin/python -m pytest tests/backend/test_real_jobflow_remote.py
```
