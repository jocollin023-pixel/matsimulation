# How the code works

A guided tour of the code, for anyone who has to read, debug or extend it. The specification
is [webapp.md](../../webapp.md). Deployment is covered in [hpc-connection.md](../hpc-connection.md).
The developer documentation set (resource estimation, production operations, the per-file code
reference) is indexed in [docs/developer/README.md](../developer/README.md).

1. [The big picture](#1-the-big-picture)
2. [Layers and the import rules](#2-layers-and-the-import-rules)
3. [Where things are](#3-where-things-are)
4. [The life of a calculation](#4-the-life-of-a-calculation), step by step with the files involved
5. [Data: what is stored where](#5-data-what-is-stored-where)
6. [Status: from jobflow-remote states to what the user sees](#6-status)
7. [The frontend](#7-the-frontend)
8. [How to extend it](#8-how-to-extend-it)
9. [Glossary](#9-glossary)

---

## 1. The big picture

```
 Browser ──► Dash frontend ──REST/JSON──► Django backend ──► MongoDB (app_* collections)
            (frontend/)                    (backend/)    │
                                                         ├──► jobflow-remote queue + jobstore (MongoDB)
                                                         │        ▲
                                                         │        │  jobflow-remote Runner (separate process)
                                                         │        └─ sbatch ─► SLURM ─► atomate2 jobs
                                                         └──► SLURM commands, read-only (squeue, sinfo, sacct, sreport)
```

Four ideas explain most of the code:

1. **No background workers (webapp.md 2.3).** Everything happens inside an HTTP request.
   Statuses are refreshed when someone opens a calculation, results are fetched and cached
   when someone opens the Results tab, and stuck submissions are repaired by the next request
   (or by Admin > Calculations > Reconcile). The jobflow-remote Runner is the only long-running
   process, and it is not part of this code.
2. **The platform plans, jobflow-remote executes.** The backend turns a request into an
   atomate2 workflow (a jobflow `Flow`) and hands it to jobflow-remote. From then on, the queue
   database is the source of truth for what ran and how it went.
3. **The catalog is data, the workflow code is code.** Programs, properties, methods, profiles,
   parameter schemas and prices live in MongoDB and are edited on the admin pages. What a
   property actually *runs* is Python in `backend/engines/workflow/adapters/`, under version
   control (webapp.md 5.5). A catalog program is usable only if an adapter with its
   `workflow_implementation` id is registered.
4. **One code path for every program.** VASP, CP2K, ABINIT, FHI-aims and the ML force fields
   share planning, checks, estimates, status mapping and result normalization. A program
   contributes only its stages, costs and atomate2 flow builder.

---

## 2. Layers and the import rules

```
 frontend/            Dash UI. Imports only shared/ and calls the REST API.
 ────────────────────────────────────────────────────────────── HTTP ───────
 backend/config/      settings, URL routing, WSGI
 backend/apps/        HTTP API per feature: views → services → repositories   (Django, DRF)
 backend/services/    service registry: which features are mounted and shown (settings.PLATFORM_SERVICES)
 backend/common/      helpers for the Django layer: env, errors, permissions, throttling
 backend/engines/     execution engines, one package each; contracts and registry   (no Django)
   workflow/          planning, adapters, custom workflows, status mapping, result normalization
   jobflow_remote/    runs jobflow flows on the SLURM cluster
   echo/              in-memory example task engine (tests and docs)
 backend/integrations/ MongoDB client, jobflow-remote gateway, SLURM monitoring  (no Django)
 shared/              stdlib-only enums used by both sides
```

The rules, which hold today:
- **`engines` and `integrations` never import Django.** They can be tested and reused
  without a web server.
- **The frontend never imports the backend and never touches MongoDB.** It talks only to
  `/api/v1/` (`frontend/api_client/client.py`).
- **Views don't touch the database.** They call a service, and only `repository.py` modules read
  or write a feature's collections.
- **Only `integrations/jobflow_remote/gateway.py` talks to jobflow-remote.** Tests replace it
  with an in-memory fake (`override_gateway`).
- **SLURM is read-only.** `integrations/slurm_monitoring/` runs fixed argument lists and never
  `sbatch` or `scancel`. Cancelling goes through jobflow-remote.

---

## 3. Where things are

| I want to understand ... | Start here |
|---|---|
| Settings and every environment variable | `backend/config/settings.py`, `.env.example` |
| The API's URLs | `backend/config/urls.py`, then `backend/apps/<feature>/urls.py` |
| Login, tokens, sessions | `backend/apps/authentication/services.py`, `jwt_tokens.py` |
| Structure upload and validation | `backend/apps/materials/views.py`, `backend/engines/workflow/structures.py` |
| What users can pick (programs, properties, methods, parameters) | `backend/apps/modeling_programs/service.py` |
| Parameter validation | `backend/engines/workflow/parameters.py` |
| Request checks and estimates | `backend/apps/calculations/request_service.py`, `backend/engines/workflow/adapters/staged.py` |
| Turning a request into stages | `backend/engines/workflow/planner.py` |
| How a program builds its atomate2 flow | `backend/engines/workflow/adapters/<program>/workflow.py` |
| How a property engine runs a program | `backend/engines/workflow/adapters/<program>/engine.py` and the program's engine modules |
| Fits and result documents shared by all programs (phonons, EOS, defects, MD, dielectric, ...) | `backend/engines/workflow/adapters/analysis/`, `adapters/property_kit.py` |
| Submission, status sync, cancel, retry, reconcile | `backend/apps/calculations/submission_service.py` |
| Talking to jobflow-remote | `backend/integrations/jobflow_remote/gateway.py` |
| jobflow-remote state → calculation status | `backend/engines/workflow/status.py` |
| Results (energies, bands, DOS, phonons, ...) | `backend/apps/calculations/results_service.py`, `backend/engines/workflow/results/normalize.py` |
| Job files (Files tab) | `backend/apps/calculations/files_service.py` |
| Cluster pages | `backend/integrations/slurm_monitoring/`, `backend/apps/cluster/` |
| Admin API | `backend/apps/administration/` (one module per admin area) |
| Default catalog and how it is loaded | `backend/engines/workflow/adapters/<program>/catalog.py`, `manage.py seed_catalog` |
| Collections and indexes | `backend/integrations/mongodb/collections.py`, `indexes.py` |
| A page in the UI | `frontend/pages/<page>.py` (layout), `frontend/callbacks/<page>.py` (behaviour) |

---

## 4. The life of a calculation

Follow one request: a user computes the band structure of silicon with VASP.

### Step 1: log in
- `frontend/callbacks/auth.py` posts the username and password to `/api/v1/auth/login/`.
- `authentication/services.py` checks the password (argon2) and `jwt_tokens.py` issues an
  access token and a refresh token. The session is recorded in `app_auth_sessions`, so it can be
  revoked, and refresh tokens are rotated.
- The frontend keeps both tokens server-side, in its signed session cookie
  (`frontend/session.py`). Browser JavaScript never sees them. `api_client/client.py` refreshes
  the access token automatically.

### Step 2: upload the structure (Submit page, step 1)
- `POST /api/v1/materials/upload/` → `materials/views.py` → `engines/workflow/structures.py`.
- The file is untrusted. Its size, format, lattice, species and interatomic distances are
  checked. It is converted into a canonical pymatgen structure with a **content hash**.
- The result is stored in `app_materials`. The 3D preview is Crystal Toolkit's viewer
  (`frontend/components/structure_viewer.py`).

### Step 3: choose program, property, method, profile, parameters (steps 2–5)
- The wizard asks `/api/v1/modeling-programs/...` what is available.
  `modeling_programs/service.py` applies the catalog rules:
  - the program must be enabled and have a registered adapter
  - the property must be enabled and validated (unvalidated ones only in development)
  - methods are those that support all the selected properties
- Parameter forms are generated from the program's **parameter schema**
  (`engines/workflow/parameters.py`, `schema_for`). Defaults come from the selected profile.

### Step 4: validate and estimate (step 6)
- `POST /api/v1/calculations/validate/` and `.../estimate/` →
  `request_service.validate_request`. It checks:
  - every parameter against the schema; anything undeclared is rejected
  - the program-specific checks (`adapter.check_request`)
  - cluster limits and policies
- The estimate (`adapter.estimate`, implemented once in `adapters/staged.py`) sizes every stage
  in core-hours, memory, nodes and walltime. The numbers come from **measured** jobs: a model
  fitted to the `resource_usage` records of earlier jobs of the same program and stage
  (`engines/workflow/estimation.py`, `apps/calculations/resource_usage.py`). The catalog's cost
  model is used only for stages that have no measurements yet. Each stage says which one it used
  (`basis`, `samples`). It also computes the runtime along the longest dependency path. See
  [resource-estimation.md](../developer/resource-estimation.md).
- Errors and warnings name the field they belong to, so the wizard shows each one next to its
  step.

### Step 5: plan
- `POST /api/v1/calculations/plan/` → `submission_service.plan_request` → `planner.build_plan`.
- Band structure needs relax → static → non-SCF (line mode). The planner builds this as a DAG
  of **stages**, keeping each shared stage once, so band structure plus DOS still relaxes only
  once.
- Each stage gets a **fingerprint** from the structure hash, the program, the method, the
  parameters that affect that stage, and its parents' fingerprints. A stage with the same
  fingerprint is the same calculation.

### Step 6: submit
`POST /api/v1/calculations/submit/` with an `Idempotency-Key` header →
`submission_service.submit`. This is the most careful part of the code. Read the module
docstring first.

1. The `Idempotency-Key` (`idempotency.py`) makes a double click or a retried request return
   the same calculation instead of creating two.
2. The per-user policies (active calculations, submissions per day, core-hours) are checked.
3. **Durable intent:** the calculation record is written to `app_calculations` *before*
   anything is queued. It holds the plan, the future flow uuid and the job → stage map.
4. The adapter builds the atomate2 `Flow` (`adapters/vasp/workflow.py`).
   `resource_assignments` attaches nodes, tasks per node and walltime to each job, and picks
   the single-node or multi-node worker.
5. `gateway.submit` adds the flow to the jobflow-remote queue, tagged with
   `mp_calculation_id`.
6. If step 5 fails halfway, the record stays `uncertain`. The next request looks the flow up
   by `mp_calculation_id` and resubmits only if it is definitely not in the queue.

From here, the **jobflow-remote Runner** (outside this code) submits the jobs to SLURM as their
dependencies finish. It runs them on the compute nodes and stores their outputs in the jobstore.
Each batch script runs the worker's `pre_run` (records the start time, sources `mpp-env.sh`), the
job, and the `post_run` probe `python -m backend.engines.workflow.usage_probe`. The probe reads the
Slurm job's cgroup (CPU time, peak memory) and writes `mpp_usage.json` into the run directory.

### Step 7: status
- Opening the calculation calls `GET /api/v1/calculations/{id}/` → `submission_service.sync`.
- At most every `STATUS_SYNC_MIN_INTERVAL_SECONDS`, it reads the job states through
  `gateway.jobs` and maps them with `engines/workflow/status.py` (section 6).
- It updates the record with a **conditional** update, so two concurrent requests can't move
  the status backwards or report a change twice.
- It records the measured usage of every finished job into `app_resource_usage`
  (`resource_usage.collect`), which feeds the estimates of later calculations.
- On a final status it creates a notification (`app_notifications`).

### Step 8: results
- The Results tab calls `GET /api/v1/calculations/{id}/results/` → `results_service.py`.
- For each completed stage that produces results, the job output is loaded once from the
  jobstore (`gateway.job_output`). It is normalized by `engines/workflow/results/normalize.py`
  into program-independent, plot-ready JSON:
  - energies and the relaxed structure
  - band structure and DOS
  - phonons and thermodynamics
  - elastic tensor, EOS, dielectric tensors and optics
- The normalized result is cached in `app_results`, keyed by job uuid and run index, so a
  retried job is read again.
- `frontend/components/results.py` draws the plots with Plotly, and the structure with Crystal
  Toolkit.
- Reading the overview also stores `result_summary` (energy, energy per atom, band gap, ...)
  on the calculation record. The **Results browser** (`/results`, `GET .../calculations/search/`,
  `search_service.py`) filters on it and on `material.elements`. Older records are filled by
  `manage.py backfill_search_fields [--results]`.
- **Export** (`export_service.py`): `GET .../{id}/export/?as=json|cif|csv` for one calculation,
  and `POST .../calculations/export/ {ids, format}` for several (ZIP for JSON/CIF, one CSV).
  The query parameter is `as`, not `format`, because DRF reserves `format`.

### Batches (next.md C3)
- Step 1 of the Submit page can collect many structures: files, a ZIP of them, or database IDs.
  They are added through `POST /api/v1/materials/bulk/` (`materials/bulk_service.py`) with the
  normal upload checks, and the answer reports each structure separately. The whole request
  body, a base64 ZIP included, is limited by `API_MAX_REQUEST_BYTES`.
- The calculation is configured and previewed once. **Submit as a batch** calls
  `POST .../batches/validate/` (per-structure validation and estimate, creates nothing) and
  then `POST .../batches/` with an `Idempotency-Key`.
- `calculations/batch_service.py` stores the parent in `app_batches` and creates one ordinary
  calculation per structure through `submission_service.submit`. Each child has the key
  `<key>-<index>` and a `batch_id`, so replays never duplicate a child.
- The policies (`max_batch_size`, active and daily limits, core-hours) are checked once for the
  whole batch.
- A plain user's batch waits for approval as **one** item. Administrators get one notification
  and approve or reject it with `/admin/approvals/batches/<id>/approve|reject/`.
- A batch's status and counts are derived from its children on every read. Cancel and retry
  act on every child they apply to and report per child.

### Custom workflows (next.md D)
- `/workflows` lists saved workflows and `/workflows/<id>` edits one. A workflow is a DAG of
  steps, each with a program (QE, VASP, or a generic `run.sh` step for experts), hand-edited input
  files, the outputs it takes from earlier steps and its resources.
  - Input files: the program's required files (`pw.in`; `INCAR`, `KPOINTS`, `POSCAR`; `run.sh`)
    plus any further files the user adds or uploads, at most 10 per step (100 kB each, 400 kB per
    step). Names that jobflow-remote or the program writes itself are refused.
  - Outputs taken from earlier steps: structure, charge density and wavefunction (the last two only
    between steps of one program), or **result files**: every file the earlier step left in its job
    directory, from any program, copied in before the step runs. The step's own input files win on
    a name clash, and jobflow-remote's files and the outputs this step's program parses are not copied.
- Every save is a new, immutable version (`apps/workflows_custom/workflow_service.py`,
  collection `app_custom_workflows`). Owners can share a workflow with experts.
- `engines/workflow/custom/` has no Django imports:
  - `validate.py` checks the definition: keys, files, the `uses` links, resources, and that
    there are no cycles (`dag.topological_order`).
  - `runners.py` holds one raw runner per program. A runner fills the placeholders such as
    `{{ATOMIC_POSITIONS}}` and `{{POSCAR}}` on the compute node, copies upstream charge
    densities, runs the step and returns a task document. `copy_result_files` copies the result
    files of the steps used for "files" first (`run_custom_step`).
  - `builder.py` builds the plan (the user's resources) and one `run_custom_step` job per step.
- A run (`POST /workflows/<id>/runs/`) is an ordinary calculation with `kind="custom"`,
  `workflow.implementation="custom"` and a snapshot of the version. It goes through the same
  idempotency, policies, approval, durable submission, sync, cancel, retry, results and files.
  `submission_service._build_for_queue` hands custom records to `run_service.build_for_queue`.
- The `custom` adapter (`engines/workflow/custom/adapter.py`) only answers the
  post-submission questions: job to stage, and every step has a summary.
- A job may carry its own `exec_config`, so the steps of one workflow can use different programs.

### Tools (next.md E)
- **`/tools`, Structure editor.**
  - Load a structure: upload a file (`tools/structure/parse/`, not saved), pick one of your
    materials, enter a database ID (C4), or use a calculation's final structure.
  - Queue operations: substitute (composition), supercell, vacancy, substitutional defect,
    interstitial. **Apply** sends them to `tools/structure/transform/`.
  - Every result passes the upload checks (`tools_service.checked`: site limit, interatomic
    distances, then `parse_structure`). The 3D view is the `tools` Crystal Toolkit viewer.
  - Export the result as CIF, POSCAR or JSON, or save it as a material to use on the Submit page.
- **`/tools`, Plotter.** An uploaded pymatgen JSON (`BandStructureSymmLine`, `Dos`/`CompleteDos`,
  `PhononBandStructureSymmLine`, `PhononDos`, or an atomate2 phonon document) goes to
  `tools/plot/parse/`. A stored result is fetched from `results/<kind>/`. Both are normalized by
  `results/normalize.py` and drawn with the same `frontend/components/results.py` views. Uploads
  are limited by `API_MAX_REQUEST_BYTES`.

### Step 9: files, cancel, retry
- **Files tab:** `files_service.py` lists a job's run directory. It works only inside the
  workers' `work_dir` and never shows POTCAR files.
- **Cancel:** `submission_service.cancel` → `gateway.stop`. jobflow-remote stops the jobs and,
  for jobs already in SLURM, runs `scancel` itself.
- **Retry:** `submission_service.retry` → `gateway.retry_failed`. Infrastructure errors are
  retried and failed jobs are rerun. A job that was killed at its Slurm time limit (its measured
  elapsed time reached 95% of the requested walltime; outcome `walltime_exceeded`) first gets
  twice the time limit, capped at the cluster maximum (`gateway.set_time_limit`). Calculations
  whose outcome is `input_error` cannot be retried.
- **Reconcile** (admin): `submission_service.reconcile_all` force-syncs every unfinished
  calculation in one batch. This updates statuses nobody has looked at, and it finishes
  submissions that were left `pending`, `submitting` or `uncertain`. Every `sync` does that
  first (`_resume_submission`).

---

## 5. Data: what is stored where

All collections of the platform start with `MONGODB_COLLECTION_PREFIX` (`app_`). The platform
never creates or indexes collections of atomate2, jobflow or jobflow-remote. It only reads them
through the gateway.

| Collection | Contents | Written by |
|---|---|---|
| `app_users` | username, password hash, role, profile, enabled | authentication, administration |
| `app_auth_sessions` | refresh-token sessions (revocable) | authentication |
| `app_materials` | uploaded structures, content hash, summary | materials |
| `app_modeling_programs`, `app_properties`, `app_methods`, `app_profiles` | the catalog | `seed_catalog`, Admin > Catalog |
| `app_calculations` | request, plan, stages, submission state, flow uuid, job → stage map, status | calculations |
| `app_results` | normalized results per job (cache) | results_service |
| `app_resource_usage` | one record per finished job attempt: features (atoms, k-points, cutoff, spin), requested and measured resources (elapsed, CPU time, peak memory, cores), test flag | resource_usage (from `sync`) |
| `app_idempotency_keys` | submit idempotency | calculations |
| `app_notifications` | user notifications | calculations |
| `app_audit_logs` | who did what: logins, uploads, submissions, admin actions | `AuditLog` (administration/audit.py), called from those features |
| `app_settings` | admin policies | Admin > Policies |
| `app_rate_limits` | throttling counters | common/throttling |
| `app_cluster_cache` | parsed SLURM command output (short TTL) | slurm_monitoring |
| jobflow-remote `jobs`, `flows`, `jf_auxiliary` | the queue (owned by jobflow-remote) | gateway (submit), Runner |
| jobstore `outputs`, `outputs_blobs` (GridFS) | atomate2 task documents | Runner |

---

## 6. Status

There are three levels, from fine to coarse (`engines/workflow/status.py`):

1. **jobflow-remote job state**, e.g. `READY`, `SUBMITTED`, `RUNNING`, `COMPLETED`,
   `FAILED`, `REMOTE_ERROR`.
2. **Stage state**, one of `queued`, `running`, `completed`, `failed`, `stopped`. Each job
   maps to one; a stage takes the worst state of its jobs.
3. **Calculation status** (`shared/enums.py`, `WorkflowStatus`): `submitted`, `queued`,
   `running`, `completed`, `partially_completed`, `failed`, `cancelled`, `recovery_required`.
   - A calculation is `completed` only when jobflow-remote reports the **flow** completed. That
     means the outputs are parsed and stored, not merely that VASP finished.
   - `partially_completed` means some requested properties finished and others failed.

The **scientific outcome** (`ScientificOutcome`: success, input error, convergence error,
out of memory, walltime exceeded, ...) is kept separate from the status. It explains *why*
something failed, and it decides whether retry makes sense.

The **submission state** (`pending → submitting → submitted | uncertain | failed`) only
describes the hand-over to the queue (section 4, step 6).

**Approval** (next.md B2): when the `approval_required` policy is on (the default), a calculation
submitted by a plain *user* is stored as status `pending_approval` with submission state
`awaiting_approval`. Nothing is sent to jobflow-remote, and status sync and reconcile skip it.
An administrator approves it on `/admin/approvals` (it becomes `submitted`/`pending` and goes
through the normal durable submission) or rejects it with a reason (status `rejected`, terminal).
The owner can cancel it while it waits. Experts and administrators never need approval.
Code: `backend/apps/calculations/approval_service.py`.

---

## 7. The frontend

Dash 3 with Crystal Toolkit. Each page is split into three kinds of file:

- **`frontend/pages/<page>.py`:** the layout. It contains only static structure and component
  ids.
- **`frontend/callbacks/<page>.py`:** the behaviour. Each callback reads inputs, calls the API
  through `api_client`, and returns components. Every callback handles `AuthExpired` (shows the
  login notice) and `ApiError` (shows the message).
- **`frontend/components/`:** functions that render things, such as tables, status badges,
  plots, the workflow graph and the structure viewer. They have no API calls, so they are easy
  to test.

Pages are registered explicitly in `frontend/app.py`. The admin pages come from
`frontend/pages/admin.py` (`ADMIN_PAGES`), and their callbacks are in
`frontend/callbacks/admin.py`, one section per admin tab. The backend enforces the
administrator role. The frontend only hides the links.

---

## 8. How to extend it

### Add a property to an existing program
1. **Catalog entry:** in `adapters/<program>/catalog.py`, add it to `PROPERTIES`: id, label,
   the stages it needs, and its parameters.
2. **Stages and costs:** in `adapters/<program>/adapter.py`, add any new stage, its
   dependencies (`STAGE_DEPENDENCIES`) and its cost in `stage_cost`.
3. **Flow builder:** in `adapters/<program>/workflow.py`, build the stage's atomate2 job(s), or
   add a property engine (a jobflow job in the program's package that runs the program and passes the
   numbers to `adapters/analysis/`). Program packages never import each other: anything a second
   program needs goes into `adapters/analysis/`.
4. **Results:** if the property produces a new kind of result, add a normalizer in
   `engines/workflow/results/normalize.py` and a plot in `frontend/components/results.py`.
5. **Load and validate:** run `manage.py seed_catalog --update` to load it. Run it on the
   cluster, then set it to *validated* in Admin > Catalog.

### Add a program
1. **Package:** create `adapters/<program>/` with `catalog.py`, `adapter.py` (subclass the
   stage-based adapter in `staged.py`) and `workflow.py`. Copy the structure of `cp2k/` or
   `aims/`.
2. **Register it:** add the adapter to `ADAPTERS` in `adapters/registry.py`, and its catalog
   module to `CATALOGS` in `seed_catalog.py`.
3. **Cluster setup:** add an `exec_config` entry for it in the jobflow-remote project file
   (`deploy/jfremote/mp_prod.yaml`).
4. **Tests:** the template test in `tests/backend/test_deploy_templates.py` checks that every
   registered program adapter has an `exec_config`.

### Add an API endpoint
- Add a view in `backend/apps/<feature>/views.py` and its route in `urls.py`.
- Put the rules in the feature's service module and database access in `repository.py`.
- Call it from the frontend through a new method in `frontend/api_client/client.py`.

### Add a whole new service
See [adding-a-service.md](adding-a-service.md): a `ServiceDescriptor` plus one line in
`settings.PLATFORM_SERVICES` mounts its API, registers its engine and adds its navbar entries.

---

## 9. Glossary

| Term | Meaning |
|---|---|
| **Program** | A simulation code in the catalog (VASP, CP2K, ABINIT, FHI-aims, ML force fields). |
| **Property** | What the user wants computed: relaxation, band structure, DOS, phonons, elastic tensor, ... |
| **Method** | The level of theory: PBE, PBEsol, r²SCAN, HSE06, or a force-field model. |
| **Profile** | A preset of parameter defaults, e.g. Fast or Accurate. |
| **Parameter schema** | The list of parameters a user may set for a program, with types and limits. Nothing else can be passed to the program. |
| **Adapter** | The program-specific code: stages, costs, checks, atomate2 flow builder. |
| **Stage** | One step of a workflow (relax, static, nscf_line, phonon displacements, ...). Shared stages run once. |
| **Fingerprint** | A hash identifying a stage's exact inputs. Equal fingerprints mean the same calculation. |
| **Plan** | The DAG of stages for one request, with resources and estimates. |
| **Flow / job** | jobflow objects: a calculation is one flow, and each stage has one or more jobs. |
| **Worker** | A jobflow-remote execution target. The platform uses two: single-node and multi-node. |
| **exec_config** | Per-program environment in the project file: modules to load and the run command. |
| **Runner** | jobflow-remote's long-running process that submits jobs to SLURM and stores outputs. |
| **Jobstore** | The MongoDB store with the job outputs (atomate2 task documents). |
| **Queue database** | jobflow-remote's MongoDB collections of jobs and flows. |
| **Durable intent** | Writing the calculation record before touching the queue, so a crash can be recovered. |
| **Reconcile** | Repairing submissions whose hand-over to the queue did not finish. |
| **Validated property** | A property that passed tests on this cluster. Only these are offered in production. |
