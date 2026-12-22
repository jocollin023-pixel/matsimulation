# Connecting the platform to the HPC cluster

This guide connects the Materials Modeling Platform to a SLURM cluster, so that submitted
calculations actually run. It is written for whoever deploys the platform on the cluster,
usually together with the HPC administrator.

**Start by collecting the values in [deployment-variables.md](project%20overview/deployment-variables.md).**
The setup scripts do most of what follows: [setup-single-node.md](setup-single-node.md) for one
machine, [setup-cluster.md](setup-cluster.md) for a head node with compute nodes. This guide explains
the connection and is the reference when the cluster is run by someone else. After each step, run
the check script, which reports what is still missing:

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

All site-specific settings live in one file, `site/site.conf`. `scripts/setup/configure.py`
generates everything else from it, so nothing is edited by hand in `~/.jfremote`,
`~/.atomate2.yaml` or `~/.config/.pmgrc.yaml`. The reference is
[programs-and-data.md](programs-and-data.md); the installation scripts are described in
[setup-single-node.md](setup-single-node.md) and [setup-cluster.md](setup-cluster.md).

```bash
cd /opt/mpplatform/app                       # as the service account
mkdir -p site && cp deploy/site.conf.example site/site.conf     # the setup scripts write it for you
nano site/site.conf                          # paths, partition, cores, <ID>_BIN / _MODULES / _SETUP
python3 scripts/setup/configure.py           # renders site/generated/, updates .env
python3 scripts/setup/prepare_data.py --all  # pseudopotentials, basis sets into data/
```

| Program | `site.conf` | Command (generated `programs/<id>.sh`) | Data (`prepare_data.py`) |
|---|---|---|---|
| VASP | `VASP_BIN`, `VASP_MODULES` | `ATOMATE2_VASP_CMD="$MPP_MPI vasp_std"` (+ gam, ncl) | `--vasp-potcars <potpaw_PBE.54>` (licensed; never downloaded) |
| Quantum ESPRESSO | `QE_BIN` (pw.x and friends) | `QE_BIN_DIR`, `QE_MPI_COMMAND` | `--qe` (SSSP 1.3.0), `--qe-extra` (PseudoDojo UPF) |
| CP2K | `CP2K_BIN`, `CP2K_SETUP` | `ATOMATE2_CP2K_CMD="$MPP_MPI cp2k.psmp"` | `--cp2k` (converted for pymatgen) |
| ABINIT | `ABINIT_BIN` | `ATOMATE2_ABINIT_CMD`, `ATOMATE2_ABINIT_MPIRUN_CMD` | `--abinit` (PseudoDojo tables) |
| FHI-aims | `AIMS_BIN` | `ATOMATE2_AIMS_CMD="$MPP_MPI aims.x > aims.out"` | species_defaults in `data/aims/species_defaults` |
| LAMMPS | `LAMMPS_BIN` | `ATOMATE2_LAMMPS_CMD`, `ATOMATE2_LAMMPS_MPICMD` | `--lammps-potentials <src>/potentials` |
| ML force fields | `FORCEFIELD_THREADS`; `--ml` when building the worker env | none (Python) | model weights are downloaded on first use; without internet on the compute nodes, run each model once on the head node |

`$MPP_MPI` is `MPI_LAUNCHER` of `site.conf` (`mpirun` or `srun`). The generated `mpp-env.sh`
exports the data paths (`PMG_CONFIG_FILE`, `ABIPY_PSREPOS_ROOT`, `QE_PSEUDO_DIR`, ...) and unsets
`CP2K_DATA_DIR`, which pymatgen would otherwise prefer over the converted data.

POTCAR files are never shown or downloadable in the platform (`RESULTS_FILE_DENY_PATTERNS`).

**Check each code by hand first.** Before connecting the platform, run one small calculation
per code by hand in an `sbatch` script. This catches module and license problems early.

---

## 6. The jobflow-remote project

The template [deploy/jfremote/mp_prod.yaml](../deploy/jfremote/mp_prod.yaml) is the same for
every site. `configure.py` fills its `@KEY@` placeholders and writes
`site/generated/jfremote/mp_prod.yaml` (mode 600, it contains the MongoDB password).
`JOBFLOW_REMOTE_PROJECTS_FOLDER` in `.env` points there.

| Part | Contents |
|---|---|
| `workers` | `vasp_single` and `vasp_multi` (= `JOBFLOW_REMOTE_WORKER_*` in `.env`): `type: local`, `scheduler_type: slurm`, `work_dir` = `MPP_JOBS/single` or `/multi`, `max_jobs`, and `pre_run: source "<MPP_ETC>/mpp-env.sh"` (worker environment, checkout on `PYTHONPATH`, data paths) |
| `exec_config` | one per program (`vasp`, `qe`, `cp2k`, `abinit`, `aims`, `lammps`, `forcefields`), each only `pre_run: source "$MPP_ETC/programs/<id>.sh"`. A program that is not installed makes its jobs fail at once with `mpp: <program> is not installed on this site` |
| `queue.store` | MongoDB connection for the queue database |
| `jobstore` | `outputs` collection, plus GridFS `outputs_blobs` as the `data` store for large results |

The backend uses the exec_config named after the program unless the administrator enters another
name. Check the project, then initialize the queue database. Initialize **only once**, on an
empty database, because `reset` deletes queued jobs (the setup scripts do this only when the
database is empty):

```bash
source site/generated/runner.env
jf project check --errors
jf admin reset            # first time only
```

### What the platform requests from SLURM

For each job the platform sets nodes, tasks per node and the time limit, using the
`CLUSTER_*` settings (from `site.conf`) and the admin Policies page. These become `--nodes`,
`--ntasks-per-node` and `--time`.

**Partition, account and QoS are not set per job.** Because the job's own resources replace
the worker's `resources:` block, a partition written there is ignored. They are set as SLURM's
input environment variables (`SBATCH_PARTITION`, `SBATCH_ACCOUNT`, `SBATCH_QOS`) in
`site/generated/runner.env`, from `SLURM_PARTITION`, `SLURM_ACCOUNT` and `SLURM_QOS` of
`site.conf`. Check with a test job (section 10) that `squeue` shows the right partition.

---

## 7. Starting the Runner

The Runner submits ready jobs to SLURM, watches them and stores their outputs. Its whole
environment is `site/generated/runner.env` (project, `SBATCH_*`, worker environment). The
`mpplatform-runner` user service (generated in `site/generated/systemd/`) sources it:

```bash
systemctl --user restart mpplatform-runner
source site/generated/runner.env && jf runner status     # should say "running"
```

- The Runner must keep running. If it is down, calculations stay "queued" in the platform.
  Nothing is lost: they continue when it starts again.
- With linger enabled (the setup scripts do it), the service starts at boot.
- Restart it after changing `site.conf` and running `configure.py`.
- Logs: `journalctl --user -u mpplatform-runner` and `MPP_VAR/jfremote/mp_prod/logs/`.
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
JOBFLOW_REMOTE_PROJECTS_FOLDER=/opt/mpplatform/app/site/generated/jfremote   # written by configure.py
JOBFLOW_REMOTE_WORKER_SINGLE=vasp_single
JOBFLOW_REMOTE_WORKER_MULTI=vasp_multi
# Keep unvalidated properties out of production (both default to false there).
# ALLOW_UNVALIDATED_SUBMISSION=false
# CATALOG_INCLUDE_UNVALIDATED=false

# Must describe the partition the platform uses (configure.py writes these from site.conf)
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
.venv-backend/bin/gunicorn -c deploy/gunicorn/backend.conf.py backend.config.wsgi:application   # systemd: mpplatform-backend
```

The longer timeout gives the first opening of a large result time to load from the jobstore.
The frontend waits up to 120 s for results.

Put gunicorn behind the site's reverse proxy (HTTPS). Point the frontend's `BACKEND_API_URL`
at the backend.

---

## 9. Catalog settings in the admin pages

Log in as the administrator and open **Admin > Catalog**:

1. Leave **jobflow-remote exec_config** empty: the platform uses the program id (`vasp`, `cp2k`,
   `abinit`, `aims`, `forcefields`, `qe`, `lammps`), which is the exec_config's name in the
   generated project file. Enter a name only for a non-standard exec_config you added.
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
| Jobs fail at once with "jf: command not found" or `mpp: worker environment ... is missing` | The worker environment is not visible on the compute node (`MPP_WORKER_ENV` must be on the shared file system). |
| Jobs fail at once with `mpp: <program> is not installed on this site` | `<ID>_BIN` is empty in `site.conf`: set it and run `configure.py`, or disable the program. |
| Jobs rejected by SLURM (invalid partition or account, time limit) | Set `SLURM_PARTITION` / `SLURM_ACCOUNT` in `site.conf`, run `configure.py`, restart the Runner (section 6). Lower the walltime and node limits on the Policies page. |
| Program not found, or license errors in the job's `queue.err` | Wrong `<ID>_BIN`, `<ID>_MODULES` or `<ID>_SETUP` in `site.conf`. Test with `bash -c 'source site/generated/mpp-env.sh && source site/generated/programs/<id>.sh && which <exe>'` on a compute node. |
| VASP fails with a POTCAR error | The POTCARs are not prepared: `prepare_data.py --vasp-potcars <potpaw_PBE.54>` (creates `data/vasp/potcars/POT_GGA_PAW_PBE_54/`). |
| Every job fails at once with a settings validation error | `deploy/atomate2.yaml` (copied to `site/generated/atomate2.yaml`) has an unknown key or a bad value. The check script names it. |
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
