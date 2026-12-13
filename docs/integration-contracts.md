# Integration Contracts and Assumptions

This document records what the application assumes about external systems and
what it stores itself (webapp.md, section 13, rule 26). Update it whenever an
integration changes.

## 1. MongoDB

- **Connection:** `MONGODB_URI` and `MONGODB_APP_DB`. The client is created with
  `tz_aware=True`, so all datetimes are stored and returned in UTC.
  MongoDB keeps only millisecond precision.
- **Application collections:** every application collection is named
  `<MONGODB_COLLECTION_PREFIX><logical name>`, with the default prefix `app_`.
  The logical names are defined in `backend/integrations/mongodb/collections.py`.
- **Index setup:** `python backend/manage.py setup_indexes` is the only schema
  operation.
  - It is idempotent and only touches prefixed collections. It never drops anything.
  - Run it with `--dry-run` first to see which collections already exist.
- **atomate2, jobflow and jobflow-remote collections:** these are read-only
  references. The application never creates, indexes, modifies or deletes them.
  Phase 3 reads their names from the jobflow-remote project configuration.
- **Local development:** use a portable MongoDB 8.0.x started with
  `scripts/dev/start_mongodb.ps1` (localhost only, no authentication).
  - 8.0 is the newest server series officially supported by PyMongo 4.10, the
    driver version that jobflow-remote 1.0.1 permits.

### Application collections

| Collection | Purpose | Key indexes |
|---|---|---|
| `app_users` | Accounts: username, Argon2 password hash, full name, company, position, role, status | unique `username_normalized` |
| `app_auth_sessions` | Login sessions behind the JWTs (current refresh `jti`, expiry) | unique `sid`; `user_id`; TTL on `expires_at` |
| `app_calculations` | Application calculation records (written from Phase 3) | unique `calculation_id`; `(owner_id, submitted_at)` |
| `app_materials` | Uploaded structures: pymatgen dict, summary, facts, content hash, source filename | unique `material_id`; `(owner_id, created_at)`; `(owner_id, content_hash)` |
| `app_modeling_programs` | Programs: parameter schema, estimation model, pricing, resource constraints, `workflow_implementation` | unique `program_id` |
| `app_properties` | Per-program properties: stages, relaxation rule, validation status, pricing | unique `(program_id, property_id)` |
| `app_methods` | Per-program methods: cost factor, supported properties, program settings | unique `(program_id, method_id)` |
| `app_profiles` | Per-program profiles: parameter defaults, whether editable (Custom) | unique `(program_id, profile_id)` |
| `app_notifications` | Per-user in-app notifications | `(user_id, created_at)` |
| `app_audit_logs` | Append-only audit trail | `created_at`, `(actor_id, created_at)` |
| `app_idempotency_keys` | Submission idempotency (Phase 3) | unique `(user_id, key)`; TTL |
| `app_rate_limits` | Shared rate-limit counters | unique `key`; TTL |
| `app_cluster_cache` | Short-lived SLURM query results (Phase 3/4) | unique `key`; TTL |

MongoDB's TTL deletion runs about once a minute, so the application also checks
`expires_at` in every query.

**No email addresses are stored anywhere.** Users are identified by username.

### `app_users` document

```json
{
  "username": "Alice.B",
  "username_normalized": "alice.b",
  "full_name": "Alice B.", "company": "Acme Labs", "position": "Researcher",
  "password_hash": "argon2$...",
  "role": "user | admin", "status": "active | disabled",
  "created_at": "datetime", "updated_at": "datetime", "last_login_at": "datetime|null",
  "password_changed_at": "datetime"
}
```

### `app_calculations` document (contract for Phase 3)

```json
{
  "calculation_id": "string, unique, application ID",
  "owner_id": "app_users _id as string",
  "shared_with": ["user ids explicitly granted read access"],
  "material": {"name": "...", "formula": "..."},
  "program_id": "vasp",
  "properties": ["band_structure", "dos"],
  "method": "PBE",
  "profile": "standard",
  "status": "shared.enums.WorkflowStatus value",
  "outcome": "shared.enums.ScientificOutcome value or null",
  "submitted_at": "datetime", "completed_at": "datetime|null", "updated_at": "datetime",
  "credits": {"estimated": 0, "consumed": null}
}
```

Visibility rule: a user can read a calculation only when `owner_id == user` or
`user ∈ shared_with`. Any other calculation returns 404, so its existence is not
revealed.

### Materials

- **Accepted files:** CIF (`.cif`), and POSCAR/CONTCAR (`POSCAR*`, `CONTCAR*`, `.vasp`, `.poscar`), sent
  as text in JSON. Default maximum size 2 MB.
- **Rejected structures:**
  - unreadable files, or CIFs that contain several structures
  - disorder (partial occupancies) and dummy species
  - lattice lengths outside 1–100 Å, angles outside 10–170°, or a non-positive volume
  - atoms closer than 0.5 Å
  - more than 500 sites
- **Duplicates:** `content_hash` is the SHA-256 of the lattice, species and
  fractional coordinates (rounded, independent of site order).
  - Re-uploading an identical structure returns the existing material (`duplicate: true`).
  - A structure that only shares its formula is never treated as a duplicate.
- **Facts** (stored for estimation): number of sites, elements, a/b/c, angles,
  reciprocal lengths (with 2π, as in VASP KSPACING), volume, space group, and
  number of inequivalent sites.
- **Visualization:** `GET /materials/{id}/structure/` returns the pymatgen
  `Structure.as_dict()`. The frontend renders it with Crystal Toolkit's
  `StructureMoleculeComponent`, which computes the bonding (CrystalNN by default),
  coordination polyhedra and legend. See `frontend/components/structure_viewer.py`.

### Catalog rules

- **Seeding:** `manage.py seed_catalog` loads the version-controlled defaults from
  `backend/engines/workflow/adapters/vasp/catalog.py`. Existing documents are left
  unchanged unless `--update` is passed.
- **Program visibility:** a program is usable only when it is `enabled` and its
  `workflow_implementation` names an adapter registered in
  `backend/engines/workflow/adapters/registry.py`.
- **Property visibility:** a property is visible when it is `enabled` and has
  `validation_status == "validated"`. `CATALOG_INCLUDE_UNVALIDATED` (development
  only) also shows unvalidated properties, flagged in the UI and returned as a
  validation warning. Every seeded property is `testing` until Phase 3 validates it on the cluster.
- **Parameters:**
  - Parameters are declared per program (`parameter_schema`), each with `applies_to` property IDs.
  - Undeclared parameters are rejected.
  - Values are type-checked and range-checked.
  - Non-Custom profiles reject any change from their defaults.

### Estimation model (VASP; other programs follow the same pattern)

Each stage's core-hours are calculated as:

```
stage_core_hours[stage] × (atoms/10)^2 × (ENCUT/520)^1.5 × (k-points/64)
  × 1.6 (if spin-polarized) × method cost factor
```

- **k-points:** VASP's KSPACING rule.
- **Phonons:** a supercell with every edge at least `phonon_min_length`. The number
  of displacements is the number of inequivalent sites × 1 (cubic), 2 (tetragonal
  to hexagonal) or 3 (lower symmetry).
- **Shared stages:** the stages requested by all properties are merged, so each
  shared stage runs once.
- **Runtime:** the longest dependency path, with parallel jobs run in waves of
  `CLUSTER_MAX_CONCURRENT_JOBS`.
- **Walltime:** core-hours ÷ cores × 1.5, rounded up to 15 minutes. A job moves
  to more nodes above `CLUSTER_SINGLE_NODE_WALLTIME_HOURS`.
- **Credits:** the sum of each property's `base_credits`, plus
  `credits_per_core_hour` × total core-hours.
- **Calibration:** all coefficients are stored in MongoDB and are uncalibrated
  starting points. Calibrate them from `sacct` data.

### Workflow execution (Phase 3, verified with atomate2 0.1.7, jobflow 0.4.0, jobflow-remote 1.0.1)

**Planner** (`backend/engines/workflow/planner.py`):
- Builds the stage DAG from the stages the properties need. Each stage appears
  once, even when several properties need it.
- Fingerprints each stage with SHA-256 over: the structure content hash, the
  program and `workflow_version`, the method and its settings, the parameters
  that affect that stage, and the fingerprints of its upstream stages.
- A completed stage of the same owner with an identical fingerprint is reported
  as `reusable_from`. Execution does not skip stages yet.

**Stage → atomate2 job:**

| Stage | atomate2 job |
|---|---|
| `relax` | `RelaxMaker` |
| `static` | `StaticMaker`, with `prev_dir` = relax |
| `nscf_line` | `NonSCFMaker(mode="line", line_density)`, from static |
| `nscf_uniform` | `NonSCFMaker(mode="uniform", reciprocal_density = 1/dos_kspacing³)`, from static |
| `phonon_displacement` | `PhononMaker`: `bulk_relax_maker=None` (the relax stage is used), `static_energy_maker=None`, `born_maker=None` (no LO-TO splitting yet) |
| `phonon_analysis` | `PhononMaker`'s `generate_frequencies_eigenvectors` job |

- **INCAR:** only these keys reach INCAR: `ENCUT`, `KSPACING`, `EDIFF`, `EDIFFG` (relax), `ISMEAR`,
  `SIGMA`, `ISPIN`, plus the method keys `GGA`, `METAGGA`, `LHFCALC`, `HFSCREEN`, `AEXX`, `LASPH`,
  `ALGO` and `PRECFOCK`.
- **Non-SCF and phonon displacement runs:** these use explicit KPOINTS, so KSPACING is
  removed there and converted to the equivalent density.

**Resources:**
- Each compute job gets its own `QResources` (nodes, processes per node, time
  limit) and worker through `jobflow_remote.set_run_config`.
- Phonon displacement jobs are created at runtime. They get theirs through a
  dynamic name filter (`"phonon static"`).
- Helper jobs get 1 process for 30 minutes on the single-node worker.
- Workers come from configuration: `JOBFLOW_REMOTE_WORKER_SINGLE` and
  `JOBFLOW_REMOTE_WORKER_MULTI`. The multi-node worker is used when a stage
  needs more than one node.

**Submission protocol** (`backend/apps/calculations/submission_service.py`):
1. The client sends the `Idempotency-Key` header. The key is reserved with a unique
   `(user_id, key)` index.
   - The same key with the same request returns the same calculation (HTTP 200).
   - The same key with a different request returns HTTP 409.
2. The calculation record is created with `submission.state = pending`.
3. Durable intent: the flow UUID and the job → stage map are saved, and
   `submission.state` becomes `submitting`.
4. `submit_flow(...)`. Every flow carries `{"mp_calculation_id": <id>}` in its metadata.
5. On success: `submitted`, with status `queued`. On an exception, the queue is
   searched by `mp_calculation_id`:
   - flow found → `submitted`
   - no flow → `failed` (status `recovery_required`)
   - queue unreachable → `uncertain`
6. Recovery happens on later requests, with no background process. A `pending` or
   `submitting` record older than `SUBMISSION_STALE_SECONDS`, or any `failed` or
   `uncertain` record, is first looked up in the queue. It is resubmitted only when
   it is not there, with at most 3 attempts.

**Status mapping** (`backend/engines/workflow/status.py`):

| jobflow-remote job state | Stage state |
|---|---|
| COMPLETED | completed |
| FAILED, REMOTE_ERROR | failed |
| USER_STOPPED, STOPPED | stopped |
| CHECKED_OUT…DOWNLOADED, BATCH_* | running |
| WAITING, READY, PAUSED | queued |

- **Flow COMPLETED:** the calculation becomes `completed`. jobflow-remote marks a flow
  COMPLETED only after outputs are stored.
- **Flow FAILED:** `partially_completed` if some properties finished, otherwise `failed`.
  The outcome is classified from the error text.
- **Flow STOPPED:** `cancelled` if a cancellation was requested.
- **Status updates:** they run when the calculation's detail endpoint is called, at most
  once per `STATUS_SYNC_MIN_INTERVAL_SECONDS`. Transitions are conditional updates on the
  previous status, and a notification is created once per terminal transition.

**Cancel and retry:**
- **Cancel:** `JobController.stop_jobs` on READY and running jobs. jobflow-remote cancels
  the SLURM process itself; the application never runs `scancel`.
- **Retry:** `retry_jobs` for REMOTE_ERROR and `rerun_jobs` for FAILED. Input errors cannot be retried.

### Programs and adapters

Each program has an adapter in `backend/engines/workflow/adapters/<program>/` with its
catalog (`catalog.py`), its stages, checks and estimate (`adapter.py`), and its
atomate2 flow builder (`workflow.py`). Planning, checks and estimation are shared
(`backend/engines/workflow/adapters/staged.py`). Common property descriptions live in
`backend/engines/workflow/adapters/catalog_common.py`.

| Program (`program_id`) | Stages | Runtime-created jobs (name filter) |
|---|---|---|
| VASP (`vasp`) | relax, static, nscf_line, nscf_uniform, nscf_optics, dielectric, phonon_*, elastic_*, eos_* | `phonon static`, `elastic relax` |
| CP2K (`cp2k`) | relax (CELL_OPT), static, nscf_line, nscf_uniform | none |
| ABINIT (`abinit`) | relax, static, nscf_line, nscf_uniform | none |
| FHI-aims (`aims`) | relax, static, bands, phonon_*, elastic_*, eos_* | `phonon static aims`, `elastic relax` |
| ML force fields (`forcefields`) | relax, static, phonon_*, elastic_*, eos_* (all single-process) | `phonon static`, `elastic relax` |
| LAMMPS (`lammps`) | relax, static, eos, elastic, phonons, energetics, surface, qha, thermal_conductivity, md, defects, migration (one engine job each; md and thermal_conductivity use the whole allocation, the rest one process) | none |

- EOS volume jobs are created when the flow is built, so they get stage resources directly.
- Phonon and elastic deformation jobs are created at runtime, so they get resources through the name filters above.
- `execution.exec_config` in a program document, when set, is applied to that program's compute jobs (`set_run_config(exec_config=...)`). Use it for module loads on the HPC.
- Verified on 2026-11-22:
  - Every program and method builds its complete flow, with every job mapped to a stage.
  - Through the API, all properties estimate, and CP2K and force-field calculations were submitted to the dev queue with the expected per-job resources, then cancelled.
  - Nothing has run on the HPC yet.

### Results and files (Phase 4)

- **Retrieval:** request-driven. When results are requested, each completed stage that provides results
  (`RESULT_SOURCES` in `backend/engines/workflow/adapters/staged.py`) is mapped to its output job:
  - a stage's own job (for example `static`)
  - or an analysis job: `generate_frequencies_eigenvectors`, `fit_elastic_tensor`, or the EOS post-processing job
- **Loading and caching:**
  - Outputs are loaded with `JobController.get_job_output(..., load=True)`, which also resolves the
    jobstore's additional stores (band structures, DOS).
  - They are normalized in `backend/engines/workflow/results/normalize.py` and cached in `app_results`, one document per
    calculation, stage and kind. The cache key includes the job UUID and run index, so a rerun job is read again.
- **Where the data lives in atomate2 0.1.7:**
  - Totals (energy, structure, band gap): each task document's `output` field.
  - Fermi level and ionic steps: `calcs_reversed[0].output`.
  - Band structure and DOS: in `vasp_objects`, `cp2k_objects`, `aims_objects` or `abinit_objects`.
  - Phonons: `PhononBSDOSDoc`.
  - Elastic tensor: `ElasticDocument`, with `elastic_tensor.ieee_format` as a 6×6 matrix.
  - EOS fits: the post-processing dict, `relax.EOS.<model>`.
  - Dielectric and optics: `calcs_reversed[0].output` and its `outcar` entry.
- **Verified on real atomate2 outputs:** Cu with the ASE EMT force field, run through the dev runner.
  The fixtures in `tests/backend/data` come from that run. Band structure, DOS, dielectric and optics are
  tested with documents built from real pymatgen objects in the atomate2 layouts.
- **Files:**
  - Job run directories (`run_dir`, never sent to clients) are listed read-only. Only paths below
    `RESULTS_FILE_ROOTS` (default: the workers' `work_dir`) are listed; symbolic links leading
    outside these roots are skipped.
  - `POTCAR*` files and similar sensitive names are never listed or served.
  - File IDs are opaque hashes, and a download re-lists the directory to resolve the ID.
  - Downloads are audit-logged and limited to `RESULTS_MAX_DOWNLOAD_BYTES`.
  - The Dash server proxies downloads at `/downloads/calculations/<id>/files/<file_id>`, using the
    session's token.

### Cluster monitoring (Phase 3)

Read-only commands are run with an absolute path from `SLURM_BIN_DIR`, with
`shell=False`, a timeout and a minimal environment:

```
sinfo --Node --noheader --format "%N|%P|%T|%C|%m|%e|%O"
squeue --noheader --all --format "%T|%P|%r"
sacct --noheader --parsable2 --jobs <validated ids> --format JobID,JobName,State,Elapsed,TotalCPU,AllocCPUS,NNodes,MaxRSS,ExitCode
```

- **Caching:** results are cached in `app_cluster_cache` for `SLURM_CACHE_TTL_SECONDS`.
- **Visibility:** users see aggregated counts only. The per-node view is for
  administrators. `squeue` is never shown per user.
- **Unavailable SLURM:** if the commands are missing or fail, the result is
  `{"available": false, "reason": ...}`.

### Materials database (next.md C4)

The external materials database is a separate project. The platform talks to it only over
HTTP, through `backend/integrations/materials_db/client.py`. The database project must
implement this contract:

| Call | Request | Answer |
|---|---|---|
| One structure | `GET {MATERIALS_DB_URL}/api/v1/structures/{id}` | `200` entry, `404` if unknown |
| Several | `POST {MATERIALS_DB_URL}/api/v1/structures/batch` with `{"ids": [...]}` (at most 100) | `200 {"results": [entry, ...], "missing": [id, ...]}` |

```json
{"id": "mp-149", "formula": "Si2", "structure": {"@module": "pymatgen.core.structure", "@class": "Structure", "...": "..."},
 "source": "relaxed PBE", "updated_at": "2026-11-01T00:00:00Z"}
```

- **Authentication:** an `X-API-Key: <MATERIALS_DB_API_KEY>` header on every request. `401` or
  `403` is treated as "unavailable" (the key is wrong), not as "not found".
- **IDs:** 1–100 characters, `[A-Za-z0-9][A-Za-z0-9_.:-]*`. Other IDs are rejected before any call.
- **`structure`:** a pymatgen `Structure.as_dict()`; molecules are refused. The platform writes it
  as CIF and runs the normal upload checks (`StructureLimits`), so the database does not need
  to pre-validate.
- **Errors:** connection errors, timeouts and `5xx` mean "try later" (`503
  materials_db_unavailable` to the user, retried twice with back-off). A non-JSON or malformed
  answer gives `502 materials_db_error`.
- **Platform API:** `GET /api/v1/materials/import/` returns `{"enabled": bool}`.
  `POST /api/v1/materials/import/ {"ids": [...]}` returns one result per ID:
  `{"db_id", "ok", "duplicate"?, "material"?, "error"?}`. Imported materials are ordinary
  materials with `source = {"type": "database", "db_id": ...}`.

## 2. Authentication model (JWT, no Django ORM)

- **Users:** stored in `app_users`. Login is by username, which is matched case-insensitively.
  - Passwords are hashed with `django.contrib.auth.hashers`: Argon2, with PBKDF2 as a fallback.
  - Hashes are upgraded automatically on login when the hasher settings change.
- **Password rules:** a minimum of 10 characters; common and purely numeric
  passwords are rejected, as are passwords similar to the username or full name.
  An ORM-free validator is used, because Django's built-in one needs `user._meta`.
- **Tokens:** PyJWT with HS256, signed with `JWT_SIGNING_KEY`.
  - The key must be at least 32 bytes and, in production, different from `DJANGO_SECRET_KEY`.
  - The algorithm is pinned on decode.
  - Claims: `iss`, `aud`, `sub` (user ID), `sid`, `jti`, `type`, `iat`, `exp`.

  | Token | Lifetime | Use |
  |---|---|---|
  | access (`type=access`) | `JWT_ACCESS_TTL_MINUTES`, default 15 minutes | `Authorization: Bearer <jwt>` |
  | refresh (`type=refresh`) | absolute session lifetime (`JWT_REFRESH_TTL_HOURS`, default 12) | `POST /auth/refresh/`, rotated on every use |

- **Server-side sessions:** every login creates an `app_auth_sessions` document,
  and both tokens carry its `sid`. Each request checks that the session still
  exists, so revocation takes effect immediately:
  - Logout revokes the session.
  - A password change revokes all other sessions.
  - An administrator password reset revokes all sessions.
  - A disabled account is rejected on every request and refresh.
- **Refresh rotation and replay detection:**
  - The session stores the `jti` of the only valid refresh token.
  - Presenting an older one revokes the whole session.
  - Exception: the token replaced by the most recent rotation is accepted for
    `JWT_REFRESH_REUSE_GRACE_SECONDS` (default 30). This handles parallel
    browser requests that refresh at the same moment. The caller joins the
    current chain, and no new rotation happens.
- **Password recovery:** there is no self-service reset (no email). An
  administrator runs `python backend/manage.py reset_password --username <name>`.
  An admin API and UI follow in Phase 6.
- **Browser sessions (Dash):**
  - The browser talks only to the Dash server.
  - The JWT pair is kept in Flask's signed, `HttpOnly` session cookie (`mp_session`)
    and is never exposed to JavaScript.
  - The Dash server refreshes the access token proactively, within 30 seconds of
    expiry, and again on any 401. It then writes the new pair back to the session.
- **CSRF on the Dash server:**
  - Double-submit token: the `_csrf_token` cookie must match the `X-CSRFToken`
    header. Dash's renderer sends this header automatically.
  - An Origin check applies to every state-changing request.
  - The token is rotated on login.
- **Account enumeration:** a failed login returns the same error and takes
  similar time, whether or not the username exists.

## 3. REST API implemented in Phases 1–4 and 6

| Method and path | Auth | Notes |
|---|---|---|
| `GET /api/v1/health/` | none | MongoDB ping; 503 when the database is unavailable |
| `POST /api/v1/auth/register/` | none | `username`, `password`, `full_name`, optional `company` and `position`; rate-limited per IP |
| `POST /api/v1/auth/login/` | none | Returns `access`, `refresh`, their expiry times, and `user`; rate-limited per IP and per username |
| `POST /api/v1/auth/refresh/` | refresh JWT in body | Returns a new pair; rate-limited per IP |
| `POST /api/v1/auth/logout/` | access JWT | Revokes the session |
| `GET, PATCH /api/v1/auth/me/` | access JWT | PATCH changes only `full_name`, `company` and `position` |
| `POST /api/v1/auth/change-password/` | access JWT | |
| `GET /api/v1/calculations/` | access JWT | `search`, `status`, `program`, `page`, `page_size` (max 100) |
| `GET /api/v1/calculations/{id}/` | access JWT | Ownership enforced |
| `GET /api/v1/dashboard/summary/` | access JWT | Counts, recent activity and results, notifications |
| `POST /api/v1/materials/upload/` | access JWT | `{filename, content, name?}`; 201 if new, 200 with `duplicate: true` if already uploaded |
| `GET /api/v1/materials/` and `{id}/`, `{id}/structure/` | access JWT | Owner only; other users' materials return 404 |
| `GET /api/v1/modeling-programs/` and `{program}/` | access JWT | Usable programs with at least one visible property |
| `GET /api/v1/modeling-programs/{program}/properties/`, `methods/?properties=a,b`, `profiles/` | access JWT | Methods are filtered to those that support every selected property |
| `GET /api/v1/modeling-programs/{program}/parameters/?properties=a,b&profile=p` and `parameters/{property}/` | access JWT | Merged schema, with defaults resolved from the profile, plus `editable` |
| `POST /api/v1/calculations/validate/` | access JWT | `{material_id, program_id, properties[], method_id, profile_id, parameters{}}` → `{valid, errors[], warnings[], request}` |
| `POST /api/v1/calculations/estimate/` | access JWT | The validation report plus `estimate` (stages, total core-hours, runtime, credits) |
| `POST /api/v1/calculations/plan/` | access JWT | The validation report plus `plan` (stages with fingerprints, `shared`, `reusable_from`, positions, edges, estimate) and `submission_allowed` |
| `POST /api/v1/calculations/submit/` | access JWT + `Idempotency-Key` | 201 if new, 200 on replay, 409 on key conflict or unvalidated property; rate-limited by `calc_submit` |
| `GET /api/v1/calculations/{id}/` | access JWT | Full detail; updates the status from the queue first. Owner, shared users and admins |
| `POST /api/v1/calculations/{id}/cancel/`, `retry/` | access JWT | Owner or admin; 409 when not allowed in the current status |
| `GET /api/v1/calculations/{id}/resource-usage/` | access JWT | `sacct` data for the calculation's SLURM jobs |
| `GET /api/v1/cluster/summary/` | access JWT | Aggregated cluster status |
| `GET /api/v1/admin/cluster/nodes/` | admin | Per-node details |
| `POST /api/v1/admin/calculations/reconcile/` | admin | Updates up to `RECONCILE_BATCH_SIZE` non-terminal calculations |
| `GET /api/v1/notifications/`, `POST /api/v1/notifications/mark-read/` | access JWT | |

Error format: `{"error": {"code": "...", "message": "...", "details": {...} | null}}`.

### Administration API (Phase 6, administrators only)

| Endpoint | Purpose |
|---|---|
| `GET admin/users/`, `GET/PATCH admin/users/{id}/`, `POST admin/users/{id}/reset-password/` | Search, detail, role and status (disabling revokes sessions), password reset |
| `GET admin/catalog/`, `PATCH admin/catalog/programs/{id}/`, `PATCH admin/catalog/programs/{id}/{properties,methods,profiles}/{item}/` | Catalog data; validated, audit-logged |
| `GET admin/workflows/` | Adapter stages, dependencies, result sources, execution statistics |
| `GET admin/calculations/`, `POST admin/calculations/reconcile/` | All calculations with filters; reconcile |
| `GET/PATCH admin/policies/` | Resource and submission policies (`app_settings`, key `policies`) |
| `GET admin/usage/?from&to` | CPU-, node- and memory-hours by user, program and property (`sacct`, ≤ 92 days) |
| `GET admin/cluster/{nodes,queue,health,utilization}/` | Read-only SLURM views (`squeue`, `sinfo --version`, `sacct` probe, `sreport`) |
| `GET admin/audit-logs/` | Filter by action prefix, actor, target and date |

- **Safeguards:**
  - Administrators cannot disable or demote themselves.
  - The last active administrator cannot be disabled or demoted.
- **What stays fixed in code:**
  - Catalog edits cannot add parameters or stages, change parameter types, or edit method `program_settings`.
  - `exec_config` is restricted to `[A-Za-z0-9_.-]`.
  - Publishing a property, by setting its status to `validated`, is logged as `workflow.published`.
- **Policies** replace `CLUSTER_LIMITS` for estimates and checks. The per-user limits are checked
  before an idempotency key is reserved, so a replay of an accepted submission is never blocked.
  Administrators are exempt.

## 4. Versions verified (2026-11-22)

- Dash 3.4.0, crystal-toolkit 2026.7.20, dash-bootstrap-components 2.0.4, plotly 7.1.0,
  dash-mp-components 0.5.2, pymatgen 2026.10.24 (frontend).
  - Dash 3 because every `crystal-toolkit` release requires `dash<4`.
  - The structure viewer was checked in headless Chrome on the Submit page.
  - crystal-toolkit 2026.7.20 calls the old pymatgen graph constructors
    (`StructureGraph.with_*`). The frontend adds aliases to the new `from_*` names;
    remove them once Crystal Toolkit is updated.
- Django 5.2.19, DRF 3.18.3, PyJWT 2.15.1, pymongo 4.10.1 (kept below 4.11 for jobflow-remote 1.0.1).
- pymatgen 2026.10.24 for development. In Phase 3, pin it to the version installed on the HPC.
- MongoDB 8.0.38 for local development.

## 5. Open items for later phases

- Read the jobflow-remote project configuration and the jobstore collection names (Phase 3).
- Map jobflow-remote states to `WorkflowStatus` for the installed release (Phase 3).
- Detect the SLURM version and whether accounting is available on the head node (Phase 3/4).
- Add an admin API and UI for password resets and enabling or disabling accounts (Phase 6).
- Materials search in external databases (`GET /materials/search/`, for example Materials
  Project). Needs a decision on API keys and outbound network access from the head node.
- Apply reuse during execution: feed reusable stage outputs (`prev_dir` / output
  references) into new flows instead of only reporting them.
- Phonons for polar materials: enable `born_maker` (DielectricMaker) and validate it.
- Validate each property end to end on the cluster with the Runner and VASP, then set
  `validation_status = "validated"`.
- The HPC administrator must confirm `PrivateData` and accounting (`slurmdbd`).
  Monitoring degrades without them.
- Calibrate the estimation coefficients against real accounting data.
