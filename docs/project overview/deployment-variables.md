# Deployment worksheet: values to collect for the head node

Fill in the **Your value** column before you deploy. Most values come from the HPC administrator
or the MongoDB administrator. Each row says where the value goes:
- `.env` in the project root
- the jobflow-remote project file `~/.jfremote/<project>.yaml`
- the service account's `~/.config/.pmgrc.yaml` (pymatgen)
- the admin pages, after the first start

Templates for the project file, `~/.atomate2.yaml`, `.pmgrc.yaml` and the Runner's environment
are in [deploy/](../../deploy/README.md). Each value to replace is marked `CHANGE` with the row
number from this worksheet.

The full procedure is in [hpc-connection.md](../hpc-connection.md). When everything is filled in,
run the check script:

```bash
.venv-backend/bin/python scripts/deploy/check_head_node.py --partition <partition> --account <account>
```

---

## 1. From the HPC administrator

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| H1 | Head node host name | `hpc-login01` | (where you install) | |
| H2 | Service account (Unix user that submits all jobs) | `mpplatform` | owner of everything below | |
| H3 | Installation directory | `/opt/mpplatform/app` | project checkout; project file: `exec_config.{vasp,qe,lammps}.export.PYTHONPATH` (the property engines are Python jobs of the platform) | |
| H4 | Shared work directory, visible from compute nodes | `/scratch/mpplatform/jobs` | project file: `workers.*.work_dir` | |
| H5 | SLURM partition | `materials` | `SBATCH_PARTITION` (Runner environment) | |
| H6 | SLURM account (if required) | `mpplatform` | `SBATCH_ACCOUNT` (Runner environment) | |
| H7 | SLURM QoS (if required) | `normal` | `SBATCH_QOS` (Runner environment) | |
| H8 | Cores per node in that partition | `16` | `.env`: `CLUSTER_CORES_PER_NODE` | |
| H9 | Maximum nodes per job the platform may use | `8` | `.env`: `CLUSTER_MAX_NODES` | |
| H10 | Partition time limit (hours) | `48` | `.env`: `CLUSTER_MAX_WALLTIME_HOURS` (≤ limit) | |
| H11 | Walltime for single-node jobs (hours) | `24` | `.env`: `CLUSTER_SINGLE_NODE_WALLTIME_HOURS` | |
| H12 | Jobs the platform may run at the same time | `50` | `.env`: `CLUSTER_MAX_CONCURRENT_JOBS`; project file: `max_jobs` | |
| H13 | Directory of the SLURM commands (`which squeue`) | `/usr/bin` | `.env`: `SLURM_BIN_DIR` | |
| H14 | Is SLURM accounting (slurmdbd) enabled? | yes | needed for usage and utilization pages | |

### Programs (only those you offer)

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| P1 | VASP modules to load | `intel/2023.2 vasp/6.4.2` | project file: `exec_config.vasp.modules` | |
| P2 | VASP run command | `srun vasp_std` | project file: `exec_config.vasp.export.ATOMATE2_VASP_CMD` | |
| P2b | VASP non-collinear run command (spin-orbit bands, magnetic anisotropy) | `srun vasp_ncl` | project file: `exec_config.vasp.export.ATOMATE2_VASP_NCL_CMD` | |
| P3 | VASP POTCAR directory, with the **PBE_54** set (`potpaw_PBE.54`) | `/opt/vasp/potcars` | `.pmgrc.yaml`: `PMG_VASP_PSP_DIR` (pymatgen layout, must contain `POT_GGA_PAW_PBE_54/`) | |
| P4 | CP2K modules and run command | `cp2k/2024.1`, `srun cp2k.psmp` | project file: `exec_config.cp2k` (`ATOMATE2_CP2K_CMD`) | |
| P5 | CP2K data directory (basis sets, potentials) | `/opt/cp2k/data` | `.pmgrc.yaml`: `PMG_CP2K_DATA_DIR` | |
| P6 | ABINIT modules, `abinit` command, MPI launcher | `abinit/9.10`, `abinit`, `srun` | project file: `exec_config.abinit` (`ATOMATE2_ABINIT_CMD`, `ATOMATE2_ABINIT_MPIRUN_CMD`) | |
| P7 | ABINIT pseudopotential tables | `/opt/abinit/pseudos` | abipy configuration | |
| P8 | FHI-aims modules and run command (must write `aims.out`) | `fhi-aims/240507`, `srun aims.x > aims.out` | project file: `exec_config.aims` (`ATOMATE2_AIMS_CMD`) | |
| P9 | FHI-aims species_defaults directory | `/opt/aims/species_defaults` | `.pmgrc.yaml`: `AIMS_SPECIES_DIR` | |
| P10 | Do compute nodes have internet access? (ML force-field model download) | no | if not, pre-download the models on the head node | |
| P11 | Modules QEpy was built with (compiler, MPI) | `intel/2023.2` | project file: `exec_config.qe.modules` | |
| P12 | Pseudopotential root holding `SSSP_efficiency/` and `SSSP_precision/` | `/opt/qe/pseudo` | project file: `exec_config.qe.export.QE_PSEUDO_DIR` | |
| P13 | LAMMPS modules, executable and MPI launcher | `lammps/2Aug2023`, `lmp`, `srun` | project file: `exec_config.lammps` (`ATOMATE2_LAMMPS_CMD`, `ATOMATE2_LAMMPS_MPICMD`) | |
| P14 | Directory with the LAMMPS potential files (the `potentials/` directory of the installation) | `/opt/lammps/potentials` | project file: `exec_config.lammps.export.LAMMPS_POTENTIALS` | |

---

## 2. From the MongoDB administrator

| # | Value | Example | Goes to | Your value |
|---|---|---|---|---|
| M1 | MongoDB host and port | `mongo.cluster.local:27017` | `.env`: `MONGODB_URI`; project file: `queue.store`, `jobstore` | |
| M2 | User name | `mpplatform` | same places | |
| M3 | Password | (secret) | same places; never commit | |
| M4 | Authentication database | `admin` | `MONGODB_URI` `?authSource=` | |
| M5 | TLS CA file (if TLS) | `/etc/pki/mongo-ca.pem` | `.env`: `MONGODB_TLS_CA_FILE`; project file store options | |
| M6 | Platform database name | `materials_platform` | `.env`: `MONGODB_APP_DB` | |
| M7 | jobflow-remote database name (queue + outputs) | `jobflow_remote` | project file: `queue.store.database`, `jobstore.*.database` | |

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
| S5 | Project folder | e.g. `/home/mpplatform/.jfremote` | `.env`: `JOBFLOW_REMOTE_PROJECTS_FOLDER` |
| S6 | Worker names | `vasp_single`, `vasp_multi` (defaults) | `.env`: `JOBFLOW_REMOTE_WORKER_SINGLE` / `_MULTI`; project file `workers` |
| S7 | Worker environment path | e.g. `/opt/mpplatform/worker-env` | project file: `workers.*.pre_run` (`source <path>/bin/activate`) |
| S8 | First administrator username | e.g. `admin` | `manage.py create_admin --username ...` |

---

## 5. After the first start (Admin pages)

| # | Setting | Where |
|---|---|---|
| A1 | exec_config name for each program (`vasp`, `cp2k`, `abinit`, `aims`, `forcefields`, `qe`, `lammps`) | Admin > Catalog > program > *jobflow-remote exec_config* |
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

The Runner's environment (for example `~/.bashrc` of the service account):

```bash
export JFREMOTE_PROJECT=<S4>
export SBATCH_PARTITION=<H5>
export SBATCH_ACCOUNT=<H6>
export SBATCH_QOS=<H7>        # only if used
```

Template: [deploy/runner.env](../../deploy/runner.env).

Then `chmod 600 .env ~/.jfremote/<S4>.yaml`. Both files contain secrets.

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

