# Infrastructure assessment (Phase 0)

Run this before JupyterLab, JupyterHub or LDAP account creation is configured. It collects the real
values of the cluster, the LDAP directory and the private PyPI, so that nothing in later phases is
guessed. The scripts are **read-only**: they run reporting commands and read files the current user
can already read. They never print passwords or tokens.

The scripts and this document fill section 7 of [deployment-variables.md](deployment-variables.md)
(rows PY, LD, JH, ST).

## 1. On the head (login) node, as a normal user

```bash
cd <checkout>/hpc/assess
python3 assess_cluster.py \
    --path "$HOME" --path <candidate shared path, e.g. /shared> \
    --group <lab group, if it exists> \
    --pypi-url http://<pypi-host>:<port> \
    --platform-url <platform backend URL as seen from the cluster> \
    --ldap-uri ldaps://<ldap-host> \
    --json cluster.json | tee cluster.txt
```

It reports the following:

| Area | What it reports |
|---|---|
| System | Ubuntu version and the Python interpreters found (looking for 3.12). |
| Slurm | Version, allow-listed `scontrol show config` keys (select/task/cgroup plugins, accounting enforcement), every node's `CPUTot` and `RealMemory` (to confirm 8 × 16 cores and the usable memory of the 32 GB nodes), partitions, `cgroup.conf` `Constrain*` settings, QOS and associations. |
| Identity | `getent` for you and `--sample-user`, `--group` lookups, UID ranges in use (counts only, no names), which directory client runs (sssd/nslcd), `nsswitch.conf`, and the **allow-listed, non-secret** keys of `sssd.conf`/`ldap.conf`/`nslcd.conf` when they are readable without root (URIs, search bases, id ranges). `sssd.conf` is normally root-only, which is expected. |
| Storage | Shared mounts (NFS/Lustre/BeeGFS/GPFS/CephFS), whether `$HOME` is on one, free space of each `--path`, quota tools. |
| Web and software | nginx and its site names, `listen` lines and certificate paths (paths only), listening ports, Node/npm, configurable-http-proxy/traefik, an existing JupyterHub, Lmod, conda/uv, Apptainer. |
| Network | The private PyPI's `/` and `/simple/`, the platform's `/api/v1/health/`, TCP to the LDAP servers, and whether pypi.org is reachable. |

Options that are off by default (ask first):

| Option | What it does |
|---|---|
| `--lock-test` | Creates and removes one empty file in each `--path` to test file locking (NFS). |
| `--with-srun` | Submits **one 2-minute, 1-task Slurm job** running `assess_node.sh` on a compute node. It checks that accounts resolve to the same UID/GID there, the shared mounts, the Python 3.12 path, and whether the node reaches the PyPI host, the platform and LDAP. |

## 2. On the private PyPI host, as the account that runs `http.server`

Copy `hpc/assess/assess_pypi_host.py` **and** `jupyter/pypi_index/mpp_simple_index.py` into one folder,
then:

```bash
python3 assess_pypi_host.py --json pypi.json | tee pypi.txt          # finds the running server and its root
python3 assess_pypi_host.py --root <docroot> --json pypi.json         # if it cannot find the root itself
python3 mpp_simple_index.py --root <docroot> --dry-run | tail -20     # what the index would contain; writes nothing
```

`assess_pypi_host.py` reports the following:

- **How the server is started:** command line, port, bind address, document root, and any systemd
  unit or cron line.
- **The repository:** package directories and file kinds, names that need normalization, directories
  that are the same project, and files under another project's directory.
- **Anything that would clash with the index:** a `simple` directory, or an `index.html` that hides a
  directory listing.
- **Space and access:** free space, and whether the account can write the index.
- **Python Lab packages:** which of `jupyterlab`, `jupyterhub`, `batchspawner`, `ipykernel` and the
  build backends are already there.

## 3. Send back

Send `cluster.txt`, `cluster.json`, `pypi.txt`, `pypi.json` and the generator's dry-run output. They
contain host names, paths and group names but no secrets. Read them before sending if your site
treats host names as confidential.

## 4. Questionnaire (cannot be detected automatically)

| # | Question |
|---|---|
| LD1–LD3 | LDAP server type (OpenLDAP, 389 DS, FreeIPA, Active Directory); the URI(s); the users and groups base DNs. |
| LD4 | A UID/GID range the platform may use for the accounts it creates, which no other system allocates from. |
| LD5 | Can the admin create a bind account that may **only** add and modify entries in the users and groups OUs (an example ACL comes in Phase 3)? Its password is put on the platform host by the admin and never sent to us. |
| LD6 | Name of the group whose members may start JupyterLab sessions. |
| LD7 | Should platform-created accounts also log in by SSH (needs a password policy), or only through the platform (locked password)? |
| ST1–ST5 | Where user areas, shared software, shared group folders and datasets should live, which filesystem, quotas, and who creates home directories today. |
| JH1–JH3 | Which machine runs the hub, the lab domain (a **separate origin** from the platform, e.g. `lab.<domain>`), and the TLS certificate and how it is renewed. |
| JH5 | Is there, or may there be, a partition or QOS for interactive sessions, and what limits? |
| — | Can the build machine reach the npm registry (needed to build the JupyterLab extensions in Phase 2)? |
| — | Where the current Python Lab data lives (`PYLAB_ROOT`), for the migration in Phase 5. |
| — | Backups of user areas: which policy already covers the shared filesystem? |

## 5. What happens next

- With the answers filled in, the first real run of the index generator on the PyPI host and its timer
  are installed **with your approval** (see [private-pypi-index.md](private-pypi-index.md)).
- Phase 2 builds the JupyterLab theme and extensions.
- Phase 3 adds LDAP account creation, using the values above.

Every change to a live system (PyPI host, LDAP, sudoers, nginx, Slurm, systemd) is a separate,
approved step with a dry run first.

## Tests

```bash
.venv-backend/Scripts/python -m pytest tests/tools/test_assess.py
```

The tests cover secret redaction (sssd/nslcd bind passwords, URL credentials), the Slurm/identity/mount
parsers, a full run that writes nothing but the JSON file, and the PyPI repository inspection.
