# Running the platform in production

How the production services are put together, how to tune them, and the routine operations. The
installation itself is in [setup-single-node.md](../setup-single-node.md) and
[setup-cluster.md](../setup-cluster.md).

## 1. Processes

| Service (systemd user unit) | Program | Listens on | Config |
|---|---|---|---|
| `mpplatform-backend` | gunicorn → Django REST (`backend.config.wsgi`) | 127.0.0.1:8000 | `deploy/gunicorn/backend.conf.py`, `.env` |
| `mpplatform-frontend` | gunicorn → Dash (`frontend.wsgi`) | 127.0.0.1:8050 | `deploy/gunicorn/frontend.conf.py`, `.env` |
| `mpplatform-ws` | daphne → Django Channels (Python Lab WebSockets) | 127.0.0.1:8001 | `.env` |
| `mpplatform-runner` | jobflow-remote Runner (`jf runner start`) | none | `site/generated/runner.env`, `site/generated/jfremote/mp_prod.yaml` |
| nginx (system) | HTTPS reverse proxy | 80 → 443 | `site/generated/nginx-mpplatform.conf` |
| MongoDB (system) | application database, job queue, jobstore | 127.0.0.1:27017 | `/etc/mongod.conf` |

`scripts/setup/configure.py` renders the units, the nginx site, the Runner environment and the
jobflow-remote project from `site/site.conf` into `site/generated/`. After changing `site.conf` or
a template:

```bash
python3 scripts/setup/configure.py
cp site/generated/systemd/mpplatform-*.service ~/.config/systemd/user/ && systemctl --user daemon-reload
sudo install -m 0644 site/generated/nginx-mpplatform.conf /etc/nginx/sites-available/mpplatform \
  && sudo nginx -t && sudo systemctl reload nginx
systemctl --user restart mpplatform-backend mpplatform-frontend mpplatform-runner
```

Restart the Runner after any change to the jobflow-remote project (workers, `pre_run`/`post_run`,
exec configs). The Runner reads the project only at start-up.

## 2. Web tuning

`deploy/gunicorn/mpp_gunicorn_common.py` holds the shared settings:

- **gthread workers.** Most requests wait on MongoDB, the backend API or jobflow-remote, so threads
  inside a few processes serve concurrent users with much less memory than more processes would.
- **Worker counts** are sized from the machine: at most one per CPU, a cap (backend 3, frontend 3),
  and no more than a quarter of the RAM (about 0.3 GB per backend worker, 0.5 GB per frontend
  worker), but always at least 2. Override them in `.env`:

  ```
  MPP_BACKEND_WORKERS=4     MPP_BACKEND_THREADS=4
  MPP_FRONTEND_WORKERS=3    MPP_FRONTEND_THREADS=8
  ```
- **Worker recycling** after about 2000 requests: pymatgen and Crystal Toolkit objects make
  long-lived processes grow.
- **The frontend preloads the app** (`preload_app = True`). Dash, Crystal Toolkit and pymatgen are
  imported once, and the forked workers share those pages. `systemctl --user reload` (HUP) then
  restarts the workers but does not reload code: use `restart` after an update.
- **Crystal Toolkit's callback cache** is a `FileSystemCache` in `FRONTEND_CACHE_DIR` (default
  `<tmp>/mpplatform-frontend-cache`). It is shared by all workers, because a viewer's next callback
  may reach a different worker.
- **Access logs** go to the journal: `journalctl --user -u mpplatform-frontend -f`. The last
  field is the response time in ms.

nginx compresses JSON, JavaScript and CSS, which matters for large Dash callback responses. It
lets browsers cache Dash's versioned component bundles and `/assets/` for a week.

On a single-node install, the web services share the machine with the calculations. Keep the
Slurm node definition (`CORES_PER_NODE`, `RealMemory`) a little below the hardware, so that a
calculation cannot starve MongoDB and the web services into swap. On the 8-core, 5.7 GB test VM a
CP2K job with 8 MPI ranks peaks at about 2 GB.

## 3. The status loop and its cost

- A calculation's status is synchronized when someone looks at it, at most once every
  `STATUS_SYNC_MIN_INTERVAL_SECONDS` (default 30). "Reconcile now" on Admin > Calculations syncs all
  unfinished calculations at once.
- Every sync also records the measured usage of finished jobs
  ([resource-estimation.md](resource-estimation.md)).
- The Runner polls the queue on jobflow-remote's default intervals (about 30 s). A job's state in
  the platform therefore lags Slurm by up to a minute.

## 4. Routine operations

| Task | Command |
|---|---|
| Create the first administrator | `python backend/manage.py create_admin --username <name>` |
| Reset a password | `python backend/manage.py reset_password --username <user>` |
| (Re)create indexes after an update | `python backend/manage.py setup_indexes` |
| Load or update the catalog | `python backend/manage.py seed_catalog` |
| Backfill measured resource usage | `python backend/manage.py record_resource_usage --limit 2000` |
| Validation runs of the workflows on this cluster | `python backend/manage.py run_workflow_tests --user <admin> [--programs qe,abinit,cp2k] [--properties static]` |
| Save one finished calculation as a test record | `python scripts/dev/save_workflow_test.py <calculation id>` |
| Check the cluster side (programs, data, Slurm) | `python scripts/deploy/check_cluster_side.py` |
| Runner state | `bash -c 'source site/generated/runner.env && jf runner status && jf job list'` |

Run the Django commands with the backend environment (`.venv-backend/bin/python`) from the
checkout, so they read `.env`.

The workflow tests (`backend/apps/calculations/workflow_tests.py`) submit through the normal path
as test runs. They wait for the jobs and save the generated inputs, program outputs, analyzed
results and measured usage under `examples/workflow-tests/<program>/`. They use real cluster time.

## 5. Updating the code

```bash
git pull
.venv-backend/bin/pip install -r requirements/backend.txt     # if requirements changed
python3 scripts/setup/configure.py                             # templates may have changed
python backend/manage.py setup_indexes
systemctl --user restart mpplatform-backend mpplatform-frontend mpplatform-ws mpplatform-runner
```

The workers import the platform's job code from the checkout (`PYTHONPATH` in `mpp-env.sh`).
Jobs that start after the update run the new code. Running jobs keep the code they started with.

## 6. Known site issues

- **Ubuntu 24.04's `quantum-espresso` package (6.7-2build4)**: pw.x aborts on every input with
  `buffer overflow detected`. Build QE from source ([programs-and-data.md](../programs-and-data.md)).
- **Small machines**: when the web services, MongoDB and a calculation together exceed the RAM,
  everything swaps and SCF steps take minutes instead of seconds. Jobs then hit their walltime.
  The retry doubles the limit, but the real fix is memory, or keeping the Slurm node size below
  the hardware.

## 7. Secrets

`.env`, `.env.product` and `site/generated/jfremote/mp_prod.yaml` contain the MongoDB password.
Keep them mode 600, out of git (`/site/` is ignored), and never print them in logs or tickets.
