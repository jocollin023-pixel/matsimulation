# Setting up the platform on Ubuntu

This guide installs the Materials Modeling Platform on an Ubuntu server, from a fresh machine to a running
HTTPS service. It is written for the person who installs and runs the platform, with sudo on the machine.

There are two kinds of installation:

| | Development / evaluation | Production |
|---|---|---|
| Machine | any Ubuntu PC or VM | the HPC head (login) node, or a node that has the SLURM client commands and sees the cluster's shared file system |
| MongoDB | local, no password | local or the site's MongoDB, with authentication |
| Calculations | stay *queued*, or cheap ones run on this machine with the development runner | run on the cluster through jobflow-remote and SLURM |
| Served by | `runserver` and `python -m frontend.app` | gunicorn and daphne under systemd, behind nginx with HTTPS |
| Sections | 1–5, then 6 (13 for pymatgen settings) | 1–4, then 7–15 (12 Slurm, 13 pymatgen, 14 JupyterHub) |

If the backend has to run on Windows, with only the jobs on the cluster, follow
[windows-backend.md](windows-backend.md) instead.

Values marked like **(H3)** are rows of [deployment-variables.md](project%20overview/deployment-variables.md). Fill in that worksheet
first for a production installation.

---

## 1. Requirements

| What | Notes |
|---|---|
| Ubuntu LTS, x86_64 | 24.04 is recommended: its own Python is 3.12. 22.04 works with Python 3.12 from the deadsnakes PPA (section 2). |
| Python 3.12 | Exactly 3.12: the lock files, the offline wheels and the cluster's worker environment all use it. |
| 4 CPU cores, 8 GB RAM, 20 GB disk | For the platform itself. MongoDB's data grows with the stored results. Plan for more if you use the Python Lab. |
| A service account | Production only. An unprivileged Unix user such as `mpplatform` **(H2)** that owns the installation and runs every service. On the head node it is the account that submits the SLURM jobs. |
| A host name and a TLS certificate | Production only, for nginx **(W1)**. |

Everything runs on the same machine in this guide. The frontend can run on a separate web server if it can reach
the backend's API (`BACKEND_API_URL`).

---

## 2. System packages

```bash
sudo apt update
sudo apt install -y git curl gnupg ca-certificates build-essential
```

**Python 3.12.** On Ubuntu 24.04:

```bash
sudo apt install -y python3.12 python3.12-venv python3.12-dev
```

On Ubuntu 22.04, add the deadsnakes PPA first:

```bash
sudo apt install -y software-properties-common
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt update
sudo apt install -y python3.12 python3.12-venv python3.12-dev
```

If your release has neither, install Python 3.12 in user space with micromamba, as in
[windows-backend.md](windows-backend.md) section 3.2, and use that `python3.12` below.

Check:

```bash
python3.12 --version        # Python 3.12.x
```

---

## 3. Service account and checkout

For **production**, create the service account and the installation directory. On the HPC head node the account
usually exists already: the HPC administrator creates it, and it must be allowed to submit SLURM jobs.

```bash
sudo adduser --disabled-password --gecos "Materials platform" mpplatform     # skip if it exists
sudo mkdir -p /opt/mpplatform
sudo chown mpplatform:mpplatform /opt/mpplatform
sudo -iu mpplatform                                    # everything from here on runs as this account
```

Then put the code in `/opt/mpplatform/app` **(H3)**, either from your Git server or as an archive of the
checkout:

```bash
git clone <repository URL> /opt/mpplatform/app
cd /opt/mpplatform/app
```

For **development**, clone into your own home directory and run everything as yourself. The paths below use
`/opt/mpplatform/app`; replace them with your checkout.

---

## 4. Python environments

The backend and the frontend have **separate virtual environments**. Create them in the checkout.

### 4.1 With internet access

```bash
cd /opt/mpplatform/app
python3.12 -m venv .venv-backend
.venv-backend/bin/pip install --upgrade pip
.venv-backend/bin/pip install -r requirements/backend.lock gunicorn

python3.12 -m venv .venv-frontend
.venv-frontend/bin/pip install --upgrade pip
.venv-frontend/bin/pip install -r requirements/frontend.lock gunicorn
```

The lock files were written on Windows and have no gunicorn, which is why it is added here. They install
unchanged on Linux (Windows-only packages carry a `sys_platform` marker).

To run the tests as well, add `-r requirements/dev.txt` to both installs.

### 4.2 Without internet access

The checkout contains every pinned package as a wheel in `requirements/wheels/linux/`
([requirements/wheels/README.md](../requirements/wheels/README.md)). Install from there:

```bash
cd /opt/mpplatform/app
python3.12 -m venv .venv-backend
.venv-backend/bin/pip install --no-index --find-links requirements/wheels/linux -r requirements/backend.lock gunicorn
python3.12 -m venv .venv-frontend
.venv-frontend/bin/pip install --no-index --find-links requirements/wheels/linux -r requirements/frontend.lock gunicorn
```

### 4.3 Check

```bash
.venv-backend/bin/python -c "import django, atomate2, jobflow_remote; print('backend ok')"
.venv-frontend/bin/python -c "import dash, crystal_toolkit; print('frontend ok')"
```

---

## 5. MongoDB

The platform needs MongoDB **8.0**, the newest version that PyMongo 4.10 (the version jobflow-remote allows)
supports. If the site already runs a MongoDB that this machine can reach, skip to section 5.3 for production, and
use its address in `.env` and in the project file.

### 5.1 Install from MongoDB's apt repository

```bash
curl -fsSL https://www.mongodb.org/static/pgp/server-8.0.asc \
  | sudo gpg -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu $(. /etc/os-release; echo "$VERSION_CODENAME")/mongodb-org/8.0 multiverse" \
  | sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt update
sudo apt install -y mongodb-org
```

MongoDB publishes this repository for Ubuntu's LTS releases only. If `apt update` reports that the release is
missing, check <https://www.mongodb.com/docs/manual/installation/> for the supported versions.

### 5.2 Development: run it without a password

Either start the system service, which listens on `127.0.0.1:27017` by default:

```bash
sudo systemctl enable --now mongod
```

or run a private instance in a terminal, with its data in `~/.local/share/mongodb` (Ctrl+C stops it):

```bash
scripts/dev/start_mongodb.sh
```

Without a password, keep MongoDB on localhost and use it for development only.

### 5.3 Production: authentication and a local disk

1. Put the data on a local disk with backups, not on `/scratch` (purged) and preferably not on NFS. The default
   is `/var/lib/mongodb`. To change it, edit `storage.dbPath` in `/etc/mongod.conf` and give the directory to the
   `mongodb` user.

2. Start MongoDB and create the users. The first user can be created from localhost while none exists.
   `passwordPrompt()` asks for each password without echoing it.

   ```bash
   sudo systemctl enable --now mongod
   mongosh
   ```
   ```javascript
   use admin
   db.createUser({user: "admin", pwd: passwordPrompt(), roles: ["root"]})
   db.createUser({user: "mpplatform", pwd: passwordPrompt(),
                  roles: [{role: "readWrite", db: "materials_platform"},
                          {role: "readWrite", db: "jobflow_remote"}]})
   ```

   The `mpplatform` user's password is **M3**; the databases are **M6** and **M7**.

3. Turn on authentication. In `/etc/mongod.conf`, keep `net.bindIp: 127.0.0.1` and add:

   ```yaml
   security:
     authorization: enabled
   ```

   ```bash
   sudo systemctl restart mongod
   mongosh "mongodb://mpplatform@127.0.0.1:27017/?authSource=admin" --eval "db.runCommand({ping: 1})"
   ```

   Authentication is required even on localhost: other users on a login node can reach `127.0.0.1`.

4. Back up both databases every night, for example with `mongodump` from cron. `jobflow_remote` holds every
   calculation's results.

---

## 6. Development: run it

These steps continue from sections 1–5 with the development choices.

1. Create `.env` from the template. The defaults suit development: MongoDB on localhost without a password,
   `APP_ENV=development`.

   ```bash
   cp .env.example .env
   ```

2. Create the local jobflow-remote project once. It uses its own `jobflow_remote_dev` database:

   ```bash
   .venv-backend/bin/python scripts/dev/setup_jobflow_remote_dev.py
   ```

3. Start the backend and the frontend, each in its own terminal. `--init` creates the indexes and loads the
   program catalog; it is needed only the first time.

   ```bash
   scripts/dev/start_backend.sh --init     # http://127.0.0.1:8000/api/v1/health/
   scripts/dev/start_frontend.sh           # http://127.0.0.1:8050
   ```

4. Create an administrator, then log in at <http://127.0.0.1:8050>:

   ```bash
   .venv-backend/bin/python backend/manage.py create_admin --username admin --full-name "Admin"
   ```

5. There is no SLURM here, so submitted calculations stay **queued**. To run cheap ones (for example ML force
   fields > Static) on this machine:

   ```bash
   .venv-backend/bin/python scripts/dev/dev_runner.py            # run queued jobs until idle
   .venv-backend/bin/python scripts/dev/dev_runner.py --forever  # keep polling
   ```

   It refuses any queue database that does not end in `_dev`.

6. Run the tests:

   ```bash
   .venv-backend/bin/python -m pytest tests/backend tests/tools
   .venv-frontend/bin/python -m pytest tests/frontend
   ```

`runserver` also serves the Python Lab's WebSockets, so nothing else is needed for the Lab in development.

---

## 7. Production: `.env`

```bash
cd /opt/mpplatform/app
cp .env.example .env
chmod 600 .env
```

Generate three different secrets **(S1–S3)**, one per line:

```bash
for i in 1 2 3; do .venv-backend/bin/python -c "import secrets; print(secrets.token_urlsafe(50))"; done
```

Then set at least these values. The cluster values come from [hpc-connection.md](hpc-connection.md) section 8.

```ini
APP_ENV=production

DJANGO_SECRET_KEY=<S1>
JWT_SIGNING_KEY=<S2>
FRONTEND_SECRET_KEY=<S3>
DJANGO_DEBUG=false
FRONTEND_DEBUG=false

# The public name (W2) plus localhost: the frontend calls the backend on 127.0.0.1
DJANGO_ALLOWED_HOSTS=materials.example.org,127.0.0.1,localhost
FRONTEND_ALLOWED_ORIGINS=https://materials.example.org

# The frontend reaches the backend directly on this machine, over plain HTTP. The backend is not
# reachable from outside, and nginx enforces HTTPS for the users. Without this line every API call
# from the frontend is redirected to https://127.0.0.1:8000 and fails.
BACKEND_API_URL=http://127.0.0.1:8000/api/v1
SECURE_SSL_REDIRECT=false

MONGODB_URI=mongodb://mpplatform:<M3>@127.0.0.1:27017/?authSource=admin
MONGODB_APP_DB=materials_platform

# jobflow-remote (hpc-connection.md section 6)
JOBFLOW_REMOTE_PROJECT=mp_prod
JOBFLOW_REMOTE_PROJECTS_FOLDER=/home/mpplatform/.jfremote

# The partition the platform uses (H8-H12)
CLUSTER_CORES_PER_NODE=16
CLUSTER_MAX_NODES=8
CLUSTER_MAX_CONCURRENT_JOBS=50
CLUSTER_MAX_WALLTIME_HOURS=48
CLUSTER_SINGLE_NODE_WALLTIME_HOURS=24

SLURM_MONITORING_ENABLED=true
SLURM_BIN_DIR=/usr/bin                 # H13: `which squeue`

# Python Lab WebSockets through nginx (section 10)
PYLAB_ROOT=/opt/mpplatform/var/pylab
FRONTEND_PYLAB_WS_URL=same-origin
```

The other production defaults suit this layout: one reverse proxy (`API_NUM_PROXIES=1`), secure session cookies,
and the frontend trusting the proxy's headers. Production refuses to start if a secret is missing, if
`JWT_SIGNING_KEY` is shorter than 32 bytes or equals `DJANGO_SECRET_KEY`, or if debugging is on.

If you set `PYLAB_ROOT`, create the directory: `mkdir -p /opt/mpplatform/var/pylab`.

---

## 8. Production: initialize the database

Run these once. `setup_indexes` and `seed_catalog` are idempotent and touch only the platform's own `app_*`
collections.

```bash
cd /opt/mpplatform/app
.venv-backend/bin/python backend/manage.py check --deploy
.venv-backend/bin/python backend/manage.py setup_indexes --dry-run      # shows what it would create
.venv-backend/bin/python backend/manage.py setup_indexes
.venv-backend/bin/python backend/manage.py seed_catalog
.venv-backend/bin/python backend/manage.py create_admin --username admin --full-name "Site Admin"
```

`check --deploy` reports two warnings that are expected here: `security.W003` (the API uses JWT bearer tokens,
not Django's CSRF middleware) and `security.W008` (`SECURE_SSL_REDIRECT=false`, section 7; nginx redirects to
HTTPS). `security.W021` (HSTS preload) is optional.

`create_admin` asks for the password, or reads `ADMIN_PASSWORD` when run non-interactively.

---

## 9. Production: systemd services

The units are user units of the service account, in [deploy/systemd/](../deploy/systemd/):

| Unit | Runs | Port |
|---|---|---|
| `mpplatform-backend` | REST API, gunicorn | 127.0.0.1:8000 |
| `mpplatform-frontend` | Dash frontend, gunicorn | 127.0.0.1:8050 |
| `mpplatform-ws` | Python Lab WebSockets, daphne | 127.0.0.1:8001 |
| `mpplatform-runner` | jobflow-remote Runner (after [hpc-connection.md](hpc-connection.md) sections 5–7) | — |

1. Let the account's services run without a login session. This one command needs sudo:

   ```bash
   sudo loginctl enable-linger mpplatform
   ```

2. As `mpplatform`, install and start the units. After `sudo -iu mpplatform`, `systemctl --user` needs
   `XDG_RUNTIME_DIR`; logging in over SSH as `mpplatform` sets it for you.

   ```bash
   export XDG_RUNTIME_DIR=/run/user/$(id -u)
   mkdir -p ~/.config/systemd/user
   cp /opt/mpplatform/app/deploy/systemd/mpplatform-*.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now mpplatform-backend mpplatform-frontend mpplatform-ws
   systemctl --user status mpplatform-backend
   ```

   If the checkout is not in `/opt/mpplatform/app`, change `WorkingDirectory`, `EnvironmentFile` and
   `ExecStart` in the copied units first. Leave out `mpplatform-ws` if you don't offer the Python Lab.

3. Check the API:

   ```bash
   curl http://127.0.0.1:8000/api/v1/health/          # {"status":"ok","mongodb":"ok"}
   ```

Large results load from the jobstore the first time they are opened, and the frontend waits up to 120 s for
them. If opening a big result times out, raise gunicorn's `--timeout` in `mpplatform-backend.service` to `180`
(as in [hpc-connection.md](hpc-connection.md) section 8).

Logs: `journalctl --user -u mpplatform-backend -f` (likewise for the other units).

---

## 10. Production: nginx and HTTPS

Only nginx is reachable from the network. It sends the pages to the frontend and the Python Lab's WebSockets
(`/ws/`) to daphne. The browser never talks to the backend directly.

```bash
sudo apt install -y nginx
```

Install the site's certificate and key, for example as `/etc/ssl/certs/materials.example.org.fullchain.pem` and
`/etc/ssl/private/materials.example.org.key` (mode 600). If the host is reachable from the internet, a Let's
Encrypt certificate from `certbot` works as well.

Create `/etc/nginx/sites-available/mpplatform`:

```nginx
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 80;
    server_name materials.example.org;                              # CHANGE (W1)
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name materials.example.org;                              # CHANGE (W1)

    ssl_certificate     /etc/ssl/certs/materials.example.org.fullchain.pem;   # CHANGE
    ssl_certificate_key /etc/ssl/private/materials.example.org.key;          # CHANGE
    ssl_protocols TLSv1.2 TLSv1.3;

    add_header Strict-Transport-Security "max-age=31536000" always;

    client_max_body_size 32m;       # the frontend's own limit for logged-in users
    proxy_read_timeout 180s;        # the first opening of a large result

    location / {
        proxy_pass http://127.0.0.1:8050;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /ws/ {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_read_timeout 1h;      # notebook kernels stay connected
    }
}
```

`listen 443 ssl http2` suits the nginx of Ubuntu 22.04 and 24.04. From nginx 1.25.1 on it prints a deprecation
warning; there, write `listen 443 ssl;` and `http2 on;` on the next line.

Enable it and open the firewall:

```bash
sudo ln -s /etc/nginx/sites-available/mpplatform /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo ufw allow OpenSSH
sudo ufw allow "Nginx Full"
sudo ufw enable
```

Ports 8000, 8001, 8050 and 27017 stay closed: the services listen on `127.0.0.1` only.

Open `https://materials.example.org` and log in as the administrator.

---

## 11. Production: connect the cluster

On the head node, continue with [hpc-connection.md](hpc-connection.md):

- section 4: the worker environment, on the shared file system, with the same package versions as
  `.venv-backend`
- section 5: the program settings (`~/.atomate2.yaml`, `~/.config/.pmgrc.yaml`)
- section 6: the jobflow-remote project file and `jf admin reset`
- section 7: the Runner. Start it with the systemd unit from section 9:
  `systemctl --user enable --now mpplatform-runner`
- sections 9–10: the catalog settings in the admin pages, and the test calculations

Then run the check script until it reports no failures:

```bash
.venv-backend/bin/python scripts/deploy/check_head_node.py --partition <H5> --account <H6>
```

Slurm itself is covered in section 12, the pymatgen settings the jobs need in section 13, and JupyterLab for
users on the cluster (JupyterHub with BatchSpawner) in section 14.

---

## 12. Slurm

The platform uses Slurm's **client commands** on the machine where the backend and the Runner run:

| Command | Used by |
|---|---|
| `sbatch` | the jobflow-remote Runner, which submits the calculations (the backend never calls it) |
| `squeue`, `sinfo`, `sacct`, `sreport` | the backend's read-only cluster pages (`SLURM_MONITORING_ENABLED`) |
| `sbatch`, `squeue`, `scancel` | JupyterHub, which starts users' JupyterLab sessions (section 14) |

`sacct`, `sreport` and the JupyterLab QOS need Slurm **accounting** (slurmdbd). Which part of this section applies
depends on the machine:

| The platform host is… | Follow |
|---|---|
| the cluster's head or login node, where `sinfo` already works | 12.1 |
| a separate Ubuntu machine that must submit to an existing cluster | 12.2, then 12.1 |
| part of a cluster that has no scheduler yet | 12.3 (the HPC administrator), then 12.1 |

### 12.1 Check the existing Slurm

As the service account:

```bash
sinfo -V                                   # client version
sinfo -s                                   # partitions and node counts
scontrol show config | grep -E '^(ClusterName|SelectType|AccountingStorageType|ProctrackType|TaskPlugin) '
sacctmgr -n show assoc user=$USER format=cluster,account,partition,qos   # the account's association
which squeue                               # its directory is SLURM_BIN_DIR (H13)
```

Then submit a two-minute test job to the partition and account the platform will use **(H5, H6)**:

```bash
sbatch --partition=<H5> --account=<H6> --nodes=1 --ntasks-per-node=16 --time=00:02:00 \
       --output=slurm-test-%j.out --wrap 'hostname; id; nproc'
squeue -u $USER
sacct -X -u $USER --starttime today --format=JobID,Partition,State,Elapsed      # after it ends
```

| Result | Meaning |
|---|---|
| `sbatch: error: Invalid account or account/partition combination` | The service account has no association for this account or partition. The HPC administrator adds one with `sacctmgr add user mpplatform account=<H6>`. |
| `Slurm accounting storage is disabled` from `sacct` | No slurmdbd. Calculations still run, but the accounting and utilization pages stay empty and the JupyterLab QOS (section 14) cannot be enforced. |
| The job stays `PD` (pending) | `squeue -j <id> -o %R` gives the reason, for example a partition limit or busy nodes. |

Write the values into `.env` (section 7): `SLURM_BIN_DIR`, and `CLUSTER_CORES_PER_NODE` / `CLUSTER_MAX_NODES` /
the walltime limits so they match the partition (`sinfo -p <H5> -o '%c %D %l'` shows cores per node, node count
and time limit). The partition, account and QOS are given to the Runner as `SBATCH_PARTITION`, `SBATCH_ACCOUNT`
and `SBATCH_QOS` ([hpc-connection.md](hpc-connection.md) section 6).

### 12.2 A separate machine as a Slurm client

A machine outside the cluster can submit jobs if it has the client commands, the cluster's configuration and
munge key, the same user accounts and the same shared file system. The HPC administrator provides the two files.

1. Install the client and munge (munge authenticates every request to the controller):

   ```bash
   sudo apt install -y slurm-client munge chrony
   sinfo -V
   ```

   The client must not be **newer** than the cluster's controller, and not more than two major releases older
   (compare with `sinfo -V` on the head node). Ubuntu 22.04 ships Slurm 21.08 and 24.04 ships 23.11. If that does
   not fit the cluster, install the same Slurm build the cluster uses instead.

2. Copy the cluster's munge key and `slurm.conf` from the head node. Ubuntu's packages read `/etc/slurm/`:

   ```bash
   sudo install -o munge -g munge -m 0400 munge.key /etc/munge/munge.key
   sudo install -o root  -g root  -m 0644 slurm.conf /etc/slurm/slurm.conf
   sudo systemctl enable --now munge chrony
   munge -n | ssh <head node> unmunge          # must print STATUS: Success (0)
   ```

   munge credentials are time-stamped, so the clocks must agree: keep chrony (or the site's NTP) running.

3. The machine must resolve the same users with the same UID and GID as the cluster, normally through the site's
   LDAP with sssd (`getent passwd mpplatform` gives the same line here and on the head node). It must also mount
   the shared file system at the same path as the compute nodes, because the backend reads the job files there.

4. The controller must be reachable: `SlurmctldPort` (6817 by default) on the controller, and `6819` on the
   slurmdbd host for `sacct`/`sreport`. `scontrol ping` checks the first.

Then continue with 12.1.

### 12.3 Installing Slurm on new Ubuntu nodes (HPC administrator)

Only for a cluster that has no scheduler yet. This is an outline of a standard installation, not a complete HPC
setup; SchedMD's [Quick Start Administrator Guide](https://slurm.schedmd.com/quickstart_admin.html) and
[accounting guide](https://slurm.schedmd.com/accounting.html) are the reference.

Before starting, every node needs:
- the same users with the same UID/GID (LDAP and sssd),
- the shared file system at the same path,
- synchronized clocks (`sudo apt install -y chrony`).

1. **munge on every node, with one key.**
   1. Install munge on every node: `sudo apt install -y munge`.
   2. On the controller, create the key if the package did not: `sudo mungekey --create`, or
      `sudo /usr/sbin/create-munge-key` on older munge.
   3. Copy `/etc/munge/munge.key` to every node (owner `munge`, mode 0400) and restart munge there.

2. **Packages.**

   ```bash
   sudo apt install -y slurmctld slurm-client          # controller (often the head node)
   sudo apt install -y slurmd                          # every compute node
   sudo apt install -y slurmdbd mariadb-server         # accounting, usually on the controller
   ```

3. **`/etc/slurm/slurm.conf`**, identical on every node. `slurmd -C` on a compute node prints its exact
   `NodeName` line. Take `RealMemory` from it, and keep it somewhat below the physical 32 GB so the operating
   system keeps some memory.

   ```ini
   ClusterName=<cluster name>
   SlurmctldHost=<controller host name>
   AuthType=auth/munge
   SlurmUser=slurm
   StateSaveLocation=/var/spool/slurmctld
   SlurmdSpoolDir=/var/spool/slurmd
   ProctrackType=proctrack/cgroup
   TaskPlugin=task/cgroup,task/affinity
   SelectType=select/cons_tres
   SelectTypeParameters=CR_Core_Memory
   JobAcctGatherType=jobacct_gather/cgroup
   AccountingStorageType=accounting_storage/slurmdbd
   AccountingStorageEnforce=associations,limits,qos

   NodeName=node[01-08] CPUs=16 RealMemory=<from slurmd -C> State=UNKNOWN
   PartitionName=<partition> Nodes=node[01-08] Default=YES MaxTime=48:00:00 State=UP
   ```

   `/etc/slurm/cgroup.conf` on every node, so that a job cannot use more cores or memory than it was given:

   ```ini
   ConstrainCores=yes
   ConstrainRAMSpace=yes
   ```

4. **Accounting.**
   1. Create a MariaDB user for slurmdbd.
   2. Write `/etc/slurm/slurmdbd.conf`: `DbdHost`, `StorageType=accounting_storage/mysql`, `StorageUser`,
      `StoragePass`. Make it owned by `slurm`, mode 0600.
   3. Start the daemons: `sudo systemctl enable --now slurmdbd slurmctld` on the controller, and
      `sudo systemctl enable --now slurmd` on the nodes.
   4. Register the cluster and the platform's account:

   ```bash
   sudo sacctmgr -i add cluster <cluster name>
   sudo sacctmgr -i add account materials Description="Materials platform"
   sudo sacctmgr -i add user mpplatform account=materials
   ```

5. **Test:** `sinfo` shows the nodes `idle`, `srun -N8 hostname` prints the eight host names, and `sacct` lists
   the job. Then continue with 12.1.

---

## 13. pymatgen

pymatgen reads structures, writes the programs' input files and parses their outputs. It is installed in three
places, from the lock files, at the same pinned version (2026.10.24):

| Environment | Installed by | Used for |
|---|---|---|
| `.venv-backend` | `requirements/backend.lock` (section 4) | uploads, checks, building the workflows, results |
| `.venv-frontend` | `requirements/frontend.lock` (section 4) | the structure viewer (Crystal Toolkit) |
| the worker environment on the shared file system | `requirements/worker.txt` | the jobs on the compute nodes |

The backend serializes each workflow and the worker environment loads it, so **the backend and the worker
environment must have the same pymatgen, atomate2, jobflow and jobflow-remote versions**. Upgrade them together,
while no calculations run.

### 13.1 The worker environment

Create it on the shared file system, at a path that is the same on the head node and every compute node:

```bash
python3.12 -m venv /opt/mpplatform/worker-env               # CHANGE to a path on the shared file system
/opt/mpplatform/worker-env/bin/pip install -r requirements/worker.txt
# without internet access:
# /opt/mpplatform/worker-env/bin/pip install --no-index --find-links requirements/wheels/linux -r requirements/worker.txt
```

Optional extras, from the comments in `worker.txt`:
- ML force fields: `mace-torch chgnet matgl`.
- Quantum ESPRESSO: QEpy, built against the cluster's QE and MPI.

Check that the versions match:

```bash
.venv-backend/bin/pip show pymatgen atomate2 jobflow-remote | grep -E '^(Name|Version)'
/opt/mpplatform/worker-env/bin/pip show pymatgen atomate2 jobflow-remote | grep -E '^(Name|Version)'
```

The jobflow-remote project file activates this environment in the workers' `pre_run`
([hpc-connection.md](hpc-connection.md) sections 4 and 6).

### 13.2 Settings: `~/.config/.pmgrc.yaml`

pymatgen finds the programs' data (VASP POTCARs, CP2K basis sets, FHI-aims species) through its settings file.
The template is [deploy/pmgrc.yaml](../deploy/pmgrc.yaml). As the service account:

```bash
mkdir -p ~/.config
cp /opt/mpplatform/app/deploy/pmgrc.yaml ~/.config/.pmgrc.yaml
nano ~/.config/.pmgrc.yaml            # set the paths; delete the programs you don't offer
```

| Key | Program | How to fill it |
|---|---|---|
| `PMG_VASP_PSP_DIR` | VASP | Convert VASP's POTCAR distribution once into pymatgen's layout: `/opt/mpplatform/worker-env/bin/pmg config -p <folder containing potpaw_PBE.54> /opt/vasp/potcars`. atomate2's input sets use the PBE_54 POTCARs, so the result must contain `POT_GGA_PAW_PBE_54/`. |
| `PMG_CP2K_DATA_DIR` | CP2K | `pmg config --cp2k <CP2K data directory> /opt/cp2k/pmg-data` |
| `AIMS_SPECIES_DIR` | FHI-aims | the `species_defaults` directory of your FHI-aims installation |

- POTCARs are licensed: keep them readable only by the accounts that may use VASP
  (`chmod -R o-rwx /opt/vasp/potcars`), and never inside `RESULTS_FILE_ROOTS`. The platform never shows or
  serves them.
- The jobs read this file **on the compute nodes**. If the service account's home is not mounted there, put the
  file on the shared file system and add `export PMG_CONFIG_FILE=<path>` to the workers' `pre_run`.
- The data directories must also be on the shared file system, at the same path everywhere.

Check, on the head node and then on a compute node. The script goes on the shared file system so the node can
read it:

```bash
CHECK=/opt/mpplatform/pmg_check.py                    # CHANGE to a path on the shared file system
cat > $CHECK <<'EOF'
from pymatgen.core import SETTINGS
print({k: SETTINGS.get(k) for k in ("PMG_VASP_PSP_DIR", "PMG_CP2K_DATA_DIR", "AIMS_SPECIES_DIR")})
from pymatgen.io.vasp import Potcar            # only if you offer VASP
print(Potcar(["Si"], functional="PBE_54").symbols)
EOF
/opt/mpplatform/worker-env/bin/python $CHECK
srun --partition=<H5> --account=<H6> -N1 -t 00:02:00 /opt/mpplatform/worker-env/bin/python $CHECK
```

`scripts/deploy/check_head_node.py` (section 11) checks the same settings and names a wrong key.

pymatgen's Materials Project client needs `PMG_MAPI_KEY`, but the platform does not use it. Users who want it in
JupyterLab set their own key with `pmg config --add PMG_MAPI_KEY <key>`. The platform's database import uses
`MATERIALS_DB_*` in `.env` instead.

---

## 14. JupyterHub

JupyterHub gives experts and administrators a JupyterLab on the cluster:
- They sign in **only through the platform**: its Lab page posts a single-use ticket to the hub.
- Each session is a Slurm job that runs **as the user's own Unix account** on a compute node. The platform
  creates those accounts in the site's LDAP.
- The hub runs as the service account, never as root. It is allowed, through one sudoers file, to start, query
  and stop jobs as the lab group's members.

The design, the account model and day-to-day operation are in [lab-operations.md](project%20overview/lab-operations.md).
This section is the installation on an Ubuntu hub host, usually the head node.

### 14.1 Before you start

| Requirement | Check |
|---|---|
| The hub host resolves the LDAP users | `getent passwd <a user>` |
| The hub host can use Slurm (section 12) | `sinfo -s` |
| Slurm accounting for the lab QOS | `sacctmgr show qos` |
| The shared file system is at the same path on the hub host and every node (`/SHARED` below, **ST1/ST2**) | `srun -N8 ls -d /SHARED/sw` |
| The same Python 3.12 path on every node (**ST3**), for the users' project environments | `srun -N8 /usr/bin/python3.12 -V` |
| The compute nodes reach the hub's API port 8081 on the hub host's cluster address (**JH1, JH7**) | after 14.6: `srun -N1 curl -s http://<hub cluster IP>:8081/hub/api` |
| A host name of its own for the lab, separate from the platform's, with a TLS certificate (**JH2, JH3**) | e.g. `lab.example.org`. User code runs in JupyterLab, so it must not share cookies with the platform. |
| The private PyPI index (**PY2**) | [private-pypi-index.md](project%20overview/private-pypi-index.md) |

On the platform side, the backend's `.env` needs the LDAP writer (`LAB_LDAP_*`, lab-operations.md section 1)
before Unix accounts can be created.

### 14.2 Software

configurable-http-proxy, the hub's proxy, is a Node.js program:

```bash
sudo apt install -y nodejs npm
sudo npm install -g configurable-http-proxy        # or from the site's npm mirror
configurable-http-proxy --version
```

If the Node.js of Ubuntu 22.04 is too old for the current configurable-http-proxy, install a current Node.js LTS
from the site's mirror or NodeSource.

The hub and the shared Jupyter environment are owned by root and read by everyone. Run these from the checkout:

```bash
INDEX=http://<PY2>/simple/                         # CHANGE
sudo python3.12 -m venv /SHARED/sw/jupyterhub/venv
sudo /SHARED/sw/jupyterhub/venv/bin/pip install --index-url $INDEX -r requirements/jupyter-hub.txt

sudo python3.12 -m venv /SHARED/sw/jupyter/2026.12/venv
sudo /SHARED/sw/jupyter/2026.12/venv/bin/pip install --index-url $INDEX -r requirements/jupyter-singleuser.txt
sudo ln -sfn /SHARED/sw/jupyter/2026.12 /SHARED/sw/jupyter/current

# JupyterLab defaults and server settings, into the shared environment:
V=/SHARED/sw/jupyter/current/venv
sudo install -D -m 0644 jupyter/config/overrides.json        $V/share/jupyter/lab/settings/overrides.json
sudo install -D -m 0644 jupyter/config/page_config.json      $V/etc/jupyter/labconfig/page_config.json
sudo install -D -m 0644 jupyter/config/jupyter_server_config.py $V/etc/jupyter/jupyter_server_config.py
```

- The platform's two packages must be on the index first: `mpp-jupyterhub` (`jupyter/hub`, built with
  `python -m build --wheel`) and `mpp-jupyterlab` (`jupyter/lab-extension`,
  [jupyterlab-extensions.md](project%20overview/jupyterlab-extensions.md)). Publishing them with
  `scripts/deploy/publish_to_private_pypi.py --apply` is an approved step.
- Without an index, install with `--no-index --find-links requirements/wheels/linux`, which contains
  `mpp-jupyterhub`. Add `--find-links <folder with the built mpp-jupyterlab wheel>`.

### 14.3 Configuration

```bash
sudo install -d -m 0750 -o root -g mpplatform /etc/mpp
sudo install -m 0640 -o root -g mpplatform jupyter/config/jupyterhub_config.py.template /etc/mpp/jupyterhub_config.py
sudoedit /etc/mpp/jupyterhub_config.py              # replace every CHANGE
sudo install -d -m 0700 -o mpplatform -g mpplatform /var/lib/jupyterhub
```

The values marked `CHANGE` in `jupyterhub_config.py`:

| Setting | Value |
|---|---|
| `hub_connect_url` | `http://<hub host's cluster IP>:8081` (JH1, JH7) |
| `platform_api_url`, `platform_lab_url`, `platform_origin` | the platform's public URL (section 10), e.g. `https://materials.example.org/api/v1` |
| `partitions` | the partitions sessions may use (JH5) |
| `slurm_bin` | `SLURM_BIN_DIR` (H13) |
| `min_uid` | the start of the platform's UID range (`LAB_LDAP_UID_MIN`) |
| `req_jupyter_env`, `shared_envs_root` | `/SHARED/sw/jupyter/current/venv`, `/SHARED/sw/envs` |
| `index_url` | read from `MPP_INDEX_URL` below |
| `base_python` | `/usr/bin/python3.12`, the same on every node (ST3) |

Secrets go into a separate root-only file that systemd reads. Generate a hub secret for the platform and the hub
(the same value on both sides) and two hub-only keys:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"     # LAB_HUB_SECRET = MPP_HUB_SECRET
openssl rand -hex 32                                              # JUPYTERHUB_CRYPT_KEY
openssl rand -hex 32                                              # CONFIGPROXY_AUTH_TOKEN
sudo install -m 0600 -o root -g root /dev/null /etc/mpp/jupyterhub.env
sudoedit /etc/mpp/jupyterhub.env
```

```ini
MPP_HUB_SECRET=<the hub secret>
JUPYTERHUB_CRYPT_KEY=<first openssl value>
CONFIGPROXY_AUTH_TOKEN=<second openssl value>
MPP_INDEX_URL=http://<PY2>/simple/
```

### 14.4 sudo, home directories and the Slurm QOS

Review both files under `hpc/admin/` before installing them, and replace `mpplatform`, `mpp-lab` and the paths
with the site's values:

```bash
sudo visudo -cf hpc/admin/sudoers-mpp-jupyterhub
sudo install -o root -g root -m 0440 hpc/admin/sudoers-mpp-jupyterhub /etc/sudoers.d/mpp-jupyterhub
sudo install -o root -g root -m 0755 hpc/admin/mpp-mkhome /usr/local/sbin/mpp-mkhome
sudo install -o root -g root -m 0644 /dev/null /etc/mpp/mkhome.conf
sudoedit /etc/mpp/mkhome.conf
```

```ini
UID_MIN=<LAB_LDAP_UID_MIN>
UID_MAX=<LAB_LDAP_UID_MAX>
HOME_PREFIX=<parent directory of the users' homes>
```

- The sudoers file allows the service account exactly three commands as members of the lab group:
  `sbatch --parsable`, a fixed `squeue` query and `scancel <id>`. It also allows `mpp-mkhome`.
- The Slurm administrator creates the QOS `lab-interactive` and, if wanted, a `lab` partition with the commands
  in [hpc/admin/slurm-qos.md](../hpc/admin/slurm-qos.md). Each platform-created user also needs an association:
  `sacctmgr -i add user <name> Account=mpp-lab`.

### 14.5 nginx for the lab's own host name

The template is [hpc/admin/nginx-jupyterhub.conf](../hpc/admin/nginx-jupyterhub.conf). It proxies to the hub on
`127.0.0.1:8010` and leaves query strings out of the access log, so tokens never land there.

```bash
sudo cp hpc/admin/nginx-jupyterhub.conf /etc/nginx/sites-available/mpp-jupyterhub
sudoedit /etc/nginx/sites-available/mpp-jupyterhub           # LAB-HOST and the certificate paths
```

The access log format is defined once in the `http {}` block. Create `/etc/nginx/conf.d/log-noquery.conf` with
the `log_format combined_noquery ...` lines from the end of the template, then:

```bash
sudo ln -s /etc/nginx/sites-available/mpp-jupyterhub /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo ufw allow from <cluster network, e.g. 10.0.0.0/24> to any port 8081 proto tcp   # hub API, nodes only
```

Only 80 and 443 (already open from section 10) and the hub API port toward the compute nodes are needed. 8010 and
8011 stay on localhost.

### 14.6 Start the hub

```bash
sudo install -m 0644 deploy/systemd/mpp-jupyterhub.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now mpp-jupyterhub
sudo systemctl status mpp-jupyterhub
sudo journalctl -u mpp-jupyterhub -f
```

This is a system unit with `User=mpplatform`, unlike the platform's user units. If the shared paths differ from
`/SHARED/...`, change `Environment=PATH` and `ExecStart` in the copy first.

### 14.7 Connect the platform

In the platform's `.env` (section 7), then restart the backend:

```ini
LAB_HUB_URL=https://lab.example.org             # the lab's own host name (JH2)
LAB_HUB_SECRET=<the hub secret>                 # the same value as MPP_HUB_SECRET
MPP_INDEX_URL=http://<PY2>/simple/
```

```bash
systemctl --user restart mpplatform-backend
.venv-backend/bin/python scripts/deploy/check_lab.py --ldap --hub --index-url http://<PY2>/simple/
```

`check_lab.py` is read-only, prints no secrets and exits with 1 if anything failed.

### 14.8 First session (canary)

Enable one administrator first:

1. **Admin → Users → (the administrator) → Unix account on the cluster**: **Preview**, then **Create account**.
2. Create the home directory: `sudo mpp-mkhome <unix name>`.
3. Add the Slurm association: `sudo sacctmgr -i add user <unix name> Account=mpp-lab`.
4. On the platform's Lab page, click **Open JupyterLab**, choose a small session, and wait for the job to start.
   `squeue -n jhub-<unix name>` shows it.
5. In a JupyterLab terminal, `id` must show the user's own account. Then create a project environment in the
   Package Manager, stop the server, and check that the job has left `squeue`.

Only then enable the experts.

| Symptom | Likely cause and fix |
|---|---|
| **Open JupyterLab** is missing on the Lab page | `LAB_HUB_URL` or `LAB_HUB_SECRET` not set, or the backend not restarted. |
| The hub refuses the login | The user is not an expert or administrator, has no active Unix account, or `MPP_HUB_SECRET` differs from `LAB_HUB_SECRET`. |
| `sudo: a password is required` in the hub log | The sudoers file is missing, or the user is not in the lab group (`id <user>`). |
| The session times out while starting | The job waited in the queue longer than `start_timeout` (600 s): `squeue -j <id> -o %R` shows why. |
| The job runs, but the hub never sees the server | The node cannot reach `hub_connect_url` (port 8081, firewall). |
| `configurable-http-proxy: not found` | npm installed it outside the unit's `PATH`: `which configurable-http-proxy`, then adjust `Environment=PATH`. |

---

## 15. Operation

### Restart, logs and status

```bash
systemctl --user restart mpplatform-backend mpplatform-frontend mpplatform-ws
systemctl --user status 'mpplatform-*'
journalctl --user -u mpplatform-frontend --since "1 hour ago"
sudo systemctl status mongod nginx
```

### Upgrades

1. Let running calculations finish, then stop the Runner: `systemctl --user stop mpplatform-runner`.
2. Update the checkout (`git pull`, or unpack the new archive).
3. Reinstall the environments from the lock files (section 4).
4. Load new programs and properties: `.venv-backend/bin/python backend/manage.py seed_catalog --update`.
   This overwrites admin edits to the default catalog entries.
5. If the workflow packages changed, update the worker environment to the same versions
   ([hpc-connection.md](hpc-connection.md) section 4).
6. Restart the services and the Runner, then run `check_head_node.py`.

### Backups

- MongoDB: `materials_platform` (users, calculations, catalog) and `jobflow_remote` (queue and results).
- `.env`, the project file `~/.jfremote/mp_prod.yaml` and `PYLAB_ROOT` (the Python Lab's notebooks and data).
- JupyterHub: `/etc/mpp/` and `/var/lib/jupyterhub/jupyterhub.sqlite`
  ([lab-operations.md](project%20overview/lab-operations.md) section 9). Users' projects live in their home directories.

---

## 16. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `python3.12: command not found` | Section 2: on 22.04 add the deadsnakes PPA. |
| pip tries to compile a package and fails | Missing build tools (`build-essential`, `python3.12-dev`), or the package has no wheel for this platform. Install offline from `requirements/wheels/linux` (section 4.2). |
| `apt update`: the MongoDB repository has no Release file | MongoDB does not publish packages for this Ubuntu release (section 5.1). |
| The backend exits at once with `ImproperlyConfigured` | A required production setting is missing or invalid; the message names it (section 7). |
| Every page says the backend is unreachable, and the backend log shows `301` responses | `SECURE_SSL_REDIRECT=false` is missing (section 7). |
| `DisallowedHost` in the backend log | Add the public host name and `127.0.0.1` to `DJANGO_ALLOWED_HOSTS`. |
| Login works, but the session ends at once | The site is opened over plain HTTP: production uses secure cookies. Open it through nginx with HTTPS. |
| The Python Lab does not connect | `mpplatform-ws` not running, the `/ws/` block missing in nginx, or `FRONTEND_PYLAB_WS_URL` not set to `same-origin`. |
| `systemctl --user`: "Failed to connect to bus" | Set `XDG_RUNTIME_DIR` (section 9), or log in as the service account over SSH. |
| The services stop when you log out | `loginctl enable-linger mpplatform` was not run (section 9). |
| `502 Bad Gateway` from nginx | The frontend or daphne is not running: `systemctl --user status 'mpplatform-*'`. |
| `ServerSelectionTimeoutError` or `Authentication failed` | MongoDB is not running (`sudo systemctl status mongod`), or the user, password or `authSource=admin` in `MONGODB_URI` is wrong. |
| Calculations stay **queued** | No Runner: in development use `dev_runner.py` (section 6), in production see [hpc-connection.md](hpc-connection.md) section 11. |

---

## 17. Security checklist

- Run every service as the unprivileged service account, never as root or as a personal account.
- `chmod 600` on `.env` and on the project file: both contain passwords.
- MongoDB listens on `127.0.0.1` with `authorization: enabled`.
- Only nginx (80, 443) and SSH are open in the firewall.
- JupyterHub runs as the service account with the sudoers file of section 14.4 only; `/etc/mpp/jupyterhub.env`
  is root-only (0600), and the lab has its own host name.
- POTCARs and other licensed data are readable only by the accounts allowed to use them (section 13.2).
- Keep `APP_ENV=production` on any machine that other people use: unvalidated properties stay hidden and
  production refuses to start with missing secrets.
