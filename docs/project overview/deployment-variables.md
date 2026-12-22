# Deployment worksheet: values to collect for the head node

Fill in the **Your value** column before you deploy. Most values come from the HPC administrator
or the MongoDB administrator. Each row says where the value goes:
- `site/site.conf`, the one site file (template [deploy/site.conf.example](../../deploy/site.conf.example));
  `scripts/setup/configure.py` generates the jobflow-remote project file, the Runner's environment,
  the program environments and `pmgrc.yaml` from it, and writes the deployment keys of `.env`
- `.env` in the project root, for secrets and web settings
- the admin pages, after the first start

The setup scripts ([setup-single-node.md](../setup-single-node.md), [setup-cluster.md](../setup-cluster.md))
detect and write most `site.conf` values themselves. The keys are described in
[programs-and-data.md](../programs-and-data.md).

The connection is explained in [hpc-connection.md](../hpc-connection.md). When everything is filled in,
run `configure.py` and the check script:

```bash
.venv-backend/bin/python scripts/deploy/check_head_node.py --partition <partition> --account <account>
```

---

## 1. From the HPC administrator

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| H1 | Head node host name | `hpc-login01` | (where you install) | |
| H2 | Service account (Unix user that submits all jobs) | `mpplatform` | owner of everything below | |
| H3 | Installation directory | `/opt/mpplatform/app` | `site.conf`: `MPP_APP` (also put on the jobs' `PYTHONPATH` by `mpp-env.sh`) | |
| H4 | Shared work directory, visible from compute nodes | `/scratch/mpplatform/jobs` | `site.conf`: `MPP_JOBS` | |
| H5 | SLURM partition | `materials` | `site.conf`: `SLURM_PARTITION` (→ `SBATCH_PARTITION` in `runner.env`) | |
| H6 | SLURM account (if required) | `mpplatform` | `site.conf`: `SLURM_ACCOUNT` | |
| H7 | SLURM QoS (if required) | `normal` | `site.conf`: `SLURM_QOS` | |
| H8 | Cores per node in that partition | `16` | `site.conf`: `CORES_PER_NODE` (→ `.env` `CLUSTER_CORES_PER_NODE`) | |
| H9 | Maximum nodes per job the platform may use | `8` | `site.conf`: `MAX_NODES` | |
| H10 | Partition time limit (hours) | `48` | `site.conf`: `MAX_WALLTIME_HOURS` (≤ limit) | |
| H11 | Walltime for single-node jobs (hours) | `24` | `site.conf`: `SINGLE_NODE_WALLTIME_HOURS` | |
| H12 | Jobs the platform may run at the same time | `50` | `site.conf`: `MAX_JOBS_SINGLE`, `MAX_JOBS_MULTI` (project file `max_jobs`; their sum → `.env` `CLUSTER_MAX_CONCURRENT_JOBS`) | |
| H13 | Directory of the SLURM commands (`which squeue`) | `/usr/bin` | `.env`: `SLURM_BIN_DIR` | |
| H14 | Is SLURM accounting (slurmdbd) enabled? | yes | needed for usage and utilization pages | |

### Programs (only those you offer)

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| P1 | VASP build directory, modules to load | `/shared/sw/vasp.6.4.3/bin`, `intel/2023.2` | `site.conf`: `VASP_BIN`, `VASP_MODULES` (`VASP_SETUP` for a file to source) | |
| P2 | MPI launcher inside a job | `mpirun` or `srun` | `site.conf`: `MPI_LAUNCHER` (the commands become e.g. `mpirun vasp_std`; no quoting needed) | |
| P2b | VASP executables | `vasp_std`, `vasp_gam`, `vasp_ncl` | expected in `VASP_BIN` | |
| P3 | Your licensed VASP POTCARs, **PBE_54** set (`potpaw_PBE.54`) | `~/potpaw_PBE.54.tgz` | `prepare_data.py --vasp-potcars` (→ `data/vasp/potcars`) | |
| P4 | CP2K build directory, setup file, modules | `/shared/sw/cp2k-2024.1/exe/local` | `site.conf`: `CP2K_BIN`, `CP2K_EXE`, `CP2K_SETUP`, `CP2K_MODULES` | |
| P5 | CP2K data directory (basis sets, potentials) | `<cp2k source>/data` | `prepare_data.py --cp2k --cp2k-source` (else downloaded) | |
| P6 | ABINIT build directory, modules | `/shared/sw/abinit-10.0.9/install/bin` | `site.conf`: `ABINIT_BIN`, `ABINIT_MODULES` | |
| P7 | ABINIT pseudopotential tables | PseudoDojo | `prepare_data.py --abinit` (→ `data/abinit/pseudos`) | |
| P8 | FHI-aims build directory and executable | `/shared/sw/aims/bin`, `aims.x` | `site.conf`: `AIMS_BIN`, `AIMS_EXE` (the command writes `aims.out` automatically) | |
| P9 | FHI-aims species_defaults directory | from the FHI-aims distribution | copy to `data/aims/species_defaults` | |
| P10 | Do compute nodes have internet access? (ML force-field model download) | no | if not, pre-download the models on the head node | |
| P11 | QE build directory (the build QEpy was compiled from), modules | `/shared/sw/qe-7.2/bin` | `site.conf`: `QE_BIN`, `QE_MODULES`; QEpy in the worker env | |
| P12 | QE pseudopotentials | SSSP 1.3.0 | `prepare_data.py --qe` (→ `data/qe/SSSP_*`) | |
| P13 | LAMMPS build directory, executable, modules | `/shared/sw/lammps/build`, `lmp` | `site.conf`: `LAMMPS_BIN`, `LAMMPS_EXE`, `LAMMPS_MODULES` | |
| P14 | LAMMPS potential files (the `potentials/` directory of the source) | `/shared/sw/lammps/potentials` | `prepare_data.py --lammps-potentials` (→ `data/lammps/potentials`) | |

---

## 2. From the MongoDB administrator

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| M1 | MongoDB host and port | `mongo.cluster.local:27017` | `site.conf`: `MONGO_HOST`, `MONGO_PORT`; `.env`: `MONGODB_URI` | |
| M2 | User name | `mpplatform` | `site.conf`: `MONGO_USER`; `.env`: `MONGODB_URI` | |
| M3 | Password | (secret) | `.env`: `MONGODB_URI` only (configure.py copies it into the generated project file, mode 600); never commit | |
| M4 | Authentication database | `admin` | `site.conf`: `MONGO_AUTH_SOURCE`; `MONGODB_URI` `?authSource=` | |
| M5 | TLS CA file (if TLS) | `/etc/pki/mongo-ca.pem` | `.env`: `MONGODB_TLS_CA_FILE`; for the project file add the TLS options to the stores in `deploy/jfremote/mp_prod.yaml` (not generated) | |
| M6 | Platform database name | `materials_platform` | `site.conf`: `MONGO_APP_DB` (→ `.env` `MONGODB_APP_DB`) | |
| M7 | jobflow-remote database name (queue + outputs) | `jobflow_remote` | `site.conf`: `MONGO_QUEUE_DB` | |

The databases must not end in `_dev`. That suffix is reserved for development.

---

## 3. Web access (from the HPC or network administrator)

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| W1 | Public URL of the platform | `https://materials.example.org` | `.env`: `FRONTEND_ALLOWED_ORIGINS` | |
| W2 | Host name(s) the proxy forwards to the backend | `materials.example.org` | `.env`: `DJANGO_ALLOWED_HOSTS` | |
| W3 | Where the frontend runs, and the backend URL it uses | same node, `http://127.0.0.1:8000/api/v1` | `.env`: `BACKEND_API_URL` | |
| W4 | Number of reverse proxies in front | `1` | `.env`: `API_NUM_PROXIES` | |
| W5 | Is registration open, or do admins create accounts? | open | `.env`: `REGISTRATION_OPEN` | |

### External materials database (optional, next.md C4)

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| D1 | Base URL of the materials database API (empty = import by ID off) | `https://materials-db.example.org` | `.env`: `MATERIALS_DB_URL` | |
| D2 | API key the database issued to this platform | (secret) | `.env`: `MATERIALS_DB_API_KEY`; never commit | |
| D3 | Request timeout in seconds | `10` | `.env`: `MATERIALS_DB_TIMEOUT` | |
| D4 | Verify the database's TLS certificate | `true` | `.env`: `MATERIALS_DB_VERIFY_TLS` | |
| D5 | Most structures one import (or batch) may take | `100` | `.env`: `MATERIALS_DB_MAX_IMPORT` | |

---

## 4. Values you generate yourself

| # | Value | How | Goes to |
|---|---|---|---|
| S1 | Django secret key | `python -c "import secrets; print(secrets.token_urlsafe(50))"` | `.env`: `DJANGO_SECRET_KEY` |
| S2 | JWT signing key (different from S1) | same command again | `.env`: `JWT_SIGNING_KEY` |
| S3 | Frontend secret key (different from S1 and S2) | same command again | `.env`: `FRONTEND_SECRET_KEY` |
| S4 | jobflow-remote project name | e.g. `mp_prod` | `.env`: `JOBFLOW_REMOTE_PROJECT`; project file `name` and file name |
| S5 | Project folder | `<MPP_ETC>/jfremote` (generated) | `.env`: `JOBFLOW_REMOTE_PROJECTS_FOLDER` (configure.py writes it) |
| S6 | Worker names | `vasp_single`, `vasp_multi` (defaults) | `.env`: `JOBFLOW_REMOTE_WORKER_SINGLE` / `_MULTI`; project file `workers` |
| S7 | Worker environment path | e.g. `/opt/mpplatform/worker-env` | `site.conf`: `MPP_WORKER_ENV` (activated by `mpp-env.sh` in the workers' `pre_run`) |
| S8 | First administrator username | e.g. `admin` | `manage.py create_admin --username ...` |

---

## 5. After the first start (Admin pages)

| # | Setting | Where |
|---|---|---|
| A1 | exec_config name for each program | leave empty: the program id (`vasp`, `qe`, ...) is the name of its standard exec_config | Admin > Catalog > program > *jobflow-remote exec_config* |
| A2 | Disable programs that are not installed | Admin > Catalog > *Enabled* |
| A3 | Per-user limits (active calculations, submissions per day, core-hours per calculation) | Admin > Policies |
| A4 | Mark properties *validated* after they pass the tests | Admin > Catalog > property > *Validation status* |

---

## 6. Resulting `.env` (production part)

```ini
APP_ENV=production
DJANGO_SECRET_KEY=<S1>
JWT_SIGNING_KEY=<S2>
FRONTEND_SECRET_KEY=<S3>
DJANGO_DEBUG=false
FRONTEND_DEBUG=false
DJANGO_ALLOWED_HOSTS=<W2>
FRONTEND_ALLOWED_ORIGINS=<W1>
API_NUM_PROXIES=<W4>
REGISTRATION_OPEN=<W5>

MONGODB_URI=mongodb://<M2>:<M3>@<M1>/?authSource=<M4>
MONGODB_APP_DB=<M6>
MONGODB_TLS_CA_FILE=<M5 or empty>

JOBFLOW_REMOTE_PROJECT=<S4>
JOBFLOW_REMOTE_PROJECTS_FOLDER=<S5>
JOBFLOW_REMOTE_WORKER_SINGLE=<S6 single>
JOBFLOW_REMOTE_WORKER_MULTI=<S6 multi>

CLUSTER_CORES_PER_NODE=<H8>
CLUSTER_MAX_NODES=<H9>
CLUSTER_MAX_CONCURRENT_JOBS=<H12>
CLUSTER_MAX_WALLTIME_HOURS=<H10>
CLUSTER_SINGLE_NODE_WALLTIME_HOURS=<H11>

SLURM_MONITORING_ENABLED=true
SLURM_BIN_DIR=<H13>

BACKEND_API_URL=<W3>
```

`configure.py` writes the `JOBFLOW_REMOTE_*`, `CLUSTER_*`, `MONGODB_APP_DB` and path keys above from
`site.conf`, keeps the secrets, and saves the previous file as `.env.bak-<time>`. The Runner's environment
(`SBATCH_PARTITION`, `SBATCH_ACCOUNT`, `SBATCH_QOS`, project, worker environment) is the generated
`site/generated/runner.env`.

`.env` and the generated project file contain secrets: both are mode 600.

---

## 7. Python Lab on JupyterHub (collected by the assessment)

These values are filled from `hpc/assess/` reports and the questionnaire in
[infrastructure-assessment.md](infrastructure-assessment.md). Nothing here is used until the JupyterHub phase.

### Private PyPI

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| PY1 | Document root of the http.server repository | `/srv/pypi` | `mpp_simple_index.py --root`; systemd unit | |
| PY2 | Host and port clients use | `pypi-host:8080` | `--index-url http://<PY2>/simple/` | |
| PY3 | Account that runs the server and owns the root | `pypi` | systemd unit `User=` | |
| PY4 | Index directory name (if `simple` is taken) | `simple` | `--index-dir` | |
| PY5 | Regeneration: systemd timer or cron | timer | `jupyter/pypi_index/systemd/` | |
| PY6 | Reachable from the hub host and the compute nodes? | yes | single-user Package Manager | |

### LDAP (platform-created Unix accounts)

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| LD1 | Server type | OpenLDAP / 389 DS / FreeIPA / AD | account provisioning | |
| LD2 | LDAP URI(s) (ldaps) | `ldaps://ldap1.example.org` | `.env` (Phase 3) | |
| LD3 | Users and groups base DNs | `ou=people,dc=example,dc=org` | `.env` (Phase 3) | |
| LD4 | UID/GID range reserved for platform-created accounts | `20000-29999` | `.env` (Phase 3) | |
| LD5 | Write-limited bind account for the service account (created by the admin) | `cn=mpplatform,ou=services,...` | `.env`, secret, never in the repo | |
| LD6 | Lab group | `mpp-lab` | sudoers template, spawner | |
| LD7 | Accounts also allowed to log in by SSH? | no | password/lock policy | |

### JupyterHub

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| JH1 | Hub host | login node / service node | system unit | |
| JH2 | Lab domain (separate origin from the platform) | `lab.example.org` | nginx, hub config | |
| JH3 | TLS certificate path and renewal | `/etc/letsencrypt/live/...` | nginx | |
| JH4 | Proxy (Node available?) | configurable-http-proxy / traefik | hub config | |
| JH5 | Partition / account / QOS for interactive sessions | `lab` / - / `lab-interactive` | spawner profiles | |
| JH6 | Usable memory per node (`RealMemory`, MB) | `31800` | spawner profiles | |
| JH7 | Compute nodes reach the hub API port? | yes | firewall | |

### Shared storage

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| ST1 | Shared filesystem for user areas | `$HOME` on NFS | spawner `notebook_dir` | |
| ST2 | Shared software path (same on every node) | `/shared/sw` | Jupyter venv, shared environments | |
| ST3 | Python 3.12 path identical on all nodes | `/usr/bin/python3.12` | project environments | |
| ST4 | Quota support | XFS project quotas | quota recommendations | |
| ST5 | Datasets area (read-only for users) | `/shared/datasets` | Materials Studio | |

