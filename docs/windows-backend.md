# Running the backend on Windows, with the jobs on a SLURM cluster

This guide is for the case where the platform (backend and frontend) runs on a **Windows PC**
and only the calculations run on the HPC cluster. If the backend can run on the Linux head node,
use [hpc-connection.md](hpc-connection.md) instead. That setup is simpler and every feature works.

It covers:
1. what runs where, and what does not work in this setup
2. what to ask the HPC administrator
3. the head node: Python environment, MongoDB, program settings, jobflow-remote Runner
4. the Windows PC: SSH key, MongoDB tunnel, project file, `.env`, starting the services
5. testing, daily operation and troubleshooting

Values marked like **(H5)** refer to the rows of [deployment-variables.md](project%20overview/deployment-variables.md).

---

## 1. How it works

```
 Windows PC                                         HPC head node (one fixed login node)
 ┌────────────────────────────────┐                 ┌──────────────────────────────────────┐
 │ Dash frontend   :8050          │                 │ MongoDB :27017 (localhost only, auth)│
 │ Django backend  :8000 ─────────┼── SSH tunnel ──►│   jobflow_remote: queue + jobstore   │
 │   (localhost:27018)            │                 │                                      │
 │ MongoDB :27017 (platform data) │                 │ jobflow-remote Runner (worker env)   │
 │                                │                 │   ── sbatch ──► SLURM ──► compute    │
 │ cancel ────────────────────────┼── SSH (scancel)►│                          nodes       │
 └────────────────────────────────┘                 └──────────────────────────────────────┘
```

- **The backend never talks to SLURM directly.** It adds flows to the jobflow-remote queue in
  MongoDB and reads job states and results from there.
- **The Runner, on the head node, does all the work on the cluster.** It submits jobs with
  `sbatch`, watches them and stores their outputs in the jobstore. It is the only long-running
  process on the cluster side.
- **The two sides share only MongoDB.** The cluster's MongoDB holds the queue and the jobstore.
  The Windows PC reaches it through an SSH tunnel, so no database port is opened to the network.
- **Cancelling a job that is already in SLURM** makes jobflow-remote log in to the head node over
  SSH and run `scancel` there.
- **The Windows PC may be switched off.** Jobs keep running, and the Runner keeps storing results.
  When you open the platform again, the statuses are brought up to date.

### What works and what does not

| Feature | In this setup |
|---|---|
| Upload structures, estimates, submit calculations | works |
| Status updates, retry, admin reconcile | works (read from MongoDB) |
| Cancel | works, through SSH. Without SSH the calculation is marked cancelled but the SLURM job keeps running (section 10) |
| Results tab (energies, band structure, DOS, phonons, ...) | works (read from the jobstore) |
| Files tab (job directories, downloads) | **not available**. The job directories are on the cluster's file system. The tab says they are not accessible |
| Cluster page, Admin > Cluster, "Resource usage" card | **not available** (no SLURM commands on Windows). Turn monitoring off (section 7.4) |
| Admin: users, catalog, policies, calculations, audit log | works |

---

## 2. Ask the HPC administrator first

| # | Question | Why |
|---|---|---|
| 1 | May a service account run **two long-running processes** on a login node: MongoDB and the jobflow-remote Runner? If not, is there a service node or VM for this? | Many sites stop long processes on login nodes |
| 2 | Which **login node** should they run on? It needs a fixed host name, e.g. `hpc-login01`, not a round-robin alias | The tunnel and the Runner must reach the same machine |
| 3 | Is **SSH login with a key** allowed from your PC without a second factor (OTP)? If not, can the service account be exempted? | The tunnel and the cancel function log in without a person present |
| 4 | Where may MongoDB keep its data? It needs a **local disk** on that node with backups, not `/scratch` (purged) and preferably not NFS | MongoDB on NFS is unreliable, and scratch is cleaned |
| 5 | Partition, account, QoS, cores per node, time limit **(H5–H11)** | SLURM rejects jobs that exceed them |
| 6 | A shared work directory visible from the compute nodes **(H4)** | Jobs run there |
| 7 | Modules and run commands for each program, POTCAR and other data locations **(P1–P10)** | `<ID>_BIN`/`<ID>_MODULES` in `site/site.conf`, data in `data/` ([programs-and-data.md](programs-and-data.md)) |
| 8 | Is there a Python 3.12 module? If not, may you install one in user space (micromamba)? | The worker environment must match the backend's Python |

If the site already runs a MongoDB that is reachable from the head node, use it instead of
section 3.3. In that case point the tunnel at it (section 4.2, `-MongoHost`).

---

## 3. Head node setup

Do everything in this section **as the service account** (e.g. `mpplatform`), on the login node
from question 2. The examples use `/opt/mpplatform`. Any directory the service account owns
will do, but use the same one everywhere.

### 3.1 Copy the files from the Windows PC

On the Windows PC, first write the exact package versions of the backend environment. Then pack
the files the head node needs:

```powershell
cd C:\Users\DELL\Desktop\MP
.\.venv-backend\Scripts\python.exe scripts\deploy\export_worker_requirements.py
tar -czf mp-cluster.tgz requirements/worker.txt deploy scripts/deploy/check_cluster_side.py
scp mp-cluster.tgz mpplatform@hpc-login01.example.org:
```

On the head node:

```bash
mkdir -p /opt/mpplatform/app && tar -xzf ~/mp-cluster.tgz -C /opt/mpplatform/app
```

Run the export again, and copy `requirements/worker.txt` again, every time you upgrade the
backend environment.

### 3.2 Python 3.12 and the worker environment

The worker environment runs the Runner and every job. Its workflow packages (atomate2, jobflow,
jobflow-remote, pymatgen, phonopy, ...) must have **exactly** the versions of the Windows backend,
because the backend serializes the flows that the cluster runs. `requirements/worker.txt`
contains those versions.

```bash
module load python/3.12            # if the site has it; otherwise see below
python3.12 -m venv /opt/mpplatform/worker-env
/opt/mpplatform/worker-env/bin/pip install --upgrade pip
/opt/mpplatform/worker-env/bin/pip install -r /opt/mpplatform/app/requirements/worker.txt
# Only if you offer ML force fields:
/opt/mpplatform/worker-env/bin/pip install mace-torch chgnet matgl
```

If there is no Python 3.12 module, install one in user space with micromamba:

```bash
cd ~ && curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xvj bin/micromamba
~/bin/micromamba create -y -p /opt/mpplatform/py312 -c conda-forge python=3.12
/opt/mpplatform/py312/bin/python3.12 -m venv /opt/mpplatform/worker-env
```

The work directory and the worker environment must be visible from the compute nodes. Their
paths go into `site/site.conf` (`MPP_JOBS`, `MPP_WORKER_ENV`, section 3.4).

### 3.3 MongoDB on the head node

Skip this step if you use an existing MongoDB (question 1).

1. Download the MongoDB **8.0** server ("tgz" for your Linux distribution) and `mongosh` from
   <https://www.mongodb.com/try/download/community>. Version 8.0 matches the PyMongo version
   that jobflow-remote uses. Unpack both, for example into `~/mongodb/server` and
   `~/mongodb/mongosh`.

2. Create the folders and `~/mongodb/mongod.conf`. Put `dbPath` on the disk from question 4:

   ```bash
   mkdir -p /local/mpplatform/mongodb-data ~/mongodb/log     # CHANGE the data path
   cat > ~/mongodb/mongod.conf <<'EOF'
   storage:
     dbPath: /local/mpplatform/mongodb-data
   systemLog:
     destination: file
     path: /home/mpplatform/mongodb/log/mongod.log
     logAppend: true
   net:
     bindIp: 127.0.0.1        # never expose it on the network; the PC uses the SSH tunnel
     port: 27017
   security:
     authorization: enabled   # required: other users on the login node can reach localhost
   processManagement:
     fork: true
     pidFilePath: /home/mpplatform/mongodb/mongod.pid
   EOF
   chmod 600 ~/mongodb/mongod.conf
   ```

3. Start it and create the users. The first user can be created from localhost while none
   exists. `passwordPrompt()` asks for the password without echoing it.

   ```bash
   ~/mongodb/server/bin/mongod --config ~/mongodb/mongod.conf
   ~/mongodb/mongosh/bin/mongosh --port 27017
   ```
   ```javascript
   use admin
   db.createUser({user: "admin", pwd: passwordPrompt(), roles: ["root"]})
   db.auth("admin", passwordPrompt())
   db.createUser({user: "mpplatform", pwd: passwordPrompt(),
                  roles: [{role: "readWrite", db: "jobflow_remote"}]})
   ```

   The `mpplatform` user's password is **M3**. The authentication database is `admin` **(M4)**.
   If you also want the platform data here (section 7.3, option B), add
   `{role: "readWrite", db: "materials_platform"}` to the roles.

4. Back up `jobflow_remote` regularly. It holds every calculation's results, for example
   with a nightly `mongodump` from cron.

### 3.4 Site configuration: programs, data, the Runner's project file and environment

The cluster side uses the same generated configuration as every other installation
([programs-and-data.md](programs-and-data.md)). As the service account, on the head node:

```bash
cd /opt/mpplatform/app
mkdir -p site && cp deploy/site.conf.example site/site.conf
nano site/site.conf
```

Set these keys:

- `MPP_MODE=cluster`, `MPP_USER`, `MPP_APP=/opt/mpplatform/app`, `MPP_ROOT=/opt/mpplatform` **(H4)**,
  and `MPP_JOBS`, which must be on the shared file system
- `SLURM_PARTITION` **(H5)**, `SLURM_ACCOUNT` **(H6)**, `SLURM_QOS` **(H7)**, `CORES_PER_NODE`,
  `MAX_NODES`, `MAX_JOBS_SINGLE`/`MAX_JOBS_MULTI` **(H12)**
- `<ID>_BIN` / `<ID>_MODULES` / `<ID>_SETUP` of the programs you offer **(P1–P8)**
- `MONGO_HOST=localhost`, `MONGO_PORT=27017` (the MongoDB from 3.3), `MONGO_USER=mpplatform`,
  `MONGO_AUTH_SOURCE=admin`

The web services run on Windows, so there is no `.env` here. Give the MongoDB password **(M3)**
for this one command and leave `.env` alone:

```bash
read -rs MPP_MONGO_PASSWORD && export MPP_MONGO_PASSWORD
python3 scripts/setup/configure.py --no-env    # writes site/generated/ (project file mode 600)
unset MPP_MONGO_PASSWORD
python3 scripts/setup/prepare_data.py --all    # pseudopotentials etc.; --vasp-potcars <your potpaw_PBE.54>
```

Run one small calculation per program by hand with `sbatch` first. This catches module and
license problems before the platform is involved.

Then check the project and initialize the queue database. Initialize **only once**, because
`reset` deletes queued jobs.

```bash
source site/generated/runner.env    # project, SBATCH_*, worker environment
jf project check --errors
jf admin reset            # first time only, on the empty database
```

### 3.5 The Runner's environment and start

`site/generated/runner.env` is the Runner's whole environment. Load it in the service account's
login shell:

```bash
echo 'source /opt/mpplatform/app/site/generated/runner.env' >> ~/.bashrc
```

SLURM must also be available in the service account's **login shell** (`~/.bashrc` or
`~/.bash_profile`), for example `module load slurm` if your site needs that. The cancel function
logs in over SSH and runs `scancel` in such a shell.

Start the Runner from a new login shell:

```bash
jf runner start
jf runner status          # Daemon status: running
```

To start everything again after a reboot, and restart the Runner if it stops, add this with
`crontab -e`:

```cron
@reboot  $HOME/mongodb/server/bin/mongod --config $HOME/mongodb/mongod.conf; . /opt/mpplatform/app/site/generated/runner.env && jf runner start
*/15 * * * *  . /opt/mpplatform/app/site/generated/runner.env && (jf runner status | grep -q "Daemon status: running" || jf runner start) >> $HOME/runner-watchdog.log 2>&1
```

Never use `scripts/dev/dev_runner.py` here. It is a development tool and refuses production
databases.

### 3.6 Check the head node

```bash
cd /opt/mpplatform/app
/opt/mpplatform/worker-env/bin/python scripts/deploy/check_cluster_side.py --partition <H5> --account <H6>
```

It checks the following and gives a hint for each failure:
- the worker environment and its package versions (against `requirements/worker.txt`)
- the project file and the work directories
- MongoDB and whether the Runner is running
- SLURM: partition, and `sbatch --test-only`
- the atomate2 and pymatgen settings

It also prints the partition's cores per node and time limit. You need them in section 7.4.
Repeat until it reports no failures.

---

## 4. Windows PC: SSH and the MongoDB tunnel

### 4.1 SSH key for the service account

In PowerShell on the Windows PC (the OpenSSH client is part of Windows 10/11):

```powershell
ssh-keygen -t ed25519 -f $HOME\.ssh\id_ed25519_mpplatform -N '""'   # no passphrase: used unattended
type $HOME\.ssh\id_ed25519_mpplatform.pub
```

Append the printed line to `~/.ssh/authorized_keys` of the service account on the head node
(`chmod 600 ~/.ssh/authorized_keys`). Then log in once by hand. This shows that the key works,
and you accept the host key after comparing its fingerprint with the one the HPC centre
publishes:

```powershell
ssh -i $HOME\.ssh\id_ed25519_mpplatform mpplatform@hpc-login01.example.org "hostname; which sbatch scancel"
```

The output must show the login node from question 2 and the paths of `sbatch` and `scancel`.

The key gives access to the service account. Keep it only in your Windows profile. Windows
OpenSSH refuses keys that other users can read.

### 4.2 Start the tunnel

The tunnel forwards `localhost:27018` on the PC to MongoDB on the head node. Port 27017 stays free
for the local MongoDB. Run it in its own terminal and keep it open. It reconnects by itself.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\deploy\start_mongodb_tunnel.ps1 `
    -HostName hpc-login01.example.org -User mpplatform -KeyFile $HOME\.ssh\id_ed25519_mpplatform
```

If you use an existing MongoDB instead of 3.3, add `-MongoHost <its host> -MongoPort <port>`
(the address as seen from the head node).

To start the tunnel automatically, create a task in **Task Scheduler**:
- trigger: "At log on"
- program: `powershell.exe`
- arguments: `-ExecutionPolicy Bypass -WindowStyle Hidden -File C:\Users\DELL\Desktop\MP\scripts\deploy\start_mongodb_tunnel.ps1 -HostName ... -User ... -KeyFile ...`

---

## 5. Windows PC: the backend's project file

The backend needs its own copy of the project file. It has the same project name, worker names,
exec_config names and databases as the Runner's copy. But the database goes through the tunnel,
and the workers are SSH workers, used only for cancelling.

```powershell
$dir = "$env:LOCALAPPDATA\materials_platform\jfremote-prod"
New-Item -ItemType Directory -Force $dir | Out-Null
Copy-Item deploy\jfremote\mp_prod.windows.yaml "$dir\mp_prod.yaml"
notepad "$dir\mp_prod.yaml"
```

Replace the `CHANGE` values:
- the login node's `host`, the service account's `user`, and the `key_filename` from 4.1
- the MongoDB user, password and database. These must be the same as in the Runner's copy

The `work_dir` values (`C:/not-used/...`) stay as they are. jobflow-remote requires a path
that is absolute on Windows, but it uses only the Runner's own copy to run jobs.

Keep both copies in step. The head node's copy is generated
(`site/generated/jfremote/mp_prod.yaml`) with the standard worker and exec_config names, and this
file uses the same names. Only the MongoDB values have to match.

---

## 6. Windows PC: environments

The backend and frontend environments are the ones you already use (README "Setup"). For serving
on Windows, add waitress (gunicorn does not run on Windows):

```powershell
.\.venv-backend\Scripts\python.exe -m pip install waitress
.\.venv-frontend\Scripts\python.exe -m pip install waitress
```

---

## 7. Windows PC: `.env`

Edit `C:\Users\DELL\Desktop\MP\.env`. The settings that differ from a head-node installation:

### 7.1 jobflow-remote

```ini
JOBFLOW_REMOTE_PROJECT=mp_prod
JOBFLOW_REMOTE_PROJECTS_FOLDER=C:\Users\DELL\AppData\Local\materials_platform\jfremote-prod
JOBFLOW_REMOTE_WORKER_SINGLE=vasp_single
JOBFLOW_REMOTE_WORKER_MULTI=vasp_multi
```

When `JOBFLOW_REMOTE_PROJECT` is set, `start_backend.ps1` no longer switches to the development
project `mp_dev`. To go back to local development, comment out these two lines.

### 7.2 Mode and secrets

```ini
APP_ENV=production
DJANGO_SECRET_KEY=<S1>
JWT_SIGNING_KEY=<S2>
FRONTEND_SECRET_KEY=<S3>
DJANGO_DEBUG=false
FRONTEND_DEBUG=false
```

Production mode hides and refuses properties that are not yet validated (section 9). For the
very first test you may keep `APP_ENV=development` instead.

**If the platform is only used on this PC** (http://127.0.0.1:8050), turn off the HTTPS-only
settings that production mode would otherwise switch on:

```ini
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
BEHIND_TLS_PROXY=false
SECURE_SSL_REDIRECT=false
SECURE_HSTS_SECONDS=0
API_NUM_PROXIES=0
SESSION_COOKIE_SECURE=false
FRONTEND_BEHIND_PROXY=false
```

If other people should reach it over the network, put an HTTPS reverse proxy (for example IIS or
Caddy) in front of the frontend, and keep the production defaults. Never publish port 8000 or
8050 directly.

### 7.3 Platform database (`app_*` collections)

Choose one option:

| Option | `.env` | Pros and cons |
|---|---|---|
| **A. Keep it on the PC (recommended here)** | `MONGODB_URI=mongodb://localhost:27017` (the local MongoDB from README) | Already set up. Log in and browsing work even when the tunnel is down. You back up two databases. The local MongoDB has no password, so keep it on localhost only. |
| B. On the head node's MongoDB | `MONGODB_URI=mongodb://mpplatform:<M3>@localhost:27018/?authSource=admin&directConnection=true` | One database with authentication and backups. The whole platform stops while the tunnel is down. The user needs `readWrite` on `materials_platform` (3.3). |

`MONGODB_APP_DB=materials_platform` in both cases. With option B, run the commands from section 8
step 1 once against the new database.

### 7.4 Cluster limits and monitoring

There is no `sinfo` on Windows, so enter the partition's limits from the output of
`check_cluster_side.py`:

```ini
CLUSTER_CORES_PER_NODE=<H8>            # becomes --ntasks-per-node: must match the nodes
CLUSTER_MAX_NODES=<H9>
CLUSTER_MAX_CONCURRENT_JOBS=<H12>
CLUSTER_MAX_WALLTIME_HOURS=<H10>       # at most the partition's time limit
CLUSTER_SINGLE_NODE_WALLTIME_HOURS=<H11>

SLURM_MONITORING_ENABLED=false         # no SLURM commands on this PC; the cluster pages say so
```

---

## 8. Windows PC: initialize and start

1. Prepare the platform database. With option A this was already done during development.
   `seed_catalog` and `setup_indexes` change nothing that already exists.

   ```powershell
   .\.venv-backend\Scripts\python.exe backend\manage.py setup_indexes
   .\.venv-backend\Scripts\python.exe backend\manage.py seed_catalog
   .\.venv-backend\Scripts\python.exe backend\manage.py create_admin --username admin --full-name "Admin"
   ```

2. Check the Windows side:

   ```powershell
   .\.venv-backend\Scripts\python.exe scripts\deploy\check_head_node.py --remote-cluster
   ```

   With `--remote-cluster` it checks `.env`, MongoDB, the backend's project file and the queue
   database through the tunnel. It also logs in over SSH with the workers' settings and looks for
   `scancel`, `squeue` and `sbatch`, and reads the Runner's last heartbeat from the queue
   database. The head-node items are left to `check_cluster_side.py`.

   The Runner checks in about once an hour. A heartbeat up to about two hours old is normal.

3. Start the services, each in its own terminal, in this order:

   | # | What | Command |
   |---|---|---|
   | 1 | Local MongoDB (option A) | `powershell -ExecutionPolicy Bypass -File scripts\dev\start_mongodb.ps1` |
   | 2 | Tunnel | `scripts\deploy\start_mongodb_tunnel.ps1 ...` (section 4.2) |
   | 3 | Backend | `.\.venv-backend\Scripts\python.exe -m waitress --listen=127.0.0.1:8000 --threads=8 backend.config.wsgi:application` |
   | 4 | Frontend | `.\.venv-frontend\Scripts\python.exe -m waitress --listen=127.0.0.1:8050 --threads=8 frontend.wsgi:application` |
   | 5 | Python Lab WebSockets | `.\.venv-backend\Scripts\daphne.exe -b 127.0.0.1 -p 8001 backend.config.asgi:application` |

   Row 5 is needed only for the Python Lab: waitress serves no WebSockets. Set
   `FRONTEND_PYLAB_WS_URL=ws://127.0.0.1:8001` in `.env` (or `same-origin` behind a reverse proxy that
   sends `/ws/` to port 8001). In development, `manage.py runserver` serves both on port 8000.

   Run the backend and frontend commands from the project folder (`C:\Users\DELL\Desktop\MP`).
   For development you can use `scripts\dev\start_backend.ps1` and `python -m frontend.app`
   instead. They read the same `.env`.

4. Open <http://127.0.0.1:8050> and log in as the administrator.

---

## 9. Admin settings and the first calculations

In **Admin > Catalog**:
1. Leave **jobflow-remote exec_config** empty. The platform uses the program id (`vasp`, `cp2k`,
   `abinit`, `aims`, `forcefields`, `qe`, `lammps`), which is also the exec_config's name in both
   project files.
2. Disable the programs that are not installed on the cluster.

In **Admin > Policies**, check the walltime, node and concurrency limits against the partition.

Then test the whole chain, in order:

| # | Test | Expected |
|---|---|---|
| 1 | Submit Si with **ML force fields > Static** (set the property to *validated* first, or test in development mode) | queued → running → completed within minutes |
| 2 | While it runs, on the head node: `jf job list` and `squeue -u mpplatform` | the jobs appear, in the right partition |
| 3 | Calculation page, **Results** tab | energy and structure shown |
| 4 | Submit a longer calculation and **Cancel** it while it runs in SLURM | status cancelled. On the head node, `squeue -u mpplatform` no longer shows it |
| 5 | Each DFT program with the **Fast** profile, then each property | completes with sensible results |

After a property passes test 5 on this cluster, set it to **validated** in Admin > Catalog.
Users in production mode see only validated properties (webapp.md 5.3).

---

## 10. Daily operation

- **Always on (head node):** MongoDB and the Runner. Cron restarts them (section 3.5).
- **On the PC, while the platform is used:** the tunnel, the backend and the frontend, plus the
  local MongoDB with option A.
- **When the PC is off,** calculations continue. Statuses are updated the next time a calculation
  page is opened.
- **When the tunnel is down,** submitting, statuses and results fail with a database error. With
  option A, log in and browsing still work. Nothing is lost. The tunnel script reconnects, then
  reload the page.
- **When the Runner is down,** new calculations stay *queued*. Jobs already running in SLURM
  finish, and their results are stored once the Runner is back.
- **If cancelling cannot log in over SSH**, the calculation is still marked cancelled, but the
  SLURM job keeps running. Cancel it by hand on the head node with `scancel <job id>`. The
  `jf job info <id>` command shows the SLURM job ID.

### Upgrades

The backend's and the worker environment's workflow packages must always have the same versions:
1. Let running calculations finish. Stop the Runner: `jf runner stop`.
2. Upgrade the backend environment on the PC.
3. Run `export_worker_requirements.py` and copy `requirements/worker.txt` to the head node.
4. Run `pip install -r requirements/worker.txt` in the worker environment.
5. Run `check_cluster_side.py`, then `jf runner start`.

---

## 11. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Calculations go to **recovery required** right after submit | The backend cannot reach the queue database. Check that the tunnel is running (`Test-NetConnection localhost -Port 27018`) and that the password in the backend's project file matches. |
| Calculations stay **queued** | The Runner is not running (`jf runner status` on the head node), or the worker names differ between the two project files. |
| Tunnel script prints "exit code 255" repeatedly | SSH login fails. Run the `ssh` command from 4.1 by hand to see why: key not in `authorized_keys`, host key changed, or OTP required. |
| `bind: Address already in use` / tunnel exits at once | Port 27018 is taken on the PC. Use `-LocalPort 27019` and the same port in `mp_prod.windows.yaml`. |
| `ServerSelectionTimeoutError ... localhost:27018` | Tunnel down, or MongoDB not running on the head node (`pgrep -u mpplatform mongod`). |
| `Authentication failed` | User or password wrong, or `auth_source` is not the database where the user was created (`admin`). |
| Check script: `work_dir must be an absolute path` | The backend's copy has a Linux path. Keep `C:/not-used/...` there. |
| Cancel leaves the SLURM job running | SSH from the worker settings fails, or `scancel` is not in the login shell's PATH. Run `check_head_node.py --remote-cluster` and see section 10. |
| Jobs rejected by SLURM | `SBATCH_PARTITION` / `SBATCH_ACCOUNT` not in the Runner's environment, or the `CLUSTER_*` limits are larger than the partition allows. Restart the Runner after changing `runner.env`. |
| Job fails at once with "jf: command not found" or an import error | `pre_run` does not activate the worker environment, or its versions differ from the backend's (`check_cluster_side.py`). |
| Results tab error after completion | The backend's jobstore settings differ from the Runner's (database, collection names), or the tunnel is down. |
| Files tab says the job directories are not accessible | Expected in this setup (section 1). Look at the files on the head node: `jf job info <id>` shows the run directory. |

---

## 12. Security

- **Use the service account for everything on the cluster.** Never use your personal account or
  root.
- **MongoDB:** listen on `127.0.0.1` only, with `authorization: enabled`. Other users on the login
  node can reach localhost, so the password is what protects the data.
- **Secrets:** `chmod 600` on `mongod.conf`, both project files, `.env` and the SSH key. The
  project files and `.env` contain database passwords.
- **SSH key:** it opens the service account. Keep it only in your Windows profile. If the PC is
  lost, remove the key from `authorized_keys` on the head node. jobflow-remote's SSH library
  accepts unknown host keys automatically, so log in by hand once (4.1) and compare the
  fingerprint.
- **Network:** don't expose the backend (8000), the frontend (8050) or MongoDB on the network.
  Remote users go through an HTTPS reverse proxy only.
