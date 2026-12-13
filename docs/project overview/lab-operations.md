# JupyterLab on the cluster: operations

The pieces and the docs that cover them:

| Piece | Where | Doc |
|---|---|---|
| Private PyPI index (PEP 503 generator) | `jupyter/pypi_index/` | [private-pypi-index.md](private-pypi-index.md) |
| JupyterLab extension (themes, panels, Package Manager) | `jupyter/lab-extension/` | [jupyterlab-extensions.md](jupyterlab-extensions.md) |
| Platform side: Unix accounts, hand-off, tokens, lab audit | `backend/apps/labhub/`, `backend/integrations/ldap/` | this page, sections 1–3 |
| Hub: JupyterHub + BatchSpawner on Slurm | `jupyter/hub/`, `hpc/admin/` | this page, sections 4–7 |

Nothing here changes a live system by itself. Every command that touches LDAP, sudoers, nginx, Slurm or the
PyPI host is something an administrator runs, after reviewing it.

## 1. Accounts: one platform account and one Unix account per person

* People sign in to the **platform**. JupyterLab is open to **experts and administrators**, and platform
  administrators are also hub administrators.
* Each of them gets a personal **Unix account** that the platform creates in the site's **LDAP** directory. The
  eight nodes resolve it through sssd/nslcd, so the UID and GID are the same everywhere. JupyterLab and the user's
  Slurm jobs run **as that account**, which gives OS-level isolation between users.
* The platform writes to LDAP using **one service account** the administrators created. Its bind password lives
  only in the backend's `.env` (mode 0600) and is never logged or shown.

### Setting up LDAP (once, by the LDAP administrators)

1. Reserve a UID/GID range for platform-created accounts that does not overlap existing users, groups or the
   sssd `min_id`/`max_id` limits. The assessment (`hpc/assess/assess_cluster.py`) reports the ranges in use.
2. Create the lab group, e.g. `cn=mpp-lab,ou=groups,...` (posixGroup with its own gidNumber). Its members may
   start JupyterLab through the hub (section 5).
3. Create the service account with an ACL that allows it to **add** entries under the users and groups subtrees,
   **modify** `memberUid` of the lab group, and **modify** `loginShell`/`shadowExpire` (or `nsAccountLock`) of
   the accounts it created. It needs nothing else. Example for OpenLDAP (`olcAccess`, adapt to your DNs):

   ```
   to dn.subtree="ou=people,dc=example,dc=org" attrs=entry,children,objectClass,uid,cn,sn,uidNumber,gidNumber,homeDirectory,loginShell,shadowExpire
      by dn.exact="cn=mpplatform,ou=services,dc=example,dc=org" write by * break
   to dn.subtree="ou=groups,dc=example,dc=org" attrs=entry,children,objectClass,cn,gidNumber,memberUid
      by dn.exact="cn=mpplatform,ou=services,dc=example,dc=org" write by * break
   ```

4. Fill `LAB_LDAP_*` in the backend `.env` (see `.env.example` and docs/project overview/deployment-variables.md LD1–LD7). Use
   `ldaps://` or STARTTLS with `LAB_LDAP_CA_FILE`; certificates are always verified.

FreeIPA and Active Directory manage POSIX attributes through their own APIs and are **not** supported by this
LDAP writer. Tell us if the site uses one of them.

### Creating, locking, unlocking (platform administrators)

On **Admin → Users → (user) → Unix account on the cluster**:

* **Preview** (a dry run) shows the name, the UID/GID and the three LDAP changes, without writing anything.
* **Create account**:
  * The name is the platform username when it is a valid POSIX name and free; otherwise the administrator types
    one.
  * The UID is the next free number of the range. It is checked against LDAP and reserved atomically in MongoDB,
    so concurrent requests cannot collide. GID = UID (a user-private group).
  * The account is added to the lab group.
  * If LDAP fails, the record stays as `failed` with the same name and number, and **Retry** reuses them.
* **Lock / Unlock**:
  * Locking sets the shell to `nologin` and the account expiry, and revokes the user's JupyterLab tokens.
  * Disabling a platform user locks their account automatically (`LAB_LOCK_ON_DISABLE=true`).
* Accounts are **never deleted** by the platform, and names and numbers are never reused.

The same operations exist as an API (`/api/v1/lab/admin/users/<id>/hpc-account/`, `.../lock/`). Every one is
recorded in the audit log: `hpc_account.created`, `hpc_account.failed`, `hpc_account.locked`, `hpc_account.unlocked`.

### Home directories

LDAP does not create home directories. Unless the site already does this (`pam_mkhomedir`/oddjob on the hub host),
the administrators create them with `hpc/admin/mpp-mkhome <name>`, or through the single sudoers rule documented
in section 5.

## 2. From the platform to the hub: hand-off tickets

1. On the platform's Lab page the user clicks **Open JupyterLab**. The platform checks the following: the user is an
   expert or admin, the lab is configured, and the user's Unix account is active. It then issues a **ticket**
   (random, 60 s, single use, stored only as SHA-256).
2. The browser **posts** the ticket to `<LAB_HUB_URL>/hub/mpp-login` in a form, in a new tab, so the ticket never
   appears in a URL or a log.
3. The hub redeems the ticket server to server (`POST /api/v1/lab/hub/redeem/`, HMAC-signed). It receives the
   user's Unix name, UID/GID, home, admin flag and the lab policy, plus a **service token** for that JupyterLab.

The hub's calls are signed with `LAB_HUB_SECRET` as HMAC-SHA256 over the timestamp, nonce, method, path and body.
Requests older than 60 s and replayed nonces are refused. During a rotation, set the new value in
`LAB_HUB_SECRET` and the old one in `LAB_HUB_SECRET_PREVIOUS` on the platform, update the hub, then clear the
previous value.

| Hub endpoint (`/api/v1/lab/hub/…`) | Purpose |
|---|---|
| `POST redeem/` `{ticket}` | identity + token + policy |
| `GET users/<unix name>/` | still allowed? (the authenticator's `refresh_user`) |
| `POST tokens/renew/` `{token}` | a fresh token for a running server; the old one is revoked |
| `POST tokens/revoke/` `{unix_username}` | revoke all of a user's lab tokens (hub admin "stop") |
| `GET policy/` | session limits (cores, memory, hours, environment size) |

## 3. Service tokens: what a JupyterLab may do on the platform

* Format `mpt_…`, sent as `Authorization: MppToken <token>`. Only the hash is stored. Tokens expire after
  `LAB_TOKEN_TTL_HOURS` (12 h by default).
* **Deny by default**: a token authenticates only the (method, path) pairs of its scope. The scope covers reading
  the user's calculations and results, validating, estimating, planning and submitting calculations, reading and
  uploading materials, the program catalog, the cluster summary, and posting lab audit events. Every other endpoint
  answers **403** to a token, including account, admin and launch endpoints and any endpoint added later.
  `tests/backend/test_labhub.py` checks every URL of the platform, and checks that the list equals the JupyterLab
  extension's proxy list.
* All platform rules still apply, because the request runs as the user: approval, quotas, ownership and
  idempotency.
* Tokens are revoked automatically when:
  * the user is disabled, or demoted to the `user` role;
  * the user changes their password, or an administrator resets it;
  * the user logs out of the platform session the lab was started from;
  * their Unix account is locked;
  * the hub revokes them.
* Inside JupyterLab the server extension removes the token from its environment at start-up. Kernels and terminals
  never see it.

Lab audit: package operations, submissions and imports done in JupyterLab arrive as `lab.<action>` entries
(`lab.package.install`, `lab.calculation.submit`, …) in **Admin → Audit logs**, next to `lab.launch` and
`lab.login`.

### Lab policy (Admin → Policies)

| Policy | Default | Meaning |
|---|---|---|
| JupyterLab cores per session | 4 | at most the cores of a node (16) |
| JupyterLab memory per session | 16 GB | leave room for the node's own processes (nodes have 32 GB) |
| JupyterLab session length | 8 h | Slurm walltime of the session |
| Project environment size | 4096 MB | per-project Python environment limit in the Package Manager |

The hub reads these values when it spawns a session (section 5).

## 4. Shared storage layout

All paths are on the shared filesystem, mounted at the **same path on every node and on the hub host**.
`/SHARED` below stands for the site's path (ST1/ST2).

| Path | Owner / mode | Holds |
|---|---|---|
| `<home>/<user>/` (from LDAP `homeDirectory`) | user, 0700 | personal files; JupyterLab starts here |
| `<home>/<user>/mpp/projects/<project>/` | user, 0700 | `project.json`, `notebooks/`, `data/`, `results/`, `envs/default/` (the project's own venv), `envs/.mpp/ops/` (Package Manager logs) |
| `<home>/<user>/.local/share/jupyter/kernels/mpp-<project>/` | user | kernels of the project environments |
| `/SHARED/groups/<group>/` | root:`<group>`, 2770 (setgid) | **shared files** of a research group (group-writable; new files inherit the group) |
| `/SHARED/datasets/` | root, 0755 | read-only reference data |
| `/SHARED/sw/jupyter/<release>/venv/` | root, 0755 | the shared Jupyter environment (`requirements/jupyter-singleuser.txt`); `current` → the active release |
| `/SHARED/sw/envs/<name>/` | root, 0755 | **shared environments** curated by administrators; listed read-only in the Package Manager |
| `/SHARED/sw/jupyterhub/venv/` | root, 0755 | the hub (`requirements/jupyter-hub.txt`), on the hub host or shared |

Users can use the shared environments and group folders, and can build their own per-project environments.
Group folders use ordinary Unix groups (posixGroup in LDAP). The administrators add members, either with their
LDAP tools or with `AccountDirectory.add_to_group` from a Django shell.

### A shared environment (administrators)

```bash
python3.12 -m venv /SHARED/sw/envs/materials-2026.12
/SHARED/sw/envs/materials-2026.12/bin/pip install --index-url http://<PY2>/simple/ ipykernel pymatgen ase phonopy
/SHARED/sw/envs/materials-2026.12/bin/python -m ipykernel install --prefix /SHARED/sw/jupyter/current/venv \
    --name shared-materials-2026.12 --display-name "Materials 2026.12 (shared)"
```

## 5. The hub (administrators, on the hub host)

Prerequisites, from the assessment:
* The hub host resolves LDAP users (`getent passwd <user>`).
* It can run `sbatch`, `squeue` and `scancel`.
* It reaches the platform API over HTTPS.
* The compute nodes reach the hub's API port (JH7).
* Node is available for configurable-http-proxy (JH4).

1. **Service account**: the hub runs as `mpplatform`, the same admin-created account, **never as root**.
2. **Software**:

   ```bash
   python3.12 -m venv /SHARED/sw/jupyterhub/venv
   /SHARED/sw/jupyterhub/venv/bin/pip install --index-url http://<PY2>/simple/ -r requirements/jupyter-hub.txt
   npm install -g configurable-http-proxy          # or from the site's npm mirror
   python3.12 -m venv /SHARED/sw/jupyter/2026.12/venv
   /SHARED/sw/jupyter/2026.12/venv/bin/pip install --index-url http://<PY2>/simple/ -r requirements/jupyter-singleuser.txt
   ln -sfn /SHARED/sw/jupyter/2026.12 /SHARED/sw/jupyter/current
   # JupyterLab defaults and server settings into the shared environment:
   cp jupyter/config/overrides.json   /SHARED/sw/jupyter/current/venv/share/jupyter/lab/settings/
   cp jupyter/config/page_config.json /SHARED/sw/jupyter/current/venv/etc/jupyter/labconfig/
   cp jupyter/config/jupyter_server_config.py /SHARED/sw/jupyter/current/venv/etc/jupyter/
   ```

   Build `mpp-jupyterhub` (`jupyter/hub`) and `mpp-jupyterlab` (`jupyter/lab-extension`), then publish both to the
   private PyPI with `scripts/deploy/publish_to_private_pypi.py --apply` (approval).
3. **Configuration**:
   * `/etc/mpp/jupyterhub_config.py` comes from `jupyter/config/jupyterhub_config.py.template` (fill every
     `CHANGE`).
   * `/etc/mpp/jupyterhub.env` (root, 0600) holds `MPP_HUB_SECRET` (= the platform's `LAB_HUB_SECRET`),
     `JUPYTERHUB_CRYPT_KEY` and `CONFIGPROXY_AUTH_TOKEN`, plus `MPP_INDEX_URL` (the private PyPI's
     `/simple/` URL, the same value as in the platform's `.env`; the spawner passes it to every session).
   * Create `/var/lib/jupyterhub`, owned by mpplatform with mode 0700.
4. **sudo**: review `hpc/admin/sudoers-mpp-jupyterhub`, then
   `visudo -cf … && install -m 0440 … /etc/sudoers.d/mpp-jupyterhub`. It allows only `sbatch --parsable`,
   `squeue -h -j <id> -o '%T %B'` and `scancel <id>`, only as members of the lab group, plus `mpp-mkhome`.
5. **Homes**: `install -m 0755 hpc/admin/mpp-mkhome /usr/local/sbin/`, plus `/etc/mpp/mkhome.conf`
   (UID range, home prefix).
6. **Slurm**: the QOS and partition from `hpc/admin/slurm-qos.md`.
7. **HTTPS**: `hpc/admin/nginx-jupyterhub.conf` on the lab's **own origin** (JH2), using the site's certificate
   (JH3). Query strings are not logged.
8. **Service**: install `deploy/systemd/mpp-jupyterhub.service` as `/etc/systemd/system/`, then
   `systemctl daemon-reload && systemctl enable --now mpp-jupyterhub`.
9. **Platform**: set `LAB_HUB_URL=https://<JH2>` and `LAB_HUB_SECRET` in the backend `.env`, then restart the
   backend. The Lab page then offers **Open JupyterLab** (section 2).
10. **Canary**: enable one administrator first.
    1. Create their Unix account (section 1) and run `mpp-mkhome <name>`.
    2. Open JupyterLab, check `id` in a terminal, create a project environment, then stop the server.
    3. Check `squeue` and the hub log.

    Only then enable the experts.

What happens on **Start**:
1. The hub checks with the platform that the user is still allowed, renews the token and reads the policy.
2. The form offers only the session sizes the policy allows.
3. The spawner checks that the UID matches the platform's record, then runs
   `sudo -E -u <user> sbatch --parsable` with values it has validated.
4. The job (`jhub-<user>`) starts JupyterLab from the shared environment, as the user, on one node.
5. The idle culler stops servers that have been unused for 1 h.
6. Stopping a server revokes its platform token.

## 6. Calculations from JupyterLab

JupyterLab sessions are for analysis and preparation, not for production runs. Multi-node calculations (VASP, QE,
…) are submitted from the **Simulation Center** panel through the platform (`calculations/plan/`, `submit/` with an
`Idempotency-Key`). They therefore go through the same validation, approval, quotas and workers as submissions
from the web interface, and appear in the user's calculation list. Users can also run their own `sbatch` jobs
from the JupyterLab terminal, as their own account under the site's normal Slurm limits.

An own job from a project (save it as `jobs/run.sbatch` and submit it with `sbatch jobs/run.sbatch` in the
terminal). The HPC Monitor panel lists it next to the JupyterLab session:

```bash
#!/bin/bash
#SBATCH --job-name=si-phonons
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=16
#SBATCH --mem=28G
#SBATCH --time=04:00:00
#SBATCH --output=%x-%j.log
source ~/mpp/projects/silicon-study/envs/default/bin/activate      # the project's environment
srun python analyse.py
```


## 7. Quotas and limits

| Resource | Enforced by | Where to set |
|---|---|---|
| Session cores / memory / hours | the hub (form + validation), Slurm QOS, cgroups | Admin → Policies (`lab_*`); `hpc/admin/slurm-qos.md` |
| Sessions per user | JupyterHub (one server per user), QOS `MaxJobsPerUser=1` | hub config; QOS |
| Lab share of the cluster | QOS `GrpTRES` | `hpc/admin/slurm-qos.md` |
| Project environment size | Package Manager (`max_env_mb`), filesystem quota | Admin → Policies; filesystem |
| Disk space per user | filesystem quotas (e.g. XFS project quotas, ST4) | storage administrators |
| Package operation time | Package Manager (`op_timeout`, 20 min) | `jupyter_server_config.py` |
| Calculations | the platform's existing policies | Admin → Policies |

Disk quota example (XFS user quotas on the home filesystem; adapt to the site):
`xfs_quota -x -c 'limit bsoft=45g bhard=50g <user>' /SHARED`.

## 8. Migrating notebooks from the old Python Lab

The old Python Lab (Monaco notebooks inside the platform) stays available until its removal is approved. Its
notebooks move to JupyterLab as follows:

1. **Dry run**, on the platform host: `python backend/manage.py migrate_pylab` (optionally `--user alice`, which
   can be repeated). It lists each user's projects, notebooks and data files, and reports problems such as missing
   files. Nothing is written.
2. **Export**: `python backend/manage.py migrate_pylab --export /SHARED/migration/pylab-2026-12`.
   * The command writes one bundle per user. Each bundle has `manifest.json` with SHA-256 hashes, the projects in
     the JupyterLab format, notebooks at the project root (so `data/...` paths keep working), and the data files.
   * Notebooks of the very first Python Lab (cells in MongoDB) are converted to `.ipynb`.
   * Sources are only read, an existing bundle folder is never overwritten, and the export is audited
     (`pylab.exported`).
   * Give each user's folder to that user: `chown -R alice: …/alice && chmod -R go-rwx …/alice`.
3. **Import, as the user**, from a JupyterLab terminal:
   `python3 /SHARED/sw/mpp/import_pylab_bundle.py /SHARED/migration/pylab-2026-12/alice` (a dry run), then add
   `--apply`.
   * Every file is checked against the manifest. Nothing is overwritten: an existing project gets a `-migrated`
     suffix.
   * The script refuses to run as root, and refuses a bundle that belongs to someone else.
4. **Verification**: the user opens the migrated notebooks, chooses a kernel (for example the project's
   environment) and confirms.
5. **Removal** of the old Python Lab code is a separate, approved change, made after all users have confirmed. It
   covers `backend/apps/pylab`, `backend/engines/jupyter`, the Channels/daphne WebSocket service and the Monaco
   assets. Keep the export folder as the archive.

### Package Manager of the old Python Lab

Until the old Python Lab is removed, its `/lab` page has its own Package Manager: a **Packages** card and a
**Package manager** window. In the window you can browse and search the private index, view versions, install,
update and remove packages, and follow the progress.

* **One environment per project.** Each project gets a venv in `<PYLAB_ROOT>/envs/<owner>/<project>/default`.
  * It sits outside the project folder, so the Files card, the project size limit and the export do not include it.
  * It is built from `PYLAB_BASE_PYTHON`. The default is the backend's Python.
  * `requirements.in` and a hashed `requirements.lock` are kept in the project folder.
* **Packages come only from `MPP_INDEX_URL`.**
  * pip runs from an argument list, with `--index-url` and with configuration files ignored.
  * pip runs without the backend's environment variables (secrets).
  * Size limit: `PYLAB_MAX_ENV_MB`. Time limit: `PYLAB_PACKAGE_TIMEOUT_SECONDS`.
  * Only one operation runs at a time per environment.
  * Every operation is audited as `pylab.package.<op>`.
* **Kernels.**
  * When the environment exists, the project's notebooks run on a kernelspec `pylab-<hash>`. It uses the same
    `launcher.py` limits as the default kernel.
  * Open notebooks reconnect by themselves when the environment is created or deleted.
  * The default kernel sets `PIP_NO_INDEX=1`, so `%pip install` cannot change the backend's Python.
* **Code.** The environment logic is the JupyterLab Package Manager's (`mpp_jupyterlab/envs.py`).
  `backend/apps/pylab/packages.py` adapts it.

## 9. Checks, monitoring and maintenance

### Health check

```bash
python scripts/deploy/check_lab.py                       # settings, MongoDB indexes, accounts, tokens
python scripts/deploy/check_lab.py --ldap --hub --index-url http://<PY2>/simple/
```

The check is read-only and never prints secrets (only their length). It exits with 1 if anything failed. Run it
after every change to the lab configuration, and from monitoring (for example daily). Also run
`mpp_simple_index.py --check` on the PyPI host (exit 1 = stale index), and `systemctl is-active mpp-jupyterhub`
on the hub host.

### Backups

| What | Where | How |
|---|---|---|
| Unix account records, tokens, audit | platform MongoDB (`app_lab_*`, `app_audit_logs`) | the platform's existing MongoDB backup |
| Hub state | `/var/lib/jupyterhub/jupyterhub.sqlite` and the cookie secret | nightly copy (`sqlite3 … ".backup …"`); losing it only signs users out |
| Users' projects and environments | home directories on shared storage | the site's storage backup; environments can be rebuilt from `requirements.lock` |
| LDAP | the directory | the site's LDAP backup (accounts are created only there) |

### Upgrades and rollback

* Shared Jupyter environment: build a new release next to the old one (`/SHARED/sw/jupyter/<new>/venv`), test it
  with one user (`c.MppSlurmSpawner.req_jupyter_env` override), then switch the `current` link. To roll back,
  point the link back. Running sessions keep their release until restarted.
* Hub: `pip install mpp-jupyterhub==<new>` into the hub venv, then `systemctl restart mpp-jupyterhub`. Running
  sessions survive a hub restart. To roll back, reinstall the previous version.
* Platform: the lab endpoints are part of the backend release. The MongoDB indexes are created by
  `manage.py setup_indexes` and are never dropped.

### Secret rotation

| Secret | Rotation |
|---|---|
| `LAB_HUB_SECRET` / `MPP_HUB_SECRET` | platform: new value in `LAB_HUB_SECRET`, old one in `LAB_HUB_SECRET_PREVIOUS`, restart; hub: new `MPP_HUB_SECRET`, restart; platform: clear the previous value |
| `LAB_LDAP_BIND_PASSWORD` | change it in LDAP, update `.env`, restart the backend |
| `JUPYTERHUB_CRYPT_KEY` | `JUPYTERHUB_CRYPT_KEY="<new>;<old>"`, restart; users' stored tokens re-encrypt at next login |
| Users' lab tokens | short-lived (12 h), renewed at every start; revoke all of a user's with Admin → Users → Lock, or `POST lab/hub/tokens/revoke/` |

### Capacity (8 nodes × 16 cores × 32 GB)

With the default policy (4 cores, 16 GB per session) a node holds 2 sessions by memory. The suggested QOS
`GrpTRES=cpu=32,mem=56G` keeps the lab to about 2 nodes' worth of resources, so 3–4 concurrent sessions, leaving
6 nodes for calculations. Watch `squeue -q lab-interactive` and adjust the QOS and policy together.

### Security checklist

- [ ] The lab has its own origin (JH2) with a valid certificate. HSTS is on. The platform sends
      `frame-ancestors 'none'`.
- [ ] `LAB_HUB_SECRET` is ≥ 32 random characters, in `.env` and `/etc/mpp/jupyterhub.env` only (mode 0600).
- [ ] The hub runs as `mpplatform`, not root. sudoers allows only `sbatch`/`squeue`/`scancel` as `%mpp-lab`,
      plus `mpp-mkhome`.
- [ ] The LDAP service account can write only the users/groups subtrees. LDAP uses `ldaps://` or STARTTLS with
      certificate verification.
- [ ] The UID range is reserved and does not overlap existing accounts (`check_lab.py --ldap`).
- [ ] Slurm QOS `lab-interactive` and cgroups enforce session limits, whatever the hub sends.
- [ ] Package Manager installs only from the private index (`--index-url`, `PIP_CONFIG_FILE=/dev/null`). Publish
      to that index only through `publish_to_private_pypi.py` (no same-name, different-content files).
- [ ] Platform tokens: scope matrix test passes (`tests/backend/test_labhub.py`). Revocation on
      disable/demote/password/logout/lock is verified (same file).
- [ ] Audit: `hpc_account.*`, `lab.launch`, `lab.login`, `lab.package.*`, `lab.calculation.*`, `pylab.exported`
      appear in Admin → Audit logs.
- [ ] Idle culler is running (sessions stop after 1 h idle). Home directories are 0700.
