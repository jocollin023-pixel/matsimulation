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

4. Fill `LAB_LDAP_*` in the backend `.env` (see `.env.example` and docs/deployment-variables.md LD1–LD7). Use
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
