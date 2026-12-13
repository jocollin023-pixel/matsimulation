# Connecting the platform to the HPC cluster

This guide connects the Materials Modeling Platform to a SLURM cluster, so that submitted
calculations actually run. It is written for whoever deploys the platform on the cluster,
usually together with the HPC administrator.

**Start by collecting the values in [deployment-variables.md](project%20overview/deployment-variables.md).** The
configuration files are ready as templates in [deploy/](../deploy/README.md). After
each step, run the check script, which reports what is still missing:

```bash
.venv-backend/bin/python scripts/deploy/check_head_node.py --partition <partition> --account <account>
```

If the backend cannot run on the head node and runs on a Windows PC instead, follow
[windows-backend.md](windows-backend.md).

On a development PC the platform uses the local `mp_dev` jobflow-remote project, where
nothing is executed (or only cheap jobs through `scripts/dev/dev_runner.py`). Everything below
replaces that with the real cluster.

---

## 1. How the connection works

```
 Users ──HTTPS──► Dash frontend ──REST──► Django backend  (on the HPC head/login node)
                                             │  │  │
             submit flows, read job states ──┘  │  └── read-only: squeue, sinfo, sacct, sreport
                                                │
                         reads job files ───────┘ (workers' work_dir on the shared file system)

 jobflow-remote Runner (head node, service account) ──sbatch──► SLURM ──► compute nodes
         │                                                         runs atomate2 jobs:
         └── MongoDB: queue database + jobstore                     VASP, CP2K, ABINIT, FHI-aims,
                                                                    ML force fields
```

- **The backend never calls `sbatch`.** It only adds flows to the jobflow-remote queue
  (`backend/integrations/jobflow_remote/gateway.py`). It also reads job states and outputs.
- **The jobflow-remote Runner sends jobs to SLURM.** This is the only long-running process. It
  runs on the head node under a service account.
- **SLURM monitoring is read-only.** The backend runs `squeue`, `sinfo`, `sacct` and `sreport`
  locally (`backend/integrations/slurm_monitoring/`). It never runs `scancel` or `sbatch`.
  Cancelling goes through jobflow-remote.
- **The backend reads job files directly from disk.** The Files and Results tabs need this.

**Requirements this places on the backend:**
- The backend must run on a machine where the SLURM client commands work. This is normally the
  head or login node.
- That machine must see the workers' `work_dir` on a shared file system.
- The backend must run as the same service account as the Runner, or as one that can read the
  Runner's files.
- The frontend can run on a separate web server. It only needs to reach the backend API.

---

## 2. Prerequisites

| What | Notes |
|---|---|
| Service account, e.g. `mpplatform` | Unprivileged Unix user that is allowed to submit SLURM jobs. Every platform job runs as this user. |
| SLURM partition(s) and account | Ask the HPC administrator which partition, account and QoS to use. |
| Shared work directory | e.g. `/scratch/mpplatform/jobs`, visible from the head node and the compute nodes. |
| MongoDB | Reachable from the head node, with authentication. Compute nodes do **not** need MongoDB access. |
| Licensed programs | VASP (license plus POTCARs), CP2K, ABINIT, FHI-aims (license plus species defaults): only the ones you offer. |
| Python 3.12 | On the head node. The compute nodes need it too, through the worker environment. |

---

## 3. MongoDB

The platform uses three groups of data. They may live in one MongoDB deployment.

| Data | Configured in | Example database |
|---|---|---|
| Platform data (`app_*` collections) | `.env`: `MONGODB_URI`, `MONGODB_APP_DB` | `materials_platform` |
| jobflow-remote queue (jobs, flows) | project file: `queue.store` | `jobflow_remote` |
| Job outputs (jobstore, plus GridFS for large data) | project file: `jobstore` | `jobflow_remote` |

- Create a MongoDB user with read and write access to these databases.
- Use TLS if MongoDB is on another host. Set `MONGODB_TLS_CA_FILE` for the platform, and the
  matching options in the project file.
- Never point a production project at a database ending in `_dev`. The development tools only
  accept `_dev` databases and refuse anything else.

---

## 4. Python environments

Two environments are needed on the cluster, both owned by the service account.

**Backend environment (head node).** This is the Django API.

```bash
cd /opt/mpplatform/app                      # the project checkout
python3.12 -m venv .venv-backend
.venv-backend/bin/pip install -r requirements/backend.lock
.venv-backend/bin/pip install "gunicorn>=23"   # the lock was generated on Windows, so it has no gunicorn
```

**Worker environment (shared file system, used by the compute nodes).** This runs the atomate2
jobs. It must contain the same versions of `atomate2`, `jobflow`, `jobflow-remote`, `pymatgen`
and `phonopy` as the backend, because the backend serializes the flows that the workers load.
The simplest way is to use the same lock file:

```bash
python3.12 -m venv /opt/mpplatform/worker-env
/opt/mpplatform/worker-env/bin/pip install -r requirements/backend.lock
# Only if you offer ML force fields (MACE-MP-0, CHGNet, M3GNet):
/opt/mpplatform/worker-env/bin/pip install mace-torch chgnet matgl
```

When you upgrade atomate2 or jobflow-remote, upgrade both environments together. Do this while
no calculations are running.

---

## 5. Program setup on the cluster

atomate2 finds the programs through its settings. Two files and the project file are involved:
- **Run commands:** the project file, per program (`exec_config.<program>.export.ATOMATE2_*_CMD`,
  section 6), next to the modules they need. Environment variables override `~/.atomate2.yaml`.
- **Other atomate2 settings** (error handling, output storage, compression):
  [deploy/atomate2.yaml](../deploy/atomate2.yaml), installed as `~/.atomate2.yaml`.
- **Data directories:** [deploy/pmgrc.yaml](../deploy/pmgrc.yaml), installed as
  `~/.config/.pmgrc.yaml` (pymatgen).

The jobs read both files on the compute nodes. If the service account's home directory is not
mounted there, put the files on the shared file system. Then set `ATOMATE2_CONFIG_FILE` and
`PMG_CONFIG_FILE` in the workers' `pre_run` (the template has the lines, commented out).

| Program | Command setting (atomate2) | Data the program needs |
|---|---|---|
| VASP | `ATOMATE2_VASP_CMD`, e.g. `srun vasp_std` (plus `_GAMMA_CMD` / `_NCL_CMD`) | `PMG_VASP_PSP_DIR`: the POTCAR library in pymatgen's layout. atomate2's input sets use the **PBE_54** set, so it must contain `POT_GGA_PAW_PBE_54/` (`pmg config -p <folder with potpaw_PBE.54> <target dir>`) |
| CP2K | `ATOMATE2_CP2K_CMD`, e.g. `srun cp2k.psmp` | `PMG_CP2K_DATA_DIR`: basis sets and pseudopotentials (`pmg config --cp2k <CP2K data> <target dir>`) |
| ABINIT | `ATOMATE2_ABINIT_CMD` (`abinit`), `ATOMATE2_ABINIT_MPIRUN_CMD` (`srun`) | Pseudopotential tables configured for abipy |
| FHI-aims | `ATOMATE2_AIMS_CMD`, e.g. `srun aims.x > aims.out`. atomate2 runs it through bash and parses `aims.out`, so keep the redirect | `AIMS_SPECIES_DIR` (species_defaults) |
| ML force fields | none (Python) | Model weights are downloaded on first use. If the compute nodes have no internet, run each model once on the head node to fill the cache. |

POTCAR files are never shown or downloadable in the platform (`RESULTS_FILE_DENY_PATTERNS`).

**Check each code by hand first.** Before connecting the platform, run one small calculation
per code by hand in an `sbatch` script. This catches module and license problems early.

---

## 6. The jobflow-remote project

The project file describes the workers, the execution settings and the databases. The
template is [deploy/jfremote/mp_prod.yaml](../deploy/jfremote/mp_prod.yaml). Install it as the
service account and replace the values marked `CHANGE`:

```bash
mkdir -p ~/.jfremote
cp /opt/mpplatform/app/deploy/jfremote/mp_prod.yaml ~/.jfremote/mp_prod.yaml
chmod 600 ~/.jfremote/mp_prod.yaml      # contains the MongoDB password
```

What it contains:

| Part | Contents |
|---|---|
| `workers` | `vasp_single` and `vasp_multi` (names must match `JOBFLOW_REMOTE_WORKER_*` in `.env`): `type: local`, `scheduler_type: slurm`, a `work_dir` on the shared file system, `pre_run` activating the worker environment, `max_jobs` |
| `exec_config` | `vasp`, `cp2k`, `abinit`, `aims`, `forcefields`, `qe`, `lammps`: modules to load and the `ATOMATE2_*_CMD` run commands. Delete the programs you don't offer |
| `queue.store` | MongoDB connection for the queue database (credentials written once, reused by the jobstore) |
| `jobstore` | `outputs` collection, plus GridFS `outputs_blobs` as the `data` store for large results |

Instead of the template you can start from `jf project generate mp_prod` and copy the parts in.
The file name must equal `name:` and `JOBFLOW_REMOTE_PROJECT`.

Check the file, then initialize the queue database. Initialize **only once**, on an empty
database, because `reset` deletes queued jobs.

```bash
export JFREMOTE_PROJECT=mp_prod
jf project check --errors
jf admin reset            # first time only
```

### What the platform requests from SLURM

For each job the platform sets nodes, tasks per node and the time limit, using the
`CLUSTER_*` settings and the admin Policies page. These become `--nodes`, `--ntasks-per-node`
and `--time`.

**Partition, account and QoS are not set per job.** Because the job's own resources replace
the worker's `resources:` block, a partition written there is ignored. Set them as SLURM's
input environment variables in the Runner's environment instead. `sbatch` reads them as
defaults:

```bash
export SBATCH_PARTITION=materials
export SBATCH_ACCOUNT=mpplatform
export SBATCH_QOS=normal        # if your site uses QoS
```

Put these lines in the service account's `~/.bashrc` (or the Runner's service unit, see
section 7) so that every Runner start has them. Check with a test job (section 10) that
`squeue` shows the right partition.

---

## 7. Starting the Runner

The Runner submits ready jobs to SLURM, watches them and stores their outputs. Its environment
comes from [deploy/runner.env](../deploy/runner.env) (project name, `SBATCH_*`, worker
environment on `PATH`); source it from the service account's `~/.bashrc`. Start the Runner as the
service account:

```bash
export JFREMOTE_PROJECT=mp_prod
export SBATCH_PARTITION=materials SBATCH_ACCOUNT=mpplatform
jf runner start
jf runner status          # should say "running"
```

- The Runner must keep running. If it is down, calculations stay "queued" in the platform.
  Nothing is lost: they continue when it starts again.
- Restart it after a reboot, for example with a `@reboot` crontab entry or a systemd user
  service that runs `jf runner start`.
- Logs are in `<base_dir>/logs/`.
- Do **not** use `scripts/dev/dev_runner.py` on the cluster. It is a development tool and
  refuses databases that don't end in `_dev`.

---

## 8. Backend configuration

Create `/opt/mpplatform/app/.env` from `.env.example`. These are the settings that matter for
the HPC connection:

```ini
APP_ENV=production

# MongoDB (platform data)
MONGODB_URI=mongodb://mpplatform:<password>@mongo.cluster.local:27017/?authSource=admin
MONGODB_APP_DB=materials_platform

# jobflow-remote
JOBFLOW_REMOTE_PROJECT=mp_prod
JOBFLOW_REMOTE_PROJECTS_FOLDER=/home/mpplatform/.jfremote
JOBFLOW_REMOTE_WORKER_SINGLE=vasp_single
JOBFLOW_REMOTE_WORKER_MULTI=vasp_multi
# Keep unvalidated properties out of production (both default to false there).
# ALLOW_UNVALIDATED_SUBMISSION=false
# CATALOG_INCLUDE_UNVALIDATED=false

# Must describe the partition the platform uses (used for estimates and job sizes)
CLUSTER_CORES_PER_NODE=16
CLUSTER_MAX_NODES=8
CLUSTER_MAX_CONCURRENT_JOBS=50
CLUSTER_MAX_WALLTIME_HOURS=48
CLUSTER_SINGLE_NODE_WALLTIME_HOURS=24

# Read-only SLURM monitoring
SLURM_MONITORING_ENABLED=true
SLURM_BIN_DIR=/usr/bin            # where squeue/sinfo/sacct/sreport live (`which squeue`)

# Job files. Empty = the workers' work_dir from the project file.
# RESULTS_FILE_ROOTS=/scratch/mpplatform/jobs
```

**Notes:**
- `CLUSTER_CORES_PER_NODE` becomes `--ntasks-per-node` for DFT jobs, so it must match the
  partition's nodes.
- The walltime and node limits can be changed later on the admin Policies page. Keep them
  within the partition's limits, because SLURM rejects jobs that exceed them.
- Also set the production secrets: `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY`,
  `DJANGO_ALLOWED_HOSTS`, plus the TLS and proxy settings. See `.env.example`.
- If the frontend calls the backend directly on the same host (`BACKEND_API_URL=http://127.0.0.1:8000/api/v1`),
  set `SECURE_SSL_REDIRECT=false` and add `127.0.0.1` to `DJANGO_ALLOWED_HOSTS`. Otherwise production redirects
  every API call to `https://127.0.0.1:8000`, which fails. The complete Ubuntu installation, with nginx, is in
  [ubuntu-setup.md](ubuntu-setup.md).

Then prepare the database and start the API:

```bash
cd /opt/mpplatform/app
.venv-backend/bin/python backend/manage.py check --deploy
.venv-backend/bin/python backend/manage.py setup_indexes
.venv-backend/bin/python backend/manage.py seed_catalog
.venv-backend/bin/python backend/manage.py create_admin --username admin --full-name "Site Admin"
.venv-backend/bin/gunicorn backend.config.wsgi:application -b 127.0.0.1:8000 -w 4 --timeout 180
```

The longer timeout gives the first opening of a large result time to load from the jobstore.
The frontend waits up to 120 s for results.

Put gunicorn behind the site's reverse proxy (HTTPS). Point the frontend's `BACKEND_API_URL`
at the backend.

---

## 9. Catalog settings in the admin pages

Log in as the administrator and open **Admin > Catalog**:

1. For each program, set **jobflow-remote exec_config** to the name from the project file
   (`vasp`, `cp2k`, `abinit`, `aims`, `forcefields`, `qe`, `lammps`), then click **Save program**.
2. Disable the programs that are not installed (the **Enabled** switch).
3. Check **Credits per core-hour** and the **estimation coefficients** against the real cluster
   once you have run some calculations.
4. All properties start as **testing**. Users in production see a property only after you set
   it to **validated** (section 10).

---

## 10. Testing the connection

First run `scripts/deploy/check_head_node.py` until it reports no FAIL items. It covers
configuration only. The steps below then check the whole chain with real jobs. Work through
them in order.

| # | Check | Expected |
|---|---|---|
| 1 | `curl http://127.0.0.1:8000/api/v1/health/` on the head node | `{"status":"ok","mongodb":"ok"}` |
| 2 | **Admin > Cluster > Health** | SLURM version shown, commands available, accounting status shown |
| 3 | **Admin > Cluster > Nodes / Queue** | Your partition's nodes and the current queue |
| 4 | `jf runner status` | running |
| 5 | Submit a cheap test: upload a small structure (e.g. Si), choose **ML force fields > Static** (set it to validated first, or test with a staging instance where `ALLOW_UNVALIDATED_SUBMISSION=true`) | Status goes queued → running → completed |
| 6 | `jf job list` and `squeue -u mpplatform` while it runs | The jobs appear, in the right partition |
| 7 | Calculation page: **Results** and **Files** tabs | Energy and structure shown, files listed and downloadable |
| 8 | Repeat step 5 with each DFT code using the **Fast** profile, then each property | Each completes, and the results look physically sensible |

Mark each property **validated** in Admin > Catalog only after it has passed step 8 on this
cluster (webapp.md 5.3).

The optional test `tests/backend/test_real_jobflow_remote.py` submits and deletes flows in a
real project, but it only accepts development projects (`_dev` databases). Run it against a
staging project, not production.

---

## 11. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Calculations stay **queued** | The Runner is not running (`jf runner status`), or the worker name in `.env` doesn't match the project file. |
| Calculations go to **recovery required** right after submit | The backend cannot read the project file or reach the queue database. Check `JOBFLOW_REMOTE_*`, file permissions and MongoDB credentials. Run `jf project check --errors` as the backend's user. |
| Jobs fail at once with "jf: command not found" | The worker's `pre_run` does not activate the worker environment on the compute node. |
| Jobs rejected by SLURM (invalid partition or account, time limit) | Set `SBATCH_PARTITION` / `SBATCH_ACCOUNT` for the Runner (section 6). Lower the walltime and node limits on the Policies page. |
| Program not found, or license errors in the job's `queue.err` | Wrong `modules` or command in the program's `exec_config`, or the exec_config name isn't set in Admin > Catalog. |
| VASP fails with a POTCAR error | `PMG_VASP_PSP_DIR` missing, or the library is not in pymatgen's layout. The library must contain `POT_GGA_PAW_PBE_54/`. |
| FHI-aims jobs fail while parsing the output | `ATOMATE2_AIMS_CMD` lacks the `> aims.out` redirect. |
| Every job fails at once with a settings validation error | `~/.atomate2.yaml` has an unknown key or a bad value. The check script names it. |
| Cluster pages show "unavailable" | SLURM commands are not on this host or not in `SLURM_BIN_DIR`, or they time out (`SLURM_COMMAND_TIMEOUT_SECONDS`). |
| Accounting / utilization empty | `sacct` / `sreport` need SLURM accounting (slurmdbd) enabled for your account. |
| Files tab empty | The backend cannot read the workers' `work_dir` (permissions, or not mounted on this host), or `RESULTS_FILE_ROOTS` doesn't include it. |
| Results tab error after completion | The backend cannot reach the jobstore database configured in the project file. |

---

## 12. Security checklist

- Run the backend and the Runner as the unprivileged service account. Never run them as root
  or as a personal account.
- `chmod 600` on `.env` and on the project file, because both contain secrets.
- Expose only the reverse proxy (HTTPS). The backend (port 8000) and MongoDB must not be
  reachable from outside.
- SLURM access from the platform is read-only by design. All job control goes through
  jobflow-remote.
- Check the result file restrictions (`RESULTS_FILE_ROOTS`, `RESULTS_FILE_DENY_PATTERNS`) when
  you change directories.
