# Code reference

One entry per source file, generated from the module docstrings by
`scripts/dev/gen_code_reference.py`. Do not edit by hand: improve the docstring and regenerate.
For how the parts fit together, read [the architecture](../project%20overview/architecture.md) first.

## Contents

- [Backend configuration](#backend-configuration) (`backend/config/`)
- [Shared backend helpers](#shared-backend-helpers) (`backend/common/`)
- [Backend apps](#backend-apps) (`backend/apps/`)
- [Workflow engine](#workflow-engine) (`backend/engines/`)
- [Integrations](#integrations) (`backend/integrations/`)
- [Frontend](#frontend) (`frontend/`)
- [Shared enums and contracts](#shared-enums-and-contracts) (`shared/`)
- [Setup scripts](#setup-scripts) (`scripts/setup/`)
- [Deployment checks](#deployment-checks) (`scripts/deploy/`)
- [Developer scripts](#developer-scripts) (`scripts/dev/`)
- [Deployment templates](#deployment-templates) (`deploy/`)

## Backend configuration

Django settings, URL root, WSGI/ASGI entry points.

### `backend/config/`

#### `backend/config/__init__.py`

Package marker.

#### `backend/config/asgi.py`

> ASGI entry point: HTTP (the same Django app as wsgi.py) and the Python Lab's WebSockets.
>
> Production runs gunicorn/waitress (WSGI) for the REST API and daphne for WebSockets:
>
>     daphne -b 127.0.0.1 -p 8001 backend.config.asgi:application
>
> with the reverse proxy sending ``/ws/`` to port 8001. In development ``manage.py runserver`` serves
> both (``daphne`` is in INSTALLED_APPS).

#### `backend/config/settings.py`

> Django settings (webapp.md 2.2, 9, 10).
>
> * No SQL database: ``DATABASES = {}``; all persistence is PyMongo.
> * No django.contrib.auth/admin/sessions/contenttypes apps (they need the ORM).
> * Token-authenticated JSON API only; no cookies, so no CSRF/session middleware.
> * All configuration comes from environment variables (optionally a ``.env`` file).

#### `backend/config/urls.py`

> API routing.
>
> Core platform APIs are mounted here directly. Feature services (calculations, cluster, ...)
> come from the service registry (settings.PLATFORM_SERVICES, backend/services).

#### `backend/config/wsgi.py`

> WSGI entry point, e.g. ``gunicorn backend.config.wsgi:application`` from the project root.

## Shared backend helpers

Database access, errors, pagination, throttling, time helpers.

### `backend/common/`

#### `backend/common/__init__.py`

> Cross-cutting helpers for the Django layer: environment parsing (env), MongoDB access
> for apps (db), error types and the JSON error format (exceptions), permissions, rate
> limiting (throttling), password rules, UTC time helpers and the health check.

#### `backend/common/db.py`

> Django-side access to the MongoDB integration, configured from ``settings.MONGODB``.

- `mongo_settings()`
- `app_db()`
- `collection()`

#### `backend/common/env.py`

> Typed environment-variable helpers. Configuration never lives in source code (webapp.md 10).

- `env_str()`
- `env_bool()`
- `env_int()`
- `env_list()`

#### `backend/common/exceptions.py`

> Domain errors and a uniform JSON error format: ``{"error": {"code", "message", "details"}}``.

- class `AppError`: Base class for expected, user-facing domain errors.
- class `InvalidCredentials`
- class `AccountDisabled`
- class `UsernameTaken`
- class `RegistrationClosed`
- class `InvalidRefreshToken`
- class `NotFound`
- `api_exception_handler()`
- class `FileTooLarge`

#### `backend/common/health.py`

> GET /api/v1/health/: liveness and MongoDB reachability, for proxies and the check scripts.

- class `HealthView`: Liveness/readiness probe. Reveals no configuration details.

#### `backend/common/params.py`

> Parsing of query-string parameters shared by the API views and services.

- `int_param()`: ``value`` as an int, or ``default`` when it is missing or not a whole number (``?page=abc``).
- `page_params()`: (page >= 1, page_size in 1..max_size) from ``page`` and ``page_size`` query parameters.

#### `backend/common/password_validation.py`

> ORM-free password validators.
>
> Django's ``UserAttributeSimilarityValidator`` reads ``user._meta`` (an ORM model
> attribute) to name the matching field, which crashes for our plain user objects.
> This subclass keeps Django's similarity logic and uses readable labels instead.

- class `AttributeSimilarityValidator`

#### `backend/common/permissions.py`

> Role-based permissions (webapp.md 4.1, 9). Users are :class:`AppUser`, not Django ORM users.

- class `IsAuthenticatedUser`
- class `IsAdmin`
- class `IsExpertOrAdmin`

#### `backend/common/throttling.py`

> MongoDB-backed fixed-window rate limiting (webapp.md 2.2).
>
> Counters live in the ``rate_limits`` collection with a TTL index, so they are
> shared by all backend processes without Redis or Django's per-process cache.

- `parse_rate()`: ``"10/min"`` -> ``(10, 60)``.
- class `MongoRateThrottle`
- class `UserRateThrottle`
- class `AnonRateThrottle`
- class `LoginIpThrottle`
- class `RegisterIpThrottle`
- class `SubmitThrottle`: Calculation submissions per user.
- class `RefreshIpThrottle`
- class `LoginUsernameThrottle`: Limits login attempts per target account, regardless of source IP.
- class `MessageThrottle`: Messages sent per user (next.md B3).

#### `backend/common/timeutils.py`

> UTC time helpers. All times are stored in MongoDB as UTC with millisecond precision.

- `utc_now()`
- `to_mongo_precision()`: MongoDB stores datetimes with millisecond precision; truncate so values round-trip exactly.
- `ensure_aware()`: MongoDB stores UTC; treat naive datetimes read back as UTC.
- `iso()`

## Backend apps

One Django app per feature: views (HTTP), services (logic), repositories (MongoDB).

### `backend/apps/`

#### `backend/apps/__init__.py`

> Feature apps of the REST API. They share one pattern (not every app needs every file):
>
> * ``urls.py``         routes under /api/v1/<feature>/ (mounted in backend/config/urls.py)
> * ``views.py``        DRF views: parse the request, check permissions, call the service layer
> * ``serializers.py``  input validation and output shapes
> * ``service*.py`` / ``*_service.py`` / module per admin area: the rules; no HTTP objects
> * ``repository.py``   the only code that reads or writes the feature's MongoDB collections
>
> Apps:
> * authentication     register, login, refresh, logout (JWT, revocable sessions)
> * users              user documents and profile rules (no endpoints of its own)
> * materials          structure upload and storage
> * modeling_programs  the catalog as users see it (programs, properties, methods, parameters)
> * calculations       validate/estimate/plan, submit, status sync, cancel/retry, results, files
> * notifications, dashboard
> * cluster            read-only SLURM summary and per-calculation usage
> * administration     admin API: users, catalog editing, policies, reconcile, audit log

### `backend/apps/administration/`

#### `backend/apps/administration/__init__.py`

Package marker.

#### `backend/apps/administration/apps.py`

Django AppConfig of this app.

- class `AdministrationConfig`

#### `backend/apps/administration/audit.py`

> Append-only audit log (webapp.md 5.8). Entries are never updated or deleted by the application.

- class `AuditLog`

#### `backend/apps/administration/catalog_admin.py`

> Catalog administration: programs, properties, methods, profiles (webapp.md 5.2, 5.3, 5.5).
>
> Administrators change catalog *data* only. Workflow code stays in version-controlled
> adapters (``backend/engines/workflow/adapters``), so:
>
> * stages a property may use, and parameter keys, must already exist in the program's
>   adapter; new parameters or stages cannot be invented here;
> * method ``program_settings`` (functional switches mapped to program input) are read-only;
> * nothing is executable, and every value is type- and range-checked before it is stored.
>
> Publishing a property (``validation_status = "validated"``) makes it visible to users in
> production; it is audit-logged as a workflow publication change. Every update records the
> changed fields and their previous values in the audit log.

- `catalog_overview()`: Everything, including disabled and unvalidated entries, for the admin catalog page.
- `update_program()`
- `update_property()`
- `update_method()`
- `update_profile()`

### `backend/apps/administration/management/`

#### `backend/apps/administration/management/__init__.py`

Package marker.

### `backend/apps/administration/management/commands/`

#### `backend/apps/administration/management/commands/__init__.py`

Package marker.

#### `backend/apps/administration/management/commands/backfill_search_fields.py`

> Fill the results-browser search fields on calculations created before they existed (next.md C1).
>
>     python backend/manage.py backfill_search_fields            # material.elements / reduced_formula
>     python backend/manage.py backfill_search_fields --results  # also result_summary of finished calculations
>
> Idempotent. ``--results`` reads job outputs through jobflow-remote (like opening the Results
> tab), so it needs the queue database and can take a while.

- class `Command`

#### `backend/apps/administration/management/commands/create_admin.py`

> Create the first administrator, or promote an existing user to administrator.
>
>     python backend/manage.py create_admin --username admin --full-name "Site Admin"
>
> The password is read interactively, or from ADMIN_PASSWORD for non-interactive use.

- `read_new_password()`
- `check_password_rules()`
- class `Command`

#### `backend/apps/administration/management/commands/record_resource_usage.py`

> manage.py record_resource_usage: store the measured resources of finished jobs now.
>
> The status sync records jobs as calculations finish. This command backfills calculations
> synced before resource recording existed, or after files became readable again.

- class `Command`

#### `backend/apps/administration/management/commands/reset_password.py`

> Administrator password reset (no email exists, so there is no self-service reset).
>
>     python backend/manage.py reset_password --username alice
>
> Sets a new password and signs the user out everywhere. The password is read
> interactively, or from ADMIN_PASSWORD for non-interactive use. Administrators can
> also do this in the web interface (Admin > Users).

- class `Command`

#### `backend/apps/administration/management/commands/run_workflow_tests.py`

> Run real workflow tests on the cluster: submit the easiest calculation of each program, wait, save the files.
>
>     python backend/manage.py run_workflow_tests --user admin                      # qe, abinit, cp2k: static on Si
>     python backend/manage.py run_workflow_tests --user admin --programs qe --properties static,band_structure
>     python backend/manage.py run_workflow_tests --user admin --programs vasp --properties all --timeout-hours 12
>
> The user must be an administrator to run properties that are still ``testing`` in the catalog (test runs).
> Everything goes through the normal submission path, so the measured resource usage of every job is recorded and
> improves later estimates. See ``backend/apps/calculations/workflow_tests.py`` for what is saved.

- class `Command`

#### `backend/apps/administration/management/commands/seed_catalog.py`

> Load the version-controlled default catalog into MongoDB (idempotent).
>
>     python backend/manage.py seed_catalog            # insert missing entries only
>     python backend/manage.py seed_catalog --update   # also overwrite existing entries with code defaults
>     python backend/manage.py seed_catalog --program qe --fields parameter_schema,estimation_model
>         # refresh only these fields of the existing QE documents (new parameters and cost model); everything
>         # else an administrator edited (enabled, exec_config, pricing, validation status) is kept
>
> By default, existing documents are never modified, so administrator edits
> (pricing, enabling, validation status) are kept.

- class `Command`

#### `backend/apps/administration/management/commands/setup_indexes.py`

> One-shot, idempotent index setup for application collections (webapp.md 7).
>
>     python backend/manage.py setup_indexes --dry-run   # inspect only
>     python backend/manage.py setup_indexes
>
> Only collections with the application prefix are touched; nothing is ever dropped.

- class `Command`

### `backend/apps/administration/`

#### `backend/apps/administration/operations.py`

> Administrator views of calculations, workflows, platform resource usage and audit logs
> (webapp.md 5.4, 5.5, 5.7, 5.8). Everything here is read-only.

- `parse_date()`
- `list_calculations()`
- `workflows()`: Workflow implementations (code) with the catalog entries that use them and execution history.
- `usage_report()`: CPU-hours, node-hours and memory of platform jobs, by user, program and property (from ``sacct``).
- `queue_with_platform_jobs()`: Full SLURM queue (administrators only) with platform jobs linked to calculations.
- `audit_logs()`

#### `backend/apps/administration/policies.py`

> Application resource and submission policies (webapp.md 5.6).
>
> Administrators change these in the web interface; they are stored in ``app_settings``
> (key ``policies``) and fall back to the environment settings (``CLUSTER_LIMITS``) when
> never set. They are application policies only: SLURM partitions and the jobflow-remote
> worker configuration still enforce the real limits on the HPC.

- class `Field`
- `defaults()`
- `current()`
- `describe()`
- `validate()`
- `update()`

#### `backend/apps/administration/stats.py`

> Platform statistics for administrators (GET /api/v1/admin/stats/?days=30).
>
> Everything comes from the application's own MongoDB collections (no cluster accounting needed), so the page
> works even when SLURM's ``sacct`` is unreachable. CPU-hours stay in the usage report (operations.usage_report).

- `platform_stats()`

#### `backend/apps/administration/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/administration/users_admin.py`

> User management for administrators (webapp.md 5.1).
>
> * Search by username, full name, company or position.
> * Detail: profile, calculation history and counts, active sessions, recent account activity.
> * Change the role, enable/disable the account (disabling signs the user out everywhere).
> * Reset the password, the only password-recovery path (also signs the user out everywhere).
>
> Safeguards: administrators cannot disable or demote themselves, and the last active
> administrator cannot be disabled or demoted (the platform would become unmanageable).
> Every change is audit-logged. Credit balances and adjustments come with Phase 5.

- class `AdminSafeguard`
- `list_users()`
- `detail()`
- `update()`
- `reset_password()`
- `usernames()`: id -> username for display (audit logs, calculation lists).

#### `backend/apps/administration/views.py`

> Administrator APIs (webapp.md 5). Every view requires the administrator role.

- class `AdminView`
- class `ReconcileCalculationsView`: POST /api/v1/admin/calculations/reconcile/ - synchronize every non-terminal calculation (one bounded batch).
- class `AdminUsersView`
- class `AdminUserDetailView`
- class `AdminUserPasswordView`
- class `AdminCatalogView`
- class `AdminProgramView`
- class `AdminCatalogItemView`: PATCH properties/<id>, methods/<id>, profiles/<id> of a program.
- class `AdminWorkflowsView`
- class `AdminCalculationsView`
- class `AdminStatsView`: GET /api/v1/admin/stats/?days=7|30|90|365 - platform statistics from the application's database.
- class `AdminUsageReportView`
- class `AdminResourceModelsView`: GET /api/v1/admin/resources/ - measured job resources and the estimation model per program stage.
- class `AdminCollectUsageView`
- class `AdminPoliciesView`
- class `AdminClusterQueueView`
- class `AdminClusterHealthView`
- class `AdminClusterUtilizationView`
- class `AdminAuditLogView`
- class `AdminApprovalsView`: GET /api/v1/admin/approvals/ - calculations waiting for approval, oldest first.
- class `AdminApproveView`
- class `AdminRejectView`
- class `AdminApproveBatchView`
- class `AdminRejectBatchView`

### `backend/apps/authentication/`

#### `backend/apps/authentication/__init__.py`

Package marker.

#### `backend/apps/authentication/apps.py`

Django AppConfig of this app.

- class `AuthenticationConfig`

#### `backend/apps/authentication/authentication.py`

> DRF authentication with JWT access tokens bound to MongoDB sessions (webapp.md 2.2).

- class `TokenContext`: Available as ``request.auth`` on authenticated requests.
- class `JWTAuthentication`

#### `backend/apps/authentication/jwt_tokens.py`

> JWT issuing and verification, bound to revocable server-side sessions (webapp.md 2.2).
>
> * **Access token** (``type=access``): short-lived (default 15 minutes), sent as
>   ``Authorization: Bearer <jwt>``.
> * **Refresh token** (``type=refresh``): exchanged at ``/auth/refresh/`` for a new
>   pair. Rotated on every use. Its lifetime is the absolute session lifetime.
> * **Session** (``<prefix>auth_sessions``): created at login. Both tokens carry its
>   ``sid``. Deleting the session revokes both tokens immediately (logout, password
>   change, admin action). The session stores the ``jti`` of the only refresh token
>   that is currently valid. Presenting an older refresh token means it was replayed,
>   so the whole session is revoked. One exception: the token replaced by the
>   most recent rotation is accepted for ``REFRESH_REUSE_GRACE_SECONDS``. The
>   caller then joins the current chain (no new rotation), so parallel browser
>   requests that refresh at the same moment do not log the user out.
>
> Claims: ``iss``, ``aud``, ``sub`` (user ID), ``sid``, ``jti``, ``type``, ``iat``,
> ``exp``. HS256 with ``JWT_SIGNING_KEY``; the algorithm is pinned on decode.

- class `TokenError`: The token is malformed, has a bad signature, has expired, or is of the wrong type.
- class `TokenPair`
- `encode()`
- `decode()`
- class `SessionRepository`
  - `rotate()`: Atomically replace the current refresh jti. False if ``old_jti`` is no longer current.
- class `JWTService`
  - `refresh()`: Return ``(user_id, new pair)``. Raises TokenError if the session is invalid or the token was replayed.
  - `verify_access()`: Signature, expiry and type checks, and the session must still exist.

#### `backend/apps/authentication/serializers.py`

> Input validation for authentication endpoints (plain DRF serializers, no ORM).

- class `RegisterSerializer`
- class `LoginSerializer`
- class `RefreshSerializer`
- class `ChangePasswordSerializer`
- class `ProfileUpdateSerializer`

#### `backend/apps/authentication/services.py`

> Authentication use cases. Views stay thin; all rules live here.
>
> Users log in with a username. No email is stored, so there is no
> self-service password reset: administrators reset passwords
> (``manage.py reset_password`` now, admin API in Phase 6).

- class `LoginResult`
- `validate_new_password()`
- class `AuthService`

#### `backend/apps/authentication/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/authentication/views.py`

> Authentication API (webapp.md 8: /api/v1/auth/...).

- class `RegisterView`
- class `LoginView`
- class `RefreshView`
- class `LogoutView`
- class `MeView`
- class `ChangePasswordView`

### `backend/apps/calculations/`

#### `backend/apps/calculations/__init__.py`

Package marker.

#### `backend/apps/calculations/approval_service.py`

> Administrator approval of users' calculations (next.md B2).
>
> A calculation submitted by a plain *user* is stored with status ``pending_approval`` and
> ``submission.state = "awaiting_approval"`` and is never sent to jobflow-remote. An
> administrator then:
>
> * **approves** it: it moves to ``submitted``/``pending`` and goes through the normal durable
>   submission (``submission_service._submit_to_queue``), or
> * **rejects** it with a reason: it becomes ``rejected`` (terminal).
>
> Both are conditional updates, so two administrators acting at once cannot both win, and both
> are written to the audit log and notified to the owner. The owner can cancel while it waits.

- `list_pending()`: Calculations waiting for approval, oldest first. Children of a batch are grouped into one
- `approve_batch()`
- `reject_batch()`
- `approve()`
- `reject()`
- `approval_view()`: Public approval info for the calculation detail (None for calculations that never needed it).

#### `backend/apps/calculations/apps.py`

Django AppConfig of this app.

- class `CalculationsConfig`

#### `backend/apps/calculations/batch_service.py`

> Batch calculations: one configuration over many structures (next.md C3).
>
> A batch is a parent record (``<prefix>batches``) whose children are ordinary calculations
> carrying ``batch_id``. Children go through ``submission_service.submit`` with keys derived from
> the batch's Idempotency-Key, so resubmitting a batch never duplicates a child, and all the
> single-calculation machinery (durable submission, status sync, cancel, retry, results,
> approval) applies to each child unchanged.
>
> * **Validation first:** every structure is validated with the same configuration before
>   anything is created. The batch is refused if any structure is invalid.
> * **Policies:** the per-user limits are checked once for the whole batch (N new calculations),
>   then each child skips its own check.
> * **Approval:** children of a plain user are created ``pending_approval``. Administrators get
>   one notification per batch and can approve or reject the batch as a whole.
> * **Status:** derived from the children on every read; never stored.
>
> Document::
>
>     {batch_id, owner_id, name, idempotency_key, request_hash, config: {program_id, properties,
>      method_id, profile_id, parameters}, material_ids: [...], children: [calculation_id, ...],
>      created_at}

- class `BatchConflict`
- `validate()`: Per-structure validation and estimate; creates nothing.
- `submit()`
- `derived_status()`: Aggregate status of a batch from its children.
- `batch_public()`
- `detail()`
- `list_batches()`
- `cancel()`
- `retry()`

#### `backend/apps/calculations/export_service.py`

> Export calculations and results as JSON, CIF or CSV (next.md C1).
>
> * **JSON**: everything the API shows about a calculation: detail, results overview, every
>   available normalized result kind and the structures.
> * **CIF**: the final (calculated) structure, or the input structure when there is none yet.
> * **CSV**: one row per calculation with the headline scalar values.
>
> One calculation gives one file. Several give a ZIP of per-calculation files for JSON and CIF,
> and a single CSV with one row each. Visibility is the same as for the calculation itself.

- class `ExportFile`
- `export_one()`
- `export_many()`

#### `backend/apps/calculations/files_service.py`

> Read-only browser for job run directories (webapp.md 4.4 Files, Phase 4).
>
> The backend runs on the HPC head node, where the jobflow-remote workers' run
> directories are mounted. For each job of a calculation, the files in its run
> directory are listed and can be downloaded, with these safeguards:
>
> * only run directories below the allowed roots (``RESULTS["FILE_ROOTS"]``, default:
>   the workers' ``work_dir``) are read; symbolic links leading outside them are skipped;
> * licensed or sensitive files (``POTCAR*`` by default) are never listed or served;
> * a file is addressed by an opaque id derived from the calculation, job and relative
>   path; downloads resolve the id by listing again, so only listed files can be served;
> * listing depth, number of files and download size are bounded.
>
> Server paths are never returned to clients.

- class `JobFile`
- `category_of()`
- `allowed_roots()`
- `file_id()`
- `list_files()`: Files of every job of the calculation, grouped by stage order.
- `find_file()`
- `max_download_bytes()`

#### `backend/apps/calculations/idempotency.py`

> Idempotency keys for submissions (webapp.md 9: idempotent, retry-safe submission).
>
> A unique index on (user_id, key) makes the reservation atomic. Records expire
> through a TTL index; calculation records themselves never expire.

- `request_hash()`
- class `IdempotencyRepository`
  - `reserve()`: Reserve the key. Returns None if newly reserved, else the existing record.

#### `backend/apps/calculations/repository.py`

> Read access to application calculation records (``<prefix>calculations``).
>
> Phase 1 only reads. Records are created by the submission pipeline in Phase 3.
> Document shape (integration contract, see docs/project overview/integration-contracts.md)::
>
>     {
>       calculation_id, owner_id, shared_with: [user_id, ...], project_id (None: the default project),
>       material: {name, formula}, program_id, properties: [...], method, profile,
>       status, outcome, submitted_at, completed_at, updated_at,
>       credits: {estimated, consumed}
>     }

- `visible_to()`: Ownership filter: users only see calculations they own or were explicitly shared (webapp.md 4.2).
- class `CalculationRepository`
  - `list_for_user()`: ``scope`` narrows the list further (e.g. one project's calculations).
  - `search()`: Results browser query (next.md C1). ``scope`` is the visibility filter of the viewer.
  - `update_if()`: Conditional atomic update: applies only if the document still matches ``expected``.

#### `backend/apps/calculations/request_service.py`

> Calculation request validation and estimation (webapp.md 4.3 steps 1-7, 6.1 steps 3-11).
>
> All validation happens here, on the backend. The frontend's checks are only for
> convenience. Errors and warnings are field-addressed lists, so the submission
> wizard can show each one next to the step it belongs to.

- class `CalculationRequestSerializer`
- `cluster_limits()`: Resource policy for estimates and checks: administrator settings over the environment defaults.
- class `ValidationReport`
- `is_admin()`: Administrators may submit ``testing`` properties as test runs (validation on the cluster).
- `validate_request()`
- `estimate_request()`

#### `backend/apps/calculations/resource_usage.py`

> Measured resources of every job, and the estimator fitted to them.
>
> Recording
> =========
> When :func:`collect` (called by the status sync) sees a job of a calculation that has finished
> (COMPLETED or FAILED) and is not yet recorded, it stores one document in ``resource_usage``. Every
> calculation is recorded, including test runs of properties that are not yet validated:
>
> * **measured**: the job's ``mpp_usage.json``, written by ``usage_probe`` in the worker's
>   ``post_run``. It holds wall time, CPU time and peak memory from the job's Slurm cgroup. Without
>   the file (an older job, or a backend that cannot see the run directory), the wall time comes from
>   jobflow-remote's start and end times and the cores from the plan. Memory is then unknown.
> * **features**: the stage's features stored with the calculation's estimate at submission
>   (backend/engines/workflow/estimation.py, :func:`stage_features`).
> * **labels**: program, stage, method, profile, properties, the owner, whether the run was a test
>   (any property not validated) and whether the job ran the program (``role = compute``) or was a
>   light helper.
>
> Estimating
> ==========
> :func:`predictor` is installed into ``estimation.set_predictor`` at start-up. For a (program, stage) it
> fits ``estimation.fit`` to the completed compute jobs (at most ``MAX_ROWS``, newest first) and caches
> the model for ``CACHE_SECONDS``. A method with at least ``MIN_SAMPLES_METHOD`` records gets its own
> model. Failed jobs are kept for the record but never fitted, because their times are truncated.

- `read_usage_file()`: The job's mpp_usage.json, only below an allowed root (the Files tab's rule).
- `build_record()`: One resource_usage document for a finished job of calculation ``doc``.
- `record_key()`: One record per run of a job: a rerun (same uuid and index) finishes at another time and is recorded too,
- `collect()`: Record every finished job of ``doc`` that is not recorded yet; returns the new keys.
- `backfill()`: Record the finished jobs of every submitted calculation (newest first, at most ``limit``).
- `invalidate()`
- `calculation_records()`: The calculation's measured usage, one entry per job attempt, oldest first (calculation page).
- `failed_records()`: The usage records of a calculation's FAILED jobs (retry looks for jobs that ran out of time).
- `timed_out()`: Whether a FAILED job of the calculation ran (nearly) its whole requested walltime: it was killed by
- `training_rows()`
- `predictor()`
- `install()`
- `summary()`: Records and one model per (program, stage) for Admin > Resources.

#### `backend/apps/calculations/results_service.py`

> Result retrieval and normalization (webapp.md 4.4, 4.5, Phase 4).
>
> Request-driven like status synchronization (webapp.md 2.3): when a client asks for
> results, every completed stage that provides results is looked up, its job output is
> loaded once from the jobflow jobstore, normalized (``backend.engines.workflow.results``) and
> cached in ``app_results``. The cache key includes the job uuid and run index, so a
> retried job is read again. Raw atomate2 documents stay in the jobstore; only bounded,
> plot-ready data is stored here.

- `collect()`: Normalize and cache results of newly completed stages. Returns problems (never raises).
- `results_for()`
- `overview()`: Headline results (webapp.md 4.4 Results) plus what can be plotted.
- `result_summary()`: Scalar headline values kept on the calculation record for search and CSV export.
- `kind_results()`
- `structures()`: Initial (uploaded) and calculated structures, as pymatgen dicts (webapp.md 8: structures/).

#### `backend/apps/calculations/results_views.py`

> Results and files API (webapp.md 8: Results and Files).
>
>     GET results/                      headline results and the list of available result kinds
>     GET results/<kind>/               one normalized result kind (summary, convergence, band_structure,
>                                       dos, phonons, elastic, eos, dielectric, optics)
>     GET structures/                   initial and calculated structures (pymatgen dicts)
>     GET bands/, dos/                  shortcuts for results/band_structure/ and results/dos/
>     GET files/                        job files (run directories), grouped by stage
>     GET files/<file_id>/download/     stream one listed file
>
> Visibility is the same as for the calculation itself: owners (and users it is shared
> with) and administrators; everyone else gets 404.

- `visible_calculation()`
- class `ResultsOverviewView`
- class `ResultKindView`
- class `StructuresView`
- class `FilesView`
- class `FileDownloadView`
- class `SearchView`: GET /api/v1/calculations/search/ - the results browser.
- class `ExportOneView`: GET /api/v1/calculations/<id>/export/?as=json|cif|csv (not ?format=: DRF reserves it for content negotiation)
- class `ExportManyView`: POST /api/v1/calculations/export/ {"ids": [...], "format": "json|cif|csv"}

#### `backend/apps/calculations/search_service.py`

> Results browser: search calculations and their headline results (next.md C1).
>
> Scope: users see their own calculations and those shared with them, experts the same (shared
> calculations are how they see users' work), administrators everything. Filters: formula or
> name, elements (all of), program, property, status, owner, submission date range, and
> "has results". Rows carry the cached ``result_summary`` (results_service), which is filled the
> first time a calculation's results are read; ``backfill_search_fields --results`` fills it for
> older records.

- `search()`

#### `backend/apps/calculations/serializers.py`

> Output shapes of calculations for the API, and the list-query serializer.
>
> ``calculation_detail`` never includes server paths (``run_dir``). It also tells the client
> whether the viewer may act on the calculation (owner or administrator: cancel, retry).

- class `CalculationListQuerySerializer`
- `calculation_detail()`: Full calculation view (webapp.md 4.4). Internal paths and fingerprints of other users are never exposed.
- `viewer_actions()`: What the viewer may do with the calculation (owner or administrator only).
- `calculation_summary()`: Row for the calculation table (webapp.md 4.2).

#### `backend/apps/calculations/service.py`

> The calculations service: the reference implementation of the service contract.
>
> It owns the materials, modeling-programs and calculations APIs and runs on the
> jobflow-remote/SLURM workflow engine.

#### `backend/apps/calculations/sharing_service.py`

> Sharing a calculation with experts (next.md B1).
>
> The owner (or an administrator) shares a calculation with users who have the *expert* role.
> Experts it is shared with can view it and its results (``repository.visible_to``) but not
> cancel or retry it. Every change is audited.

- `shared_with()`
- `list_shares()`
- `share()`
- `unshare()`

#### `backend/apps/calculations/submission_service.py`

> Planning, idempotent submission, on-demand status sync, cancel, retry, reconciliation.
>
> webapp.md 2.3, 6.1 and 9 (submission reliability). There are no background
> workers: everything below runs inside an API request.
>
> Submission states (``submission.state``):
>
>     pending -> submitting -> submitted
>                       \-> uncertain   (the submit call failed; the queue could not be checked)
>                       \-> failed      (the queue was checked: the flow is not there)
>
> * Before the queue is touched, the flow uuid and the job -> stage map are saved
>   (durable intent).
> * Every flow carries ``mp_calculation_id`` in its metadata. A request that finds
>   a submission in ``pending``, ``submitting`` or ``uncertain`` first searches the
>   queue by that id. It resubmits only when the queue was checked and holds no
>   flow, and the record is older than ``SUBMISSION_STALE_SECONDS``.
> * All status transitions are conditional updates on the previous status, so
>   concurrent requests cannot move a calculation backwards or report a transition twice.

- class `IdempotencyConflict`
- class `PropertyNotValidated`
- class `ActionNotAllowed`
- class `SubmissionLimitReached`
- class `WorkflowManagerUnavailable`
- `plan_request()`
- `submit()`: Validate and submit one calculation. ``batch_id`` marks it as a child of a batch (next.md C3):
- `needs_approval()`: Plain users' calculations wait for an administrator when the policy is on (next.md B2).
- `notify_admins()`
- `material_fields()`: Material identity copied onto the calculation; ``elements``/``reduced_formula`` are the
- `program_exec_config()`: The jobflow-remote exec_config a program's compute jobs run with.
- `sync()`
- `cancel()`
- `retry()`
- `reconcile_all()`: Admin 'reconcile now': synchronize non-terminal calculations in one bounded batch.

#### `backend/apps/calculations/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/calculations/views.py`

> Calculation endpoints: list, validate, estimate, plan, submit, detail, cancel, retry.
>
> Views stay thin: they check visibility (404 for calculations the user may not see) and
> call ``request_service`` (validation, estimates) or ``submission_service`` (everything that
> touches the workflow queue). Results and files are in ``results_views.py``.

- class `CalculationListView`: GET /api/v1/calculations/ - searchable, filterable, paginated; ownership enforced.
- class `CalculationDetailView`: GET /api/v1/calculations/{id}/ - synchronizes status on demand (webapp.md 2.3).
- class `CalculationPlanView`: POST /api/v1/calculations/plan/ -> validation report, workflow DAG, reuse candidates, estimate.
- class `CalculationSubmitView`: POST /api/v1/calculations/submit/ with an ``Idempotency-Key`` header.
- class `CalculationCancelView`
- class `CalculationRetryView`
- class `CalculationValidateView`: POST /api/v1/calculations/validate/ -> {valid, errors[], warnings[], request}.
- class `CalculationEstimateView`: POST /api/v1/calculations/estimate/ -> validation report plus resources, runtime and credits.
- class `CalculationShareView`: GET: experts the calculation is shared with. POST/DELETE ``{"usernames": [...]}``: share/unshare.
- class `BatchValidateView`: POST {config, material_ids} -> per-structure validation and estimate; creates nothing.
- class `BatchListView`: GET: the user's batches. POST {name?, config, material_ids} with an Idempotency-Key: submit a batch.
- class `BatchDetailView`
- class `BatchCancelView`
- class `BatchRetryView`

#### `backend/apps/calculations/workflow_tests.py`

> Real workflow tests: submit the easiest calculation of each program through the platform, wait for it on the real
> cluster, and save what it produced.
>
> Each test goes the same way as a user's calculation (validation, plan, estimate, submission to jobflow-remote,
> Slurm, status sync, results), so a passing test shows that the whole chain works for that program and property.
> Properties that are still ``testing`` in the catalog run as test calculations, which only administrators may submit.
>
> For every test this module writes, under ``<out>/<program>/<properties>-<calculation id>/``:
>
> - ``calculation.json``: the API record, with the plan and the estimate
> - ``results/``: the analyzed results, as the Results page receives them
> - ``resource_usage.json``: the measured usage records (elapsed time, CPU time, peak memory, cores)
> - ``jobs/<stage>/``: generated inputs and program outputs. Text files up to 2 MB are copied; binary files
>   (wavefunctions, densities, NetCDF) are only listed in ``files.txt``
> - ``README.md``: a summary
>
> and ``<out>/REPORT.md`` lists every test of the run. Entry points: ``manage.py run_workflow_tests`` (submit, wait,
> save) and ``scripts/dev/save_workflow_test.py`` (save a calculation that already finished).

- class `WorkflowCase`
- `ensure_test_material()`: The user's test material (reused when the same structure was imported before).
- `submit()`
- `wait()`: Poll (and sync) until the calculation ends or ``timeout_s`` passes.
- `save()`: Write the calculation's inputs, outputs, analyzed results and usage under ``out``; returns the folder.
- `write_report()`
- `property_ids()`: Properties to test, one calculation each. ``["all"]`` means every property the user can see.
- `run()`: Submit, wait and save every (program, property) test; returns the cases (also written to REPORT.md).

### `backend/apps/cluster/`

#### `backend/apps/cluster/__init__.py`

Package marker.

#### `backend/apps/cluster/apps.py`

Django AppConfig of this app.

- class `ClusterConfig`

#### `backend/apps/cluster/monitor.py`

> Builds the read-only SLURM ``ClusterMonitor`` from settings (webapp.md 2.5, 5.7).
>
> The monitor runs fixed squeue/sinfo/sacct/sreport commands and caches their parsed output
> in ``app_cluster_cache`` for ``SLURM_CACHE_TTL_SECONDS``.

- `get_monitor()`
- `override_runners()`: Tests only: replace the SLURM command functions with fakes.

#### `backend/apps/cluster/service.py`

> The cluster status service (read-only SLURM monitoring).

#### `backend/apps/cluster/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/cluster/views.py`

> Cluster status API (webapp.md 2.5, 4.8, 5.7). Read-only; aggregated for users, detailed for admins.

- class `ClusterSummaryView`: GET /api/v1/cluster/summary/ - node states, CPUs, memory per partition, queue counts (no user data).
- class `AdminClusterNodesView`: GET /api/v1/admin/cluster/nodes/ - per-node details (administrators).
- class `CalculationResourceUsageView`: GET /api/v1/calculations/{id}/resource-usage/ - sacct accounting for the calculation's SLURM jobs (when

### `backend/apps/dashboard/`

#### `backend/apps/dashboard/__init__.py`

Package marker.

#### `backend/apps/dashboard/apps.py`

Django AppConfig of this app.

- class `DashboardConfig`

#### `backend/apps/dashboard/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/dashboard/views.py`

> GET /api/v1/dashboard/summary/ - everything the user dashboard needs in one call (webapp.md 4.2).

- class `DashboardSummaryView`

### `backend/apps/hello/`

#### `backend/apps/hello/__init__.py`

> Minimal example service (docs/project overview/adding-a-service.md). Enabled by ENABLE_EXAMPLE_SERVICES.

#### `backend/apps/hello/service.py`

> Descriptor of the example "hello" service.

#### `backend/apps/hello/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/hello/views.py`

> Example service API: submit a task to the echo engine and read it back.
>
> The view stays thin and talks only to the engine via the registry, which is exactly the
> shape a real service (for example a Python runner) would have.

- class `HelloTasksView`
- class `HelloTaskView`

### `backend/apps/labhub/`

#### `backend/apps/labhub/__init__.py`

> JupyterLab on the cluster: Unix accounts (LDAP), hand-off to JupyterHub, service tokens, lab audit.
>
> See docs/project overview/lab-operations.md. The hub side lives in jupyter/hub/, the JupyterLab extension in
> jupyter/lab-extension/.

#### `backend/apps/labhub/config.py`

> Settings access for the lab service (``settings.LAB`` and ``settings.LAB_LDAP``).

- class `LabNotConfigured`
- `lab()`
- `hub_configured()`
- `hub_secrets()`
- `ldap_settings()`
- `uid_range()`
- `accounts_configured()`
- `directory()`
- `override_directory()`: Tests: use a directory backed by ldap3's MOCK_SYNC strategy.

#### `backend/apps/labhub/hpc_accounts.py`

> Personal Unix accounts, created by the platform in LDAP (one per platform user, same UID/GID on every node).
>
> Lifecycle (administrators only):
>
> * **create**: the Unix name is the platform user name when it is a valid POSIX name that nobody uses, otherwise the
>   administrator chooses one. The number comes from the reserved range ``LAB_LDAP_UID_MIN..MAX``. It must be free
>   in LDAP, and it is reserved atomically in MongoDB (unique indexes on user, name and number), so two concurrent
>   requests can never get the same one. UID = GID (user-private group). Numbers and names are never reused.
> * **lock / unlock**: no login and no new jobs (login shell nologin + account expiry). Disabling a platform user
>   locks the account automatically (``LAB_LOCK_ON_DISABLE``) and revokes the user's JupyterLab tokens.
> * Accounts are **never deleted** by the platform: home directories and results stay with their owner.
>
> A dry run reports the entries that would be written, without writing anything.
> Home directories are not created by LDAP. ``hpc/admin/mpp-mkhome`` does that, run by the administrators or
> through the single sudoers rule documented in docs/project overview/lab-operations.md.

- class `AccountConflict`
- class `InvalidUnixName`
- class `DirectoryUnavailable`
- `public()`
- `get()`
- `get_by_unix_name()`
- `status()`
- `suggested_name()`
- `create()`
- `set_locked()`
- `lock_on_disable()`: Called when a platform user is disabled. Returns a warning when the account could not be locked.

#### `backend/apps/labhub/hub_auth.py`

> HMAC authentication of the hub's server-to-server calls (no user session involved).
>
> Headers::
>
>     X-MPP-Hub-Timestamp: <unix seconds>
>     X-MPP-Hub-Nonce:     <16-64 url-safe characters, never reused>
>     X-MPP-Hub-Signature: v1=<hex HMAC-SHA256(secret, "<ts>\n<nonce>\n<METHOD>\n<path>\n" + body)>
>
> The timestamp must be within ``LAB_SIGNATURE_MAX_SKEW_SECONDS``, and a nonce is accepted once (stored with a
> TTL), so captured requests cannot be replayed. Both the current and the previous secret are accepted, so the secret
> can be rotated without downtime. jupyter/hub/mpp_jupyterhub/platform.py implements the signing side.

- `signature()`
- `verify()`: (ok, reason). ``request`` is a DRF/Django request; the body is read raw.
- class `HubSignature`

### `backend/apps/labhub/management/`

#### `backend/apps/labhub/management/__init__.py`

Package marker.

### `backend/apps/labhub/management/commands/`

#### `backend/apps/labhub/management/commands/__init__.py`

Package marker.

#### `backend/apps/labhub/management/commands/migrate_pylab.py`

> Export the old Python Lab's notebooks for JupyterLab on the cluster (read-only on the sources).
>
>     python backend/manage.py migrate_pylab                       # dry run: what would be exported
>     python backend/manage.py migrate_pylab --user alice          # only some users (repeatable)
>     python backend/manage.py migrate_pylab --export /srv/mpp/pylab-export-2026-12-06
>
> Each user's bundle is then imported by that user (as their Unix account) with
> hpc/admin/import_pylab_bundle.py. See docs/project overview/lab-operations.md, section 8.

- class `Command`

### `backend/apps/labhub/`

#### `backend/apps/labhub/pylab_migration.py`

> Export the old Python Lab's notebooks (backend/apps/pylab) as bundles for JupyterLab on the cluster.
>
> Read-only on the sources: notebooks are read from ``<PYLAB_ROOT>/projects/<owner>/<project>/`` (or, for notebooks
> of the first Python Lab, from their cells in MongoDB) and written to a **new** directory. Nothing in PYLAB_ROOT or
> MongoDB is changed. The old Python Lab keeps working until its removal is approved.
>
> Bundle layout (one folder per user, imported by that user with hpc/admin/import_pylab_bundle.py)::
>
>     <out>/<platform username>/
>         manifest.json                     # files with sha256 and sizes, sources, notebook ids, problems
>         projects/<project slug>/
>             project.json                  # JupyterLab project (mpp-jupyterlab format), template "migrated"
>             README-migrated.md
>             <notebook>.ipynb              # at the project root, so relative paths such as data/x.csv still work
>             data/...                      # the project's data files
>             notebooks/ results/ envs/     # empty, as in new projects
>
> Notebook changes: the kernel becomes the standard ``python3``, and ``metadata.materials_platform.migrated_from``
> records where the notebook came from. Cells and outputs are unchanged.

- class `MigrationError`
- class `FilePlan`
- class `UserPlan`
- `build_plan()`
- `export()`: Write the bundles. Refuses to write into an existing user folder (never overwrites).

#### `backend/apps/labhub/service.py`

> Descriptor of the JupyterLab-on-the-cluster service (JupyterHub + BatchSpawner,
> docs/project overview/lab-operations.md).
>
> It has no navigation entry of its own: the "Python Lab" entry (/lab) becomes the JupyterLab launcher once the hub
> is configured, and the old in-platform Python Lab stays until its notebooks are migrated.

#### `backend/apps/labhub/tickets.py`

> Single-use hand-off tickets: the platform (where the user is signed in) -> the hub (another origin).
>
> The browser posts the ticket to ``<hub>/hub/mpp-login`` in a form (never in a URL, so it is not logged). The
> hub redeems it once, server to server (``POST /api/v1/lab/hub/redeem/``, HMAC-signed). A ticket lives
> ``LAB_TICKET_TTL_SECONDS`` (60 s). Only its SHA-256 is stored, and redeeming is atomic.

- `issue()`
- `redeem()`: The ticket document (user_id, sid) if valid, unused and unexpired; marks it used. Otherwise None.

#### `backend/apps/labhub/tokens.py`

> Opaque, scoped service tokens for the users' JupyterLab servers (``Authorization: MppToken <token>``).
>
> A JupyterLab server needs to call the platform for its user (materials, calculations, cluster summary, lab audit).
> It gets a token from the hub at spawn time. The token:
>
> * is random (``mpt_`` + 43 characters); only its SHA-256 is stored;
> * expires (``LAB_TOKEN_TTL_HOURS``) and is revoked when the user is disabled or demoted below expert, changes or
>   has their password reset, logs out of the platform session it came from, or when their HPC account is locked;
> * is **deny by default**: it authenticates only requests whose (method, path) is on its scope's allow-list.
>   Everything else is refused here, before any view runs, so a new endpoint is never reachable with a token by
>   accident (tests/backend/test_labhub.py checks every URL pattern).
>
> The allow-list mirrors the JupyterLab extension's proxy list (jupyter/lab-extension/mpp_jupyterlab/
> platform_client.py); a test keeps the two equal.

- `path_allowed()`
- class `ServiceTokenContext`: ``request.auth`` for token requests. ``sid`` is the platform session the token was issued from.
- `issue()`: Return (raw token, expires_at, token_id). The raw token is shown once and never stored.
- `lookup()`: The live token document for ``raw`` or None (unknown, expired or revoked).
- `revoke()`
- `revoke_for_user()`
- `revoke_for_session()`
- `active_count()`
- class `MppTokenAuthentication`

#### `backend/apps/labhub/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/labhub/views.py`

> Lab API (mounted at /api/v1/lab/).
>
> Users (platform session):    GET status/, POST launch/
> JupyterLab (MppToken):       POST audit/
> Administrators:              GET/POST admin/users/<id>/hpc-account/, POST admin/users/<id>/hpc-account/lock/
> Hub (HMAC, no session):      POST hub/redeem/, GET hub/users/<unix name>/, POST hub/tokens/renew/,
>                              POST hub/tokens/revoke/, GET hub/policy/

- `lab_policy()`
- `launch_state()`: (can_launch, reason, account).
- `hub_user()`
- class `LabStatusView`
- class `LabLaunchView`: Issue a single-use ticket; the frontend posts it to the hub in a form (new tab).
- class `LabAuditView`: Audit events from a user's JupyterLab server (package operations, submissions, imports).
- class `AdminHpcAccountView`
- class `AdminHpcAccountLockView`
- class `HubView`
- class `HubRedeemView`
- class `HubUserView`: Used by the authenticator's refresh_user: is this person still allowed?
- class `HubTokenRenewView`
- class `HubTokenRevokeView`
- class `HubPolicyView`

### `backend/apps/materials/`

#### `backend/apps/materials/__init__.py`

Package marker.

#### `backend/apps/materials/apps.py`

Django AppConfig of this app.

- class `MaterialsConfig`

#### `backend/apps/materials/bulk_service.py`

> Add many structures at once for a batch (next.md C3).
>
> Sources, in one request: structure files as text (CIF/POSCAR/CONTCAR), a ZIP of such files
> (base64), and IDs of the external materials database. Every structure goes through the same
> ``parse_structure`` checks as a single upload and is de-duplicated against the user's library.
> The answer has one item per structure, in input order, so the user sees exactly which
> structures failed and why.

- `add_structures()`

#### `backend/apps/materials/import_service.py`

> Import structures from the external materials database by ID (next.md C4).
>
> Each structure is fetched over HTTP (backend/integrations/materials_db), written out as CIF and
> parsed by the same ``parse_structure`` as an upload, so every upload check (size, sites,
> ordering, lattice, interatomic distances) applies. Identical structures already owned by the
> user are reused, like duplicate uploads. The result is reported per ID: one bad ID never
> fails the others.

- class `MaterialsDbDown`
- class `MaterialsDbBroken`
- `db_settings()`
- `enabled()`
- `import_by_ids()`: Import structures for ``user``; returns one result per requested ID, in order.

#### `backend/apps/materials/repository.py`

> Uploaded materials (``<prefix>materials``). Owner-only access.
>
> Document::
>
>     {material_id, owner_id, name, formula, reduced_formula, content_hash,
>      summary: {...}, facts: {...}, structure: <pymatgen Structure.as_dict()>,
>      source: {type: "upload", filename, format}, created_at}

- `to_public()`
- class `MaterialRepository`

#### `backend/apps/materials/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/materials/views.py`

> Materials API (webapp.md 8: /api/v1/materials/...). Users only ever see their own materials.

- `structure_limits()`
- class `UploadSerializer`
- class `ListQuerySerializer`
- class `MaterialUploadView`: POST /api/v1/materials/upload/ - CIF or POSCAR/CONTCAR text. Identical uploads are de-duplicated.
- class `MaterialListView`
- class `MaterialDetailView`
- class `MaterialStructureView`
- class `MaterialImportView`: POST /api/v1/materials/import/ {"ids": [...]} - import from the external materials database (next.md C4).
- class `MaterialBulkView`: POST /api/v1/materials/bulk/ {files: [{filename, content}], zip: <base64>, db_ids: [...]}

### `backend/apps/messaging/`

#### `backend/apps/messaging/__init__.py`

> Messaging between users, experts and administrators (next.md B3).

#### `backend/apps/messaging/apps.py`

Django AppConfig of this app.

- class `MessagingConfig`

#### `backend/apps/messaging/messaging_service.py`

> Messaging rules (next.md B3).
>
> * Who may *start* a conversation is decided by :mod:`backend.apps.messaging.policy`;
>   participants may always reply.
> * A conversation may be about a calculation; the sender must be able to see it.
> * The recipient gets a notification for the first unread message of a conversation (not
>   for every message, to keep the notification list readable).
> * Delivery is by polling (no websockets).

- class `MessagingNotAllowed`
- `conversation_public()`
- `message_public()`
- `list_conversations()`
- `unread()`
- `contacts()`: Active users this user may start a conversation with.
- `start()`: Open (or reuse) a conversation with ``recipient`` (a username) and post the first message.
- `reply()`
- `messages()`: ``before`` is a message id: returns the page of messages older than it.
- `mark_read()`

#### `backend/apps/messaging/policy.py`

> Who may start a conversation with whom (next.md B3). Stdlib only.
>
> * user   -> expert, admin
> * expert -> expert, admin
> * admin  -> anyone (to answer or follow up)
>
> User-to-user conversations are not allowed. Once a conversation exists, both participants
> may always reply, whatever their roles are now.

- `can_start()`
- `contact_roles()`

#### `backend/apps/messaging/repository.py`

> Conversations and messages (``<prefix>conversations``, ``<prefix>messages``).
>
> conversation::
>
>     {conversation_id, participants: [user_id, user_id] (sorted), pair_key, created_by,
>      subject: {calculation_id} | None, created_at, last_message_at, preview,
>      unread: {user_id: n}}
>
> message::
>
>     {conversation_id, sender_id, body, created_at}
>
> ``pair_key`` (participants + subject) is unique: one conversation per pair and topic.

- `pair_key()`
- class `MessagingRepository`
  - `add_message()`: Store a message; returns it and the recipient's unread count *before* it.
  - `list_messages()`: Up to ``limit`` messages older than the message ``before_id``, oldest first (newest last).

#### `backend/apps/messaging/service.py`

> Descriptor of the messaging service (next.md B3).

#### `backend/apps/messaging/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/messaging/views.py`

> Messaging API (next.md B3). Thin views: the rules are in messaging_service.

- class `ConversationsView`
- class `MessagesView`
- class `MarkReadView`
- class `ContactsView`
- class `UnreadView`

### `backend/apps/modeling_programs/`

#### `backend/apps/modeling_programs/__init__.py`

Package marker.

#### `backend/apps/modeling_programs/apps.py`

Django AppConfig of this app.

- class `ModelingProgramsConfig`

#### `backend/apps/modeling_programs/repository.py`

> Catalog collections: modeling programs, properties, methods, profiles (webapp.md 5.2-5.3).
>
> Every document belongs to one program (``program_id``). Parameter schemas live
> on the program, so one program's parameters never apply to another program.

- class `CatalogRepository`
  - `upsert()`: Insert a seed document. Existing documents are kept unless ``overwrite`` (admin edits win);

#### `backend/apps/modeling_programs/service.py`

> Catalog rules: what users may see and select (webapp.md 4.3 steps 2-6, 5.2-5.3).
>
> * A program is usable when it is enabled and its ``workflow_implementation`` has
>   a registered code adapter.
> * A property is shown when it is enabled and validated. In development
>   (``CATALOG_INCLUDE_UNVALIDATED``), unvalidated properties are also shown, with
>   a flag.
> * Methods are filtered to those that support every selected property.
> * Parameter schemas come from the selected program only, filtered to the
>   selected properties, with defaults from the selected profile.

- `program_public()`
- `property_public()`
- `method_public()`
- `profile_public()`
- `method_supports()`
- class `CatalogService`
  - `for_user()`: The catalog as ``user`` sees it: administrators also see the ``testing`` properties, so they

#### `backend/apps/modeling_programs/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/modeling_programs/views.py`

> Modeling program catalog API (webapp.md 8: /api/v1/modeling-programs/...).

- class `ProgramListView`
- class `ProgramDetailView`
- class `ProgramPropertiesView`
- class `ProgramMethodsView`: ?properties=a,b limits the list to methods that support all of them.
- class `ProgramProfilesView`
- class `ProgramParametersView`: Merged schema for several properties: ?properties=a,b&profile=standard.
- class `PropertyParametersView`: GET /modeling-programs/{program_id}/parameters/{property_id}/?profile=standard (webapp.md 8).

### `backend/apps/notifications/`

#### `backend/apps/notifications/__init__.py`

Package marker.

#### `backend/apps/notifications/apps.py`

Django AppConfig of this app.

- class `NotificationsConfig`

#### `backend/apps/notifications/repository.py`

> User notifications (``<prefix>notifications``). Created when status changes are observed (webapp.md 2.3).

- `to_public()`
- class `NotificationRepository`

#### `backend/apps/notifications/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/notifications/views.py`

> Notification endpoints: list the user's notifications and mark them read.
>
> Notifications are created by the calculations app when a calculation reaches a final state.

- class `NotificationListView`
- class `NotificationMarkReadView`

### `backend/apps/projects/`

#### `backend/apps/projects/__init__.py`

Package marker.

#### `backend/apps/projects/project_service.py`

> Projects: group calculations (jobs) by research question, like folders.
>
> Rules:
> * Projects are private to their owner. A calculation shared with you stays in its owner's project.
> * Every user has one **default project** ("Default project"), created on first use. It holds
>   calculations submitted without a project and those of a deleted project; it cannot be deleted.
> * Names are unique per owner (case-insensitive), 1-100 characters; descriptions up to 2000.
> * Deleting a project never deletes calculations: they move to the default project.
> * Moving calculations between projects is allowed for the owner's own calculations only.

- class `ProjectNameTaken`
- class `DefaultProjectLocked`
- `ensure_default()`: The owner's default project, created on first use (safe under concurrent requests).
- `public()`
- `list_projects()`
- `get()`: The user's project (404 for anyone else's).
- `detail()`
- `create()`
- `update()`
- `delete()`
- `move_jobs()`: Move the user's own calculations into the project.
- `resolve_for_submit()`: The project a new calculation goes into: the given one (must be the user's) or the default.
- `jobs_filter()`: Calculation filter for the project's jobs (raises 404 for a project that is not the user's).

#### `backend/apps/projects/repository.py`

> Projects (``<prefix>projects``): named groups of a user's calculations (jobs).
>
> Document shape::
>
>     {project_id, owner_id, name, name_normalized, description, is_default, created_at, updated_at}
>
> A calculation belongs to a project through its ``project_id``. Calculations submitted before projects
> existed have no ``project_id``; they belong to the owner's default project.

- class `ProjectRepository`
  - `jobs_filter()`: Calculations of ``project`` (the default project also holds the owner's unassigned ones).
  - `counts()`: {project_id: {total, pending, queued, running, completed, failed, last_submitted_at}}.

#### `backend/apps/projects/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/projects/views.py`

> Project endpoints (mounted at /api/v1/projects/ by the calculations service).

- class `ProjectListView`: GET: the user's projects with job counts. POST {name, description?}: create one.
- class `ProjectDetailView`: GET, PATCH {name?, description?}, DELETE (its jobs move to the default project).
- class `ProjectJobsView`: POST {calculation_ids: [...]}: move the user's own calculations into the project.

### `backend/apps/pylab/`

#### `backend/apps/pylab/__init__.py`

> Python Lab: notebooks connected to the platform's results (experts and administrators).

#### `backend/apps/pylab/consumers.py`

> Python Lab WebSocket: one connection per open notebook, relaying its IPython kernel in real time.
>
> ``/ws/pylab/<notebook_id>/?ticket=<ticket>`` (Django Channels, served by daphne). The ticket comes from
> ``POST /api/v1/pylab/notebooks/<id>/ticket/`` (signed, 60 s, bound to the user and the notebook); the
> browser asks the frontend for it, so it never holds the JWT. Ticket auth also makes cross-site
> WebSocket hijacking moot: there is no cookie to ride on.
>
> The consumer opens the notebook's Jupyter session (its kernel keeps running between connections until
> idle-culled) and a WebSocket to the kernel's channels on the Jupyter Server, and translates:
>
> browser -> server  ``{"type": "execute", "cell_id", "code"}``, ``{"type": "interrupt"}``,
>                    ``{"type": "restart"}``, ``{"type": "save", "notebook"}``, ``{"type": "ping"}``
> server -> browser  ``notebook`` (the saved .ipynb, on connect), ``kernel`` (state: starting, idle, busy,
>                    restarting, dead), ``execute_input`` (cell_id, execution_count), ``output`` (cell_id, an
>                    nbformat output), ``clear`` (cell_id, wait), ``done`` (cell_id, status,
>                    execution_count), ``saved`` (last_modified), ``error`` (message), ``pong``
>
> Outputs are nbformat outputs (stream, execute_result, display_data, error), so the browser keeps the
> notebook in .ipynb form and saving sends it back unchanged.

- class `NotebookConsumer`

#### `backend/apps/pylab/notebook_service.py`

> Python Lab notebooks: metadata, files on the Jupyter Server, project files, connected results, export.
>
> Notebook document (``<prefix>pylab_notebooks``)::
>
>     {notebook_id, owner_id, name, project, path,
>      connected: {calculation_id, title, material, program, status, band_gap_ev, files} | None,
>      created_at, updated_at}
>
> The notebook itself is a Jupyter ``.ipynb`` file at ``path`` (relative to ``<PYLAB_ROOT>/projects``),
> read and written through the Jupyter Server's contents API (engine ``jupyter``). It runs in an IPython
> kernel of that server, reached over WebSocket (backend/apps/pylab/consumers.py); users save it
> explicitly. Notebooks belong to a *project*: a folder ``<PYLAB_ROOT>/projects/<owner>/<project slug>/``
> holding the notebooks and their ``data/``, which is also the kernels' working directory. Notebooks are
> private to their owner.
>
> Notebooks created before the Jupyter Server (cells stored in MongoDB) are written to ``.ipynb`` files
> the first time they are opened.

- `new_notebook()`: An nbformat 4 notebook with the given (cell_type, source) cells.
- `project_rel()`: The project folder relative to <PYLAB_ROOT>/projects (the Jupyter Server's root).
- `project_dir()`
- `public()`
- `get_owned()`
- `list_for()`
- `create()`
- `save()`: Rename the notebook or move it to another project (its kernel is stopped: the path changes).
- `delete()`
- `touch()`
- `ticket()`: A short-lived, signed ticket that opens the notebook's WebSocket (the browser never holds the JWT).
- `read_ticket()`: (user id, notebook id) of a valid ticket; raises signing.BadSignature otherwise.
- `kernel_status()`
- `restart()`: Stop the notebook's kernel (a new one starts when the notebook is opened or run again).
- `environment()`
- `files()`
- `upload()`: Write a file into the project. Large files arrive in several requests: the first with
- `delete_file()`
- `connect()`: Connect a completed calculation (its results are copied into the project's data/), or disconnect.
- `export_ipynb()`: The notebook as last saved, as Jupyter .ipynb JSON.
- `validate_notebook()`: A notebook sent by the browser for saving, checked against nbformat 4.

#### `backend/apps/pylab/packages.py`

> Package Manager of the Python Lab: one Python environment per project, packages only from the private PyPI.
>
> The notebook kernels of the Python Lab otherwise run on the backend's own Python, which must never change. A
> project gets its own environment instead:
>
> * a venv in ``<PYLAB_ROOT>/envs/<owner>/<project>/default``, outside the project folder (so the Files card, the
>   project size limit and the export do not see it), made from ``PYLAB["BASE_PYTHON"]`` (default: the backend's
>   Python);
> * ``requirements.in`` and ``requirements.lock`` (exact pins with sha256) in the project folder, next to its data;
> * a kernelspec ``pylab-<hash>`` that starts the venv's Python through the same launcher.py, with the same memory,
>   file-size and thread limits as the default kernel. Notebooks of the project switch to it (and back when the
>   environment is deleted); open notebooks reconnect by themselves.
>
> The environment code is the JupyterLab Package Manager's (jupyter/lab-extension/mpp_jupyterlab/envs.py): pip runs
> from an argument list, only against ``MPP_INDEX_URL`` (``--index-url``, configuration files ignored), names and
> versions must be on the index, hashed lock, ``pip check``, size quota, one operation at a time, progress. pip
> starts from the same stripped environment as the kernels, without the backend's secrets. Every operation is
> recorded in the audit log (``pylab.package.<op>``).

- class `IndexUnavailable`
- class `EnvironmentBusy`
- `index_url()`
- `kernel_name()`
- `kernel_for()`: The kernel a notebook runs on: its project's environment when there is one, else the default kernel.
- `status()`
- `start()`
- `operation()`
- `search()`
- `versions()`

#### `backend/apps/pylab/routing.py`

> WebSocket routes of the Python Lab (mounted by backend/config/asgi.py).

#### `backend/apps/pylab/service.py`

> Descriptor of the Python Lab service (design: Python Lab.png).
>
> Notebooks run in IPython kernels of a Jupyter Server on the backend host (engine ``jupyter``), so the
> service is limited to experts and administrators; every endpoint and the WebSocket check the role too.

#### `backend/apps/pylab/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/pylab/views.py`

> Python Lab REST API. Thin views; the rules are in notebook_service. Experts and administrators only.
>
> Running cells and saving happen over the notebook's WebSocket (consumers.py); ``ticket/`` opens it.

- class `LabView`
- class `EnvironmentView`
- class `NotebooksView`
- class `NotebookView`
- class `TicketView`: POST: a signed ticket (60 s) for the notebook's WebSocket, ``/ws/pylab/<notebook_id>/?ticket=``.
- class `RestartView`: POST: stop the notebook's kernel (a fresh one starts when the notebook is opened again).
- class `KernelView`
- class `FilesView`: GET: the project's notebooks and files. POST {path, content_base64}: upload. DELETE ?path=: remove.
- class `ConnectView`: POST {calculation_id}: connect a completed calculation and copy its results to data/; null disconnects.
- class `ExportView`: GET: the notebook as last saved, as Jupyter .ipynb (nbformat 4) JSON.
- class `PackagesView`: The notebook's project environment (Package Manager).
- class `PackageOperationView`: GET: an operation's state, progress {percent, phase} and log.
- class `PackageIndexView`: GET ?q=&offset=&limit=: browse or search the private package index (A-Z when q is empty).
- class `PackageVersionsView`: GET: a package's versions on the index, marked installable for the environments' Python.

### `backend/apps/tools/`

#### `backend/apps/tools/__init__.py`

> Tools: structure editor and plotter (next.md E).

#### `backend/apps/tools/service.py`

> Descriptor of the Tools service (next.md E).

#### `backend/apps/tools/tools_service.py`

> Structure editor and plotter (next.md E).
>
> **Structure editor.** Operations on a pymatgen structure, applied in order:
>
> * ``substitute``: replace an element with another, for all sites or a fraction of them
>   (``fraction``; the first ``round(fraction * n)`` sites of that element, so the result is
>   reproducible). This changes the composition.
> * ``supercell``: ``[a, b, c]`` multiples or a 3x3 matrix.
> * ``vacancy``: remove the site at ``site`` (0-based index).
> * ``substitution_defect``: replace the species of one site.
> * ``interstitial``: add a species at fractional coordinates.
>
> Every result goes through the same checks as an upload (written as CIF and parsed with
> ``parse_structure``), so the editor can never produce a structure a calculation would refuse.
> Results are previewed, exported (CIF/POSCAR/JSON) or saved as a material for a calculation.
>
> **Plotter.** An uploaded JSON file of a pymatgen ``BandStructure(SymmLine)``, ``Dos``/
> ``CompleteDos``, ``PhononBandStructureSymmLine`` or ``PhononDos`` is decoded and normalized
> with the same code as calculation results, so the frontend draws it with the same plots.

- class `ExportFile`
- `checked()`: The structure re-read through the upload checks (raises ValidationError with the reason).
- `apply()`
- `parse_file()`: A CIF/POSCAR text as a structure to edit (not saved to the user's materials).
- `transform()`
- `export()`
- `save_material()`
- `parse_plot()`: Normalized plot data for an uploaded pymatgen JSON object.

#### `backend/apps/tools/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/tools/views.py`

> Tools API (next.md E): structure editor and plotter.

- class `ParseView`: POST {filename, content} -> {structure, summary} (nothing is saved).
- class `TransformView`: POST {structure, ops: [...]} -> {structure, summary}.
- class `ExportView`: POST {structure, format: cif|poscar|json} -> the file.
- class `SaveMaterialView`: POST {structure, name?} -> a new material of the user (for "Use in calculation").
- class `PlotParseView`: POST {content: <JSON text>} -> {kind: band_structure|dos|phonons, data: <normalized>}.

### `backend/apps/users/`

#### `backend/apps/users/__init__.py`

Package marker.

#### `backend/apps/users/apps.py`

Django AppConfig of this app.

- class `UsersConfig`

#### `backend/apps/users/domain.py`

> Application user (stored in MongoDB, not the Django ORM). Users log in with a username; no email is stored.

- `normalize_username()`
- `is_valid_username()`
- class `AppUser`
  - `needs_approval()`: Calculations of plain users wait for an administrator's approval (next.md B2).
  - `to_public_dict()`: Safe representation for API responses (never includes the password hash).

#### `backend/apps/users/repository.py`

> PyMongo repository for application users (``<prefix>users``).

- class `UserRepository`
  - `update_profile()`: Update profile fields only (full name, company, position); anything else is ignored.

### `backend/apps/workflows_custom/`

#### `backend/apps/workflows_custom/__init__.py`

> Custom (manual) workflows: save, version, share and run hand-edited step DAGs (next.md D).

#### `backend/apps/workflows_custom/apps.py`

Django AppConfig of this app.

- class `WorkflowsCustomConfig`

#### `backend/apps/workflows_custom/run_service.py`

> Running a saved custom workflow on a material (next.md D).
>
> A run is an ordinary calculation record with ``kind = "custom"``, ``program_id = "custom"``,
> ``workflow.implementation = "custom"`` and a snapshot of the workflow version it ran
> (``custom_workflow``). It therefore uses the same pipeline as every other calculation:
> idempotency, policies, administrator approval, durable submission, status sync, cancel,
> retry, results, files and readable errors. Hand-edited inputs are executed as written;
> ``warnings`` on the record says so.

- `run()`
- `build_for_queue()`: submission_service hook: (built, stages, default exec_config, per-stage exec_config).
- `runs_of()`

#### `backend/apps/workflows_custom/service.py`

> Descriptor of the custom-workflows service (next.md D).

#### `backend/apps/workflows_custom/urls.py`

URL routes of this app (path → view class).

#### `backend/apps/workflows_custom/views.py`

> Custom workflows API (next.md D). Thin views; the rules are in workflow_service and run_service.

- class `WorkflowsView`
- class `TemplatesView`
- class `ImportStructureView`: POST {program_id, material_id, files} -> {files, material}: a material's structure written into the
- class `ValidateView`: POST {steps} -> {valid, errors, plan}: check a definition without saving it. ``plan`` (the DAG
- class `WorkflowView`
- class `DuplicateView`
- class `ShareView`
- class `RunView`: GET: this user's runs of the workflow. POST {material_id, version?} with an Idempotency-Key: run it.

#### `backend/apps/workflows_custom/workflow_service.py`

> Saved custom workflows (next.md D): create, save new versions, duplicate, share, list.
>
> Document (``<prefix>custom_workflows``)::
>
>     {workflow_id, owner_id, name, description, version, steps, versions: [{version, steps, saved_at}],
>      shared_with: [user_id], created_at, updated_at}
>
> Every save creates a new, immutable version (runs record which version they used); the last
> ``MAX_VERSIONS`` are kept. Owners can share a workflow with experts, who may view, duplicate
> and run it.

- `allowed_programs()`: Programs ``user`` may put in a workflow: generic script steps run arbitrary commands on the
- `check()`
- `public()`
- `get_visible()`
- `list_for()`
- `create()`
- `save()`: Save a new version (and optionally rename).
- `version_steps()`
- `duplicate()`
- `delete()`
- `share()`
- `templates()`: Starting files per program the user may use, which of them are required, the file limits, and what each
- `import_structure()`: POST import-structure/: write a material's species, cell and atomic positions into a step's input files
- `structure_mismatches()`: Steps whose written-out structure is not the run's material (same atoms, element by element).

## Workflow engine

Program adapters, planning, estimation, status mapping, results. No Django: the workers import this package too.

### `backend/engines/`

#### `backend/engines/__init__.py`

> Execution engines: the back-ends that services hand work to (no Django imports).
>
> One package per engine:
>
> * ``workflow/``        the materials workflow engine: request -> stages -> atomate2/jobflow flow
>                        (program adapters, custom workflows), job states -> calculation status,
>                        raw outputs -> program-independent results
> * ``jobflow_remote/``  runs jobflow flows on the SLURM cluster (a WorkflowEngine)
> * ``jupyter/``         Python Lab: a Jupyter Server with IPython kernels on the backend host
> * ``echo/``            in-memory example TaskEngine (tests and docs only)
>
> Shared: :mod:`backend.engines.base` (the contracts) and :mod:`backend.engines.registry`.
> See docs/project overview/adding-a-service.md.

#### `backend/engines/base.py`

> Engine contracts (no Django imports).
>
> An *engine* executes work on behalf of a *service* (backend/services). Two shapes exist:
>
> * :class:`WorkflowEngine`: runs jobflow flows on the cluster. Its operations are the
>   :class:`~backend.integrations.jobflow_remote.gateway.WorkflowGateway` protocol, which the
>   calculations service already uses (submit, find_flows, flow_status, jobs, stop,
>   retry_failed, job_output, worker_roots).
> * :class:`TaskEngine`: runs one self-contained task and returns its result. This is the shape
>   for future engines such as a sandboxed Python runner or a database query engine.
>
> Every engine has an ``engine_id`` and a ``health()`` that never raises.

- class `EngineUnavailable`: The engine (or the system behind it) cannot be reached right now.
- class `TaskState`
- class `TaskStatus`
- class `Engine`
  - `health()`: ``{"available": bool, ...}``. Must not raise.
- class `TaskEngine`
  - `submit()`: Start a task and return its handle.
  - `result()`: Output of a completed task.
- class `WorkflowEngine`: A jobflow workflow back-end. ``gateway()`` returns the WorkflowGateway to use.

### `backend/engines/echo/`

#### `backend/engines/echo/__init__.py`

> Echo engine: an in-memory example TaskEngine (tests and docs only); see ``engine.py``.

#### `backend/engines/echo/engine.py`

> In-memory example :class:`~backend.engines.base.TaskEngine` (tests and docs only).
>
> It "runs" a task instantly and returns the payload's ``message`` upper-cased. It exists to show
> the TaskEngine contract end to end; see docs/project overview/adding-a-service.md.

- class `EchoEngine`

### `backend/engines/jobflow_remote/`

#### `backend/engines/jobflow_remote/__init__.py`

> jobflow-remote engine: runs jobflow flows on the SLURM cluster; see ``engine.py``.

#### `backend/engines/jobflow_remote/engine.py`

> The jobflow-remote/SLURM workflow engine (no Django imports).
>
> A thin wrapper: the real work stays in backend/integrations/jobflow_remote/gateway.py, and
> ``override_gateway`` keeps working for tests because ``gateway()`` calls ``get_gateway``.
> The project name is read on every call (``project`` is a callable) so configuration
> changes behave exactly as before the engine layer existed.

- class `JobflowRemoteEngine`

### `backend/engines/jupyter/`

#### `backend/engines/jupyter/__init__.py`

> Python Lab notebook engine: a Jupyter Server with IPython kernels on the backend host.
>
> See ``server.py`` (server management, contents/sessions/kernels API, isolation) and ``launcher.py``
> (the kernelspec's launcher, which applies resource limits before starting ipykernel).

#### `backend/engines/jupyter/launcher.py`

> Start an IPython kernel (ipykernel) for the Python Lab with resource limits.
>
> This is the ``argv`` of the "pylab" kernelspec that :class:`~backend.engines.jupyter.server.JupyterEngine`
> writes: ``python -I launcher.py -f {connection_file}``. It imports nothing from the platform. Before
> handing over to ipykernel it applies the limits passed in the kernelspec's environment (Linux and macOS;
> Windows has no setrlimit): address space (``PYLAB_MEMORY_BYTES``) and file size (``PYLAB_FILE_BYTES``).

#### `backend/engines/jupyter/server.py`

> Python Lab notebook engine: a Jupyter Server on the backend host (no Django imports).
>
> The Jupyter Server owns the notebook files (contents API, ``.ipynb`` under ``<root>/projects``) and the
> IPython kernels (one session, so one kernel, per notebook; kernelspec ``pylab``). The backend talks to
> it over its REST API and relays each kernel's WebSocket channels to the browser
> (backend/apps/pylab/consumers.py). It is bound to 127.0.0.1 and protected by a token.
>
> Two ways to run it:
>
> * **managed** (default): the first request starts ``jupyter server`` as a detached process and records
>   its url, token, pid and start time in ``<root>/jupyter/server.json``; every backend worker finds it
>   there. A lock file makes sure only one worker starts it.
> * **external**: ``url`` and ``token`` point at a Jupyter Server started elsewhere (e.g. a systemd unit
>   using the same configuration; see docs).
>
> Isolation is limited and deliberate (the Python Lab is for experts and administrators): the server and
> its kernels get a stripped environment (no database URIs or secrets of the backend), a private Jupyter
> configuration under ``<root>/jupyter`` (not ``~/.jupyter``), terminals disabled, and the kernels start
> through ``launcher.py``, which limits memory and file sizes on Linux. Kernels still run as the
> backend's operating-system user, so this is not a security sandbox.

- `stripped_environ()`: The environment the server, its kernels and the Package Manager's pip start from (no backend secrets).
- class `JupyterError`: The Jupyter Server could not be started or answered with an error.
- class `KernelLimits`
- class `JupyterEngine`
  - `session_for()`: The notebook's session (and kernel), started when missing. A session with another kernel (the
  - `stop_sessions_under()`: Stop every session of the notebooks in a project folder (relative to <root>/projects).
  - `write_kernelspec()`: A kernel running ``python`` (a project's venv) through launcher.py, with the same limits.
  - `channels()`: WebSocket url and headers of a kernel's channels (shell, iopub, stdin, control).
  - `stop_server()`: Stop a managed server (tests and maintenance).

### `backend/engines/`

#### `backend/engines/registry.py`

> Engine registry (no Django imports).
>
> Engines are registered as zero-argument factories, so nothing connects to a back-end until
> a service asks for it. ``override_engine`` replaces one engine in tests.

- class `UnknownEngine`
- `register_engine()`
- `get_engine()`
- `engine_ids()`
- `override_engine()`: Install a fake engine (tests only). Pass None to remove it.

### `backend/engines/workflow/`

#### `backend/engines/workflow/__init__.py`

> Workflow engine: turns a validated request into an atomate2 workflow and its results
> into plot-ready data. Framework-independent (no Django imports).
>
> * ``structures.py``  parse and validate uploaded CIF/POSCAR files, content hash
> * ``parameters.py``  schema-driven parameter validation and defaults
> * ``planner.py``     request -> DAG of stages, shared stages kept once, stage fingerprints
> * ``dag.py``         ordering, cycle detection, layout for drawing
> * ``adapters/``      one adapter per program (VASP, CP2K, ABINIT, FHI-aims, force fields):
>                      stages, checks, estimates, atomate2 flow builder; ``registry.py``
>                      maps catalog programs to adapters
> * ``status.py``      jobflow-remote job states -> stage states -> calculation status
> * ``results/``       atomate2 outputs -> program-independent results
>
> Executable workflow code lives here in version-controlled modules, never in the
> database (webapp.md 5.5).

### `backend/engines/workflow/adapters/`

#### `backend/engines/workflow/adapters/__init__.py`

> Program adapters (webapp.md 6.3).
>
> ``base.py`` defines the interface, ``staged.py`` the shared stage-based implementation
> (planning, checks, estimates), ``catalog_common.py`` catalog entries shared by programs.
> Each program package has ``catalog.py`` (default catalog seeded into MongoDB),
> ``adapter.py`` (stages, costs, checks) and ``workflow.py`` (atomate2 flow builder).
> ``registry.py`` registers the adapters by their ``workflow_implementation`` id.

### `backend/engines/workflow/adapters/abinit/`

#### `backend/engines/workflow/adapters/abinit/__init__.py`

Package marker.

#### `backend/engines/workflow/adapters/abinit/adapter.py`

> ABINIT adapter: stages, checks and resource estimation.
>
> Core-hours per stage::
>
>     base(stage) x (atoms/ref)^size_exponent x (ecut/ref)^basis_exponent x (k-points/ref) x spin x method factor
>                 x number of ABINIT calculations in the stage
>
> where k-points = kppa / atoms (k-points per reciprocal atom). The atomate2 stages (relax, static, nscf_line,
> nscf_uniform) are one calculation each; the property engines (abinit/*.py) run all their ABINIT calculations
> in one job, so their cost is the cost of one SCF of their cell times ``calculations_per_stage``.

- `dfpt_counts()`: (irreducible q-points, irreducible atomic perturbations per q), rough symmetry reduction: each
- `defect_runs()`: ABINIT calculations of the defects stage: a relaxation per defect and charge state (charge states only
- class `AbinitAdapter`

#### `backend/engines/workflow/adapters/abinit/catalog.py`

> Default ABINIT catalog (atomate2.abinit with abipy, verified against atomate2 0.1.7).
>
> ABINIT is a plane-wave DFT code with norm-conserving PseudoDojo pseudopotentials.
> The functional follows the pseudopotential table (PBE or PBEsol). The HPC
> administrator must install ABINIT, abipy (with its manager configuration) and the
> PseudoDojo tables in the workflow environment.
>
> Energies are in Hartree, as in ABINIT. Every property starts as "testing".

#### `backend/engines/workflow/adapters/abinit/defects.py`

> Point defects and migration barriers with ABINIT (compute nodes).
>
> ``abinit_defects``
>     Vacancies (every symmetry-inequivalent site), self-interstitials (largest empty spaces) and, with a dopant,
>     substitutions, dopant interstitials and dopant-vacancy complexes, in a supercell whose widths are at least
>     ``defect_min_length`` (candidate generation shared with the Quantum ESPRESSO engine). Every cell is relaxed
>     at fixed lattice, spin-polarized (defect moments). Formation energy of charge state q::
>
>         E_f(q, E_F) = E(q) − E(host) − Σᵢ nᵢ μᵢ + q (E_VBM + ΔV + E_F) + E_corr(q)
>
>     μᵢ: elemental reference phases (element-rich limit). For insulators (host gap > 0.05 eV) the charge states
>     −``defect_charges`` … +``defect_charges`` are computed (ABINIT ``charge``); E_corr is the point-charge
>     image correction −q² E_Madelung/ε (pymatgen Ewald sum of a point charge in a neutralizing background,
>     ε = ``defect_dielectric``) and ΔV the potential alignment (planar-averaged Hartree potentials of the defect and
>     host cells far from the defect, abipy). Reported: E_f of every charge state at E_F = VBM, the lowest E_f
>     versus E_F across the gap, thermodynamic charge-transition levels ε(q/q′), vertical (optical) transition
>     levels at fixed geometry with the Franck-Condon shift, Kohn-Sham defect levels in the gap, magnetic moments,
>     the density difference ρ(defect) − ρ(host) of neutral defects (cube files) and binding energies of
>     dopant-vacancy complexes E_b = E_f(A) + E_f(B) − E_f(AB) (positive: bound).
>
> ``abinit_migration``
>     Vacancy migration by the climbing-image nudged elastic band (ASE NEB, every image an ABINIT ground state),
>     end points relaxed with ABINIT.
>
> The analysis is program-independent: :func:`defect_study` and :func:`vacancy_migration` take a
> :class:`DefectBackend` (how to run and read one program); the analysis is :mod:`analysis.defects`.

- `abinit_backend()`
- `abinit_defects()`
- `abinit_migration()`

#### `backend/engines/workflow/adapters/abinit/dfpt.py`

> Density-functional perturbation theory with ABINIT, post-processed with anaddb and abipy (compute nodes).
>
> One multi-dataset ABINIT run per structure, written here directly (no abipy TaskManager), on the standard
> primitive cell:
>
> 1. ground state (``prtwf 1``, fixed occupations for insulators, smearing for metals);
> 2. insulators only: response to the k-derivative (DDK, ``rfelfd 2``);
> 3. Γ: atomic displacements (``rfphon 1``), insulators also the electric field (``rfelfd 3``) and, for the
>    dielectric engine, the strain (``rfstrs 3``);
> 4. every other irreducible q-point of the ``ph_ngqpt``³ mesh: a non-SCF run for the k+q wavefunctions
>    (``iscf -2``) and the phonon response (``rfphon 1``).
>
> The DDB files are merged with ``mrgddb`` and analysed with ``anaddb`` (inputs from abipy's ``AnaddbInput``
> factories); the netCDF results are read with abipy (``PhbstFile``, ``PhdosFile``, ``AnaddbNcFile``).
>
> ``abinit_phonons``
>     Phonon dispersion along the high-symmetry path and phonon DOS (Fourier-interpolated force constants, dipole-
>     dipole and LO-TO splitting for polar insulators), frequencies and eigenvectors at Γ, dynamical stability,
>     zero-point energy and the harmonic F, S, Cv and U up to ``thermal_t_max`` (abipy ``PhononDos``).
> ``abinit_dielectric``
>     Insulators: electronic (ε∞) and static (ε0) dielectric tensors, Born effective charges, relaxed-ion
>     piezoelectric (e) and elastic tensors, infrared intensities of the Γ modes (mode effective charges).
> ``abinit_polarization``
>     Berry-phase polarization (``berryopt -1``); defined modulo the polarization quantum, which is reported.
> ``abinit_qha``
>     Quasi-harmonic approximation: ``qha_points`` volumes within ±``qha_strain``, positions relaxed and DFPT
>     phonon DOS at each, combined with abipy's ``QHA``: G(T) = F(T) at P = 0, V(T), α(T), B(T), S(T), H(T), Cv
>     and Cp(T).

- `irreducible_qpoints()`: Irreducible points of the Γ-centred n x n x n q-mesh (reduced coordinates of ``structure``).
- `dfpt_input()`: (MultiDataset, indices of the datasets that write a DDB) for the DFPT run described in the module.
- `is_insulator()`
- `run_dfpt()`: Probe ground state, DFPT run and mrgddb: (merged DDB path, insulator?).
- `gamma_modes()`: Frequencies and eigendisplacements at Γ (degenerate sets grouped like the QE engine).
- `harmonic_thermo()`: F, S, Cv, U per mole of cells from abipy's PhononDos (eV per cell → J/mol).
- `phonon_document()`: PhononBSDOSDoc-shaped document from anaddb's PHBST.nc and PHDOS.nc (abipy).
- `phonon_anaddb()`
- `abinit_phonons()`
- `ir_intensities()`: Relative infrared intensities Σ_α |Σ_κβ Z*_κ,αβ u_ν(κβ)|² of the Γ modes (normalized to 1).
- `dielectric_document()`: ε∞, ε0, Born charges, piezoelectric and elastic tensors from anaddb.nc (abipy AnaddbNcFile).
- `vibrational_document()`: Γ modes with relative infrared intensities from the anaddb phonon output.
- `abinit_dielectric()`
- `parse_polarization()`
- `polarization_quantum()`: e·R_i/Ω (C/m²) along each lattice vector: the polarization is defined modulo these.
- `abinit_polarization()`
- `qha_document()`: abipy QHA (Vinet) at P = 0: G, V, α, B, S, H, Cv, Cp versus T.
- `abinit_qha()`

#### `backend/engines/workflow/adapters/abinit/electronic.py`

> Projected DOS and real-space charge properties with ABINIT, post-processed with abipy (compute nodes).
>
> ``abinit_pdos``
>     SCF on the dense DOS mesh (``dos_kppa``) with ``prtdos 3``: ABINIT writes the projections of every state on
>     the atomic spheres (FATBANDS.nc). abipy's ``FatBandsFile.get_dos_integrator`` gives the total DOS (pymatgen
>     ``Dos``) and the DOS projected on each element and angular momentum (s, p, d, f), stored as
>     ``dos_projections`` next to the DOS object. Also: Fermi level, gap, and the electrons inside each atomic
>     sphere (``Density.integrate_in_spheres``).
>
> ``abinit_charge``
>     SCF writing the real-space fields as netCDF: valence density (DEN), Hartree potential (VHA), local
>     pseudopotential (VPSP), Kohn-Sham potential (POT) and the electron localization function (ELF).
>     abipy reads density and potentials (e/Å³ and eV); the electrostatic potential is V_H + V_loc. For each field:
>     range, planar averages along a, b and c, and a Gaussian cube file in the job directory (VESTA, Files tab).
>     Spin-polarized runs add the spin density ρ↑ − ρ↓ and the moments. Charges per atom are the electrons
>     inside the abipy default spheres (not a partition of space: they do not add up to the electron count).

- `read_fatbands()`: (pymatgen Dos as dict, projections {energies, elements, orbitals}) from FATBANDS.nc (abipy).
- `sphere_charges()`: Electrons inside atomic spheres (abipy) per site; the valence of the pseudopotential for reference.
- `abinit_pdos()`
- `raw_field()`: First real-space array of an ABINIT netCDF field file as (nspden, n1, n2, n3); potentials in eV.
- `read_fields()`: Arrays of every field ABINIT wrote in ``work`` (missing ones are reported in ``problems``).
- `abinit_charge()`

#### `backend/engines/workflow/adapters/abinit/energetics.py`

> Total, cohesive and formation energies with ABINIT (compute nodes).
>
> The material and every reference are computed in the same job with the same pseudopotentials, cutoff and
> k-point density, so that errors cancel (same scheme as the Quantum ESPRESSO engine):
>
> * **Material**: one SCF of the (relaxed) structure: total energy, energy per atom and pressure.
> * **Isolated atoms**: one atom in an orthorhombic box (``reference_box`` Å, slightly different edges to break
>   the cubic symmetry), spin-polarized, Γ point, small Gaussian smearing.
>   Cohesive energy per atom = (Σ nᵢ E_atom,i − E_material) / N  (positive = bound).
> * **Elemental references** (chemical potentials μᵢ): the ground-state crystal of each element from ASE's
>   reference states, cell and positions relaxed; H, N, O, F and Cl as relaxed diatomic molecules in a box (O₂
>   as a triplet). Formation energy per atom = (E_material − Σ nᵢ μᵢ) / N.
>
> Plain DFT energies, no fitted corrections. Thermodynamic potentials at finite temperature (F, G, H, S, Cp)
> come from the phonon and quasi-harmonic engines (dfpt.py).

- `atom_energy()`
- `molecule_energy()`: (energy, atoms) of a relaxed molecule in a box.
- `reference_energy()`: (μ in eV/atom, description) of the element's reference state.
- `abinit_energetics()`

#### `backend/engines/workflow/adapters/abinit/engine.py`

> ABINIT building blocks for the property engines (runs on the compute nodes).
>
> Every ABINIT property engine (equation of state, DFPT phonons, optics, defects, GW, ...) is a sequence of
> ABINIT runs. This module is the one place that turns a pymatgen ``Structure`` plus the request's settings into
> an ABINIT input (abipy ``AbinitInput`` from the abipy factories), runs the ABINIT executables and reads the
> results back with abipy:
>
> * :func:`make_input`      ground-state input (abipy ``scf_input``) with the request's cutoff, k-points, spin,
>                           smearing and pseudopotentials; ``extra`` adds or removes ABINIT variables.
> * :data:`RUNNER`          runs ``abinit``, ``mrgddb``, ``anaddb`` and ``optic`` (:class:`AbinitRunner`); tests swap
>                           in a stand-in, exactly as the QE engines swap pw.x for EMT.
> * :func:`ground_state`    energy, forces, stress, Fermi level, gap and magnetic moments of one structure (GSR.nc
>                           and DEN.nc through abipy).
> * :func:`relax`           ABINIT's own optimizer (``ionmov 22``; ``optcell 2`` for the cell), history from HIST.nc.
>
> Executables come from the same settings atomate2 already uses for the ABINIT stages (``ABINIT_CMD``,
> ``ABINIT_MPIRUN_CMD``, ``ABINIT_MRGDDB_CMD``, ``ABINIT_ANADDB_CMD`` in atomate2's configuration or environment);
> ``optic`` is looked up next to ``abinit`` unless ``ABINIT_OPTIC_CMD`` is set. A missing program fails the stage
> with a message naming it (docs/modeling program/abinit-properties.md).
>
> Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the physical sign (positive =
> tensile), like the QE engines, so that the shared analysis helpers work for both programs.

- class `PseudopotentialError`
- `abinit_settings()`: The stage-independent settings every ABINIT engine job receives (JSON-serializable).
- `command()`: argv prefix that starts ``program`` ("abinit", "mrgddb", "anaddb", "optic").
- `mpi_prefix()`
- `pseudo_table()`: PseudoTable from a PseudoDojo table name ("ONCVPSP-PBE-SR-PDv0.4:standard"), one file or a list of files
- `pseudos_for()`
- `valences()`: Valence charge (Z_val) of each element's pseudopotential.
- `seed_moments()`: spinat (μB along z) of a spin-polarized run; explicit ``moments`` (orderings) win.
- `make_input()`: Ground-state ``AbinitInput`` (abipy ``scf_input``) for ``structure`` with the request's settings.
- `multi_input()`: A multi-dataset input from single-dataset AbinitInputs (same structure and pseudopotentials).
- `input_text()`
- `find_output()`: The newest file of ``work`` (recursively) whose name ends with ``suffix`` (e.g. "_GSR.nc", "_DDB").
- class `AbinitRunner`: Runs the ABINIT executables in a sub-directory of the job directory (one per calculation).
  - `abinit()`: Run ``abinit run.abi`` in ``./<name>``. ``inputs`` links files into indata (e.g. {"in_DEN": path}).
  - `mrgddb()`: Merge DDB files; returns the merged file (a single DDB is used as it is).
  - `anaddb()`: Run anaddb on ``ddb`` (files file on stdin, as abipy's AnaddbTask); returns the work directory with
  - `optic()`: Run optic with an input text that already names the WFK and DDK files; returns the work directory.
- `abiopen()`
- `gap_of()`: Fundamental gap (eV) of abipy ElectronBands: 0 for metals.
- `band_edges()`: Highest occupied and lowest empty Kohn-Sham levels (eV, both spins) of abipy ElectronBands.
- `site_moments()`: Total/absolute magnetization (μB/cell) and per-site moments (μB, abipy sphere integration of DEN.nc).
- `read_ground_state()`: Energy (eV), forces (eV/Å), stress (eV/Å³, physical sign), Fermi level, gap, structure and moments.
- `read_relaxation()`: (final structure, final ground-state result, history [{energy, forces}]) of an ionmov relaxation.
- `ground_state()`: Energy, forces, stress, Fermi level, gap and magnetic moments of one structure (``make_input`` options).
- `relax()`: Relax positions (and the cell when ``cell``) with ABINIT's BFGS (ionmov 22).
- `isolated_options()`: make_input options for an atom or a molecule in a box: Γ only, spin-polarized, small Gaussian smearing,
- `base_document()`

#### `backend/engines/workflow/adapters/abinit/excited.py`

> Excited states with ABINIT many-body perturbation theory, read with abipy (compute nodes).
>
> ``abinit_gw``
>     One-shot G₀W₀ with the Godby-Needs plasmon-pole model (abipy ``g0w0_with_ppmodel_inputs``): SCF, non-SCF
>     with ``gw_nband_factor`` x the occupied bands, the RPA screening (cutoff ``gw_ecuteps``) and the self-energy
>     (exchange cutoff ``gw_ecutsigx``, default the wavefunction cutoff) for the bands around the gap at every
>     k-point of the irreducible zone. SIGRES.nc is read with abipy (``SigresFile``): quasiparticle energies,
>     corrections and renormalization factors Z, the Kohn-Sham and quasiparticle fundamental and direct gaps, the
>     scissor shifts of the band edges and the quasiparticle band structure on the high-symmetry path (abipy
>     star-function interpolation of the corrections).
>
> ``abinit_bse``
>     Bethe-Salpeter equation (abipy ``bse_with_mdf_inputs``): SCF, non-SCF on a shifted mesh and the BSE in the
>     Tamm-Dancoff approximation with the model dielectric function (ε∞ = ``bse_epsinf``), the quasiparticle gap
>     opened with a scissor (``bse_scissor``, e.g. the G₀W₀ correction), electron-hole basis from
>     ``bse_nband_below`` occupied to ``bse_nband_above`` empty bands; Haydock solver. MDF.nc is read with abipy
>     (``MdfFile``): the macroscopic dielectric function with excitonic effects, without them (quasiparticle RPA,
>     no local fields) and the Kohn-Sham RPA, absorption, the first excitonic peak and an exciton binding estimate
>     (red shift of the first absorption peak by the electron-hole interaction).

- `occupied_bands()`
- `gw_input()`: (MultiDataset SCF → NSCF → SCR → SIGMA, number of bands).
- `qp_table()`: Rows {spin, kpoint, band, e_ks, e_qp, correction, z} and the band-edge summary (eV).
- `qp_bands()`: Kohn-Sham and quasiparticle bands near the gap on the high-symmetry path (abipy interpolation).
- `abinit_gw()`
- `bse_input()`: (MultiDataset SCF → NSCF → BSE, first and last band of the electron-hole basis).
- `bse_document()`
- `abinit_bse()`

#### `backend/engines/workflow/adapters/abinit/hubbard.py`

> DFT+U with ABINIT (PAW), read with abipy (compute nodes).
>
> ``abinit_hubbard``
>     Two spin-polarized PAW ground states of the same structure with the same settings: plain GGA (U = 0) and
>     GGA+U (``usepawu 1``, fully localized limit double counting) with U = ``hubbard_u`` and J = ``hubbard_j``
>     (eV) on the d shell of transition metals and the f shell of lanthanides and actinides (``lpawu``, other
>     species −1). PAW datasets are required (method setting ``paw_pseudos``, configured by the administrator);
>     the fine grid ``pawecutdg`` is twice the plane-wave cutoff. Reported for both: total energy, band gap and band
>     edges, total/absolute magnetization and the per-site moments (abipy), plus the change of the gap and of the
>     moments with U. Energies with different U are not comparable with each other (or with other U values in
>     formation energies).

- `species_order()`: Element of each ABINIT atom type (typat order) as abipy writes the input.
- `hubbard_vars()`
- `abinit_hubbard()`

#### `backend/engines/workflow/adapters/abinit/magnetism.py`

> Magnetism with ABINIT: orderings, exchange couplings, anisotropy and spin-orbit bands (compute nodes).
>
> ``abinit_magnetic``
>     Collinear configurations at fixed geometry (orderings shared with the Quantum ESPRESSO engine): non-magnetic,
>     ferromagnetic and antiferromagnetic (alternating planes along a, b, c; checkerboard), starting moments
>     through ``spinat``; moments read from DEN.nc with abipy (sphere integration). Energies per magnetic atom
>     relative to FM, the ground state, the spin density of the ground state (cube file) and the nearest-neighbour
>     exchange constant J₁ by energy mapping onto a Heisenberg model H = −Σ_<ij> J Sᵢ·Sⱼ (each pair once)::
>
>         E_AFM − E_FM = N_mag · z_opp · J · S²
>
>     with z_opp the nearest magnetic neighbours of opposite spin per magnetic atom in the AFM cell and S = m/2
>     from the FM moment; one estimate per ordering (they differ when longer-range couplings matter).
>
> ``abinit_magnetic_anisotropy``
>     Non-collinear runs with spin-orbit coupling (``nspinor 2``, ``nspden 4``, fully relativistic
>     pseudopotentials ``fr_pseudos``), moments started along [001], [100], [110] and [111] (crystal directions):
>     energies, easy and hard axes and the magnetic anisotropy energy (MAE).
>
> ``abinit_soc_bands``
>     Spin-orbit-coupled band structure along the high-symmetry path (SCF + non-SCF with ``nspinor 2``) next to
>     the scalar-relativistic one at the same settings: SOC-split bands, gaps with and without SOC.

- `abinit_magnetic()`
- `soc_options()`: make_input options of a non-collinear spin-orbit run (fully relativistic pseudopotentials).
- `abinit_magnetic_anisotropy()`
- `soc_bands_input()`: SCF + band-path non-SCF (abipy ``ebands_input``) with or without spin-orbit coupling.
- `read_bands()`: (pymatgen BandStructureSymmLine dict, gap) of the band-path dataset ``index`` (abipy GSR).
- `abinit_soc_bands()`

#### `backend/engines/workflow/adapters/abinit/mechanics.py`

> Equation of state, enthalpy and elastic constants with ABINIT (compute nodes).
>
> ``abinit_eos``
>     E(V) at ``eos_points`` volumes spanning ±``eos_strain`` of the relaxed volume, atomic positions relaxed at
>     every fixed cell (ABINIT ``ionmov 22``, ``optcell 0``); energies and stresses read from GSR.nc with abipy.
>     Fitted with four EOS forms (pymatgen, the same helper as Quantum ESPRESSO): V0, E0, bulk modulus B0 and
>     B0'. The equilibrium structure (positions relaxed at the fitted V0) gives the lattice parameters. The
>     enthalpy H = E + PV at the pressure of every sampled cell (P from the ABINIT stress) is reported as well,
>     so phases can be compared at a given pressure. The document has atomate2's EOS shape (``relax`` → volume,
>     energy, EOS), read by the platform's EOS normalizer and plot.
>
> ``abinit_elastic``
>     Second-order elastic constants from stress-strain: the six independent strains at four magnitudes
>     (pymatgen ``DeformedStructureSet``), positions relaxed in every strained cell, stresses from ABINIT,
>     ``ElasticTensor.from_independent_strains`` with the residual stress of the unstrained cell subtracted.
>     Derived: Voigt/Reuss/Hill K and G, Young's modulus E, Poisson's ratio ν, the universal anisotropy index and
>     the Born stability test (all eigenvalues of the 6x6 stiffness matrix positive). The stress-strain points
>     are part of the document.

- `abinit_eos()`
- `abinit_elastic()`

#### `backend/engines/workflow/adapters/abinit/optics.py`

> Optical properties with ABINIT and ``optic``, transport with BoltzTraP2, read with abipy (compute nodes).
>
> ``abinit_optics``
>     One multi-dataset ABINIT run on the dense mesh (``dos_kppa``): SCF, non-SCF with ``optics_nband_factor`` x
>     the occupied bands (``kptopt 2``), and the three d/dk responses (DDK). ``optic`` then computes the
>     independent-particle (RPA without local fields) dielectric tensor ε_ii(ω), i = x, y, z, with broadening
>     ``optics_broadening`` up to ``optics_max_energy``; OPTIC.nc is read with abipy (``OpticNcFile``). Derived:
>     ε1, ε2, refractive index n, extinction k, reflectivity R, absorption α, optical conductivity σ₁, the
>     electron energy-loss function −Im(1/ε) (EELS), the static ε∞, the absorption onset and the main
>     interband transitions. Interband only (no Drude term for metals), no excitonic effects (see the BSE
>     engine).
>
> ``abinit_transport``
>     The eigenvalues of a dense-mesh SCF (GSR.nc, read with abipy) interpolated with BoltzTraP2 in the constant
>     relaxation-time approximation (:func:`analysis.transport.boltzmann`): σ, Seebeck S, κₑ, power factor,
>     carrier concentration and mobility versus T and chemical potential. Effective masses come with the band
>     structure (band analysis of the nscf_line stage).

- `optics_input()`: (MultiDataset, index of the non-SCF dataset, indices of the DDK datasets).
- `optic_text()`: optic input: the &FILES namelist (WFK and DDK files) and abipy's OpticInput namelists.
- `read_optic()`: ε(ω) components (complex) and the photon energies in eV from OPTIC.nc (abipy).
- `optics_document()`: The optics section (QE engine shape) from ε_ii(ω); missing diagonal components equal the mean of the
- `abinit_optics()`
- `band_data()`: (ASE atoms, IBZ k-points, bands in eV (nbands·nsppol x nk), Fermi level, electrons, dosweight).
- `abinit_transport()`

#### `backend/engines/workflow/adapters/abinit/surfaces.py`

> Surface energy, work function and adsorption energy with ABINIT (compute nodes).
>
> ``abinit_surface``
>     One facet (``surface_miller``): a slab of at least ``slab_thickness`` with ``slab_vacuum`` of vacuum
>     (pymatgen SlabGenerator, symmetric non-polar terminations preferred; the helpers are shared with the QE
>     engine), positions relaxed with ABINIT. ::
>
>         γ = (E_slab − N·ε_bulk) / 2A
>
>     with ε_bulk the energy per atom of the oriented bulk cell at the same settings. Work function
>     Φ = V_vacuum − E_F from the planar average of the electrostatic potential V_H + V_loc (ABINIT VHA and VPSP
>     files, read with abipy) of the relaxed slab; the Kohn-Sham potential is used when VPSP is missing. With an
>     ``adsorbate``: adsorption energies at the top, bridge and hollow sites, lower half of the slab fixed::
>
>         E_ads = E(slab + adsorbate) − E(slab) − E(adsorbate reference)
>
>     references: half the diatomic molecule for H, N, O, the free molecule for OH, CO, H2O. No dipole
>     correction is applied, so use thick vacuum for polar adsorbates.

- `slab_options()`: k-points of the slab: the request's density in the plane, a single point along the normal.
- `work_function()`: Φ from the planar average (along c, the slab normal) of the electrostatic potential.
- `adsorbate_reference()`
- `adsorption()`
- `abinit_surface()`

#### `backend/engines/workflow/adapters/abinit/workflow.py`

> Build atomate2 ABINIT flows from planned stages (verified against atomate2 0.1.7 + abipy 1.0).
>
> | stage        | atomate2                                                                  |
> |--------------|---------------------------------------------------------------------------|
> | relax        | ``RelaxMaker`` with ``RelaxSetGenerator(relax_cell=True)`` (ions + cell)   |
> | static       | ``StaticMaker`` (SCF) on the relaxed structure                            |
> | nscf_line    | ``LineNonSCFMaker`` from the SCF density (``prev_outputs``)               |
> | nscf_uniform | ``UniformNonSCFMaker`` from the SCF density                               |
>
> Property engines (jobflow jobs in this package that run ABINIT directly and read the results with abipy):
>
> | stage        | job                                                                       |
> |--------------|---------------------------------------------------------------------------|
> | eos          | ``abinit_eos``: fixed-volume relaxations, EOS fits, enthalpy (mechanics)   |
> | elastic      | ``abinit_elastic``: strained cells, stress-strain fit (mechanics)          |
> | energetics   | ``abinit_energetics``: material, isolated atoms, references (energetics)   |
> | pdos         | ``abinit_pdos``: prtdos 3 on the dense mesh, FATBANDS.nc (electronic)      |
> | charge       | ``abinit_charge``: DEN/VHA/VPSP/POT/ELF fields (electronic)                |
> | surface      | ``abinit_surface``: surface energy, work function, adsorption (surfaces)   |
> | phonons      | ``abinit_phonons``: DFPT q-mesh, mrgddb, anaddb bands/DOS/thermo (dfpt)    |
> | dielectric   | ``abinit_dielectric``: ε∞, ε0, Born charges, piezo, IR (dfpt)              |
> | polarization | ``abinit_polarization``: Berry phase (dfpt)                                |
> | qha          | ``abinit_qha``: DFPT phonon DOS at several volumes, abipy QHA (dfpt)       |
> | optics       | ``abinit_optics``: DDK + optic dielectric function, EELS (optics)          |
> | transport    | ``abinit_transport``: BoltzTraP2 on dense-mesh GSR bands (optics)          |
> | magnetic     | ``abinit_magnetic``: orderings, J₁ by energy mapping (magnetism)           |
> | magnetic_anisotropy | ``abinit_magnetic_anisotropy``: SOC along four directions (magnetism) |
> | soc_bands    | ``abinit_soc_bands``: spinor band structure vs scalar-relativistic         |
> | defects      | ``abinit_defects``: charged defects, corrections, levels, binding (defects) |
> | migration    | ``abinit_migration``: climbing-image NEB with ABINIT forces (defects)      |
> | gw           | ``abinit_gw``: G₀W₀ plasmon-pole, SIGRES quasiparticles (excited)          |
> | bse          | ``abinit_bse``: Bethe-Salpeter, model dielectric function, MDF (excited)   |
> | hubbard      | ``abinit_hubbard``: PAW DFT+U versus U = 0 (hubbard)                       |
>
> Every engine starts from the relaxed structure (atomate2's relax output) when the relax stage is planned.
>
> Settings reach ABINIT through the abipy input factories (``scf_input``,
> ``ion_ioncell_relax_input``, ``ebands_from_gsinput``, ``dos_from_gsinput``) as
> factory keyword arguments; only the keys below are passed.

- `gs_factory_kwargs()`
- `build_abinit_flow()`

### `backend/engines/workflow/adapters/aims/`

#### `backend/engines/workflow/adapters/aims/__init__.py`

Package marker.

#### `backend/engines/workflow/adapters/aims/adapter.py`

> FHI-aims adapter: stages, checks and resource estimation.
>
> Core-hours per stage::
>
>     base(stage) x (atoms/ref)^size_exponent x basis_factor(level) x (k-points/ref) x spin x method factor
>               x number of FHI-aims calculations in the stage (property engines)
>
> The atomate2 stages (relax, static, bands, phonons, elastic, EOS) are one calculation per job; the property
> engines (aims/*.py) run all their FHI-aims calculations in one job, so their cost is the cost of one SCF of their
> cell times ``calculations_per_stage``.

- class `AimsAdapter`

#### `backend/engines/workflow/adapters/aims/basic.py`

> Formation energy, surfaces and quasi-harmonic thermodynamics with FHI-aims (compute nodes).
>
> The analyses are the shared ones of :mod:`property_kit` (the same as the Quantum ESPRESSO, ABINIT and CP2K
> engines); this module only says how FHI-aims runs a calculation (:func:`aims_ops`):
>
> * free atoms and molecules are non-periodic FHI-aims runs (no lattice vectors, no k-points): atoms
>   spin-polarized with Hund's-rule starting moments (``default_initial_moment hund``), O₂ as a triplet;
> * slabs with an asymmetric termination or an adsorbate use FHI-aims' dipole correction
>   (``use_dipole_correction``), and the work function is the one FHI-aims prints for the upper and lower
>   surfaces of a slab run with the correction (vacuum level − Fermi level).
>
> ``aims_energetics``  total, cohesive and formation energies against elemental reference phases.
> ``aims_surface``     surface energy (relaxed and unrelaxed), work function and adsorption energies.
> ``aims_qha``         phonons (phonopy) at ``qha_points`` volumes and phonopy's quasi-harmonic G(T), V(T), α, B(T), Cp.

- `read_work_function()`: {upper, lower} work functions (eV) printed by FHI-aims with the dipole correction.
- `aims_ops()`
- `aims_energetics()`
- `aims_surface()`
- `aims_qha()`

#### `backend/engines/workflow/adapters/aims/catalog.py`

> Default FHI-aims catalog (atomate2.aims + pymatgen-io-aims, verified against atomate2 0.1.7).
>
> FHI-aims is an all-electron DFT code with numeric atom-centred orbitals. Basis
> quality is chosen with the species defaults level (light, intermediate, tight);
> the HPC administrator sets ``AIMS_SPECIES_DIR`` (the species_defaults root) and
> the FHI-aims command for atomate2 in the workflow environment.
>
> Relaxation, static, band structure, phonons, elastic constants and the equation of
> state are atomate2 stages; every other property is a property engine in this
> package (docs/modeling program/aims-properties.md).
>
> Every property starts as "testing" and is validated on the cluster first.

#### `backend/engines/workflow/adapters/aims/correlated.py`

> Magnetic orderings, DFT+U and G₀W₀ quasiparticles with FHI-aims (compute nodes).
>
> ``aims_magnetic``
>     Collinear configurations at fixed geometry (orderings shared with the Quantum ESPRESSO, ABINIT and CP2K
>     engines): non-magnetic, ferromagnetic and antiferromagnetic (alternating planes along a, b, c; checkerboard),
>     started from ``initial_moment`` on the magnetic sites. Moments from the Mulliken spin analysis; energies per
>     magnetic atom relative to FM, the ground state and the nearest-neighbour exchange J₁ by energy mapping (the
>     analysis of :mod:`analysis.magnetism`).
>
> ``aims_hubbard``
>     Two spin-polarized ground states with the same settings: plain DFT (U = 0) and DFT+U (``plus_u n l U_eff`` in
>     the species of every d or f element, U_eff = U − J, FHI-aims' on-site projectors and fully localized
>     double counting): energies, band gaps and moments, with the change of the gap and moments with U.
>
> ``aims_gw``
>     Periodic one-shot G₀W₀ on top of the request's functional (``qpe_calc gw_expt``, analytic continuation
>     with two poles, ``gw_frequency_points`` imaginary frequencies), with band output along the high-symmetry path:
>     FHI-aims writes the Kohn-Sham (``band1xxx.out``) and quasiparticle (``GW_band1xxx.out``) energies on the path.
>     Reported: Kohn-Sham and quasiparticle gaps, the shifts of the band edges and the quasiparticle bands near the
>     gap.

- `aims_magnetic()`
- `principal_number()`: n of the outermost shell with angular momentum ``l`` (3d of Fe, 4f of Gd, 5f of U).
- `hubbard_lines()`
- `aims_hubbard()`
- `qp_document()`
- `aims_gw()`

#### `backend/engines/workflow/adapters/aims/defects.py`

> Point defects and migration barriers with FHI-aims (compute nodes).
>
> The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
> :func:`analysis.defects.vacancy_migration`):
> vacancies, self-interstitials, dopant substitutions/interstitials and dopant-vacancy complexes in a supercell at
> least ``defect_min_length`` wide, relaxed at fixed lattice, spin-polarized; for insulators the charge states
> −``defect_charges`` … +``defect_charges`` (FHI-aims ``charge`` with its compensating background), point-charge
> image correction with ε = ``defect_dielectric``, Hartree-potential alignment, transition and optical levels,
> Kohn-Sham levels, density differences and complex binding energies; climbing-image NEB for vacancy hops.
>
> FHI-aims specifics: k-points from the request's density (the grid shrinks with the supercell); band edges from
> FHI-aims' VBM/CBM; the Hartree potential and density are cube files on the same grid for the host and every
> defect cell (the grid follows the lattice, which is fixed).

- `aims_backend()`
- `aims_defects()`
- `aims_migration()`

#### `backend/engines/workflow/adapters/aims/dynamics.py`

> Born-Oppenheimer molecular dynamics with FHI-aims (compute nodes).
>
> ``aims_md``
>     A supercell at least ``md_min_length`` wide, Maxwell-Boltzmann velocities at ``md_temperature``
>     (``MD_MB_init``), ``md_steps`` steps of ``md_timestep`` fs: NVT with the Bussi-Donadio-Parrinello stochastic
>     velocity-rescaling thermostat (``NVT_parrinello``, relaxation time 100 fs) or NVE. FHI-aims has no barostat
>     of its own, so NPT is not offered. Every step's free energy, temperature, kinetic energy, conserved
>     quantity and positions are read from ``aims.out``; the analysis (averages, drift, g(r), coordination, MSD and
>     diffusion coefficients) is :func:`analysis.dynamics.md_document`.

- `md_keywords()`
- `read_md()`: (symbols, positions frames x atoms x 3, lattice per frame or None, energies for :func:`md_document`).
- `aims_md()`

#### `backend/engines/workflow/adapters/aims/electronic.py`

> Electronic properties with FHI-aims (compute nodes).
>
> ``aims_dos``
>     One SCF on the denser ``dos_k_density`` mesh with ``output dos`` and ``output species_proj_dos``: total DOS,
>     element- and l-projected DOS (s, p, d, f) from FHI-aims' Mulliken-type projections, Mulliken and Hirshfeld
>     charges. Both the dos and the pdos properties use this stage.
> ``aims_charge``
>     Real-space fields as cube files on a 0.1 Å grid along the lattice vectors (``output cube``): electron density,
>     spin density (spin-polarized runs), Hartree potential and the electron localization function, with planar
>     averages; Hirshfeld and Mulliken charges and the moments.
> ``aims_transport``
>     One closed-shell SCF on the dense mesh printing every k-point's eigenvalues (``output k_eigenvalue``);
>     BoltzTraP2 interpolation and the constant relaxation-time Boltzmann equation
>     (:func:`analysis.transport.boltzmann`): σ, S, κₑ, power factor, carriers and mobility versus T and μ.
> ``aims_soc_bands``
>     Band structure along the high-symmetry path (``output band``) with spin-orbit coupling in second variation
>     (``include_spin_orbit non_self_consistent``); FHI-aims writes the spin-orbit bands (``band1xxx.out``) and the
>     scalar-relativistic bands of the same run (``band1xxx.out.no_soc``), so one run gives both gaps.

- `charge_rows()`: The platform's charges shape: Hirshfeld (or Mulliken) net charges per atom, Mulliken next to them.
- `dos_outputs()`
- `read_dos_files()`: (energies eV absolute, {spin: total}, {element: {spin: columns (total, l=0, l=1, ...)}}).
- `dos_document()`
- `aims_dos()`
- `cube_lines()`: ``output cube <keyword>`` with a grid along the lattice vectors (≈ ``CUBE_STEP_A``) covering the cell.
- `field_lines()`
- `read_cube()`
- `aims_charge()`
- `read_eigenvalues()`: (fractional k-points nk x 3, energies eV nbands x nk of spin 1, electrons) of the last SCF.
- `aims_transport()`
- `band_path()`: Segments (start, end fractional, points, labels) of the standard high-symmetry path.
- `band_lines()`
- `read_band_file()`: (fractional k nk x 3, occupations nk x nb, energies eV nk x nb) of one FHI-aims band file.
- `band_files()`
- `bands_object()`: (pymatgen BandStructureSymmLine dict, gap) of the band files of one spin channel.
- `gap_from_occupations()`
- `aims_soc_bands()`

#### `backend/engines/workflow/adapters/aims/engine.py`

> FHI-aims building blocks for the property engines (runs on the compute nodes).
>
> Every FHI-aims property engine (formation energy, projected DOS, phonons at several volumes, defects, molecular
> dynamics, ...) is a sequence of FHI-aims runs. This module is the one place that turns a pymatgen ``Structure``
> (or ``Molecule``, for atoms and molecules: no lattice vectors, no k-points) plus the request's settings into
> ``control.in`` and ``geometry.in``, runs FHI-aims and reads ``aims.out``:
>
> * :func:`make_input`    an :class:`AimsInput`: the request's functional, dispersion correction, basis level,
>                         k-point density, SCF accuracy and spin, plus run options (forces, stress, relaxation,
>                         charge, moments, outputs). Only keywords set here reach ``control.in``; users cannot add
>                         any. The species blocks are the administrator's species defaults
>                         (``AIMS_SPECIES_DIR``/<light|intermediate|tight>/<ZZ>_<El>_default), exactly the files the
>                         atomate2 stages use; DFT+U adds ``plus_u`` lines inside them.
> * :data:`RUNNER`        runs atomate2's ``AIMS_CMD`` (default ``aims.x > aims.out``, may include the MPI launcher)
>                         (:class:`AimsRunner`); tests swap in a stand-in, exactly as the QE, ABINIT and CP2K engines.
> * :func:`ground_state`  energy, forces, stress, band edges, Fermi level, Mulliken and Hirshfeld charges, spin
>                         moments, dipole, Berry-phase polarization and the DFPT dielectric tensor.
> * :func:`relax`         FHI-aims' own BFGS (``relax_geometry``; ``relax_unit_cell full`` for the cell).
>
> Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the physical sign (positive =
> tensile), like the other engines, so that the shared analysis helpers work for every program.

- `aims_settings()`: The stage-independent settings every FHI-aims engine job receives (JSON-serializable).
- `periodic()`
- `k_grid()`: Monkhorst-Pack grid for ``density`` k-points per Å⁻¹ (pymatgen's rule, as the atomate2 stages).
- class `AimsInput`: ``control.in`` keywords (ordered, rendered values) and ``geometry.in`` of one FHI-aims run.
- `species_file()`
- `species_block()`: The species defaults of ``element``; ``extra`` lines (e.g. ``plus_u``) go right after ``species``.
- `make_input()`: FHI-aims input for ``structure``.
- `command()`: Shell command that runs FHI-aims and writes aims.out (atomate2's AIMS_CMD).
- `species_root()`
- class `AimsRunner`: Runs FHI-aims in a sub-directory of the job directory (one per calculation).
- `read_edges()`: VBM, CBM, gap and Fermi level (eV) of the last SCF printed in ``aims.out``.
- `read_charges()`: Mulliken charges and spins (summary tables of ``output mulliken``) and Hirshfeld charges (e, μB).
- `magnetization()`
- `read_images()`: ASE Atoms (with a single-point calculator) of every image of ``aims.out`` (relaxation steps, MD frames).
- `read_result()`: Energy, forces, stress, band edges, charges, moments, dipole and polarization of a finished run.
- `read_relaxation()`: (final structure, final result, history [{energy}]) of a relaxation.
- `ground_state()`: Energy, forces, stress, edges, charges and moments of one structure (``make_input`` options).
- `relax()`: Relax positions (and the cell when ``cell``) with FHI-aims' BFGS.
- `base_document()`
- `hybrid()`
- `is_insulator()`

#### `backend/engines/workflow/adapters/aims/response.py`

> Dielectric response, Born charges, infrared modes, piezoelectricity, polarization and optics with FHI-aims.
>
> ``aims_dielectric`` (primitive cell, the request's k-points, insulators only):
>
> * **ε∞** from density-functional perturbation theory (``DFPT dielectric``, LDA/GGA functionals).
> * **Born effective charges** from the Berry-phase polarization (``output polarization`` along the three
>   reciprocal directions) of cells with each atom displaced by ±``phonon_displacement`` along x, y and z:
>   Z*_κ,αβ = Ω/e ∂P_α/∂u_κβ, charge neutrality imposed.
> * **Γ phonons** from the forces of the same displaced cells (force constants at q = 0 are exact in the primitive
>   cell): frequencies, mode effective charges and relative **infrared intensities**, ε_ion and **ε₀** = ε∞ + ε_ion.
> * **Piezoelectric tensor** (non-centrosymmetric structures): proper clamped-ion part from strained Berry-phase
>   polarizations plus the internal-relaxation part Z*·K⁻¹·Λ, e_iJ in C/m².
>
> ``aims_polarization``: Berry-phase polarization of the cell and the polarization quantum eR/Ω.
>
> ``aims_optics``: independent-particle dielectric function ε(ω) from the Kohn-Sham states (``compute_dielectric``,
> Lorentzian broadening ``optics_broadening``) on the denser ``dos_k_density`` mesh, averaged over x, y and z, with the
> refractive index, extinction, reflectivity, absorption and optical conductivity.

- `berry_outputs()`: ``output polarization i n1 n2 n3`` for the three reciprocal directions (denser along i).
- `berry_options()`
- `cell_dipole()`: Cell dipole d = P·Ω (e·Å) from FHI-aims' Cartesian Berry-phase polarization (C/m²).
- `displacement_response()`: (Born charges n x 3 x 3 as Z[κ][α=polarization][β=displacement], force constants 3n x 3n eV/Å²).
- `piezo_tensor()`: (total, clamped-ion) proper piezoelectric tensors e_iJ (3x6, C/m²) from strained Berry-phase cells.
- `aims_dielectric()`
- `aims_polarization()`
- `read_dielectric_files()`: (ω eV, ε₁, ε₂) averaged over the diagonal components FHI-aims wrote (``dielectric*`` files).
- `aims_optics()`

#### `backend/engines/workflow/adapters/aims/workflow.py`

> Build atomate2 FHI-aims flows from planned stages (verified against atomate2 0.1.7).
>
> | stage               | atomate2                                                          |
> |---------------------|-------------------------------------------------------------------|
> | relax               | ``RelaxMaker.full_relaxation`` (positions and lattice)            |
> | static              | ``StaticMaker`` on the relaxed structure                          |
> | bands               | ``BandStructureMaker`` (SCF with band output along the k-path)    |
> | phonon_displacement | ``PhononMaker`` displaced supercells (runtime jobs)               |
> | phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job       |
> | elastic_deformation | ``ElasticMaker`` strained fixed-cell relaxations (runtime jobs)   |
> | elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job                     |
> | eos_deformation     | ``AimsEosMaker`` fixed-cell relaxations at six volumes            |
> | eos_analysis        | ``AimsEosMaker``'s post-processing                                |
> | dos                 | ``aims_dos``: total and projected DOS, charges (electronic)       |
> | charge              | ``aims_charge``: density, Hartree potential, ELF cubes (electronic)|
> | energetics          | ``aims_energetics``: atoms, references, formation energy (basic)  |
> | surface             | ``aims_surface``: surface energy, work function, adsorption (basic)|
> | qha                 | ``aims_qha``: phonons at several volumes, phonopy QHA (basic)     |
> | dielectric          | ``aims_dielectric``: DFPT ε∞, Born charges, IR, ε0, piezo         |
> | polarization        | ``aims_polarization``: Berry-phase polarization (response)        |
> | md                  | ``aims_md``: molecular dynamics, g(r), MSD, diffusion (dynamics)  |
> | magnetic            | ``aims_magnetic``: NM/FM/AFM orderings, J₁ (correlated)           |
> | hubbard             | ``aims_hubbard``: DFT+U against U = 0 (correlated)                |
> | defects             | ``aims_defects``: charged point defects and levels (defects)      |
> | migration           | ``aims_migration``: CI-NEB vacancy hops (defects)                 |
> | optics              | ``aims_optics``: independent-particle ε(ω) (response)             |
> | transport           | ``aims_transport``: dense-mesh eigenvalues, BoltzTraP2            |
> | soc_bands           | ``aims_soc_bands``: spin-orbit bands, second variation            |
> | gw                  | ``aims_gw``: periodic G₀W₀ quasiparticle bands (correlated)       |
>
> The species defaults level (light/intermediate/tight) is passed as the relative
> ``species_dir``; the root comes from ``AIMS_SPECIES_DIR`` on the HPC. atomate2's
> own initial relaxations are disabled because the relax stage is shared. The method's
> functional (including the PBE0/HSE06 hybrids) and dispersion correction (TS, MBD) reach
> both the atomate2 stages and the engines; only the keys of ``aims_settings`` reach the
> engines' control.in.

- `user_params()`
- `build_aims_flow()`

### `backend/engines/workflow/adapters/analysis/`

#### `backend/engines/workflow/adapters/analysis/__init__.py`

> Program-independent analyses of the property engines (no program is started here).
>
> Each program package (qe, cp2k, abinit, aims, lammps, vasp) runs its calculations and hands the numbers to
> these modules, so every program produces the same fits and result documents. Engines depend on this package
> and on :mod:`property_kit`, never on another program's package.

#### `backend/engines/workflow/adapters/analysis/defects.py`

> Point-defect thermodynamics shared by the defect engines: candidate defects, image-charge correction, potential
> alignment, formation energies and transition levels, complexes, vacancy migration (NEB).

- `madelung_energy()`: Energy (eV) of a lattice of unit point charges in a neutralizing background (pymatgen Ewald sum).
- `image_correction()`: Makov-Payne point-charge correction −q² E_Madelung / ε (eV); 0 for neutral defects.
- `potential_alignment()`: ΔV (eV): defect − host planar-averaged Hartree potential (electron potential energy, arrays on the same
- `envelope()`: Lowest formation energy versus E_F ∈ [0, gap] and the thermodynamic transition levels.
- `candidates()`: (info, defect cell, {element: added count}, defect position (fractional)) for every defect.
- `complexes()`: Dopant-vacancy pairs: each substitution next to the vacancy of its nearest host neighbour.
- `density_difference()`: ρ(defect) − ρ(host) on the common grid (cube file); None when the grids differ.
- class `DefectBackend`: How one program runs and reads the defect cells (all energies in eV, structures as pymatgen).
- `defect_study()`: (host supercell, ``defects`` result section) for the defects described in the module docstring.
- `one_shot_calculator()`: ASE calculator running a fresh ground state per evaluation (the NEB images).
- `vacancy_migration()`: (host supercell, ``migration`` section): CI-NEB vacancy hops; ``relax_fn(structure, name)`` relaxes the end

#### `backend/engines/workflow/adapters/analysis/dielectric.py`

> Lattice dielectric response: Γ modes from force constants and Born charges, infrared intensities, ionic dielectric
> tensor, Raman activity flags and Berry-phase polarization helpers.

- `wrapped_difference()`: d₊ − d₋ (e·Å) with the Berry-phase branch ambiguity e·Rᵢ removed (nearest branch).
- `fractional_dipole()`: Dipole d (e·Å, Cartesian) in fractional coordinates of the lattice vectors.
- `require_insulator()`: Stop with a clear message unless ``probe`` (a ground-state result) has a gap above INSULATOR_GAP_EV.
- `polarization_quantum()`: e·|Rᵢ|/Ω (C/m²) along each lattice vector of ``structure``.
- `optical_modes()`: Indices of the modes other than the three acoustic ones (smallest |ω²|).
- `ionic_dielectric()`: ε_ion (3x3) = e²/(ε₀Ω) Σ_m s_m s_mᵀ / ω_m² over the optical modes; soft or unstable modes are left out
- `frequencies_thz()`: Frequencies (THz) of eigenvalues ω² in eV/(Å²·amu); imaginary modes come out negative.
- `ir_document()`: Γ modes with frequencies and infrared intensities |s_m|² (mode effective charges s), relative to the
- `strained()`: Copy of ``structure`` with fixed fractional coordinates under the engineering strain η along ``voigt``.
- `centrosymmetric()`: True if the structure has inversion symmetry (Laue class); False when symmetry is undetermined.
- `rounded()`: Nested list of ``a`` rounded to ``digits`` (for JSON documents).
- `dielectric_gamma_modes()`: (ω² in eV/(Å²·amu), mass-weighted eigenvectors as columns, mode effective charges S_m (3N x 3)).
- `activity()`: Mark IR/Raman-active modes; the three acoustic modes (|ω| smallest) are never active.

#### `backend/engines/workflow/adapters/analysis/dynamics.py`

> Molecular-dynamics analysis: averages and drift, g(r), coordination, mean-square displacement and diffusion
> coefficients.

- `unwrap()`: Continuous trajectories: frame-to-frame jumps across the cell removed (minimum image).
- `msd()`: {element: (lags fs, MSD Å²)} averaged over time origins and atoms of that element.
- `diffusion()`: (D in cm²/s, R² of the fit) from the linear part (20-80 % of the lag window) of MSD = 6Dt + c.
- `rdf()`: g(r) of every element pair and of all atoms, averaged over up to RDF_FRAMES frames (minimum image).
- `widths()`: Perpendicular widths of a cell (Å).
- `first_shell()`: First-peak position and coordination number (∫ 4πρ g r² dr up to the following minimum).
- `md_document()`: Analysis of an MD trajectory (positions Å per frame, one cell per frame, energies of ``read_energies``).

#### `backend/engines/workflow/adapters/analysis/fields.py`

> Real-space fields on an FFT grid: planar averages, cube files and the charge-density document entries.

- `planar_average()`: Average of a 3-D grid over the planes normal to lattice vector ``axis``, at most PLANAR_POINTS points.
- `field_entry()`: Charge-density document entry of one field: unit, range, planar averages along a, b, c and a cube file.
- `moment_rows()`: Total, absolute and per-site magnetic moments (μB) of a result's ``magnetization``.

#### `backend/engines/workflow/adapters/analysis/magnetism.py`

> Collinear magnetic orderings, exchange estimates from their energies, anisotropy directions and the correlated
> (d/f) shells of DFT+U.

- `magnetic_indices()`: Indices of the sites whose element can carry a moment (MAGNETIC_ELEMENTS).
- `orderings()`: [{name, structure, signs}] of antiferromagnetic candidates (signs for every site, 0 = non-magnetic).
- `magnetic_state()`: One row of the magnetism document: energy (total and per magnetic atom) and moments of a configuration.
- `opposite_neighbours()`: Mean number of nearest magnetic neighbours with opposite spin per magnetic atom (z_opp).
- `exchange_estimates()`: J₁ (meV) per AFM ordering from E_AFM − E_FM = N_mag z_opp J S² (S = m_FM/2).
- `correlated_shells()`: {element: l} of the species that receive U (2 = d, 3 = f).

#### `backend/engines/workflow/adapters/analysis/mechanics.py`

> Equation-of-state fits and the elastic tensor from strain-stress data.

- `eos_fits()`: Fits of E(V) with pymatgen's equations of state; a form that fails reports its exception.
- `strain_set()`: Normal strains ±``magnitude``, ±``magnitude``/2 and shear strains six times larger (pymatgen's ratio).
- `elastic_summary()`: IEEE-oriented Voigt matrix (GPa), derived moduli and the Born stability test.
- `pressure_gpa()`: Hydrostatic pressure (GPa, positive = compressed) from a stress tensor in eV/Å³ (physical sign).
- `scaled_cell()`: Copy of the structure with the volume scaled by ``volume_factor`` (fractional positions kept).
- `enthalpy_curve()`: H = E + PV (eV) at the pressure of every sampled cell, ordered by pressure.

#### `backend/engines/workflow/adapters/analysis/optics.py`

> Optical constants from ε(ω), interband transitions and absorption peaks.

- `optical_constants()`: n, k, R, α (cm⁻¹) and σ₁ (S/cm) from the dielectric function.
- `transitions()`: Absorption onset (ε₂ above ONSET_FRACTION of its maximum) and the strongest interband peaks of ε₂.
- `absorption_peaks()`: Energies of the local maxima of ε₂ above ABSORPTION_PEAK_FRACTION of the highest one.
- `first_peak()`: Energy of the first absorption peak of ε(ω) (complex), or None.

#### `backend/engines/workflow/adapters/analysis/phonons.py`

> Finite-displacement phonons with phonopy: force constants from any force calculator, dispersion, DOS, harmonic
> thermodynamics, Γ modes and the quasi-harmonic document.

- `force_constants()`: (phonopy object with force constants, supercell matrix, number of displacements).
- `harmonic_thermo()`: phonopy's harmonic thermodynamics per mole of cells (kJ/mol, J/(K·mol)).
- `gamma_modes()`: Frequencies at Γ grouped into degenerate sets; the three lowest are the acoustic modes.
- `phonon_document()`: atomate2 PhononBSDOSDoc-shaped result of finite-displacement force constants.
- `qha_document()`: phonopy QHA (Vinet) at P = 0 from the harmonic thermodynamics at each volume.
- `thermal_conductivity()`: Lattice thermal conductivity from the phonon Boltzmann equation (phono3py, relaxation-time approximation)

#### `backend/engines/workflow/adapters/analysis/structures.py`

> Cell construction shared by the property engines: primitive cells, supercells at least a given width, inequivalent
> and interstitial sites, vacancy hops, molecules in a box.

- `as_structure()`: A pymatgen Structure (a Molecule for a dict without a lattice); pymatgen objects pass through. Job inputs
- `structure_dict()`: The structure as a dict, whether a job input arrives as a dict or as a pymatgen object.
- `from_ase()`: pymatgen Structure of ASE atoms.
- `primitive()`: Standard primitive cell (the cell the band path is defined for).
- `supercell_matrix()`: Diagonal multiples so that every perpendicular width of the supercell is at least ``min_length``.
- `ase_atoms()`: Periodic ASE Atoms of a phonopy/phono3py cell.
- `supercell_multiple()`: Cells in the diagonal supercell whose widths (2π/|b*ᵢ|) all reach ``min_length`` (estimates use the
- `supercell()`: Diagonal supercell of a structure dict with every lattice vector at least ``min_length`` Å.
- `inequivalent_sites()`: [{index, species, wyckoff, multiplicity}] one per symmetry-equivalent group.
- `interstitial_sites()`: Fractional positions of the ``count`` largest empty spaces (farthest from all atoms), mutually apart.
- `hops()`: (vacancy site, hopping neighbour) per inequivalent site: the nearest atom of the same element.
- `box()`: Periodic copy of ``atoms`` centred in a slightly orthorhombic box (size, size + 0.5, size + 1.0 Å) so that
- `supercell_with_count()`: (supercell, number of cells): the diagonal supercell whose widths all reach ``min_length``.

#### `backend/engines/workflow/adapters/analysis/surfaces.py`

> Slab construction (Miller indices, terminations, adsorption sites) shared by the surface engines.

- `miller()`: Miller indices from text such as "1 1 0" or "1,1,0".
- `make_slab()`: (slab, warnings) preferring symmetric, non-polar terminations.
- `surface_area()`: Area (Å²) spanned by the slab's first two lattice vectors.

#### `backend/engines/workflow/adapters/analysis/transport.py`

> Constant relaxation-time Boltzmann transport from band energies (BoltzTraP2).

- `boltzmann()`: Constant relaxation-time transport (BoltzTraP2) from band energies in eV (nbands x nk) on the irreducible

#### `backend/engines/workflow/adapters/analysis/units.py`

> Unit conversions shared by the property engines (CODATA 2018 values).

### `backend/engines/workflow/adapters/`

#### `backend/engines/workflow/adapters/base.py`

> Program adapter interface (webapp.md 6.3) and the data passed to adapters.
>
> Phase 2 covers request checks and resource estimation. Phase 3 adds input
> generation, workflow construction, output parsing and result normalization.

- class `StructureFacts`: Structure summary computed once at upload (no pymatgen needed afterwards).
- class `ClusterLimits`: Application policy limits (webapp.md 5.6); real limits are enforced by SLURM.
- class `CalculationRequest`
- class `Issue`
- class `StageEstimate`
- class `Estimate`
- `round_walltime()`: Round up to the next quarter hour (minimum 15 minutes).
- class `BuiltWorkflow`: A jobflow Flow plus where each job belongs.
- class `WorkflowParts`: The pieces of a BuiltWorkflow collected while an adapter builds its flow.
- class `JobResources`
- `stage_resources()`
- class `ProgramAdapter`
  - `check_request()`: Program-specific checks. Returns (errors, warnings).
  - `estimate()`: Resource, runtime and credit estimate for a request that passed validation.
  - `stage_parameters()`: The parameters that influence one stage's result (used in the stage fingerprint).
  - `build_workflow()`: Construct the jobflow Flow for the planned stages (atomate2 where supported).
  - `stage_for_job_name()`: Stage of a job created at runtime (unknown uuid), from its name.
- `resource_assignments()`: (job, resources) for compute jobs and (name filter, resources) for dynamic jobs, per planned stage.

#### `backend/engines/workflow/adapters/catalog_common.py`

> Shared catalog building blocks: property descriptions and parameter definitions.
>
> The same scientific property (for example "Phonons") is described identically for
> every program; each program's catalog chooses which properties it supports and
> maps them onto its own stages. Program-specific parameters (cutoffs, k-points,
> basis sets) stay in each program's catalog and are never shared (webapp.md 4.3).

- `property_doc()`: Catalog document for a property of one program. Every property starts as "testing"
- `relax_first_param()`
- `phonon_params()`
- `eos_strain_param()`
- `standard_profiles()`: Quick / Standard / Accurate / High accuracy / Custom (Custom starts from Standard and is editable).
- `shared_parameters()`: Program-independent parameters, defined once in another program's catalog: the Quantum ESPRESSO catalog,
- `applies_to()`: ``param`` restricted to ``properties``.

### `backend/engines/workflow/adapters/cp2k/`

#### `backend/engines/workflow/adapters/cp2k/__init__.py`

Package marker.

#### `backend/engines/workflow/adapters/cp2k/adapter.py`

> CP2K adapter: stages, checks and resource estimation.
>
> Core-hours per stage::
>
>     base(stage) x (atoms/ref)^size_exponent x (CUTOFF/ref)^basis_exponent x (k-points/ref) x method factor
>                 x number of CP2K calculations in the stage
>
> The atomate2 stages (relax, static, nscf_line, nscf_uniform) are one calculation each; the property engines
> (cp2k/*.py) run all their CP2K calculations in one job, so their cost is the cost of one SCF of their cell
> times ``calculations_per_stage``. Γ-point supercells count their atoms and a single k-point.

- class `Cp2kAdapter`

#### `backend/engines/workflow/adapters/cp2k/catalog.py`

> Default CP2K catalog (atomate2.cp2k, verified against atomate2 0.1.7).
>
> CP2K uses mixed Gaussian and plane-wave basis sets (GPW). atomate2's default
> basis sets (MOLOPT-UZH, with ADMM auxiliary bases) and GTH pseudopotentials are
> made for PBE, so the methods are PBE, PBE with D3(BJ) dispersion and the PBE-based
> hybrids PBE0 and HSE06 (ADMM, Γ point). The HPC administrator must install CP2K
> and configure the CP2K command for atomate2 in the workflow environment. Property
> engines beyond the atomate2 stages are in this package (docs/modeling program/cp2k-properties.md).
>
> Every property starts as "testing" and is validated end to end on the cluster
> before users see it in production. The stage costs are uncalibrated starting
> points; tune them from ``sacct`` accounting data.

#### `backend/engines/workflow/adapters/cp2k/defects.py`

> Point defects and migration barriers with CP2K (compute nodes).
>
> The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
> :func:`analysis.defects.vacancy_migration`):
> vacancies, self-interstitials, dopant substitutions/interstitials and dopant-vacancy complexes in a supercell at
> least ``defect_min_length`` wide, relaxed at fixed lattice, spin-polarized; for insulators the charge states
> −``defect_charges`` … +``defect_charges`` (CP2K ``CHARGE`` with a neutralizing background), point-charge image
> correction with ε = ``defect_dielectric``, Hartree-potential alignment, transition and optical levels, Kohn-Sham
> levels, density differences and complex binding energies; climbing-image NEB for vacancy hops.
>
> CP2K specifics: every defect cell runs at the Γ point (supercells); the band edges (VBM, CBM) come from the
> Γ-point eigenvalues and occupations of the ``.pdos`` files (``NLUMO`` empty states), the alignment from the
> Hartree-potential cube and the density difference from the electron-density cubes.

- `edges_from_pdos()`: {vbm, cbm, bandgap} (eV) from the eigenvalues and occupations of CP2K ``.pdos`` files (all kinds, spins).
- `with_edges()`: ``result`` with VBM, CBM and gap from the run's ``.pdos`` files (kept if already known).
- `cp2k_backend()`
- `cp2k_defects()`
- `cp2k_migration()`

#### `backend/engines/workflow/adapters/cp2k/dynamics.py`

> Born-Oppenheimer molecular dynamics with CP2K and its analysis (compute nodes).
>
> ``cp2k_md`` runs ``md_steps`` steps of ``md_timestep`` fs in a Γ-point supercell at least ``md_min_length``
> wide, starting from Maxwell-Boltzmann velocities at ``md_temperature``:
>
> * NVT: canonical sampling through velocity rescaling (CSVR thermostat, time constant 100 fs);
> * NPT_I: isotropic cell fluctuations at ``md_pressure`` (GPa) with the CSVR thermostat;
> * NVE: microcanonical (energy conservation test).
>
> The first ``md_equilibration`` fraction of the trajectory is discarded. From the rest (:func:`md_document`):
> temperature, potential, kinetic and conserved energies versus time, their means and fluctuations, the drift of
> the conserved quantity, the volume and density (NPT), radial distribution functions g(r) of every element
> pair with the first-peak positions and coordination numbers, mean-square displacements per element and the
> self-diffusion coefficients D = MSD/6t (Einstein relation, linear fit), and the final structure.

- `md_input()`
- `read_energies()`: Columns of CP2K's ``.ener`` file (energies converted to eV).
- `cp2k_md()`

#### `backend/engines/workflow/adapters/cp2k/electronic.py`

> Projected DOS, atomic charges and real-space fields with CP2K (compute nodes).
>
> ``cp2k_pdos``
>     CP2K projects the molecular orbitals on the atomic kinds and angular momenta only at the Γ point, so the
>     calculation runs in a diagonal supercell at least ``gamma_min_length`` wide (the CP2K way of sampling the
>     Brillouin zone), with ``pdos_nlumo`` empty states. The ``.pdos`` files (one per kind and spin) are broadened
>     with Gaussians into the total DOS (pymatgen ``Dos``) and the DOS per element and per s, p, d, f, per cell
>     of the original structure, stored as ``dos_projections``. Hirshfeld and Mulliken charges and spin moments
>     come from the same run.
>
> ``cp2k_charge``
>     SCF printing cube files: valence electron density (and spin density for unrestricted runs), the Hartree
>     potential of the total (electron + core) charge and the electron localization function. Read with ASE;
>     densities in e/Å³, potentials in eV. CP2K's Hartree potential has the sign of an electron's potential
>     energy (the opposite of the physical electrostatic potential), which is the convention of the work
>     function. For each field: range, planar averages along a, b and c, and a cube file (VESTA, Files tab).
>     Hirshfeld charges (charge transfer relative to the GTH valence) and Mulliken populations.

- `charge_rows()`: Hirshfeld populations and transfer per atom (the platform's charges shape), Mulliken next to them.
- `read_pdos_file()`: {kind, spin, efermi (eV), energies (eV), occupations, columns {label: weights}} of one ``.pdos`` file.
- `pdos_document()`: (pymatgen Dos dict, dos_projections, Fermi level) from CP2K ``.pdos`` files, per original cell.
- `cp2k_pdos()`
- `read_fields()`: Arrays (platform units) of the cube files CP2K wrote in ``work``.
- `cp2k_charge()`

#### `backend/engines/workflow/adapters/cp2k/energetics.py`

> Total, cohesive and formation energies with CP2K (compute nodes).
>
> The material and every reference are computed in the same job with the same basis sets, GTH potentials,
> functional and cutoffs, so that errors cancel (same scheme as the Quantum ESPRESSO and ABINIT engines):
>
> * **Material**: one SCF of the (relaxed) structure: total energy, energy per atom, pressure, gap, Mulliken and
>   Hirshfeld charges.
> * **Isolated atoms**: one atom in an orthorhombic box (``reference_box`` Å), Γ point, unrestricted Kohn-Sham
>   with the multiplicity of the atom's Hund's-rule ground term (pymatgen). Cohesive energy per atom =
>   (Σ nᵢ E_atom,i − E_material) / N (positive = bound).
> * **Elemental references** (chemical potentials μᵢ): the ground-state crystal of each element from ASE's
>   reference states, cell and positions relaxed (CELL_OPT); H, N, O, F and Cl as relaxed diatomic molecules in a
>   box (O₂ as a triplet). Formation energy per atom = (E_material − Σ nᵢ μᵢ) / N.
>
> Plain DFT energies (with the method's dispersion correction, if any), no fitted corrections.

- `hund_multiplicity()`: 2S + 1 of the free atom's ground term (pymatgen term symbol, e.g. '3P2' → 3).
- `isolated_options()`: make_input options for an atom or a molecule in a box: Γ only, no smearing, fixed multiplicity.
- `atom_energy()`
- `molecule_energy()`: (energy, atoms) of a relaxed molecule in a box; ``moment`` per atom sets the multiplicity.
- `reference_energy()`: (μ in eV/atom, description) of the element's reference state.
- `cp2k_energetics()`

#### `backend/engines/workflow/adapters/cp2k/engine.py`

> CP2K building blocks for the property engines (runs on the compute nodes).
>
> Every CP2K property engine (equation of state, elastic constants, phonons, defects, molecular dynamics, ...) is
> a sequence of CP2K runs. This module is the one place that turns a pymatgen ``Structure`` plus the request's
> settings into a CP2K input, runs CP2K and reads the results:
>
> * :func:`make_input`    input set from atomate2's own CP2K input generator (``StaticSetGenerator`` with the
>                         request's cutoffs, k-points, functional, hybrid and dispersion settings), so the engines
>                         use exactly the basis sets and GTH potentials of the atomate2 stages; options add run
>                         types, charge, multiplicity, moments and printed properties.
> * :data:`RUNNER`        runs ``cp2k -i cp2k.inp -o cp2k.out`` (:class:`Cp2kRunner`); tests swap in a stand-in,
>                         exactly as the QE and ABINIT engines.
> * :func:`ground_state`  energy, forces, stress, gap, Fermi level, Mulliken/Hirshfeld charges and spin moments.
> * :func:`relax`         CP2K's own optimizer (GEO_OPT, CELL_OPT for the cell), final structure from the
>                         trajectory and cell files.
>
> The command is atomate2's ``CP2K_CMD`` (configuration file or ``ATOMATE2_CP2K_CMD``), the same one the atomate2
> stages use; it may include the MPI launcher (``srun cp2k.psmp``). A missing executable fails the stage with a
> message naming it (docs/modeling program/cp2k-properties.md).
>
> Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the physical sign (positive =
> tensile; CP2K prints the opposite sign), like the QE and ABINIT engines, so that the shared analysis helpers
> work for every program.

- `cp2k_settings()`: The stage-independent settings every CP2K engine job receives (JSON-serializable).
- `generator_settings()`: ``user_input_settings`` of atomate2's CP2K input generators (DftSet keyword arguments and
- `hybrid_options()`: Truncation radius of the exact exchange: at most half the smallest perpendicular width of the cell.
- `make_input()`: atomate2 ``Cp2kInputSet`` for ``structure``.
- `input_text()`
- `command()`: argv prefix that starts CP2K (atomate2's CP2K_CMD, possibly with the MPI launcher).
- `find_output()`: The newest file of ``work`` matching the glob ``pattern`` (e.g. "*-ELECTRON_DENSITY-1_0.cube").
- class `Cp2kRunner`: Runs CP2K in a sub-directory of the job directory (one per calculation).
- `read_energy()`
- `read_forces()`: Forces of the last force evaluation in eV/Å (old 'ATOMIC FORCES in [a.u.]' and new 'FORCES|' tables).
- `read_stress()`: Last stress tensor in eV/Å³, physical sign (CP2K prints GPa with the opposite sign).
- `read_band_edges()`: Gap (eV) and Fermi level (eV) of the last SCF; None when CP2K printed none.
- `read_dipole()`: Last cell dipole (MOMENTS print; Berry phase with PERIODIC) in e·Å; defined modulo e·(lattice vector).
- `read_charges()`: Mulliken and Hirshfeld net charges (e) and spin moments (μB) per atom of the last SCF.
- `magnetization()`
- `read_result()`: Energy, forces, stress, gap, Fermi level, charges and moments of a finished CP2K run.
- `read_frames()`: (symbols, positions Å, energy eV) of every frame of a CP2K xyz trajectory.
- `read_cells()`: Cell matrices (Å) of every step of a CP2K ``.cell`` file.
- `read_relaxation()`: (final structure, final result, history [{energy}]) of a GEO_OPT/CELL_OPT run.
- `ground_state()`: Energy, forces, stress, gap, charges and moments of one structure (``make_input`` options).
- `relax()`: Relax positions (and the cell when ``cell``) with CP2K's BFGS (GEO_OPT / CELL_OPT).
- `base_document()`

#### `backend/engines/workflow/adapters/cp2k/excited.py`

> Excited states and optical absorption from linear-response TDDFT with CP2K (compute nodes).
>
> ``cp2k_tddfpt``
>     CP2K's TDDFPT (``PROPERTIES/TDDFPT``, Tamm-Dancoff linear-response TDDFT with the method's kernel; hybrids
>     with ADMM) for the lowest ``tddfpt_states`` singlet excitations of a Γ-point supercell at least
>     ``gamma_min_length`` wide, closed shell. Transition dipoles in the Berry-phase form (periodic cells).
>
>     Reported: excitation energies and oscillator strengths, the optical gap (first bright excitation), and a
>     dielectric function built from the excitations as Lorentz oscillators of width ``optics_broadening``::
>
>         ε(ω) = 1 + (4π/Ω) Σₙ fₙ / (ωₙ² − ω² − iγω)        (atomic units, f-sum rule consistent)
>
>     with n, k, R, α and σ₁ derived from it. Only the computed states contribute: the spectrum is meaningful up to
>     the highest excitation, and ε₁ lacks the contribution of higher excitations.

- `tddfpt_input()`
- `read_excitations()`: Excitations of the last TDDFPT table: energy (eV), transition dipole (a.u.), oscillator strength.
- `lorentz_dielectric()`: (energies eV, ε₁, ε₂) of the excitations as Lorentz oscillators (isotropic oscillator strengths).
- `cp2k_tddfpt()`

#### `backend/engines/workflow/adapters/cp2k/magnetism.py`

> Magnetic orderings and DFT+U with CP2K (compute nodes).
>
> ``cp2k_magnetic``
>     Collinear configurations at fixed geometry (orderings shared with the Quantum ESPRESSO and ABINIT engines):
>     non-magnetic (restricted Kohn-Sham), ferromagnetic and antiferromagnetic (alternating planes along a, b, c;
>     checkerboard), unrestricted Kohn-Sham with starting moments as separate atomic kinds (``MAGNETIZATION``) and
>     Fermi-Dirac smearing so that the moments can relax. Moments from the Mulliken spin populations. Energies per
>     magnetic atom relative to FM, the ground state, its spin density (cube file) and the nearest-neighbour
>     exchange J₁ by energy mapping (:mod:`analysis.magnetism`).
>
> ``cp2k_hubbard``
>     Two spin-polarized ground states with the same settings: plain DFT (U = 0) and DFT+U (Dudarev, U_eff = U − J
>     on the d shell of transition metals and the f shell of lanthanides and actinides, Mulliken projection,
>     ``PLUS_U_METHOD MULLIKEN``), in a Γ-point supercell at least ``gamma_min_length`` wide: energies, band gaps
>     and the magnetic moments, with the change of the gap and moments with U.

- `spin_options()`
- `cp2k_magnetic()`
- `add_hubbard()`: DFT_PLUS_U (L, U_MINUS_J in eV) in the KIND of every correlated element; Mulliken projection.
- `cp2k_hubbard()`

#### `backend/engines/workflow/adapters/cp2k/mechanics.py`

> Equation of state, enthalpy and elastic constants with CP2K (compute nodes).
>
> ``cp2k_eos``
>     E(V) at ``eos_points`` volumes spanning ±``eos_strain`` of the relaxed volume, atomic positions relaxed at
>     every fixed cell (CP2K GEO_OPT); energies and analytical stresses from the CP2K output.
>     Fitted with four EOS forms (pymatgen, the same helper as Quantum ESPRESSO and ABINIT): V0, E0, bulk modulus B0 and
>     B0'. The equilibrium structure (positions relaxed at the fitted V0) gives the lattice parameters. The
>     enthalpy H = E + PV at the pressure of every sampled cell (P from the CP2K stress) is reported as well,
>     so phases can be compared at a given pressure. The document has atomate2's EOS shape (``relax`` → volume,
>     energy, EOS), read by the platform's EOS normalizer and plot.
>
> ``cp2k_elastic``
>     Second-order elastic constants from stress-strain: the six independent strains at four magnitudes
>     (pymatgen ``DeformedStructureSet``), positions relaxed in every strained cell, analytical stresses from CP2K,
>     ``ElasticTensor.from_independent_strains`` with the residual stress of the unstrained cell subtracted.
>     Derived: Voigt/Reuss/Hill K and G, Young's modulus E, Poisson's ratio ν, the universal anisotropy index and
>     the Born stability test (all eigenvalues of the 6x6 stiffness matrix positive). The stress-strain points
>     are part of the document.

- `cp2k_eos()`
- `cp2k_elastic()`

#### `backend/engines/workflow/adapters/cp2k/response.py`

> Dielectric response, Born charges, infrared modes, piezoelectricity and polarization with CP2K (compute nodes).
>
> CP2K's Berry-phase dipole (``PRINT/MOMENTS PERIODIC``) and its finite periodic electric field
> (``DFT/PERIODIC_EFIELD``) work at the Γ point only, so every calculation here uses a Γ-point supercell of the
> standard primitive cell, at least ``gamma_min_length`` wide, without smearing. Insulators only (a probe SCF
> checks the gap).
>
> ``cp2k_dielectric`` (finite differences, no DFPT):
>
> * **ε∞** from the dipole change under fields ±E along x, y and z with clamped ions:
>   ε∞_αβ = δ_αβ + 4π ΔP_α / ΔE_β (atomic units).
> * **Born effective charges** from the forces under the same fields: Z*_κ,αβ = ∂F_κβ / ∂(eE_α), averaged over the
>   periodic images of each atom, charge neutrality imposed.
> * **Γ phonons** from finite displacements in the same supercell (phonopy): frequencies, mode effective charges
>   and relative **infrared intensities**; the ionic dielectric contribution
>   ε_ion = (e²/ε₀Ω) Σ_m S_m S_mᵀ / ω_m² and **ε₀** = ε∞ + ε_ion.
> * **Piezoelectric tensor** (non-centrosymmetric structures): proper clamped-ion part from the Berry-phase
>   dipole of ±strained cells, plus the internal-relaxation part Z*·K⁻¹·Λ (Λ = force-response internal strain
>   tensor), e_iJ in C/m².
>
> ``cp2k_polarization``: Berry-phase polarization P = d/Ω of the Γ supercell and the polarization quantum eR/Ω.

- `berry_options()`: ``ground_state`` options of a Berry-phase run: Γ point, no smearing, cell dipole printed.
- `efield()`
- `field_response()`: (ε∞ 3x3, Born charges n_prim x 3 x 3 as Z[κ][α=field/polarization][β=displacement/force]).
- `gamma_modes()`: (ω² in eV/(Å²·amu), mass-weighted eigenvectors as columns, mode effective charges S_m (3N x 3)).
- `piezo_tensor()`: (total, clamped-ion) proper piezoelectric tensors e_iJ (3x6, C/m²).
- `cp2k_dielectric()`
- `cp2k_polarization()`

#### `backend/engines/workflow/adapters/cp2k/surfaces.py`

> Surface energy, work function and adsorption energy with CP2K (compute nodes).
>
> ``cp2k_surface``
>     One facet (``surface_miller``): a slab of at least ``slab_thickness`` with ``slab_vacuum`` of vacuum
>     (pymatgen SlabGenerator, symmetric non-polar terminations preferred; the helpers are shared with the QE
>     and ABINIT engines), positions relaxed with CP2K (GEO_OPT; the request's k-point density gives a single
>     k-point along the normal). ::
>
>         γ = (E_slab − N·ε_bulk) / 2A
>
>     with ε_bulk the energy per atom of the oriented bulk cell at the same settings. Work function
>     Φ = V_vacuum − E_F from the planar average along the normal of CP2K's Hartree potential cube (the potential
>     energy of an electron in the field of all charges) of the relaxed slab. Asymmetric slabs and adsorbate
>     calculations use CP2K's surface dipole correction along c. With an ``adsorbate``: adsorption energies at
>     the top, bridge and hollow sites, lower half of the slab fixed::
>
>         E_ads = E(slab + adsorbate) − E(slab) − E(adsorbate reference)
>
>     references: half the diatomic molecule for H, N, O, the free molecule for OH, CO, H2O.

- `slab_options()`
- `work_function()`: Φ from the planar average (along c, the slab normal) of the Hartree potential cube.
- `adsorbate_reference()`
- `adsorption()`
- `cp2k_surface()`

#### `backend/engines/workflow/adapters/cp2k/transport.py`

> Electronic transport from CP2K band energies (compute nodes; BoltzTraP2).
>
> ``cp2k_transport``
>     One closed-shell SCF with the request's k-point mesh whose ``BAND_STRUCTURE`` print evaluates the Kohn-Sham
>     energies at the irreducible k-points of a dense Γ-centred mesh (``dos_kpoint_density``; one
>     ``KPOINT_SET`` of special points, no points in between). The energies (CP2K ``.bs`` file) are interpolated
>     with BoltzTraP2 and the Boltzmann equation is solved in the constant relaxation-time approximation
>     (:func:`analysis.transport.boltzmann`): σ, S, κₑ, power factor, carriers and mobility versus T and μ.

- `dense_mesh()`
- `irreducible_kpoints()`
- `transport_input()`
- `read_bands_file()`: (fractional k-points (nk x 3), energies in eV (nbands x nk)) of a closed-shell CP2K ``.bs`` file.
- `electrons()`: Number of electrons of the first SCF (closed shell).
- `cp2k_transport()`

#### `backend/engines/workflow/adapters/cp2k/vibrations.py`

> Phonons and quasi-harmonic thermodynamics with CP2K (compute nodes).
>
> Finite displacements, exactly as the Quantum ESPRESSO engines: CP2K computes the forces of the displaced
> supercells, phonopy builds the force constants (:mod:`analysis.phonons`). Calculations use the
> standard primitive cell of the input structure.
>
> ``cp2k_phonons``
>     Supercell with every width at least ``phonon_min_length``, displacements of ``phonon_displacement``: phonon
>     dispersion along the high-symmetry path, phonon DOS, Γ frequencies, dynamical stability and the harmonic
>     F, S, Cv and U up to ``thermal_t_max`` (atomate2 PhononBSDOSDoc shape). No non-analytical (LO-TO) correction:
>     the dielectric property gives the Born charges and ε∞ of polar insulators.
> ``cp2k_qha``
>     ``qha_points`` volumes within ±``qha_strain`` of the relaxed volume, positions relaxed (GEO_OPT) and phonons
>     at each, combined by phonopy's QHA at P = 0: G(T), V(T), α(T), B(T) and Cp(T).

- `displaced_forces()`: CP2K forces (eV/Å) of every displaced supercell, net force removed (``ground_state`` options).
- `cp2k_phonons()`
- `cp2k_qha()`

#### `backend/engines/workflow/adapters/cp2k/workflow.py`

> Build CP2K flows from planned stages (verified against atomate2 0.1.7).
>
> | stage        | job                                                                       |
> |--------------|---------------------------------------------------------------------------|
> | relax        | atomate2 ``CellOptMaker`` (CELL_OPT: positions and lattice)               |
> | static       | atomate2 ``StaticMaker`` on the relaxed structure (``prev_dir`` = relax)  |
> | nscf_line    | atomate2 ``NonSCFMaker(mode="line")`` from the static run                 |
> | nscf_uniform | atomate2 ``NonSCFMaker(mode="uniform")`` from the static run              |
> | eos          | ``cp2k_eos``: fixed-volume relaxations, EOS fits, enthalpy (mechanics)     |
> | elastic      | ``cp2k_elastic``: strained cells, stress-strain fit (mechanics)            |
> | energetics   | ``cp2k_energetics``: material, isolated atoms, references (energetics)     |
> | pdos         | ``cp2k_pdos``: Γ-point supercell PDOS, charges (electronic)                |
> | charge       | ``cp2k_charge``: density, Hartree potential, ELF cubes (electronic)        |
> | surface      | ``cp2k_surface``: surface energy, work function, adsorption (surfaces)     |
> | phonons      | ``cp2k_phonons``: finite displacements, phonopy (vibrations)               |
> | qha          | ``cp2k_qha``: phonons at several volumes, phonopy QHA (vibrations)         |
> | dielectric   | ``cp2k_dielectric``: ε∞, Born charges, IR, ε0, piezo (response)            |
> | polarization | ``cp2k_polarization``: Berry-phase polarization (response)                 |
> | md           | ``cp2k_md``: molecular dynamics, g(r), MSD, diffusion (dynamics)           |
> | magnetic     | ``cp2k_magnetic``: NM/FM/AFM orderings, J₁, spin density (magnetism)       |
> | hubbard      | ``cp2k_hubbard``: DFT+U against U = 0 (magnetism)                          |
> | defects      | ``cp2k_defects``: charged point defects and levels (defects)               |
> | migration    | ``cp2k_migration``: CI-NEB vacancy hops (defects)                          |
> | optics       | ``cp2k_tddfpt``: TDDFT excitations and spectrum (excited)                  |
> | transport    | ``cp2k_transport``: dense-mesh bands, BoltzTraP2 (transport)               |
>
> Every engine starts from the relaxed structure when the relax stage is planned. The method's functional,
> dispersion correction and hybrid settings reach both the atomate2 stages and the engines (``generator_settings``);
> hybrids run at the Γ point. Only the keys of ``cp2k_settings`` reach the CP2K input; users cannot inject
> arbitrary sections.

- `input_settings()`: ``user_input_settings`` of the atomate2 CP2K stages.
- `build_cp2k_flow()`

### `backend/engines/workflow/adapters/`

#### `backend/engines/workflow/adapters/errors.py`

> Errors raised by the property engines on the compute nodes.

- class `ToolMissing`: A program, file or Python package that a property needs is not installed; the message says what and
- `log_tail()`: The last ``lines`` lines of a program's log (for error messages), or "(no output)".

### `backend/engines/workflow/adapters/forcefields/`

#### `backend/engines/workflow/adapters/forcefields/__init__.py`

Package marker.

#### `backend/engines/workflow/adapters/forcefields/adapter.py`

> ML force field adapter: stages, checks and resource estimation.
>
> Every stage runs as one process. Core-hours per job::
>
>     base(stage) x (atoms/ref)^size_exponent        (phonon supercells use the supercell size)

- class `ForceFieldAdapter`

#### `backend/engines/workflow/adapters/forcefields/catalog.py`

> Default machine-learning force field catalog (atomate2.forcefields, verified against atomate2 0.1.7).
>
> Universal ML interatomic potentials (MACE, CHGNet, M3GNet) give near-DFT
> structures and phonons in seconds to minutes. They are a fast screening tool,
> not a replacement for DFT. The model is the "method". The HPC administrator must
> install the model packages (``mace-torch``, ``chgnet``, ``matgl``) in the
> workflow environment; the web backend itself only needs ``ase``.
>
> Jobs run as a single process. Every property starts as "testing".

#### `backend/engines/workflow/adapters/forcefields/workflow.py`

> Build atomate2 ML force field flows from planned stages (verified against atomate2 0.1.7).
>
> | stage               | atomate2                                                           |
> |---------------------|--------------------------------------------------------------------|
> | relax               | ``ForceFieldRelaxMaker`` (positions and cell)                      |
> | static              | ``ForceFieldStaticMaker``                                          |
> | phonon_displacement | ``PhononMaker`` with ``ForceFieldStaticMaker`` displacements       |
> | phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job        |
> | elastic_deformation | ``ElasticMaker`` with fixed-cell ``ForceFieldRelaxMaker`` jobs     |
> | elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job                      |
> | eos_deformation     | ``ForceFieldEosMaker`` fixed-cell relaxations at six volumes       |
> | eos_analysis        | ``ForceFieldEosMaker``'s post-processing                           |
>
> The model comes from the method's ``force_field_name`` (an atomate2 ``MLFF`` name).

- `build_forcefield_flow()`

### `backend/engines/workflow/adapters/lammps/`

#### `backend/engines/workflow/adapters/lammps/__init__.py`

Package marker.

#### `backend/engines/workflow/adapters/lammps/adapter.py`

> LAMMPS adapter: stages, checks and resource estimation.
>
> Every stage is one property engine job (lammps/*.py). Core-hours per stage::
>
>     stage_core_hours(stage) + atom_step_seconds x cost_factor(potential) x Σ (atoms x force evaluations) / 3600
>
> where the force evaluations of a stage are counted from its LAMMPS runs: ``minimize_steps`` per minimization, one
> per finite displacement, the requested steps for dynamics. Molecular dynamics and Green-Kubo runs use the whole
> allocation (LAMMPS with MPI, ``LAMMPS_MPICMD``); every other stage runs as one process.

- class `LammpsAdapter`
  - `force_calls()`: Σ atoms x force evaluations of the stage's LAMMPS runs.

#### `backend/engines/workflow/adapters/lammps/basic.py`

> Structural, mechanical, vibrational and surface properties with LAMMPS (compute nodes).
>
> Every analysis is shared with the DFT engines (:mod:`property_kit`, the same fits, phonopy calls and documents);
> LAMMPS only supplies energies, forces and stresses of the method's interatomic potential (:func:`lammps_ops`).
>
> ``lammps_relax``     cell and positions minimized (``fix box/relax tri`` cycles, then conjugate gradients).
> ``lammps_static``    energy, forces and stress of the (relaxed) structure.
> ``lammps_eos``       E(V) with positions relaxed at ``eos_points`` volumes, four EOS fits, H = E + PV.
> ``lammps_elastic``   Cij from stress-strain (relaxed ions), moduli, Born stability.
> ``lammps_phonons``   finite displacements (phonopy) in a supercell at least ``phonon_min_length`` wide.
> ``lammps_qha``       phonons at ``qha_points`` volumes, phonopy's quasi-harmonic G(T), V(T), α, B(T), Cp.
> ``lammps_energetics`` cohesive energy (free atoms in a box) and formation energy against the elemental crystals
>                      relaxed with the same potential.
> ``lammps_surface``   surface energy (relaxed and unrelaxed) of a slab; no work function (no electrons).

- `lammps_ops()`
- `potential_note()`
- `lammps_relax()`
- `lammps_static()`
- `lammps_eos()`
- `lammps_elastic()`
- `lammps_phonons()`
- `lammps_qha()`
- `lammps_energetics()`
- `lammps_surface()`

#### `backend/engines/workflow/adapters/lammps/catalog.py`

> Default LAMMPS catalog (classical interatomic potentials; property engines in this package).
>
> LAMMPS evaluates classical potentials (EAM, Finnis-Sinclair, Tersoff, Stillinger-Weber): thousands of atoms and
> nanoseconds of dynamics are cheap, but every result is only as good as the potential, which must describe every
> element and phase of the material. The method is the potential: its pair style, its file (in the directory named by
> ``LAMMPS_POTENTIALS`` on the compute nodes) and the elements it covers. The default methods are potential files
> distributed with LAMMPS; the HPC administrator adds or removes methods for the files installed at the site
> (docs/modeling program/lammps-properties.md).
>
> No stage uses atomate2's LAMMPS support: every stage is a property engine (one jobflow job each).
> Every property starts as "testing" and is validated on the cluster first.

#### `backend/engines/workflow/adapters/lammps/defects.py`

> Point defects and migration barriers with LAMMPS (compute nodes).
>
> The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
> :func:`analysis.defects.vacancy_migration`):
> vacancies, self-interstitials, dopant substitutions/interstitials and dopant-vacancy complexes in a supercell at
> least ``defect_min_length`` wide, relaxed at fixed lattice; climbing-image NEB for vacancy hops.
>
> Interatomic potentials have no electrons, so every defect is neutral: no charge states, transition levels,
> Kohn-Sham levels, image corrections or density differences. Chemical potentials are the elemental crystals relaxed
> with the same potential (a dopant must be one of the potential's elements).

- `lammps_backend()`
- `lammps_defects()`
- `lammps_migration()`

#### `backend/engines/workflow/adapters/lammps/dynamics.py`

> Molecular dynamics and lattice thermal conductivity with LAMMPS (compute nodes).
>
> ``lammps_md``
>     A supercell at least ``md_min_length`` wide, Gaussian velocities at ``md_temperature`` (zero total momentum and
>     angular momentum), ``md_steps`` steps of ``md_timestep`` fs: NVT (Nosé-Hoover chain, damping 100 steps), NPT
>     (Nosé-Hoover, isotropic, ``md_pressure``, damping 1000 steps) or NVE. Thermo output every 10 steps (time,
>     temperature, potential, kinetic and conserved energy, volume) and unwrapped positions every ``md_dump_every``
>     steps; the analysis (averages, drift, g(r), coordination, MSD and diffusion) is
>     :func:`analysis.dynamics.md_document`.
>
> ``lammps_thermal_conductivity`` (``kappa_method``):
>
> * ``green_kubo``: equilibrium MD in a supercell at least ``gk_min_length`` wide: NVT equilibration, then NVE with
>   the heat flux J = Σ eᵢvᵢ − Σ Sᵢvᵢ (``compute heat/flux`` with ``centroid/stress/atom``, correct for many-body
>   potentials) sampled every ``gk_sample`` steps. κ_αα = 1/(V k_B T²) ∫₀^τ ⟨J_α(0)J_α(t)⟩ dt with the
>   autocorrelation from FFTs, the running integral reported up to ``gk_correlation_ps`` and κ taken as the mean of its
>   second half (plateau).
> * ``bte``: phonon Boltzmann equation in the relaxation-time approximation (phono3py) with second- and third-order
>   force constants from LAMMPS forces (the Quantum ESPRESSO engine's method), κ(T) from 100 K to ``thermal_t_max``.
>
> Interatomic potentials have no electrons: both give the lattice (phonon) part only.

- `md_job()`
- `md_energies()`
- `lammps_md()`
- `heat_flux_job()`
- `autocorrelation()`: ⟨x(0)x(t)⟩ for t = 0 … n_lags−1 (unbiased, via FFT).
- `green_kubo()`: Running κ (W/(m·K)) per Cartesian direction from the heat-flux series J·V (eV·Å/ps), sampled every ``dt_ps``.
- `read_heat_flux()`
- `lammps_thermal_conductivity()`

#### `backend/engines/workflow/adapters/lammps/engine.py`

> LAMMPS building blocks for the property engines (runs on the compute nodes).
>
> LAMMPS evaluates classical interatomic potentials (EAM, Finnis-Sinclair, Tersoff, Stillinger-Weber), so every
> property is a sequence of fast LAMMPS runs. This module is the one place that turns a pymatgen ``Structure`` plus
> the request's settings into a LAMMPS data file and input script, runs LAMMPS and reads ``log.lammps`` and the
> dump files:
>
> * :func:`make_job`      a :class:`LammpsJob`: the structure (written with ASE's ``write_lammps_data`` as a triclinic
>                         box in LAMMPS' orientation), the method's potential and one of the run kinds below. Only
>                         commands written here reach the input; users cannot add any.
> * :data:`RUNNER`        runs atomate2's ``LAMMPS_CMD`` (default ``lmp``), prefixed by ``LAMMPS_MPICMD`` when set
>                         (:class:`LammpsRunner`); tests swap in a stand-in, exactly as for the other programs.
> * :func:`ground_state`  energy, forces and stress (``run 0``).
> * :func:`relax`         conjugate-gradient minimization (``min_modify norm max``), with ``fix box/relax tri`` cycles
>                         for the cell; atoms in ``fixed`` are held with ``fix setforce``.
> * :func:`md_job`        NVT (Nosé-Hoover), NPT (Nosé-Hoover, isotropic) or NVE molecular dynamics with a thermo
>                         log and an unwrapped-coordinate trajectory.
>
> Potentials come from the method (``pair_style`` and the potential file); LAMMPS finds the file in the directory
> named by ``LAMMPS_POTENTIALS``, which the administrator sets to the potentials directory of the LAMMPS
> installation (docs/modeling program/lammps-properties.md).
>
> Units: LAMMPS ``metal`` units (eV, Å, ps, bar). Results use eV, Å, eV/Å and eV/Å³ with the physical sign (positive
> = tensile), rotated back from LAMMPS' box orientation to the structure's own frame, like the other engines.

- `lammps_settings()`: The stage-independent settings every LAMMPS engine job receives (JSON-serializable).
- `check_elements()`
- class `LammpsJob`: One LAMMPS run: structure (ASE frame), type order, script body and the box rotation.
- `make_job()`
- `isolated()`: Periodic cubic box ``ISOLATED_BOX`` wide around an atom or ASE molecule (as a pymatgen Structure).
- `command()`: argv that starts LAMMPS (atomate2's LAMMPS_MPICMD + LAMMPS_CMD).
- `check_potential()`
- class `LammpsRunner`: Runs LAMMPS in a sub-directory of the job directory (one per calculation).
- `thermo_blocks()`: Every thermo table of ``log.lammps`` as {column: values} (a table ends at its first non-numeric line).
- `thermo()`: All thermo tables of a log concatenated column by column.
- `read_dump()`: Frames of a text dump: {step, cell, origin, ids, types, columns {name: array}} (sorted by id).
- `frame_structure()`: pymatgen Structure (structure's own frame) of a dump frame of ``job``.
- `read_result()`: Energy, forces, stress and structure of a single point or minimization (last thermo row, final dump).
- `ground_state()`: Energy, forces and stress of one structure.
- `relax()`: Minimize positions (and the cell when ``cell``); returns (structure dict, final result, history).
- `base_document()`
- `task_document()`: Summary-shaped document (``output`` with energy, forces, stress, structure and ionic steps).

#### `backend/engines/workflow/adapters/lammps/workflow.py`

> Build LAMMPS flows from planned stages: one property engine job per stage.
>
> | stage                | engine                                                                |
> |----------------------|-----------------------------------------------------------------------|
> | relax                | ``lammps_relax``: box/relax cycles and conjugate gradients (basic)    |
> | static               | ``lammps_static``: energy, forces, stress (basic)                     |
> | eos                  | ``lammps_eos``: relaxed volumes, EOS fits, enthalpy (basic)           |
> | elastic              | ``lammps_elastic``: stress-strain Cij, moduli, stability (basic)      |
> | phonons              | ``lammps_phonons``: phonopy finite displacements (basic)              |
> | energetics           | ``lammps_energetics``: free atoms, elemental references (basic)       |
> | surface              | ``lammps_surface``: slab surface energy (basic)                       |
> | qha                  | ``lammps_qha``: phonons at several volumes, phonopy QHA (basic)       |
> | thermal_conductivity | ``lammps_thermal_conductivity``: Green-Kubo or phono3py (dynamics)    |
> | md                   | ``lammps_md``: NVT/NPT/NVE, g(r), MSD, diffusion (dynamics)           |
> | defects              | ``lammps_defects``: neutral point defects and complexes (defects)     |
> | migration            | ``lammps_migration``: CI-NEB vacancy hops (defects)                   |
>
> The method's potential (pair style, file, elements) is the only method setting that reaches the input
> (``lammps_settings``); every later stage starts from the relaxed structure when the relax stage is planned.

- `build_lammps_flow()`

### `backend/engines/workflow/adapters/`

#### `backend/engines/workflow/adapters/property_kit.py`

> Program-independent property analyses shared by the FHI-aims, LAMMPS and VASP engines (compute nodes).
>
> The fits and documents come from :mod:`analysis` (the same for every program, so the same platform
> normalizers read them); only *how one calculation runs* changes between programs. An :class:`Ops` bundles that:
>
> * ``ground_state(structure, name, **options) -> result`` (energy eV, forces eV/Å, stress eV/Å³ physical sign,
>   optional band edges, charges, moments);
> * ``relax(structure, name, *, cell=False, fixed=None, **options) -> (structure dict, result, history)``;
> * ``document(structure, **sections) -> dict`` (the program's task document);
> * ``isolated_atom(element) -> eV`` and ``molecule(name, moment) -> (eV, atoms)`` for free atoms and molecules;
> * ``slab_options(slab, dipole) -> options`` and ``work_function(slab, dipole, problems) -> dict | None``.
>
> Functions here never start a program themselves; every calculation goes through the ``Ops``.

- class `Ops`
- `eos_document()`: E(V) with positions relaxed at every volume, four EOS fits, the equilibrium structure and H = E + PV.
- `elastic_document()`: Cij from stress-strain (six independent strains at four magnitudes, relaxed ions).
- `reference_energy()`: (μ in eV/atom, description): relaxed diatomic molecule for H, N, O, F, Cl; else the relaxed ASE crystal.
- `energetics_document()`: Total, cohesive (needs ``ops.isolated_atom``) and formation energy against the elemental references.
- `displaced_forces_fn()`: phonopy ``forces`` hook of ``analysis.phonons.force_constants`` running ``ops.ground_state``.
- `phonon_document()`
- `qha_document()`
- `bte_document()`: κ(T) from the phonon Boltzmann equation (:func:`analysis.phonons.thermal_conductivity`) with forces from
- `adsorbate_reference()`
- `adsorption()`
- `surface_document()`: γ = (E_slab − N ε_bulk)/2A of a relaxed slab, the program's work function and adsorption energies.

### `backend/engines/workflow/adapters/qe/`

#### `backend/engines/workflow/adapters/qe/__init__.py`

> Quantum ESPRESSO (pw.x and its post-processing programs, run as subprocesses).

#### `backend/engines/workflow/adapters/qe/adapter.py`

> Quantum ESPRESSO adapter: stages, checks and resource estimation (next.md C5).
>
> Core-hours per stage::
>
>     base(stage) x (atoms/ref)^size_exponent x (ecutwfc/ref)^basis_exponent x (k-points/ref) x spin x method
>                 x number of pw.x calculations in the stage
>
> Property engines run all their pw.x calculations in one job (one stage = one job), so a stage's cost is the
> cost of one SCF of its cell times the calculations it performs (``calculations_per_stage``).

- class `QeAdapter`

#### `backend/engines/workflow/adapters/qe/catalog.py`

> Default Quantum ESPRESSO catalog: pw.x and the post-processing programs as subprocesses.
>
> The HPC administrator builds Quantum ESPRESSO (QE_BIN in site/site.conf) and installs the SSSP
> pseudopotential libraries with scripts/setup/prepare_data.py --qe (docs/programs-and-data.md). Every property starts as "testing" and is validated end to end on the
> cluster before users see it in production. The stage costs are uncalibrated starting points;
> tune them from ``sacct`` accounting data.

#### `backend/engines/workflow/adapters/qe/defects.py`

> Point defects and migration barriers with pw.x (compute nodes).
>
> ``qe_defects``
>     Neutral vacancies (every symmetry-inequivalent site), self-interstitials (host elements at the largest
>     empty spaces of the cell) and, when a dopant is chosen, substitutions and dopant interstitials, in a
>     supercell whose widths are at least ``defect_min_length``. Positions are relaxed at fixed cell. Formation
>     energies::
>
>         E_f = E(defect) − E(host) − Σᵢ nᵢ μᵢ        (nᵢ > 0 added, nᵢ < 0 removed)
>
>     with each μᵢ the energy per atom of the element's reference phase (element-rich limit; the same
>     references as the formation-energy property). Charged defects (and their finite-size corrections) are
>     not computed.
>
> ``qe_migration``
>     Vacancy migration barriers by the climbing-image nudged elastic band: for up to ``MAX_HOPS``
>     inequivalent sites, a neighbour of the same element hops into the vacancy. End points are relaxed,
>     ``neb_images`` intermediate images are optimized until the NEB forces fall below ``neb_fmax``.

- `qe_defects()`
- `one_shot_calculator()`: ASE calculator running a fresh pw.x single point per evaluation (the NEB images share
- `qe_migration()`

#### `backend/engines/workflow/adapters/qe/dfpt.py`

> Γ-point density-functional perturbation theory with ph.x and dynmat.x (compute nodes).
>
> ``qe_dfpt``
>     SCF with fixed occupations, then ph.x at Γ (``epsil``, ``trans``; ``lraman`` when norm-conserving
>     pseudopotentials are configured) and dynmat.x with the crystal acoustic sum rule. Reports the Γ phonon
>     frequencies with their infrared intensities and, with ``nc_pseudo_family`` set, Raman activities and
>     depolarization ratios; the electronic dielectric tensor ε∞ and the Born effective charges (with the
>     charge-neutrality sum rule applied).
>
>     Restrictions of ph.x: insulators and semiconductors only (``epsil`` needs a gap), Raman tensors only with
>     norm-conserving pseudopotentials and LDA/GGA functionals without spin polarization.

- `ph_input()`
- `parse_dyn()`: Electronic dielectric tensor and Born effective charges (E-U block) from a ph.x dynamical-matrix file.
- `parse_dynmat()`: Rows of dynmat.x's mode table: frequency, IR intensity and (if computed) Raman activity.
- `qe_dfpt()`

#### `backend/engines/workflow/adapters/qe/electronic.py`

> Projected DOS, Löwdin charges and real-space charge properties (compute nodes; projwfc.x and pp.x).
>
> ``qe_pdos``      projwfc.x on the dense-mesh non-SCF run: DOS projected on atoms and orbitals (s, p, d, f and
>                  their m components) as a pymatgen ``CompleteDos``, Löwdin charges and the spilling parameter.
> ``qe_charge``    pp.x on the SCF run: valence electron density, electrostatic potential (bare + Hartree), electron
>                  localization function and, for spin-polarized runs, the spin density; the charge-density
>                  difference ρ(crystal) − Σ ρ(free atoms) (atomic densities from the pseudopotential files); Löwdin
>                  charges and charge transfer (projwfc.x on the SCF wavefunctions). Every field is also written as a
>                  Gaussian cube file in the job directory (Files tab) for 3D viewers such as VESTA.
>
> Charge transfer here is Löwdin's (projection on atomic orbitals): qualitative, basis dependent, and it does
> not sum exactly to the electron count (spilling). Bader analysis needs the separate ``bader`` program and is
> not part of this engine.

- `copy_save()`
- `run_projwfc()`
- `parse_pdos()`: CompleteDos from projwfc.x's ``<prefix>.pdos_*`` files (energies in eV).
- `parse_lowdin()`
- `valences()`
- `qe_pdos()`
- `run_pp()`: pp.x for one field -> ``<field>.cube``.
- `atomic_superposition()`: Σ ρ_atom on the cube grid (e/bohr³) from each element's (r [bohr], 4πr²ρ) table.
- `qe_charge()`

#### `backend/engines/workflow/adapters/qe/energetics.py`

> Total, cohesive and formation energies with pw.x (compute nodes).
>
> All references are computed in the same job with the same pseudopotentials, cutoffs and smearing as the
> material, so that errors cancel:
>
> * **Isolated atoms**: one atom in an orthorhombic box (``reference_box`` Å, slightly different edges to break
>   the cubic symmetry), spin-polarized, Γ point, small Gaussian smearing.
>   Cohesive energy per atom = (Σ nᵢ E_atom,i − E_material) / N  (positive = bound).
> * **Elemental references** (chemical potentials μᵢ): the ground-state crystal of each element from ASE's
>   reference states (``ase.build.bulk``), cell and positions relaxed; H, N, O, F and Cl as relaxed diatomic
>   molecules in a box (O₂ as a triplet). Formation energy per atom = (E_material − Σ nᵢ μᵢ) / N.
>
> These are plain DFT energies: no fitted corrections (for example for the O₂ overbinding of GGA), so formation
> energies of oxides and nitrides are less accurate than those of intermetallics. Stability is judged against
> the elements only; other competing phases need their own calculations.

- `atom_energy()`
- `reference_energy()`: (μ in eV/atom, description) of the element's reference state.
- `qe_energetics()`
- `structure_formula()`

#### `backend/engines/workflow/adapters/qe/engine.py`

> pw.x building blocks for the Quantum ESPRESSO property engines (runs on the compute nodes).
>
> Every property engine (equation of state, elastic constants, phonons, defects, surfaces, ...) is a
> sequence of pw.x calculations on different structures. This module is the one place that turns an
> ASE ``Atoms`` object plus the request's settings into a pw.x run:
>
> * :func:`pw_calculator`: writes ``pw_<name>.in`` and returns the pw.x ASE calculator
>   (:mod:`pw_runner`, a subprocess per evaluation; tests swap in a cheap ASE calculator).
> * :func:`single_point`: energy, forces, stress (and magnetization) of one structure.
> * :func:`relax`: positions (optionally also the cell) relaxed with ASE's BFGS, every force/stress
>   from pw.x.
> * :func:`release`: called after each structure (a no-op for subprocess calculators).
>
> Units follow ASE: eV, Å, eV/Å, and stress in eV/Å³ (positive = tensile, physical sign). Helpers convert
> to GPa where an engine reports pressures or elastic constants.

- `atoms_of()`
- `structure_of()`
- `pseudopotential_map()`: (library directory, {species label: UPF file}) for every element of ``atoms``, including the
- `seed_magnetization()`: Give a spin-polarized run non-zero starting moments (pw.x stays non-magnetic when every
- `pw_calculator()`: pw.x calculator for ``atoms``: writes ``pw_<name>.in`` in the job directory, logs to ``pw_<name>.out``.
- `write_input()`: Write ``pw_<name>.in`` (see :func:`pw_calculator`) without starting pw.x; for non-SCF runs.
- `log_path()`
- `release()`
- `single_point()`: Energy (eV), forces (eV/Å), stress (eV/Å³, 3x3) and magnetization of one structure.
- `relax()`: Relax positions (and the cell when ``cell``); returns (relaxed atoms, final single-point result, steps).
- `magnetization()`: Total and absolute magnetization (μB/cell) and per-site moments (μB) of a spin-polarized pw.x run,

#### `backend/engines/workflow/adapters/qe/inputs.py`

> pw.x input preparation (next.md C5). Pure Python + ASE, testable anywhere.
>
> * **Pseudopotentials** come from ``$QE_PSEUDO_DIR/<family>/`` (for example the SSSP
>   "efficiency" or "precision" libraries). For each element the file whose name starts with the
>   symbol followed by ``.``, ``_`` or ``-`` is used (case-insensitive), e.g. ``Si.pbe-n-rrkjus_psl.1.0.0.UPF``.
> * **Settings** are the request's parameters mapped onto pw.x namelists; the same dict drives
>   every stage so that SCF and non-SCF runs are consistent.

- class `PseudopotentialError`
- `pseudo_dir()`
- `pseudopotentials()`: {element: file name} for every element, or PseudopotentialError naming the missing ones.
- `qe_settings()`: The stage-independent settings every QE job receives (JSON-serializable).
- `input_data()`: ASE ``input_data`` for pw.x (namelists control/system/electrons).
- `kspacing_grid()`: Monkhorst-Pack grid for the platform's k-point spacing, VASP KSPACING convention (|b_i| includes 2π):
- `write_pw_input()`: Write a pw.x input with ASE. ``explicit_kpoints`` (fractional, weight 1) is used for band paths.
- `n_bands()`: Bands for non-SCF runs: ``factor`` x occupied bands (needs the valence count).

#### `backend/engines/workflow/adapters/qe/jobs.py`

> jobflow jobs for Quantum ESPRESSO (pw.x as a subprocess, see pw_runner). They run on the compute nodes.
>
> | job            | does                                                                    |
> |----------------|-------------------------------------------------------------------------|
> | qe_relax       | positions + cell relaxation: ASE BFGS on a FrechetCellFilter, pw.x SCF |
> |                | (pw_runner.PwCalculator) for every force/stress evaluation             |
> | qe_scf         | self-consistent run; keeps ``out/mp.save`` for the non-SCF stages      |
> | qe_nscf_bands  | non-SCF along the high-symmetry path -> BandStructureSymmLine           |
> | qe_nscf_dos    | non-SCF on a dense uniform mesh -> total DOS                            |
>
> Each job returns a task document (outputs.task_document) that the platform's result
> normalizers read like any atomate2 task. The worker environment must be able to import this
> package (``backend.engines.workflow`` has no Django dependency): install the platform checkout
> on the workers' PYTHONPATH (HPC-environment.md).

- `electrons()`
- `qe_relax()`
- `qe_scf()`
- `qe_nscf_bands()`
- `qe_nscf_dos()`

#### `backend/engines/workflow/adapters/qe/magnetism.py`

> Magnetic moments, collinear orderings and magnetic anisotropy with pw.x (compute nodes).
>
> ``qe_magnetic``
>     Total energies of the non-magnetic state, the ferromagnetic state and antiferromagnetic orderings at fixed
>     geometry. The orderings alternate the moments of the magnetic atoms (transition metals, lanthanides,
>     actinides) plane by plane along a, b and c (doubling the cell along that axis when it holds a single
>     magnetic plane), plus the checkerboard pattern of all three when the cell allows it. Reported per
>     configuration: energy per magnetic atom relative to the ferromagnetic state, total and absolute
>     magnetization, and site moments; the ground state among those tried. Orderings with longer periods or
>     non-collinear spins are not searched.
>
> ``qe_magnetic_anisotropy``
>     Non-collinear, spin-orbit-coupled SCF runs with the moments constrained along [001], [100], [110] and
>     [111] (``constrained_magnetization = 'atomic direction'``). Needs fully relativistic pseudopotentials,
>     configured by an administrator as ``fr_pseudo_family`` in the method's program settings. The magnetic
>     anisotropy energy is a small difference of large numbers: use tight convergence and dense k-points.

- `qe_magnetic()`
- `qe_magnetic_anisotropy()`

#### `backend/engines/workflow/adapters/qe/mechanics.py`

> Equation of state and elastic constants with pw.x (compute nodes).
>
> ``qe_eos``
>     E(V) at ``eos_points`` volumes spanning ±``eos_strain`` of the relaxed volume (atomic positions relaxed
>     at each fixed cell), fitted with four EOS forms (pymatgen). Reports the energy-volume curve, the pressure
>     at every volume (from the pw.x stress), V0, E0, B0, B0' and the equilibrium structure (positions relaxed
>     at the fitted V0). The document has the shape of atomate2's EOS output, so the platform's EOS
>     normalizer and plot read it unchanged.
>
> ``qe_elastic``
>     Second-order elastic constants from stress-strain: the six independent strains at four magnitudes
>     (pymatgen ``DeformedStructureSet``), positions relaxed in every strained cell, stresses from pw.x, fit with
>     ``ElasticTensor.from_independent_strains`` (residual stress of the unstrained cell subtracted). Derived:
>     Voigt/Reuss/Hill bulk and shear moduli, Young's modulus, Poisson's ratio, universal anisotropy, and the
>     mechanical (Born) stability test: all eigenvalues of the 6x6 stiffness matrix positive.

- `qe_eos()`
- `qe_elastic()`

#### `backend/engines/workflow/adapters/qe/optics.py`

> Optical properties with pw.x and epsilon.x (compute nodes).
>
> ``qe_optics``
>     Independent-particle (RPA without local fields) dielectric function from epsilon.x: an SCF run, a non-SCF
>     run on the full uniform mesh (``nosym``/``noinv``, ``optics_nbnd_factor`` x the occupied bands) and
>     epsilon.x with Gaussian broadening ``optics_broadening`` up to ``optics_max_energy``. Derived from ε(ω):
>     refractive index n, extinction coefficient k, normal-incidence reflectivity R, absorption coefficient α,
>     optical conductivity σ₁, the static (electronic) ε∞, the absorption onset and the main interband
>     transitions (peaks of ε₂).
>
>     epsilon.x works with norm-conserving pseudopotentials only and without spin polarization: an
>     administrator configures a norm-conserving library as ``nc_pseudo_family`` in the method's program
>     settings. Excitonic and local-field effects are not included (they need BSE/TDDFT codes).

- `require_nc_family()`
- `read_epsilon()`: (energies, [xx, yy, zz] columns) of an epsilon.x ``eps{r,i}_<prefix>.dat`` file.
- `qe_optics()`

#### `backend/engines/workflow/adapters/qe/outputs.py`

> Turn QE results into task documents the result normalizers already understand (next.md C5).
>
> ``backend/engines/workflow/results/normalize.py`` is layout-generic: it reads ``output.energy``,
> ``output.structure``, ``output.forces``, ``output.ionic_steps``, ``calcs_reversed[0].output``
> (efermi, bandgap, is_metal) and ``<program>_objects`` (bandstructure, dos). QE jobs emit exactly
> that shape with ``qe_objects``, so the plots, the search fields and the export work unchanged.
> Pure Python + pymatgen: testable without QE.

- `task_document()`
- `eigenvalue_array()`: (spins, k-points, bands) eigenvalues in eV from an ASE single-point calculator.
- `band_gap()`: Gap between the highest level below and the lowest above the Fermi level (0 for metals).
- `band_structure()`: pymatgen ``BandStructureSymmLine`` (as a dict) from eigenvalues along an explicit path.
- `kpath()`: (fractional k-points, {label: fractional coordinate}) along the standard high-symmetry path.
- `density_of_states()`: Gaussian-broadened total DOS (pymatgen ``Dos`` dict) from uniform-mesh eigenvalues.

#### `backend/engines/workflow/adapters/qe/phonons.py`

> Phonons, harmonic and quasi-harmonic thermodynamics, lattice thermal conductivity with pw.x (compute nodes).
>
> All three engines use finite displacements: pw.x computes the forces of displaced supercells, phonopy (or
> phono3py) builds the force constants. Calculations use the standard primitive cell of the input structure so
> that the band path, the DOS and the per-cell thermodynamics refer to one cell.
>
> ``qe_phonons``
>     Supercell with every edge at least ``phonon_min_length`` (diagonal multiple of the primitive cell),
>     displacements of ``phonon_displacement``; phonon dispersion along the high-symmetry path, phonon DOS,
>     frequencies and modes at Γ, dynamical stability (imaginary frequencies), and the harmonic heat capacity,
>     vibrational entropy and Helmholtz free energy up to ``thermal_t_max``. The document has the shape of
>     atomate2's PhononBSDOSDoc, so the platform's phonon normalizer reads it unchanged.
>
> ``qe_qha``
>     Quasi-harmonic approximation at zero pressure: ``qha_points`` volumes spanning ±``qha_strain`` of the
>     relaxed volume, positions relaxed and phonons computed at each, combined by phonopy's QHA: Gibbs free
>     energy G(T), equilibrium volume V(T), volumetric thermal expansion α(T), isothermal bulk modulus B(T) and
>     the constant-pressure heat capacity Cp(T).
>
> ``qe_thermal_conductivity``
>     Lattice thermal conductivity κ(T) from third-order force constants in the relaxation-time approximation
>     (phono3py, an optional package that must be installed in the worker environment). Costly: hundreds of
>     supercell calculations even for small cells.

- `displaced_forces()`: pw.x forces of every displaced supercell, drift (net force) removed.
- `qe_phonons()`
- `qe_qha()`
- `qe_thermal_conductivity()`

#### `backend/engines/workflow/adapters/qe/pw_runner.py`

> The only module that starts pw.x (runs on the compute nodes).
>
> pw.x is a separate process. Each evaluation writes a pw.x input, runs
>
>     $QE_MPI_COMMAND pw.x -input pw_<name>.in   >  pw_<name>.out
>
> in the job directory and reads energy, forces, stress, the Fermi level and the eigenvalues back
> from the output with ASE's ``espresso-out`` reader. ``QE_MPI_COMMAND`` (for example ``mpirun`` or
> ``srun``) is set by the site's ``programs/qe.sh``. Without it, pw.x runs serially. ``QE_BIN_DIR`` or
> the job's ``PATH`` locates ``pw.x`` (see :mod:`.tools`).
>
> Entry points (the property engines and the jobs use only these):
>
> * :func:`calculator`: an ASE calculator for one pw.x input. When ASE moves atoms or changes the
>   cell (BFGS relaxations), the CELL_PARAMETERS and ATOMIC_POSITIONS cards of the input are replaced
>   and pw.x runs again. Every other setting of the input stays as written.
> * :func:`run_nscf`: one non-self-consistent run (``calculation = 'bands' | 'nscf'``) that reads the
>   charge density of a previous SCF from ``<outdir>/<prefix>.save``.
> * :func:`read_log`: the last image of a pw.x output as ASE Atoms with a single-point calculator.
> * :func:`release`: kept for the engines' structure; a subprocess calculator holds nothing.
>
> Tests replace :func:`calculator`, :func:`run_nscf` and :func:`read_log`. This module needs a QE build to run.

- `run_pw()`: Run pw.x on ``input_path`` in its directory; RuntimeError with the end of the log on failure.
- `read_log()`: Last image of a pw.x output log as ASE Atoms with a single-point calculator
- `run_nscf()`: Non-SCF diagonalization on the k-points of ``input_path`` from the saved SCF density.
- `update_geometry()`: The pw.x input ``text`` with CELL_PARAMETERS and ATOMIC_POSITIONS replaced by ``atoms`` (Å).
- class `PwCalculator`: ASE calculator that reruns pw.x on a template input with the current geometry.
- `calculator()`: ASE calculator running pw.x with ``input_path`` (rewritten with the current geometry per run).
- `release()`

#### `backend/engines/workflow/adapters/qe/surfaces.py`

> Surface energy, work function and adsorption energy with pw.x (compute nodes).
>
> ``qe_surface``
>     One facet (``surface_miller``): a slab of at least ``slab_thickness`` with ``slab_vacuum`` of vacuum
>     (pymatgen SlabGenerator; a symmetric, non-polar termination is preferred), positions relaxed. ::
>
>         γ = (E_slab − N·ε_bulk) / 2A
>
>     with ε_bulk the energy per atom of the oriented bulk cell at the same settings. Work function
>     Φ = V_vacuum − E_F from the planar-averaged electrostatic potential (pp.x) of the relaxed slab. With an
>     ``adsorbate``, adsorption energies at the top, bridge and hollow sites (pymatgen AdsorbateSiteFinder),
>     the lower half of the slab fixed::
>
>         E_ads = E(slab + adsorbate) − E(slab) − E(adsorbate reference)
>
>     references: half the diatomic molecule for H, N, O (and the halogens), the free molecule for molecular
>     adsorbates (OH, CO, H2O), computed in a box. Negative E_ads means binding. A one-sided adsorbate creates a
>     dipole; no dipole correction is applied, so use thick vacuum for polar adsorbates.

- `work_function()`: Φ from pp.x's electrostatic potential (``potential.cube``) averaged over the surface planes.
- `adsorbate_reference()`
- `adsorption()`
- `qe_surface()`

#### `backend/engines/workflow/adapters/qe/tools.py`

> Quantum ESPRESSO post-processing executables and pseudopotential files (compute nodes).
>
> pw.x runs through :mod:`.pw_runner`. Properties that need QE's other programs run them here:
>
> | program      | used for                                                           |
> |--------------|--------------------------------------------------------------------|
> | projwfc.x    | projected DOS (atoms, orbitals) and Löwdin charges                 |
> | pp.x         | electron density, electrostatic potential, ELF, spin density (cube) |
> | epsilon.x    | independent-particle dielectric function (optics)                  |
> | ph.x         | DFPT at Γ: Born charges, dielectric tensor, Raman tensors          |
> | dynmat.x     | IR and Raman intensities from the Γ dynamical matrix               |
>
> Where they are is a site decision, never guessed here: ``$QE_BIN_DIR`` (the ``bin`` directory of the QE build) or the job's ``PATH``. ``$QE_MPI_COMMAND`` (for example ``srun`` or
> ``mpirun -np 16``) is put in front of the parallel programs when set; otherwise they run serially. A missing
> program fails the stage with a message naming it (see docs/modeling program/qe-properties.md).

- `executable()`
- `run()`: Run ``name`` with ``<stem>.in`` (written from ``input_text``) in ``cwd``; returns ``<stem>.out``.
- `namelist()`: A Fortran namelist block: strings quoted, booleans as .true./.false.
- `upf_valence()`
- `upf_atomic_density()`: (r in bohr, 4πr²ρ_atom(r) in e/bohr) of a UPF file, or None when the file has no atomic density.
- `is_norm_conserving()`

#### `backend/engines/workflow/adapters/qe/transport.py`

> Electronic transport from the dense-mesh band energies (compute nodes; BoltzTraP2).
>
> ``qe_transport``
>     Reads the eigenvalues of the uniform non-SCF run (the DOS stage), interpolates the bands with BoltzTraP2
>     and solves the Boltzmann equation in the constant relaxation-time approximation (τ = ``transport_tau``):
>     electrical conductivity σ, Seebeck coefficient S, electronic thermal conductivity κₑ, power factor S²σ,
>     carrier concentration and mobility μ = σ/(n e), as functions of temperature at the intrinsic Fermi level
>     and of the chemical potential (doping) at 300 K.
>
>     BoltzTraP2 is an optional package installed in the worker environment by an administrator. Scattering by
>     phonons (electron-phonon coupling, EPW) is not computed: τ is a single constant chosen by the user, so σ,
>     κₑ and μ scale with it while S does not.

- `band_data()`: (atoms, fractional k-points, bands in eV (nbands x nk), Fermi level in eV, electrons, dosweight).
- `qe_transport()`

#### `backend/engines/workflow/adapters/qe/workflow.py`

> Build the Quantum ESPRESSO flow from planned stages (next.md C5).
>
> | stage         | job                                                                         |
> |---------------|-----------------------------------------------------------------------------|
> | relax         | ``qe_relax`` (positions and cell)                                           |
> | static        | ``qe_scf`` on the relaxed (or input) structure                              |
> | nscf_line     | ``qe_nscf_bands`` from the static stage's saved charge density              |
> | nscf_uniform  | ``qe_nscf_dos`` from the static stage's saved charge density                |
> | eos           | ``qe_eos``: fixed-volume relaxations and EOS fits (mechanics.py)            |
> | elastic       | ``qe_elastic``: strained cells, stress-strain fit (mechanics.py)            |
> | energetics    | ``qe_energetics``: isolated atoms and elemental references (energetics.py)  |
> | pdos          | ``qe_pdos``: projwfc.x on the dense-mesh non-SCF run (electronic.py)        |
> | charge        | ``qe_charge``: pp.x fields, density difference, Löwdin charges              |
> | magnetic      | ``qe_magnetic``: non-magnetic, ferromagnetic and AFM orderings              |
> | magnetic_anisotropy | ``qe_magnetic_anisotropy``: spin-orbit runs along four directions     |
> | phonons       | ``qe_phonons``: finite displacements, phonopy (phonons.py)                  |
> | qha           | ``qe_qha``: phonons at several volumes, quasi-harmonic approximation        |
> | thermal_conductivity | ``qe_thermal_conductivity``: phono3py, relaxation-time approximation |
> | optics        | ``qe_optics``: SCF, dense non-SCF and epsilon.x (optics.py)                 |
> | dfpt          | ``qe_dfpt``: ph.x and dynmat.x at Γ, infrared and Raman (dfpt.py)           |
> | defects       | ``qe_defects``: vacancies, interstitials, substitutions (defects.py)         |
> | migration     | ``qe_migration``: vacancy hops by climbing-image NEB (defects.py)           |
> | surface       | ``qe_surface``: surface energy, work function, adsorption (surfaces.py)     |
> | transport     | ``qe_transport``: BoltzTraP2 on the dense-mesh bands (transport.py)         |
>
> The non-SCF jobs take the SCF job's directory (``dir_name``) and Fermi level as inputs, so
> jobflow orders them after it and passes the values at run time. Property engines start from the
> relaxed structure (or the static one when they need its energy).

- `build_qe_flow()`

### `backend/engines/workflow/adapters/`

#### `backend/engines/workflow/adapters/registry.py`

> Code-level adapter registry.
>
> A catalog program is usable only if its ``workflow_implementation`` names an
> adapter registered here. That ties the database catalog to version-controlled
> code (webapp.md 5.2, 5.5).

- `get_adapter()`

#### `backend/engines/workflow/adapters/staged.py`

> Shared implementation for stage-based program adapters (webapp.md 6.2, 6.3).
>
> A program adapter describes its calculation *stages* (relax, static, non-SCF, phonon
> displacements, ...), how they depend on each other, which parameters influence each
> one, and what one job of each stage costs. Planning, checks and estimation are then
> the same for every program:
>
> * ``required_stages`` collects the stages of all requested properties, adds the
>   relaxation when a property needs it, and keeps each shared stage once.
> * ``estimate`` sizes each stage (nodes, walltime) from its core-hours and computes
>   the runtime along the longest dependency path, with parallel jobs in waves.
> * ``check_request`` applies the site limit and the walltime limit; adapters add
>   program-specific warnings in ``extra_checks``.
>
> Each program implements ``stage_cost`` (core-hours per job and number of jobs) from
> its own ``estimation_model`` in the catalog, so administrators can calibrate it.

- `kpoint_count()`: VASP KSPACING rule: N_i = max(1, ceil(|b_i| / KSPACING)).
- `kpoints_from_density()`: Grid from a linear density in k-points per Å⁻¹ (ASE / FHI-aims ``k_grid`` density, |b_i| including 2π):
- `kpoints_from_reciprocal_density()`: pymatgen ``reciprocal_density`` (k-points per Å⁻³ of reciprocal volume): N ≈ density·(2π)³/V.
- `phonon_supercell()`
- `displacements_per_site()`: Symmetry-reduced displacement directions (rough): cubic 1, tetragonal..hexagonal 2, lower 3.
- `phonon_jobs()`
- `elastic_deformations()`: Strained structures after symmetry reduction (rough; atomate2 starts from 24 = 6 strains x 4 sizes).
- class `StagedAdapter`: Generic planning, checks and estimation; subclasses define stages and costs.
  - `stage_cost()`: (core-hours per job, number of jobs) for one stage.
  - `extra_checks()`: Program-specific checks (append to ``errors`` / ``warnings``).
  - `required_stages()`: Stage key -> requesting properties. Shared stages appear once (webapp.md 6.2).
  - `result_sources()`: Result kinds per stage of this program (only stages the program has).
  - `stage_for_job_name()`: Stage of a job created at runtime (unknown uuid), from its name.
  - `scaled_cost()`: base(stage) x (atoms/ref)^size_exp x basis_ratio^basis_exp x (k-points/ref) x spin x method factor.
  - `estimate()`: Per-stage resources: measured jobs when there are any (estimation.predict), else the catalog's
- `assign_eos_jobs()`: EOS volume calculations are compute jobs; strain generation and the fit are light helpers.
- `iter_jobs()`: All jobs of a (nested) flow.

### `backend/engines/workflow/adapters/vasp/`

#### `backend/engines/workflow/adapters/vasp/__init__.py`

Package marker.

#### `backend/engines/workflow/adapters/vasp/adapter.py`

> VASP adapter: stages, request checks and resource estimation.
>
> The estimate is a transparent heuristic, not a benchmark. Each stage's
> core-hours are calculated as::
>
>     base(stage) x (atoms / ref_atoms)^size_exponent x (ENCUT / ref_ENCUT)^encut_exponent
>       x (k-points / ref_k-points) x spin factor x method cost factor
>
> All coefficients live in the program's ``estimation_model`` (MongoDB), so
> administrators can calibrate them against real accounting data.
>
> The atomate2 stages are one calculation per job; the property engines (vasp/*.py) run all
> their VASP calculations in one job, so their cost is the cost of one SCF of their cell
> times ``calculations_per_stage``.

- class `VaspAdapter`

#### `backend/engines/workflow/adapters/vasp/basic.py`

> Formation energy, surfaces, quasi-harmonic thermodynamics and lattice thermal conductivity with VASP.
>
> The analyses are the shared ones of :mod:`property_kit` (the same as the Quantum ESPRESSO, FHI-aims and LAMMPS
> engines); this module only says how VASP runs a calculation (:func:`vasp_ops`):
>
> * free atoms and molecules sit in a periodic box ``reference_box`` Å wide (Γ point, no symmetry); atoms are
>   spin-polarized with their Hund's-rule moment fixed (``NUPDOWN``), O₂ is a triplet;
> * slabs with an asymmetric termination or an adsorbate use VASP's dipole correction along c (``LDIPOL``,
>   ``IDIPOL = 3``, centred on the slab); the work function is the vacuum level of the planar-averaged
>   electrostatic potential (``LVHAR``: ionic + Hartree, LOCPOT) minus the Fermi level, on both sides of the slab.
>
> ``vasp_energetics``            total, cohesive and formation energies against elemental reference phases.
> ``vasp_surface``               surface energy (relaxed and unrelaxed), work function and adsorption energies.
> ``vasp_qha``                   phonons (phonopy) at ``qha_points`` volumes and phonopy's quasi-harmonic G(T), V(T),
>                                α, B(T), Cp.
> ``vasp_thermal_conductivity``  κ(T) from the phonon Boltzmann equation (phono3py) with VASP forces.

- `read_planar_potential()`: Planar average (eV) of LOCPOT along lattice vector ``axis``.
- `slab_extent()`: (bottom, top, vacuum gap) of a slab along c in fractional units; top may exceed 1 (periodic image).
- `vacuum_levels()`: (upper, lower) vacuum levels: mean potential in the middle part of the vacuum above and below the slab,
- `dipole_tags()`
- `hund_moment()`
- `vasp_ops()`
- `vasp_energetics()`
- `vasp_surface()`
- `vasp_qha()`
- `vasp_thermal_conductivity()`

#### `backend/engines/workflow/adapters/vasp/catalog.py`

> Default VASP catalog: program, properties, methods, profiles, parameter schema, estimation model.
>
> Seed data only. ``manage.py seed_catalog`` loads it into MongoDB, and from then on
> administrators manage it (Phase 6). These parameters are VASP-specific and are
> never applied to another program (webapp.md 4.3 step 5).
>
> Every property starts as ``validation_status = "testing"``. It becomes
> ``"validated"`` only after its atomate2 workflow has run end to end on the cluster
> (Phase 3). Until then it is hidden from users in production (webapp.md 5.3).
>
> The stage costs below are uncalibrated starting points. Tune them from real
> ``sacct`` accounting data (webapp.md 5.7).
>
> Relaxation, static, band structure, DOS, phonons, elastic constants, the equation of
> state, the dielectric tensor and optics are atomate2 stages; every other property is a
> property engine in this package (docs/modeling program/vasp-properties.md).

#### `backend/engines/workflow/adapters/vasp/correlated.py`

> Magnetism, DFT+U, G₀W₀ and the Bethe-Salpeter equation with VASP (compute nodes).
>
> ``vasp_magnetic``
>     Collinear configurations at fixed geometry (orderings shared with the other engines): non-magnetic,
>     ferromagnetic and antiferromagnetic (alternating planes along a, b, c; checkerboard), started from
>     ``MAGMOM``; site moments from OUTCAR (LORBIT = 11 spheres); energies per magnetic atom relative to FM, the
>     ground state and J₁ by energy mapping (:mod:`analysis.magnetism`).
> ``vasp_magnetic_anisotropy``
>     Magnetic force theorem: a collinear ferromagnetic SCF, then non-self-consistent spin-orbit runs from its
>     density (``ICHARG = 11``, ``LSORBIT``, ``vasp_ncl``) with the moments along [001], [100], [110] and [111]
>     (``SAXIS``); the MAE is the spread of their energies.
> ``vasp_hubbard``
>     Two spin-polarized ground states: plain DFT and Dudarev's DFT+U (``LDAUTYPE = 2``, U_eff = U − J on the d or
>     f shell, ``LMAXMIX``); band gaps and moments.
> ``vasp_gw``
>     One-shot G₀W₀ in three steps sharing WAVECAR: SCF, exact diagonalization with many empty bands and the
>     long-wavelength derivatives (``ALGO = Exact``, ``LOPTICS``), then ``ALGO = EVGW0`` with one iteration
>     (``NELMGW = 1``). Quasiparticle energies on the SCF mesh from OUTCAR's QP table.
> ``vasp_bse``
>     The same three steps (keeping W), then the Bethe-Salpeter equation (``ALGO = BSE``, Tamm-Dancoff) with
>     ``bse_nbands_occupied`` valence and ``bse_nbands_empty`` conduction bands: excitonic ε(ω), first peak and the
>     exciton binding against the independent-particle spectrum shifted by the GW gap correction.

- `lmaxmix()`
- `vasp_magnetic()`
- `cartesian_direction()`
- `vasp_magnetic_anisotropy()`
- `hubbard_tags()`
- `vasp_hubbard()`
- `read_qp_table()`: Rows {kpoint, band, e_ks, e_qp, z, occupation} of the last quasiparticle table in OUTCAR.
- `qp_summary()`: Kohn-Sham and quasiparticle gaps, band-edge shifts and the smallest direct gaps (eV).
- `gw_steps()`: Run SCF → exact diagonalization → G₀W₀; returns (optics dir, GW dir, SCF result, NBANDS).
- `vasp_gw()`
- `read_dielectric()`: (ω eV, complex ε averaged over xx, yy, zz) of the frequency-dependent dielectric function in vasprun.
- `bse_document()`
- `vasp_bse()`

#### `backend/engines/workflow/adapters/vasp/defects.py`

> Point defects and migration barriers with VASP (compute nodes).
>
> The analysis is shared by all defect engines (:func:`analysis.defects.defect_study`,
> :func:`analysis.defects.vacancy_migration`):
> vacancies, self-interstitials, dopant substitutions/interstitials and dopant-vacancy complexes in a supercell at
> least ``defect_min_length`` wide, relaxed at fixed lattice, spin-polarized; for insulators the charge states
> −``defect_charges`` … +``defect_charges`` (``NELECT`` with VASP's compensating background), point-charge image
> correction with ε = ``defect_dielectric``, alignment of the electrostatic potential, transition and optical levels,
> Kohn-Sham levels, density differences and complex binding energies; climbing-image NEB for vacancy hops.
>
> VASP specifics: k-points from the request's KSPACING (the mesh shrinks with the supercell); band edges from the
> host's eigenvalues; the electrostatic potential (``LVHAR``: ionic + Hartree, LOCPOT) and the density (CHGCAR) are on
> the same FFT grid for the host and every defect cell (same lattice and cutoff).

- `read_volumetric()`: LOCPOT (eV) or CHGCAR (e/Å³) of a finished run on its FFT grid; None when missing.
- `vasp_backend()`
- `vasp_defects()`
- `vasp_migration()`

#### `backend/engines/workflow/adapters/vasp/dynamics.py`

> Born-Oppenheimer molecular dynamics with VASP (compute nodes).
>
> ``vasp_md``
>     A supercell at least ``md_min_length`` wide, ``md_steps`` steps of ``md_timestep`` fs (``IBRION = 0``) with
>     Maxwell-Boltzmann velocities at ``md_temperature`` (``TEBEG``), no symmetry:
>
>     * NVT: Nosé-Hoover thermostat (``MDALGO = 2``, ``SMASS = 0``: a period of about 40 steps);
>     * NPT: Parrinello-Rahman barostat with a Langevin thermostat (``MDALGO = 3``, ``ISIF = 3``, friction
>       10 ps⁻¹ on atoms and lattice, ``PSTRESS`` = ``md_pressure``); the plane-wave basis is set up for the
>       starting cell, so ENCUT is raised by 30 % against Pulay stress;
>     * NVE: no thermostat (``MDALGO = 1`` with ``ANDERSEN_PROB = 0``).
>
>     Every step's free energy, kinetic energy, conserved quantity, positions and cell are read from vasprun.xml;
>     the analysis (averages, drift, g(r), coordination, MSD and diffusion coefficients) is
>     :func:`analysis.dynamics.md_document`.

- `md_tags()`
- `read_md()`: (symbols, positions frames x atoms x 3 Å, cells frames x 3 x 3, energies for :func:`md_document`).
- `vasp_md()`

#### `backend/engines/workflow/adapters/vasp/electronic.py`

> Electronic properties with VASP (compute nodes).
>
> ``vasp_pdos``
>     One SCF on the denser ``dos_kspacing`` mesh with site- and lm-projections (``LORBIT = 11``, ``NEDOS = 3001``):
>     pymatgen's CompleteDos (total, element- and orbital-projected DOS) and, when the ``bader`` program is
>     installed, Bader charges from the all-electron density (``LAECHG``).
> ``vasp_charge``
>     Real-space fields on VASP's FFT grid: electron density and spin density (CHGCAR), electrostatic potential
>     (``LVHAR``: ionic + Hartree, LOCPOT) and the electron localization function (``LELF``, ELFCAR), with planar
>     averages and cube files; Bader charges (if installed) and the site moments.
> ``vasp_transport``
>     One non-spin-polarized SCF on the dense mesh; the eigenvalues on the irreducible k-points go through
>     BoltzTraP2 and the constant relaxation-time Boltzmann equation (:func:`analysis.transport.boltzmann`).
> ``vasp_soc_bands``
>     A scalar-relativistic SCF, then two non-self-consistent band paths from its density (``ICHARG = 11``): without
>     and with spin-orbit coupling (``LSORBIT``, ``vasp_ncl``, twice the bands), so both gaps share the density.

- `bader_rows()`: Bader charges (pymatgen's BaderAnalysis on CHGCAR with AECCAR0 + AECCAR2 as reference); None without the
- `read_complete_dos()`: pymatgen CompleteDos (as a dict) of a run with LORBIT = 11.
- `vasp_pdos()`
- `read_fields()`: Arrays in platform units: density and spin density (e/Å³), potential (eV) and ELF.
- `vasp_charge()`
- `read_eigenvalues()`: (irreducible fractional k-points nk x 3, energies eV nbands x nk of spin up, NELECT, Fermi level).
- `vasp_transport()`
- `read_bands()`: (pymatgen BandStructureSymmLine dict, gap) of a line-mode run, energies on the SCF Fermi level.
- `vasp_soc_bands()`

#### `backend/engines/workflow/adapters/vasp/engine.py`

> VASP building blocks for the property engines (runs on the compute nodes).
>
> Every VASP property engine (formation energy, projected DOS, defects, molecular dynamics, GW, ...) is a sequence of
> VASP runs. This module is the one place that turns a pymatgen ``Structure`` (or ``Molecule``: placed in a box,
> Γ point only) plus the request's settings into INCAR, POSCAR, KPOINTS and POTCAR, runs VASP and reads
> ``vasprun.xml`` and ``OUTCAR``:
>
> * :func:`make_input`    a :class:`VaspInput`: the request's INCAR settings (``inputs.base_incar``: ENCUT, EDIFF,
>                         smearing, spin and the method's functional tags) plus run options (relaxation, charge,
>                         moments, spin-orbit coupling, k-points, outputs). Only tags set here reach INCAR; users
>                         cannot add any. POTCARs are atomate2's choices (``_BASE_VASP_SET``, PBE_54) from the
>                         administrator's ``PMG_VASP_PSP_DIR``, exactly those of the atomate2 stages.
> * :data:`RUNNER`        runs atomate2's ``VASP_CMD`` (``VASP_NCL_CMD`` for spin-orbit runs) in a sub-directory per
>                         calculation (:class:`VaspRunner`); tests swap in a stand-in, as for the other engines.
> * :func:`ground_state`  energy, forces, stress, band edges, Fermi level, moments and charges of one run.
> * :func:`relax`         VASP's conjugate-gradient relaxation (IBRION = 2; ISIF = 3 for the cell).
>
> Units: energies in eV, lengths in Å, forces in eV/Å and stress in eV/Å³ with the physical sign (positive =
> tensile; VASP prints the opposite sign in kBar), like the other engines, so the shared analyses work unchanged.

- `vasp_settings()`: The stage-independent settings every VASP engine job receives (JSON-serializable).
- `hybrid()`
- `meta_gga()`
- `periodic()`
- `boxed()`: A molecule centred in a slightly orthorhombic box (no spurious symmetry), ``size`` Å wide.
- `species_groups()`: POSCAR species in order of appearance (consecutive runs; a species may repeat), POTCAR follows them.
- `potcar_symbols()`
- `default_moments()`: atomate2's default MAGMOM per element (5 μB on Fe, Mn, Ni, ...; 0.6 otherwise).
- `line_kpoints()`: Explicit KPOINTS along the high-symmetry path (pymatgen HighSymmKpath, ``density`` points per Å⁻¹).
- class `VaspInput`: INCAR tags, structure, k-points and options of one VASP run.
- `species_counts()`
- `make_potcar()`
- `make_input()`: VASP input for ``structure``.
- `command()`: Shell command that runs VASP (atomate2's VASP_CMD, or VASP_NCL_CMD for spin-orbit runs).
- `finished()`
- class `VaspRunner`: Runs VASP in a sub-directory of the job directory (one per calculation).
- `vasprun()`
- `outcar()`
- `physical_stress()`: VASP stress (kBar, positive = compressive) as the physical stress in eV/Å³ (positive = tensile).
- `step_energy()`
- `moments_from_outcar()`: {total_mu_b, absolute_mu_b, site_moments_mu_b} from OUTCAR's site magnetization (LORBIT).
- `read_result()`: Energy, forces, stress, band edges, moments of a finished run (last ionic step).
- `read_relaxation()`: (final structure, final result, history [{energy, forces}]) of a relaxation.
- `ground_state()`: Energy, forces, stress, edges and moments of one structure (``make_input`` options).
- `relax()`: Relax positions (and the cell when ``cell``) with VASP's conjugate gradients.
- `base_document()`
- `is_insulator()`
- `occupied_bands()`
- `read_berry()`: (electronic, ionic) dipole moments in e·Å from OUTCAR of an LCALCPOL run.

#### `backend/engines/workflow/adapters/vasp/inputs.py`

> Translate validated platform parameters into VASP INCAR settings for atomate2 input sets.
>
> Only keys declared here ever reach INCAR. Users cannot inject arbitrary tags
> (webapp.md 4.3 step 6). Method settings come from the catalog (for example
> GGA=PS, METAGGA=R2SCAN, LHFCALC), which only administrators can edit.

- `base_incar()`
- `relax_incar()`
- `nscf_incar()`: Non-SCF runs use explicit KPOINTS (line path or uniform mesh), so KSPACING must not be set.
- `reciprocal_density()`: Uniform-mesh density (k-points per Å⁻³) equivalent to a KSPACING value: 1 / kspacing³.

#### `backend/engines/workflow/adapters/vasp/response.py`

> Infrared and Raman spectra, dielectric tensors and Berry-phase polarization with VASP (compute nodes).
>
> ``vasp_dfpt`` (the raman_ir property; primitive cell, insulators, LDA/GGA functionals):
>
> * one density-functional perturbation run (``IBRION = 8``, ``LEPSILON``): the Γ-point force constants (the
>   mass-weighted Hessian of vasprun.xml), the Born effective charges and ε∞ (OUTCAR), and VASP's ionic
>   dielectric tensor;
> * Γ frequencies and eigenvectors from the force constants (acoustic sum rule imposed), mode effective charges
>   and infrared intensities (:mod:`analysis.dielectric`), ε₀ = ε∞ + ε_ion;
> * Raman activities (``dfpt_raman``): ε∞ from ``LEPSILON`` in cells displaced by ±``phonon_displacement`` Å along
>   every optical mode; Raman tensor α = Ω/4π ∂ε∞/∂Q, activity 45ā² + 7γ², depolarization ratio 3γ²/(45ā² + 4γ²)
>   (the finite-difference scheme of Porezag and Pederson, as in vasp_raman.py).
>
> ``vasp_polarization``: Berry-phase polarization (``LCALCPOL``) of the cell: electronic + ionic dipole, the branch
> nearest to zero and the polarization quantum.

- `read_dfpt()`: {hessian (3n x 3n, eV/Å²/amu, VASP's sign), eps_inf, eps_ion, born (n x 3 x 3)} of an IBRION = 8 run.
- `read_epsilon()`: ε∞ (3x3) of a static LEPSILON run.
- `raman_tensor_activity()`: (activity 45ā² + 7γ², depolarization ratio) of a Raman tensor.
- `raman_activities()`: {mode index: (activity Å⁴/amu, depolarization)} from ε∞ of cells displaced along every optical mode.
- `vasp_dfpt()`
- `vasp_polarization()`

#### `backend/engines/workflow/adapters/vasp/workflow.py`

> Build atomate2 VASP flows from planned stages (verified against atomate2 0.1.7).
>
> Stage to atomate2 maker:
>
> | stage               | atomate2                                                        |
> |---------------------|-----------------------------------------------------------------|
> | relax               | ``RelaxMaker`` (ISIF=3 full relaxation)                         |
> | static              | ``StaticMaker`` on the relaxed structure (``prev_dir`` = relax) |
> | nscf_line           | ``NonSCFMaker(mode="line")`` from the static run                |
> | nscf_uniform        | ``NonSCFMaker(mode="uniform")`` from the static run             |
> | phonon_displacement | ``PhononMaker`` displacements (relax supplied by our stage)     |
> | phonon_analysis     | ``PhononMaker``'s ``generate_frequencies_eigenvectors`` job     |
> | nscf_optics         | ``NonSCFMaker`` with ``optics=True`` (LOPTICS) from the static  |
> | dielectric          | ``DielectricMaker`` (DFPT, LEPSILON) on the relaxed structure   |
> | elastic_deformation | ``ElasticMaker`` strained fixed-cell relaxations (runtime jobs) |
> | elastic_analysis    | ``ElasticMaker``'s ``fit_elastic_tensor`` job                   |
> | eos_deformation     | ``EosMaker`` fixed-cell relaxations at six volumes             |
> | eos_analysis        | ``EosMaker``'s post-processing (Birch-Murnaghan fits)          |
> | pdos                | ``vasp_pdos``: LORBIT = 11 projected DOS, Bader (electronic)    |
> | charge              | ``vasp_charge``: CHGCAR, LOCPOT, ELFCAR fields (electronic)     |
> | energetics          | ``vasp_energetics``: atoms, references, formation (basic)       |
> | surface             | ``vasp_surface``: surface energy, work function (basic)         |
> | qha                 | ``vasp_qha``: phonons at several volumes, phonopy QHA (basic)   |
> | thermal_conductivity| ``vasp_thermal_conductivity``: phono3py BTE (basic)             |
> | dfpt                | ``vasp_dfpt``: IBRION = 8 modes, IR, Raman (response)           |
> | md                  | ``vasp_md``: NVT/NPT/NVE MD, g(r), MSD, diffusion (dynamics)    |
> | magnetic            | ``vasp_magnetic``: NM/FM/AFM orderings, J₁ (correlated)         |
> | magnetic_anisotropy | ``vasp_magnetic_anisotropy``: force-theorem MAE (correlated)    |
> | hubbard             | ``vasp_hubbard``: DFT+U against U = 0 (correlated)              |
> | defects             | ``vasp_defects``: charged point defects and levels (defects)    |
> | migration           | ``vasp_migration``: CI-NEB vacancy hops (defects)               |
> | transport           | ``vasp_transport``: dense-mesh eigenvalues, BoltzTraP2          |
> | soc_bands           | ``vasp_soc_bands``: bands with and without SOC (electronic)     |
> | polarization        | ``vasp_polarization``: LCALCPOL Berry phase (response)          |
> | gw                  | ``vasp_gw``: SCF, exact diagonalization, EVGW0 (correlated)     |
> | bse                 | ``vasp_bse``: G₀W₀ then ALGO = BSE (correlated)                 |
>
> Shared stages are built once: band structure, DOS and optics start from the same
> static job; phonons, elastic, EOS and dielectric start from the same relaxation
> (atomate2's own initial relaxations are disabled).
> …

- `build_vasp_flow()`
- `stage_for_job_name()`: Jobs created at runtime (phonon/elastic displacements) have unknown uuids; map them by name.

### `backend/engines/workflow/custom/`

#### `backend/engines/workflow/custom/__init__.py`

> User-defined (manual) workflows: hand-edited inputs wired into a DAG (next.md D). No Django imports.

#### `backend/engines/workflow/custom/adapter.py`

> Engine adapter for custom-workflow calculations (next.md D). No Django imports.
>
> Custom runs are stored as ordinary calculations (``workflow.implementation = "custom"``) so
> status sync, cancel, retry, files and readable errors work unchanged. This adapter answers the
> two questions the rest of the platform asks an adapter after submission: which job belongs to
> which stage, and which results each stage has (a summary of every step). Planning and flow
> building go through :mod:`backend.engines.workflow.custom.builder` instead of
> ``build_workflow``, because the definition is not a catalog request.

- class `CustomWorkflowAdapter`

#### `backend/engines/workflow/custom/builder.py`

> Plan and jobflow Flow for a custom workflow (next.md D). No Django imports.
>
> Each step becomes one job of :func:`run_custom_step`. A step's structure comes from the step
> it ``uses`` for "structure", or from the calculation's material. Charge densities,
> wavefunctions and result files ("files", keyed ``files:<step>``) are passed as the producing
> job's directory. The plan reuses the engine's DAG
> layout and fingerprints, with the user's resources as the estimate.

- `build_plan()`
- `run_custom_step()`: Run one hand-edited step in the job's directory (on the compute node).
- `build_custom_workflow()`

#### `backend/engines/workflow/custom/runners.py`

> Raw-input runners: run one hand-edited step of a custom workflow (next.md D). No Django imports.
>
> A runner knows, for one program:
>
> * the **files** a step edits and a starting template for them,
> * the **placeholders** it fills in on the compute node (the structure handed down from the
>   previous step, pseudopotentials, ...),
> * which **outputs** it produces and can consume (structure, charge density, wavefunction),
> * the file names it **reserves** (files it generates or parses),
> * how to **run** the step and turn its result into a task document the platform's result
>   normalizers read.
>
> Every step may add further input files of its own (``MAX_FILES`` per step), written to the job
> directory next to the program's files, and may take the **result files** of earlier steps
> (:func:`copy_result_files`). Hand-edited inputs are executed as given: beyond the checks here,
> validation is limited. The generic runner runs a user's own ``run.sh``; see
> :class:`GenericScriptRunner` for who may use it.

- class `StepInputError`
- `reserved_names()`: File names a step of ``runner`` cannot use for its input files.
- `copy_result_files()`: Copy the job directories of the steps used for their "files" (``upstream["files:<step>"]``) into
- class `QeRawRunner`: pw.x input written by hand, run with pw.x as a subprocess (see adapters/qe/pw_runner).
  - `structure_values()`: NAT, NTYP and the three structure cards of pw.in. Without ``pseudos`` each species' pseudopotential
  - `import_structure()`: Write ``structure`` into pw.in: species, cell, atomic positions, nat, ntyp and ibrav = 0. Replaces the
  - `written_species()`: Element of each atom of a written-out ATOMIC_POSITIONS card; None while it is a placeholder.
- class `VaspRawRunner`: INCAR/KPOINTS (and optionally POSCAR) written by hand; POTCAR generated; run through atomate2.
  - `import_structure()`: Write ``structure`` as the step's POSCAR (species, lattice, positions), replacing the placeholder or a
  - `written_species()`: Element of each atom of a written-out POSCAR (VASP 5 format, species line present); None while it is
- class `GenericScriptRunner`: Any program installed on the cluster: ``run.sh`` (run with bash in the job directory) plus input files
- `get_runner()`

#### `backend/engines/workflow/custom/validate.py`

> Validation of a custom workflow definition (next.md D). No Django imports.
>
> step::
>
>     {"key": "scf", "label": "SCF", "program_id": "qe", "method_id": "pbe" | None,
>      "files": {"pw.in": "...", "<any name>": "..."},   # the program's files plus further input files
>      "uses": [{"step": "relax", "output": "structure" | "charge_density" | "wavefunction" | "files"}],
>      "resources": {"nodes": 1, "walltime_hours": 2.0}}
>
> A step has the program's own files (``runner.files``, required) and up to ``MAX_FILES`` in all; the
> other files are named by the user. "files" in ``uses`` copies every result file of that step into this
> step's job directory before it runs (any program to any program, see runners.copy_result_files).

- `validate_steps()`: Human-readable problems; empty when the workflow can run. ``allowed_programs`` limits the programs
- `dependencies()`

### `backend/engines/workflow/`

#### `backend/engines/workflow/dag.py`

> Workflow DAG utilities (webapp.md 6.2): ordering, cycle detection, and layout for drawing.

- class `CycleError`
- `topological_order()`: Kahn's algorithm. ``nodes`` maps node -> dependencies. Insertion order breaks ties.
- `layers()`: Depth of each node (longest dependency chain), used as its column when drawing.
- `layout()`: (x, y) positions: x = layer, y spread evenly within a layer.

#### `backend/engines/workflow/error_messages.py`

> Readable explanations of failures (next.md C2). No Django imports.
>
> ``status.classify_failure`` decides the :class:`ScientificOutcome`; this module turns that
> outcome (plus the raw error text) into something a user can act on: a short title, a hint,
> and the raw log for whoever wants the details. More specific patterns refine the generic
> message for an outcome (SCF vs. ionic convergence, a missing POTCAR vs. a missing program,
> a failed SLURM node, ...).

- class `Explanation`
- `explain_failure()`: Readable explanation of a failed calculation's errors.
- `readable_error()`: The readable error for a calculation record, or None when nothing failed.

#### `backend/engines/workflow/estimation.py`

> Resource estimation from measured jobs (no Django; numpy only).
>
> The platform does not estimate resources from theory. Every finished job records what it
> actually used (``usage_probe`` → ``resource_usage`` collection, see
> backend/apps/calculations/resource_usage.py). For a new request each stage's
> core-hours and peak memory are predicted from those records:
>
>     log(y) = b0 + b1·log(atoms) + b2·log(k-points) + b3·log(cutoff) + b4·spin + b5·log(calculations)
>
> ``y`` is core-hours per job (wall time × allocated cores) or peak memory per job (MB). One model is
> fitted per (program, stage). The method, if it has enough records, gets a model of its own. The fit is
> ridge-regularised towards typical scaling exponents (``PRIOR``). With one or two records it is
> therefore those exponents anchored at the measurements. With many records the data decide. The spread
> of the residuals gives an upper estimate that the Slurm time limit uses.
>
> Features come only from the request: the cell (atoms, reciprocal lattice, volume), the program's
> k-point and cutoff parameters (one rule per parameter name), spin polarization and the number of
> calculations a stage runs (EOS points, displacements). See :func:`stage_features`.
>
> Until a stage has a measurement, the program catalog's default numbers are used (``basis =
> "default"``) and the estimate says so. The adapters call :func:`predict`, and the web backend
> installs the database-backed predictor with :func:`set_predictor` at start-up.

- class `Prediction`
- `set_predictor()`: Install the database-backed predictor (backend start-up); None removes it (tests).
- `predict()`
- `stage_features()`: Measurable description of one stage of a request (stored with the job's usage record).
- `feature_vector()`
- class `LogLinearModel`
- `fit()`: Ridge fit of log(value) on the features, pulled towards PRIOR[target]; None without data.
- `model_error()`: Leave-one-out median absolute relative error of :func:`fit` (for the admin page).

#### `backend/engines/workflow/parameters.py`

> Schema-driven parameter validation (webapp.md 4.3 step 6).
>
> Every parameter a user may set is declared in the program's parameter schema.
> Anything undeclared is rejected, so users can never pass arbitrary program input
> (for example raw INCAR tags) or code.
>
> A parameter spec is a plain dict, so it can be stored in MongoDB::
>
>     {
>       "key": "encut", "label": "Plane-wave cutoff", "program_key": "ENCUT",
>       "description": "...", "type": "float" | "int" | "bool" | "choice",
>       "unit": "eV", "min": 300, "max": 1000,           # numeric types
>       "choices": [{"value": 0, "label": "Gaussian"}],  # choice type
>       "default": 520, "recommended": 520,
>       "applies_to": ["*"] | ["band_structure", ...],   # property ids
>       "advanced": false
>     }

- class `ParameterError`
- class `ParameterResult`
- `applies()`
- `schema_for()`: Parameters relevant to the selected properties, in declaration order.
- `resolve_defaults()`: Default value per parameter: the profile's value, else the schema default.
- `validate_parameters()`: Merge user overrides onto defaults and validate every value against the schema.
- `validate_schema()`: Sanity-check a parameter schema (used for seeded/admin-edited catalog data).

#### `backend/engines/workflow/planner.py`

> Central workflow planner (webapp.md 6.1 steps 7-11, 6.2, 6.4).
>
> The planner turns a validated request into a DAG of stages:
> * Each stage appears once, even when several properties need it (shared prerequisite).
> * Each stage gets a fingerprint covering the exact structure, program and
>   workflow version, method, every parameter that affects that stage, and the
>   fingerprints of its upstream stages. Two stages are interchangeable only when
>   their fingerprints are equal, never merely because the formula matches.
>
> Reuse is reported as *candidates* (a completed stage with an identical
> fingerprint). Execution does not skip stages yet; wiring reuse into atomate2
> inputs is a later step.

- class `PlanStage`
- class `WorkflowPlan`
- `build_plan()`

### `backend/engines/workflow/results/`

#### `backend/engines/workflow/results/__init__.py`

Package marker.

#### `backend/engines/workflow/results/electronic.py`

> Band-structure analysis (any program): band edges, gaps, effective masses and band dispersion.
>
> * **Band edges**: valence-band maximum (VBM) and conduction-band minimum (CBM) with their k-points; the
>   fundamental gap, whether it is direct, and the smallest direct gap with its k-point (the lowest optical
>   transition in the independent-particle picture).
> * **Effective masses**: parabolic fit E(k) = E₀ + ħ²k²/(2m*) to the band at each band edge, separately along
>   every path segment leaving the extremum, using points within ``FIT_WINDOW`` Å⁻¹ (at least three points).
>   m*/mₑ = (ħ²/2mₑ) / a with ħ²/2mₑ = 3.80998 eV·Å². Holes are reported with a positive mass.
> * **Dispersion**: width (max − min) of the top valence and the bottom conduction band along the path.
>
> Masses from a band path are directional and only as good as the path's sampling near the extremum: use a dense
> path (band path density) for quantitative values.

- `band_analysis()`

#### `backend/engines/workflow/results/geometry.py`

> Crystal geometry of a structure: lattice, atomic positions, bond lengths, bond angles and coordination.
>
> Program independent (pymatgen only), used for the "structure analysis" result of every relaxation and
> static calculation. Bonds are the nearest-neighbour shell of each site: neighbours closer than
> ``BOND_TOLERANCE`` x the site's shortest distance. Only symmetry-inequivalent sites are analysed, so
> large cells stay cheap; positions are listed for at most ``MAX_SITES`` atoms.

- `analyze()`

#### `backend/engines/workflow/results/normalize.py`

> Normalize atomate2 job outputs into program-independent, plot-ready results (webapp.md 4.4, 4.5, 6.3).
>
> Inputs are job outputs as stored by jobflow (JSON-like dicts, with pymatgen objects
> in their ``as_dict`` form). The same functions serve every program, because
> atomate2's task documents share their layout:
>
> * ``output`` holds energy, structure, band gap, forces and stress;
> * band structures and DOS are in ``<program>_objects`` (``vasp_objects``,
>   ``cp2k_objects``, ``aims_objects``, ``abinit_objects``) as pymatgen objects;
> * phonons, elastic tensors and EOS fits come from atomate2's common analysis jobs
>   (``PhononBSDOSDoc``, ``ElasticDocument``, the EOS post-processing dict).
>
> Every function returns plain JSON (lists, floats, strings) and keeps the payload
> bounded (energy windows, point caps), because results are cached in MongoDB.

- class `NormalizationError`: The output does not contain the data a result kind needs.
- `as_dict()`: Plain JSON form of pydantic models / MSONable objects, recursively.
- `find_object()`: An entry of ``<program>_objects`` (vasp_objects, cp2k_objects, ...) under any of ``names``.
- `lattice_summary()`
- `task_summary()`: Energy, structure, band gap, Fermi level, forces/stress of a single-point or relaxation task.
- `convergence()`: Energy and maximum force per ionic step of a relaxation (all program layouts).
- `band_structure()`: Band structure along the high-symmetry path, energies relative to the Fermi level.
- `dos()`: Total, element-projected and orbital-projected DOS around the Fermi level.
- `phonons()`: Phonon dispersion, phonon DOS and harmonic thermodynamics from atomate2's PhononBSDOSDoc.
- `elastic()`: Elastic tensor (Voigt, GPa) and derived moduli from atomate2's ElasticDocument.
- `eos()`: Energy-volume points and EOS fits (with sampled curves) from atomate2's EOS post-processing.
- `dielectric()`: Static dielectric tensors, Born effective charges and piezoelectric tensor (VASP or QE DFPT).
- `optics()`: Frequency-dependent dielectric function (VASP LOPTICS or QE epsilon.x), averaged over x, y, z, with
- `thermal()`: Quasi-harmonic G(T), V(T), thermal expansion, B(T) and Cp(T) (QE phonon engine).
- `thermal_conductivity()`: Lattice thermal conductivity κ(T) (phono3py).
- `vibrational_spectra()`: Γ-point modes with infrared intensities and Raman activities (QE ph.x + dynmat.x).
- `structure_analysis()`: Lattice, positions, bond lengths, bond angles and coordination of the task's final structure.
- `energetics()`: Total, cohesive and formation energies with their references (QE energetics engine).
- `band_analysis()`: VBM, CBM, direct/indirect gaps, effective masses and band widths (results/electronic.py).
- `charges()`: Löwdin populations and charge transfer per atom (QE projwfc.x).
- `charge_density()`: Planar averages and ranges of the real-space fields (density, difference, potential, ELF, spin).
- `magnetism()`: Magnetic orderings / anisotropy (QE magnetism engine), or the moments of a spin-polarized run.
- `normalize()`

### `backend/engines/workflow/`

#### `backend/engines/workflow/status.py`

> Map jobflow-remote states to application workflow status and scientific outcome (webapp.md 6.5).
>
> State names are those of jobflow-remote 1.0.1. Re-check this mapping whenever
> the installed jobflow-remote version changes.
>
> | jobflow-remote                                   | stage state |
> |--------------------------------------------------|-------------|
> | COMPLETED                                        | completed   |
> | FAILED, REMOTE_ERROR                             | failed      |
> | USER_STOPPED, STOPPED                            | stopped     |
> | CHECKED_OUT .. DOWNLOADED, BATCH_*               | running     |
> | WAITING, READY, PAUSED                           | queued      |
>
> A flow is ``completed`` only when jobflow-remote reports the flow COMPLETED,
> meaning outputs are parsed and stored, not merely that VASP finished.

- `job_stage_state()`
- `aggregate_stage_state()`: A stage is completed only when all of its jobs are; otherwise its 'worst' job decides.
- `classify_failure()`
- class `DerivedStatus`
- `derive_status()`: ``jobs_by_stage`` maps stage key -> job dicts with at least ``state`` and ``error``.

#### `backend/engines/workflow/structures.py`

> Structure parsing and validation (webapp.md 4.3 step 1). Uploaded files are untrusted.
>
> Accepts CIF and POSCAR/CONTCAR text. Checks file type, size, readability, lattice,
> species, ordering and interatomic distances. Produces a canonical pymatgen
> structure, a summary of facts, and a content hash. The hash identifies the exact
> structure: same lattice, species and positions (webapp.md 6.4 — never just the formula).

- class `StructureLimits`
- class `StructureError`: The upload is not an acceptable periodic structure. The message is user-facing.
- class `ParsedStructure`
- `detect_format()`
- `content_hash()`: Stable hash of lattice, species and fractional positions (rounded), independent of site order.
- `facts_and_summary()`
- `facts_to_dict()`
- `parse_structure()`

#### `backend/engines/workflow/usage_probe.py`

> Measured resources of one Slurm job, written by the job itself (the workers' ``post_run``).
>
>     python -m backend.engines.workflow.usage_probe        # in the job's run directory
>
> It writes ``mpp_usage.json`` next to the job's files:
>
> | key              | meaning                                                                       |
> |------------------|-------------------------------------------------------------------------------|
> | elapsed_s        | wall time since the job's ``pre_run`` (``MPP_JOB_START``)                      |
> | cpu_s            | CPU time of every process of the job on this node (cgroup ``cpu.stat``)        |
> | peak_memory_mb   | peak memory of the job on this node (cgroup ``memory.peak``, incl. page cache) |
> | nodes, ntasks, cpus_per_node, slurm_job_id, hostname                                              |
> | source           | ``cgroup2`` / ``cgroup1`` / ``none`` (wall time only)                           |
>
> Slurm's cgroup plugins put every process of a job, including ``srun`` steps, under one
> ``job_<id>`` directory per node. That directory is found from ``/proc/self/cgroup``. A
> multi-node job is measured on its first node; the backend scales CPU time by the node count
> (see backend/apps/calculations/resource_usage.py). No Slurm accounting (slurmdbd) is needed.
>
> Pure standard library: it must work in any worker environment and never fail the job.

- `job_cgroup()`: {"kind": "cgroup2"|"cgroup1", "memory": dir, "cpu": dir} of the job's cgroup, or None outside one.
- `cgroup_usage()`: CPU seconds and peak memory (MB) recorded by the job's cgroup.
- `measure()`
- `main()`

## Integrations

MongoDB client and indexes, jobflow-remote gateway, Slurm monitoring, external services.

### `backend/integrations/`

#### `backend/integrations/__init__.py`

> Integrations with externally managed systems. Framework-independent (no Django).
>
> * ``mongodb/``          client, logical collection names (``app_*``), index definitions
> * ``jobflow_remote/``   the gateway: submit flows, read job states and outputs, cancel, retry.
>                         The only module that talks to jobflow-remote.
> * ``slurm_monitoring/`` read-only squeue/sinfo/sacct/sreport: fixed argument lists,
>                         parsers, and a short MongoDB cache. Never sbatch or scancel.

### `backend/integrations/jobflow_remote/`

#### `backend/integrations/jobflow_remote/__init__.py`

> jobflow-remote integration: the only module that talks to the jobflow-remote queue.

#### `backend/integrations/jobflow_remote/gateway.py`

> Thin gateway around the jobflow-remote Python API (verified against jobflow-remote 1.0.1).
>
> * Submission writes to the jobflow-remote queue in MongoDB. The Runner on the head
>   node (infrastructure) submits the SLURM jobs.
> * Cancellation uses ``JobController.stop_jobs``. jobflow-remote cancels the
>   queued or running SLURM process itself through the worker's queue manager.
>   The application never calls scancel.
> * Everything else only reads the queue database.
>
> The backend depends on the :class:`WorkflowGateway` protocol. Tests replace it
> with an in-memory fake through :func:`override_gateway`.

- class `JobStatus`
- class `FlowStatus`
- class `SubmissionSpec`: Where and with which resources each job runs. Resources are dicts with keys
- class `WorkflowGateway`
- class `GatewayUnavailable`: jobflow-remote is not configured or its queue database cannot be reached.
- class `JobflowRemoteGateway`
  - `time_limit()`: The Slurm time limit (seconds) the job was queued with.
  - `set_time_limit()`: Give a FAILED job a new time limit before it is rerun (the other resources are kept).
  - `job_output()`: Output document of one job run, with large objects (band structures, DOS) loaded
  - `worker_roots()`: Work directories of the project's workers: the only places job files may be read from.
- `get_gateway()`
- `override_gateway()`: Install a fake gateway (tests only). Pass None to remove it.

### `backend/integrations/ldap/`

#### `backend/integrations/ldap/__init__.py`

> Account directory (LDAP) client used to create the users' Unix accounts. No Django imports.

#### `backend/integrations/ldap/directory.py`

> Create and lock the users' Unix accounts in the site's LDAP directory (OpenLDAP or 389 Directory Server).
>
> The eight compute nodes resolve users through their LDAP client (sssd or nslcd), so an account created here has
> the same name, UID and GID on every node. Each account is:
>
> * ``uid=<name>,<users_dn>``: objectClass inetOrgPerson + posixAccount + shadowAccount, with no password (people
>   sign in through the platform; SSH access, if any, is the administrators' decision);
> * ``cn=<name>,<groups_dn>``: the user-private posixGroup (gidNumber = the account's gidNumber);
> * a ``memberUid`` of the lab group (``cn=<lab_group>,<groups_dn>``), which the sudoers rule for BatchSpawner and
>   the lab's Slurm QOS are tied to.
>
> The bind identity is the one service account the administrators created. Its ACLs should allow writing only the
> users and groups subtrees (docs/project overview/lab-operations.md). Its password is never logged or returned.
>
> FreeIPA and Active Directory manage POSIX attributes through their own APIs. This module refuses to run against
> them, and they need a different backend.
>
> Numbers are **not** chosen here: the caller (backend/apps/labhub/hpc_accounts.py) reserves them atomically and
> asks :meth:`AccountDirectory.number_in_use` whether the directory already uses them.

- `is_valid_unix_name()`
- class `DirectoryError`: The directory refused or could not be reached. The message is safe to show to administrators.
- class `LdapSettings`
- class `PosixAccount`
- class `AccountDirectory`: Small, explicit LDAP client. ``connect`` may be injected (tests use ldap3's MOCK_SYNC strategy).
  - `name_in_use()`: True when a user or a group with this name exists anywhere under the two subtrees.
  - `number_in_use()`: True when ``number`` is any account's uidNumber or gidNumber, or any group's gidNumber.
  - `plan_create()`: The entries :meth:`create` would write (for dry runs and the audit log).
  - `set_locked()`: Lock (no login, no new jobs: the shell becomes nologin and the account expires) or unlock.

### `backend/integrations/materials_db/`

#### `backend/integrations/materials_db/__init__.py`

> HTTP client for the external materials database project (next.md C4). No Django imports.

#### `backend/integrations/materials_db/client.py`

> Client for the external materials database (next.md C4). No Django imports.
>
> The database is a separate project; this platform only talks to it over HTTP. The contract
> (docs/project overview/integration-contracts.md, "Materials database") is:
>
>     GET  {base}/api/v1/structures/{id}           -> 200 {id, formula, structure, source, updated_at} | 404
>     POST {base}/api/v1/structures/batch {ids}    -> 200 {results: [<same as above>], missing: [id, ...]}
>
> ``structure`` is a pymatgen ``Structure.as_dict()``. Authentication is an ``X-API-Key`` header.
>
> The backend depends on the :class:`MaterialsDb` protocol; tests install a fake through
> :func:`override_client`. Errors are split into "not found", "unavailable" (connection,
> timeout, 5xx, not configured: try later) and "bad response" (the other side broke the contract).

- class `MaterialsDbError`: The database answered, but not as the contract says.
- class `MaterialsDbUnavailable`: The database cannot be reached right now (or is not configured).
- class `MaterialNotFound`
- class `MaterialsDbSettings`
- class `DbStructure`
- class `MaterialsDb`
- `valid_id()`
- class `HttpMaterialsDb`
- `get_client()`
- `override_client()`: Install a fake client (tests only). Pass None to remove it.

### `backend/integrations/mongodb/`

#### `backend/integrations/mongodb/__init__.py`

> PyMongo access to the existing MongoDB deployment (webapp.md 2.2 and 7).

#### `backend/integrations/mongodb/client.py`

> Process-wide PyMongo client.
>
> The client is created lazily on first use, so it is never shared across a fork
> (for example, gunicorn pre-forking workers). Framework-independent: callers
> pass a :class:`MongoSettings` instance.

- class `MongoSettings`
- `get_client()`
- `get_app_database()`
- `get_app_collection()`: Return the application collection for a logical name, e.g. ``users`` -> ``app_users``.
- `override_client()`: Replace the client (tests only). Pass ``None`` to remove the override.

#### `backend/integrations/mongodb/collections.py`

> Logical names of application collections (webapp.md 7).
>
> The physical name is ``<prefix><logical name>``, for example ``app_users``.
> Never add atomate2/jobflow/jobflow-remote collections here: the application
> only references those records and never creates or indexes them.

#### `backend/integrations/mongodb/indexes.py`

> Idempotent index setup for application collections (webapp.md 7).
>
> Index setup is the only schema operation, because there are no ORM migrations.
> It only ever touches collections whose names start with the application prefix,
> and it never drops anything.

- class `DatabaseInspection`: What exists in the database before any index setup (webapp.md 7: inspect first).
- `inspect_database()`
- `ensure_indexes()`: Create the application indexes. Safe to run repeatedly; never drops anything.

### `backend/integrations/slurm_monitoring/`

#### `backend/integrations/slurm_monitoring/__init__.py`

> Read-only SLURM monitoring from the head node (webapp.md 2.5). Never changes scheduler state.

#### `backend/integrations/slurm_monitoring/commands.py`

> Allow-listed, read-only SLURM queries (webapp.md 2.5).
>
> * Only the templates below can run. User input is never interpolated except job
>   IDs and partition names, which are validated against strict patterns first.
> * Commands run with ``shell=False``, an absolute path, a minimal environment and a timeout.
> * There are no job-control commands here (no sbatch, scancel or scontrol update).

- class `SlurmUnavailable`: SLURM commands are missing, timed out, or failed. The message is safe to show.
- class `SlurmConfig`
- `sinfo_nodes()`
- `squeue_all()`
- `sacct_jobs()`
- `squeue_jobs()`: Every job the service account can see (administrators only).
- `slurm_version()`
- `sacct_probe()`: Cheap accounting query; fails when SLURM accounting storage is not available.
- `sreport_utilization()`: Cluster utilization in CPU-hours between two dates (YYYY-MM-DD, validated).

#### `backend/integrations/slurm_monitoring/parsers.py`

> Parsers for the fixed-format SLURM outputs requested in commands.py (pure functions).

- `parse_sinfo_nodes()`: ``%N|%P|%T|%C|%m|%e|%O`` -> one entry per node and partition.
- `summarize_nodes()`
- `parse_squeue()`: ``%T|%P|%r`` -> aggregated counts only (no users or job names: webapp.md 2.5 privacy).
- `duration_seconds()`: SLURM durations: ``[DD-][HH:]MM:SS[.mmm]``.
- `size_bytes()`
- `parse_sacct()`: Aggregate job steps per allocation: max MaxRSS over steps; CPU efficiency from the allocation line.
- `parse_squeue_jobs()`: ``%i|%u|%j|%T|%P|%D|%C|%m|%M|%l|%r|%V`` -> one row per job (administrators only).
- `parse_version()`: ``slurm 23.11.4`` -> ``23.11.4``.
- `parse_sreport_utilization()`: ``sreport --parsable2 cluster utilization`` (with its header lines) -> one row per cluster.

#### `backend/integrations/slurm_monitoring/service.py`

> Cached cluster monitoring (webapp.md 2.5).
>
> Results are cached in MongoDB with a short TTL, so many page views cause at most
> one SLURM query per TTL. The cache is filled only on demand; there is no
> background sampler. Failures degrade to ``{"available": False, "reason": ...}``.

- class `ClusterMonitor`
  - `summary()`: Aggregated view for every user: node states, CPUs, memory per partition, queue counts.
  - `node_details()`: Administrators only: per-node rows.
  - `health()`: Monitoring integration health: SLURM version, accounting, last error and cache age.

## Frontend

The Dash web application: pages, callbacks, components, API client.

### `frontend/`

#### `frontend/__init__.py`

> Dash frontend (webapp.md 3.1). Talks only to the Django REST API, never to MongoDB.
>
> * ``app.py``         app factory: Flask server, security headers, page registration
> * ``pages/``         one layout per URL (static structure, ids)
> * ``callbacks/``     behaviour: each callback calls the API and renders components
> * ``components/``    reusable rendering functions (tables, plots, structure viewer)
> * ``api_client/``    the HTTP client for the REST API (JWT refresh included)
> * ``session.py``     JWT pair kept server-side in the signed session cookie
> * ``layouts/``       navbar and page shell; ``assets/`` CSS

### `frontend/api_client/`

#### `frontend/api_client/__init__.py`

Package marker.

#### `frontend/api_client/client.py`

> HTTP client for the Django REST API (the frontend's only data source).
>
> Authenticated clients carry a JWT access token and the refresh token. When the
> access token is about to expire, or the API answers 401, the client refreshes
> once, reports the new pair through ``on_tokens`` (so the browser session is
> updated), and retries the request.

- class `ApiError`
- class `AuthExpired`: The session expired or was revoked; the user must log in again.
- `error_message()`: Human-readable message, including field-level validation errors.
- class `ApiClient`
  - `refresh()`: Exchange the refresh token for a new pair and adopt it.
  - `import_materials()`: Import structures from the external materials database (next.md C4).
  - `bulk_materials()`: Add many structures (files, a base64 ZIP, database IDs) at once (next.md C3).
  - `material_structure()`: pymatgen ``Structure.as_dict()`` of an uploaded material.
  - `open_file_download()`: Streaming response for one job file (caller must close it). Raises ApiError on failure.
  - `import_structure()`: A material's structure written into a step's input files: {files, material}.
  - `lab_upload()`: Upload a file in parts that each fit the backend's request size limit.
  - `admin_cluster()`: section: nodes | queue | health | utilization
- `public_client()`: Unauthenticated client (login, registration).
- `session_client()`: Client for the current browser session; refreshed tokens are written back to the session.

### `frontend/`

#### `frontend/app.py`

> Dash application factory and development entry point.
>
> python -m frontend.app                          # development server
> gunicorn "frontend.app:create_app().server"     # production (from the project root)

- `create_app()`
- `main()`

### `frontend/callbacks/`

#### `frontend/callbacks/__init__.py`

> Importing this package registers all Dash callbacks.

#### `frontend/callbacks/account.py`

> Account page callbacks: profile update and password change.

- `save_profile()`
- `change_password()`

#### `frontend/callbacks/admin.py`

> Administrator interface callbacks (webapp.md 5).

- `status_toggle()`: The account status as a button that switches access (a plain label on the admin's own row).
- `load_users()`
- `load_user()`
- `user_action()`
- `hpc_account()`
- `hpc_action()`
- `reset_password()`
- `load_catalog()`
- `render_catalog()`
- `save_program()`
- `save_estimation()`
- `save_schema()`
- `save_property()`
- `save_method()`
- `save_profile()`
- `load_workflows()`
- `load_admin_calculations()`
- `reconcile()`
- `resources()`
- `policies()`
- `cluster()`
- `health_view()`
- `nodes_view()`
- `queue_view()`
- `utilization_view()`
- `usage_view()`
- `cluster_controls()`
- `audit()`
- `load_approvals()`
- `decide_approval()`
- `toggle_status()`: Enabling applies at once; disabling (which signs the user out everywhere) asks first.
- `confirm_disable()`

#### `frontend/callbacks/admin_stats.py`

> Administration overview: platform statistics (GET /api/v1/admin/stats/, pages/admin.overview_layout).
>
> Charts follow the platform's chart rules: one axis, thin marks (2px lines, bars at most 24px thick with rounded
> ends), recessive grid, a legend whenever there are two or more series, and values in hover tooltips. Status bars
> always carry their status word, so colour is never the only cue.

- `activity_figure()`: Calculations per day: submitted, completed and failed (one axis, three 2px lines).
- `bar_figure()`: Horizontal bars, largest first, value at the tip; one series, so no legend.
- `render()`
- `load_stats()`

#### `frontend/callbacks/auth.py`

> Login, logout and registration callbacks.

- `login()`
- `logout()`
- `register()`

#### `frontend/callbacks/batches.py`

> Batch calculations (next.md C3): adding structures on the Submit page, submitting the batch,
> and the batch pages.

- `structures_table()`
- `split_uploads()`: (text files, base64 zip or None, errors) from a multi-file dcc.Upload.
- `add_to_batch()`
- `clear_batch()`
- `batch_button()`
- `submit_batch()`
- `progress()`
- `load_batches()`
- `load_batch()`
- `batch_action()`

#### `frontend/callbacks/calculation.py`

> Calculation detail page callbacks: on-demand refresh, cancel, retry.

- `refresh()`
- `act()`
- `load_shares()`
- `change_shares()`

#### `frontend/callbacks/cluster.py`

> Cluster status page: loads the aggregated SLURM summary from the API on each refresh.

- `refresh_cluster()`

#### `frontend/callbacks/common.py`

> Helpers shared by the callback modules (not a callback module itself).

- `session_expired()`: End the local session after the API refused the token; returns the notice asking the user to log in.

#### `frontend/callbacks/dashboard.py`

> Dashboard data loading. Polls the API only while the dashboard is open (webapp.md 2.3).

- `refresh_summary()`
- `reset_page_on_filter_change()`
- `refresh_table()`
- `compute_panel()`: Live, aggregated cluster numbers from the read-only SLURM monitor (no per-user data).

#### `frontend/callbacks/jobs.py`

> My jobs page callbacks (next.md C2): live table, inline cancel and retry.

- `refresh_jobs()`
- `job_action()`

#### `frontend/callbacks/lab.py`

> Python Lab callbacks (pages/lab.py): everything around the notebook.
>
> The notebook itself (Monaco editors, cells, outputs, running, saving) lives in the browser
> (assets/lab-notebook.js) and talks to its IPython kernel over a WebSocket. These callbacks load the
> page (``lab-meta``: name, project, the project's notebooks, connected result; ``lab-env-data``), and
> handle the tabs, new/switch/delete notebook, the connected result, the project's files and export.

- `safe_file_name()`: A browser file name the backend accepts: letters, digits, '.', '_', '-' and spaces.
- `load()`
- `render_meta()`
- `environment()`
- `new_notebook()`
- `connect()`
- `files_view()`
- `files()`
- `export()`
- `switch_notebook()`
- `ask_delete()`
- `delete_notebook()`
- `hub_status()`
- `hub_launch()`

#### `frontend/callbacks/lab_packages.py`

> Python Lab Package Manager (pages/lab.py: the "Packages" card and the "Package manager" window).
>
> Each project can have its own Python environment; its notebooks then run on it. Packages come only from the
> private package index (backend/apps/pylab/packages.py). Operations run in the background on the backend; while one
> runs, ``lab-pkg-poll`` polls its state and the progress bar follows it.

- `blocked_reason()`: Why packages cannot be installed right now ('' when they can).
- `progress_view()`
- `refresh()`: Load the environment status with the notebook, and again whenever an operation finishes.
- `busy_flag()`
- `render_status()`
- `open_window()`
- `page()`
- `catalog()`
- `select_package()`
- `versions()`
- `ask_delete()`
- `start()`
- `poll()`

#### `frontend/callbacks/messages.py`

> Messages page callbacks (next.md B3) and the navbar unread badge.

- `conversation_list()`
- `message_list()`
- `load_inbox()`
- `load_contacts()`
- `send_new()`
- `load_thread()`
- `send_reply()`
- `unread_badge()`

#### `frontend/callbacks/projects.py`

> Projects pages (pages/projects.py): project cards, create/edit/delete, a project's calculations.

- `job_counts()`: Small status chips: 12 calculations · 2 running · 9 completed · 1 failed.
- `project_card()`
- `load_projects()`
- `open_create()`
- `create_project()`
- `load_project()`
- `load_jobs()`
- `open_edit()`
- `save_edit()`
- `ask_delete()`
- `delete_project()`
- `move_jobs()`

#### `frontend/callbacks/results.py`

> Calculation page: tab switching, results (webapp.md 4.5) and job files (webapp.md 4.4).

- `switch_tab()`
- `results_views()`: Cards for every available result kind, in a fixed order.
- `load_results()`
- `load_files()`
- `render_files()`

#### `frontend/callbacks/results_browser.py`

> Results browser callbacks (next.md C1): search, selection and JSON/CIF/CSV export.

- `table_rows()`
- `search()`
- `selected_count()`
- `export()`
- `export_one()`

#### `frontend/callbacks/submission.py`

> Submission wizard callbacks (webapp.md 4.3).
>
> When the program changes, selections the new program does not support are cleared
> and properties, methods, profiles and parameters are reloaded (step 3 rule).

- `decode_upload()`: dcc.Upload gives 'data:<mime>;base64,<data>'; structure files are text.
- `upload_material()`
- `show_material()`: Summary table and the Crystal Toolkit 3D view of the selected material.
- `load_program()`
- `select_properties()`: The group cards' ticks, merged into one list (load_program sets it when the cards are rebuilt).
- `load_methods()`
- `load_parameters()`
- `collect_parameters()`: Typed parameter values from the form (only sent for editable profiles).
- `estimate()`
- `submit_calculation()`
- `import_material()`: Import one structure by its materials-database ID and select it (next.md C4).

#### `frontend/callbacks/tools.py`

> Tools page callbacks (next.md E): structure editor and plotter.

- `make_op()`: An operation for the API from the three generic inputs (raises ValueError if incomplete).
- `describe()`
- `summary_view()`
- `load_materials()`
- `load_structure()`
- `op_help()`
- `edit_ops()`
- `show_ops()`
- `apply_ops()`
- `preview()`
- `export()`
- `save()`
- `plot_view()`
- `plot()`

#### `frontend/callbacks/workflows.py`

> Custom workflow pages (next.md D): list, step-card editor, check/save/duplicate, run and share.
>
> The step cards are rendered from the ``wf-steps`` store only when steps or files are loaded, added
> or removed. Typing changes only the inputs, and every action rebuilds the steps from the inputs'
> current values (:func:`collect_steps`), so focus and edits are never lost to a re-render.
>
> A step has its program's required files and any further input files the user adds (blank, or
> uploaded several at a time), renames or removes. Under "Uses from earlier steps" every step can
> also take the **result files** of any other step: they are copied into its job directory before it
> runs, and its own input files win on a name clash.

- `required_files()`
- `load_list()`
- `uses_options()`
- `structure_source()`
- `structure_note()`: Where a QE or VASP step's structure comes from: an earlier step, the imported material, or not chosen yet.
- `file_block()`: One input file of a step: a required file by its fixed name, or a file of the user's with a name box and
- `step_card()`
- `collect_steps()`: The steps as currently typed in the cards (program and file names come from the store; the user's own
- `load_editor()`
- `render_cards()`
- `add_or_remove()`
- `safe_file_name()`: An uploaded file's name as a step file name: letters, digits, '.', '_' and '-', starting with a letter or
- `decode_text_file()`
- `add_uploads()`: Add uploaded (filename, contents) pairs to ``step``'s files; returns the problems, one per skipped file.
- `edit_files()`
- `import_into()`: The step's files with the material's structure written in, or (None, error message).
- `upload_material()`
- `choose_material()`: Choosing a material writes its structure into every QE step that does not take one from an earlier step.
- `check()`
- `save_or_duplicate()`
- `run()`
- `share()`

### `frontend/components/`

#### `frontend/components/__init__.py`

> Reusable presentation components (no API calls).

#### `frontend/components/calculation_detail.py`

> Calculation detail view (webapp.md 4.4) from the backend's normalized calculation record.

- `actions()`
- `error_alert()`: Readable failure explanation with the raw log behind a toggle (next.md C2).
- `approval_alert()`: Approval state for calculations that needed it (next.md B2).
- `usage_view()`: Estimated resources per stage next to what the jobs actually used (measured inside each Slurm job), plus
- `detail_view()`

#### `frontend/components/calculation_table.py`

> Calculation table (webapp.md 4.2) built from normalized API rows.

- `calculation_table()`: Calculation rows; with ``actions`` a Cancel/Retry column is added (the My jobs page).
- `activity_list()`
- `notification_list()`

#### `frontend/components/common.py`

> Small building blocks used on every page: status badges, time formatting, cards, alerts.

- `status_badge()`: Soft tinted status pill of the design system (``.msp-status.s-<status>`` in assets/10-app.css).
- `fmt_time()`
- `stat_card()`: Design-system stat card: label, large number, optional coloured note.
- `page_header()`: Page title block of the design: mono eyebrow, serif title (after the page's sidebar icon), lead text,
- `auth_card()`
- `field()`
- `login_required_notice()`
- `alert()`

#### `frontend/components/files.py`

> Job file browser view (webapp.md 4.4 Files).

- `human_size()`
- `filter_files()`
- `files_view()`

#### `frontend/components/landing_figures.py`

> Figures of the public landing page (design: Landing page.png): silicon as the worked example.
>
> The curves are computed from small textbook models rather than drawn by hand, so they have
> the right shape (indirect gap, degeneracies at Γ, acoustic branches going to zero):
>
> * electronic bands: the sp3s* nearest-neighbour tight-binding model of Vogl, Hjalmarson and Dow,
>   J. Phys. Chem. Solids 44, 365 (1983), with their silicon parameters;
> * phonons: a nearest-neighbour Born–von Kármán model of the diamond lattice (one bond-stretching
>   and one bond-bending force constant), scaled to the measured optical frequency at Γ (15.5 THz);
> * crystal structure: the conventional diamond-cubic cell (Fd-3m, a = 5.43 Å) in an oblique projection.
>
> They are illustrations of what the platform shows, not results of a calculation on the cluster,
> and are labelled as such on the page. Everything is computed once, at import.

- `k_path()`: Points along a path through the named special points: (k vectors, distance along path, tick positions).
- `silicon_bands()`: (path distance, energies relative to the valence-band maximum [n_k × 10], tick positions).
- `silicon_phonons()`: (path distance, frequencies in THz [n_k × 6], tick positions).
- `silicon_cell()`: Atoms of the conventional cell (fractional coordinates, boundary images included) and their bonds.
- `structure_figure()`
- `band_figure()`
- `phonon_figure()`
- `graph()`

#### `frontend/components/results.py`

> Reusable result views (webapp.md 4.5). Every function takes the backend's normalized
> result data (``backend.engines.workflow.results.normalize``) and returns Dash components; none of
> them knows which program produced the data.

- `card()`
- `summary_cards()`
- `lattice_table()`
- `convergence_figure()`
- `band_structure_view()`: Band structure, with the DOS alongside on the same energy axis when available.
- `dos_view()`
- `phonon_view()`
- `elastic_view()`
- `eos_view()`
- `dielectric_view()`
- `optics_view()`
- `structure_analysis_view()`: Bond lengths, bond angles, coordination and atomic positions of a calculated structure.
- `energetics_view()`: Total, cohesive and formation energy, pressure, and the reference energies they were computed from.
- `band_analysis_view()`: Band edges, direct/indirect gap, effective masses and band widths.
- `charges_view()`: Löwdin populations and charge transfer per atom.
- `charge_density_view()`: Planar averages of the real-space fields along a, b and c, with their ranges.
- `magnetism_view()`: Magnetic configurations, anisotropy and site moments.
- `thermal_view()`: Quasi-harmonic G(T), V(T), α(T), B(T) and Cp(T).
- `thermal_conductivity_view()`
- `spectra_view()`: Γ-point modes as infrared and Raman stick spectra plus the mode table.
- `defects_view()`
- `migration_view()`
- `surface_view()`
- `transport_view()`
- `spin_orbit_view()`: Gaps with and without spin-orbit coupling (ABINIT spinor band structure).
- `gw_view()`: G₀W₀ quasiparticle gaps, corrections and the interpolated quasiparticle bands (ABINIT SIGRES).
- `excitons_view()`: Bethe-Salpeter absorption with and without the electron-hole interaction (ABINIT MDF).
- `hubbard_view()`: DFT+U against plain DFT (ABINIT PAW).
- `md_view()`: Molecular dynamics: thermodynamic traces, g(r), mean-square displacements and diffusion coefficients.

#### `frontend/components/structure_viewer.py`

> 3D crystal structure viewer: Crystal Toolkit's StructureMoleculeComponent (webapp.md 2.4).
>
> Crystal Toolkit components register their callbacks once per app and keep their
> state in hidden ``dcc.Store`` elements that must be part of the layout. Its
> ``CrystalToolkitPlugin`` would do that, but it freezes the app layout (ours is
> built per request, for the session-dependent navbar) and loads Bulma and Font
> Awesome from a CDN. So the wiring is done here instead:
>
> - ``viewer()`` creates the single component instance at startup. Component ids
>   must be unique, so it is never created inside a page layout.
> - ``install(app)`` generates the component callbacks with a server-side cache.
> - ``stores()`` returns the hidden stores; ``serve_layout`` adds them to every page.
>
> Pages put ``viewer_layout()`` in their layout and fill the viewer with a callback
> that outputs a pymatgen ``Structure.as_dict()`` to ``Output(data_id(), "data")``.

- `viewer()`
- `data_id()`: Id of the store that holds the displayed structure (Crystal Toolkit prefixes ids with "CT").
- `container_id()`
- `placeholder_id()`
- `cache_config()`: Crystal Toolkit keeps viewer state between callbacks in this cache. Production runs several gunicorn
- `install()`: Register Crystal Toolkit callbacks on ``app`` (call once, after the app is created).
- `stores()`: Hidden stores that hold the Crystal Toolkit component state (must be in every layout).
- `viewer_layout()`: The Crystal Toolkit 3D view. Its colour legend and display options (bonding, colours,

#### `frontend/components/submission.py`

> Presentation helpers for the calculation submission wizard (no API calls).

- `step_card()`
- `material_option()`
- `material_summary()`
- `property_group()`
- `property_option()`
- `grouped_properties()`: (group key, title, properties) in display order, empty groups left out.
- `property_cards()`: One card per property group (Structural, Electronic, ...): horizontal, the group's image from
- `merge_property_values()`: Selected property ids of all group checklists, in the cards' display order.
- `program_logo()`
- `program_options()`
- `method_options()`
- `profile_options()`
- `parameter_input()`
- `parameter_form()`
- `issues_list()`
- `plan_view()`: Workflow preview (webapp.md 4.3 step 7) and review summary (step 8).
- `memory_text()`
- `basis_badge()`: Where a stage's numbers come from: measured jobs (how many) or the catalog's defaults.
- `estimate_view()`

#### `frontend/components/workflow_graph.py`

> Workflow DAG figure (webapp.md 4.3 step 7, 4.4) drawn with Plotly from the backend plan.

- `workflow_figure()`

### `frontend/`

#### `frontend/config.py`

> Frontend configuration from environment variables (webapp.md 10).

- class `ConfigError`
- class `FrontendSettings`
- `load_settings()`
- `pylab_ws_base()`: Where browsers open the Python Lab's WebSocket ("" = the page's own origin).
- `get_settings()`
- `set_settings()`: Install explicit settings (app factory and tests).

#### `frontend/downloads.py`

> File download proxy (webapp.md 4.4 Files).
>
> The browser never holds the JWT (it lives in the signed server-side session), so it
> cannot call the backend download endpoint itself. This Flask route streams the file
> from the backend with the session's access token. It is a plain GET to the same
> origin, so the session login guard (``security.py``) applies; ids are validated
> before they are put into the backend URL.

- `download_url()`
- `init_downloads()`

#### `frontend/lab_ws.py`

> Python Lab WebSocket tickets for the browser.
>
> The notebook page (assets/lab-notebook.js) talks to its IPython kernel over a WebSocket served by the
> backend (Django Channels). The browser never holds the JWT (it lives in the signed server-side
> session), so before each connection it asks this route for a short-lived ticket, which the frontend
> gets from the backend with the session's access token. The route is a same-origin GET guarded by the
> session login; the JSON answer cannot be read by other sites.

- `init_lab_ws()`

### `frontend/layouts/`

#### `frontend/layouts/__init__.py`

Package marker.

#### `frontend/layouts/shell.py`

> Application shell of the design system (design/*.png). Evaluated per request (reads the session).
>
> * Logged in: a left sidebar (logo, the service navigation from frontend/services.py with icons,
>   account/admin links) and a top bar (where you are, theme toggle, unread messages, the user and
>   log out) around the page container.
> * Logged out: a slim public header (logo, theme toggle, log in / get started).
> * ``/`` is the landing page (pages/landing.py) for everyone; the dashboard is ``/dashboard``. A
>   logged-in user's layout carries both the app shell and a home header; ``home_mode`` (clientside,
>   from the URL) shows the home header without sidebar and top bar on ``/``, so moving between the
>   landing page and the app needs no reload.
>
> The light/dark theme is the ``data-bs-theme`` attribute on <html>, set before rendering by
> assets/01-theme.js and flipped by the toggle through a clientside callback (no server round trip).

- `icon()`
- `brand()`
- `theme_toggle()`
- `admin_nav()`: Sidebar menu of the administration area (administrators only).
- `home_header()`: Header of the landing page for a logged-in user (shown on ``/`` only, see home_mode).
- `navbar()`: The sidebar for a logged-in user, or the public header otherwise.
- `topbar()`
- `footer()`
- `serve_layout()`
- `page_title()`: Name of the registered page for ``path`` (path templates match on their fixed prefix).
- `crumb()`

### `frontend/pages/`

#### `frontend/pages/__init__.py`

> Page layouts. Registered explicitly in frontend.app (no Dash folder auto-discovery).

#### `frontend/pages/account.py`

> Account / profile page (webapp.md 4.7).

- `layout()`

#### `frontend/pages/admin.py`

> Administrator interface (webapp.md 5). Part of the Dash frontend; it only talks to the admin
> REST API, which enforces the administrator role again on every request. Data is loaded by the
> callbacks in ``frontend.callbacks.admin`` when a page opens.

- `is_admin()`
- `admin_nav()`
- `overview_layout()`: Administration overview: platform statistics (callbacks/admin_stats.py).
- `approvals_layout()`
- `users_layout()`
- `user_detail_layout()`
- `catalog_layout()`
- `workflows_layout()`
- `calculations_layout()`
- `resources_layout()`
- `policies_layout()`
- `cluster_layout()`
- `audit_layout()`

#### `frontend/pages/auth_pages.py`

> Login and registration pages (webapp.md 4.1). Users log in with a username; no email is collected.

- `login_layout()`
- `register_layout()`

#### `frontend/pages/batches.py`

> /batches and /batches/<batch_id> (next.md C3). Both refresh every 15 s while work is running.

- `list_layout()`
- `detail_layout()`
- `submit_panel()`: Step 1 of the Submit page: optional extra structures that turn the request into a batch.

#### `frontend/pages/calculation_detail.py`

> /calculations/<calculation_id> (webapp.md 4.4). Polls while the calculation is active (webapp.md 2.3).
>
> Three tabs: Overview (status, stages, diagnostics, history), Results (normalized results,
> calculated structure, plots) and Files (job files with downloads). Results and files are
> loaded when their tab is opened.
>
> Inactive tab panes are moved off-screen instead of being hidden with ``display: none``:
> the Results tab holds a Crystal Toolkit 3D scene whose camera controls must start with a
> real size (see ``structure_viewer.viewer_layout``).

- `share_card()`: Owner/administrator only: share the calculation with experts (next.md B1).
- `layout()`

#### `frontend/pages/cluster.py`

> Cluster status page (webapp.md 4.8): aggregated, read-only; refreshes only while open.

- `layout()`
- `cluster_view()`

#### `frontend/pages/dashboard.py`

> User dashboard at ``/dashboard`` (webapp.md 4.2; design: Dashboard.png). ``/`` is the landing page
> (pages/landing.py) for everyone; /dashboard needs a login (frontend/security.py).

- `layout()`

#### `frontend/pages/jobs.py`

> /jobs: "My jobs" (next.md C2). Every calculation the user can see, with live status and
> inline cancel/retry. Refreshes every 15 s; failed rows show the readable error title, and the
> full explanation is on the calculation page.

- `layout()`

#### `frontend/pages/lab.py`

> /lab and /lab/<notebook_id>: the Python Lab (design: Python Lab.png). Experts and administrators.
>
> A Jupyter notebook in the centre and three cards on the right: the connected calculation result,
> the project's files and the kernel's environment. The notebook itself (Monaco editors, cells, outputs
> and the WebSocket to the notebook's IPython kernel) is run in the browser by assets/lab-notebook.js
> inside ``#lab-notebook``; no Dash callback touches that element. The toolbar buttons are plain
> buttons that script handles. Dash keeps the tabs, the side cards, new/switch/delete and export.

- `can_use_lab()`
- `jupyterlab_card()`: JupyterLab on the cluster (backend/apps/labhub). Hidden until the hub is configured on the platform.
- `packages_card()`: The project's environment (Package Manager): status, progress of the running operation, and the buttons.
- `packages_modal()`
- `new_notebook_modal()`
- `layout()`

#### `frontend/pages/landing.py`

> Public landing page at ``/`` for visitors who are not logged in (design: Landing page.png).
>
> The copy follows what the platform really does: upload or import a structure, choose a
> program and properties, run atomate2 workflows on the cluster through jobflow-remote, and
> explore electronic and phonon results; plus custom workflows, batches and the Tools page.

- `layout()`: The landing page for everyone; a logged-in user's buttons lead into the app instead of to sign-up.

#### `frontend/pages/messages.py`

> Messages (next.md B3): inbox at /messages and a conversation at /messages/<conversation_id>.
>
> Delivery is by polling: the inbox refreshes every 30 s and an open conversation every 15 s.
> ``/messages?calculation=<id>`` pre-fills a new conversation about that calculation (the
> "Ask an expert" link on the calculation page).

- `inbox_layout()`
- `thread_layout()`

#### `frontend/pages/not_found.py`

*No module docstring.*

- `layout()`

#### `frontend/pages/projects.py`

> /projects and /projects/<project_id>: projects group a user's calculations (jobs).
>
> Every user has a default project, which holds calculations submitted without a project. A project can hold any
> number of calculations and batches; deleting one moves its calculations to the default project.

- `project_form()`: Name + description modal (``<prefix>-modal``, ``-name``, ``-description``, ``-save``, ``-alert``).
- `list_layout()`
- `detail_layout()`

#### `frontend/pages/results_browser.py`

> /results: search calculations and their headline results, export JSON/CIF/CSV (next.md C1).

- `layout()`

#### `frontend/pages/submit.py`

> Guided calculation submission (webapp.md 4.3): steps 1-8 on one page.

- `db_import_panel()`: Import by ID from the external materials database (next.md C4); shown when it is configured.
- `project_picker()`: Which project the calculation (or batch) goes into; preselected from ``/submit?project=<id>``.
- `layout()`

#### `frontend/pages/tools.py`

> /tools (next.md E): structure editor and plotter.
>
> * **Structure editor:** load a structure (upload, one of your materials, a materials-database
>   ID or the result of a calculation), queue operations (substitute elements, supercell,
>   vacancy, substitutional defect, interstitial), apply them, preview in 3D, then export it
>   (CIF/POSCAR/JSON) or save it as a material for a calculation.
> * **Plotter:** plot band structure, DOS and phonons from a stored result or an uploaded
>   pymatgen JSON file, with the same plots as the calculation page.

- `layout()`

#### `frontend/pages/workflows.py`

> /workflows (list) and /workflows/<workflow_id> (editor) for custom workflows (next.md D).
>
> The editor shows one card per step. A step has a program, hand-edited input files (prefilled
> from the program's template, with placeholders such as {{ATOMIC_POSITIONS}} filled on the
> compute node, plus further files the user adds or uploads, several at a time), the outputs it
> takes from earlier steps (structure, charge density, wavefunction, or all their result files),
> and its resources. Choosing or uploading a material
> imports its structure (species, cell, atomic positions) into every QE step (pw.in) and VASP step (POSCAR).
> ``/workflows/new`` starts an empty workflow. Every save creates a new version; runs record the version they used.
> Experts and administrators also get "+ Add step": a generic step (``run.sh`` plus a blank input file)
> for any program installed on the cluster; the backend refuses generic steps from other users.

- `list_layout()`
- `can_add_generic()`
- `editor_layout()`

### `frontend/`

#### `frontend/security.py`

> Security for the Dash/Flask server (webapp.md 2.2, 9).
>
> * Session cookie: signed, HttpOnly, Secure (production), SameSite=Lax.
> * CSRF: double-submit token. Dash's renderer reads the ``_csrf_token``
>   cookie and sends it in the ``X-CSRFToken`` header on every callback; the
>   server compares it with the value stored in the signed session.
> * Origin check on every state-changing request.
> * Unauthenticated full-page loads are redirected to ``/login``.

- `init_security()`

#### `frontend/services.py`

> Navigation built from the backend's service registry (next.md A2).
>
> Pages are still registered at startup in frontend/app.py (Dash needs them up front); the
> backend decides which ones a user sees: ``GET /api/v1/services/`` returns each visible
> service's navigation entries. A new service therefore appears in the navbar once it is
> registered in ``settings.PLATFORM_SERVICES`` and its pages exist here.

- `nav_from_services()`
- `nav_entries()`: Navigation entries for the logged-in user (cached in the session).
- `refresh_user()`: Re-read the logged-in user from the backend (at most once a minute) so that a role an
- `init_user_refresh()`

#### `frontend/session.py`

> Server-side handling of the JWT pair (webapp.md 2.2).
>
> The access and refresh tokens live in Flask's signed, HttpOnly session cookie.
> They are never sent to browser JavaScript and are attached to backend calls
> server-side only. The session lasts as long as the refresh token (the backend's
> absolute session lifetime).

- `login_session()`
- `update_tokens()`
- `logout_session()`
- `is_logged_in()`
- `current_token()`: The access token (may be close to expiry; the API client refreshes it).
- `current_refresh_token()`
- `access_token_expiring()`
- `current_user()`
- `update_user()`
- `user_check_due()`: Is the stored user (role, name) older than USER_REFRESH_SECONDS? See services.refresh_user.
- `refresh_user()`: Store the user as the backend now reports it; True when the role changed. The cached navigation is
- `current_nav()`
- `set_nav()`

#### `frontend/theme.py`

> Plotly theme of the design system (design/*.png): one template that reads well on the light and
> the dark page background, because Plotly figures are rendered once and do not follow the CSS theme.
>
> * transparent paper/plot backgrounds (the card colour shows through),
> * neutral mid-grey text and translucent grid lines,
> * the colourway of the modern theme (assets/20-modern.css): teal, blue, light teal, then quieter tones.

- `register()`: Install the "msp" template and make it the default for every figure.

#### `frontend/wsgi.py`

> WSGI entry point for production servers that need a module-level application object.
>
> waitress-serve --listen=127.0.0.1:8050 frontend.wsgi:application     (Windows)
> gunicorn "frontend.wsgi:application" -b 127.0.0.1:8050 -w 2          (Linux)

## Shared enums and contracts

Types used by both the backend and the frontend.

### `shared/`

#### `shared/__init__.py`

> Code shared by the frontend and backend. Must stay dependency-free (stdlib only).

#### `shared/enums.py`

> Application-wide enumerations (webapp.md sections 4.1 and 6.5).
>
> Stdlib only, so both the Dash frontend and the Django backend can import it.

- class `UserRole`
- `role_at_least()`: True when ``role`` ranks at or above ``minimum``. Unknown roles rank lowest.
- class `AccountStatus`
- class `WorkflowStatus`: Application-level workflow status. Kept separate from scientific outcome.
- class `ScientificOutcome`

## Setup scripts

Site configuration, data preparation, single-node and cluster setup.

### `scripts/setup/`

#### `scripts/setup/configure.py`

> Render every configuration file of the platform from ONE site file (site/site.conf).
>
>     python3 scripts/setup/configure.py                  # render site/generated/, update .env
>     python3 scripts/setup/configure.py --check          # only show what would change
>     python3 scripts/setup/configure.py --site other.conf
>
> Standard library only, so it runs before any virtual environment exists. Re-run it after every
> change to site.conf; it is idempotent. docs/programs-and-data.md describes the files.
>
> Reads:   site/site.conf (template: deploy/site.conf.example), .env (secrets, MongoDB password)
> Writes:  <MPP_ETC> (default site/generated/):
>            mpp-env.sh            sourced by every job (worker pre_run) and the Runner
>            programs/<id>.sh      sourced by the jobs of each program (the standard exec_config)
>            jfremote/mp_prod.yaml the jobflow-remote project (from deploy/jfremote/mp_prod.yaml), mode 600
>            runner.env            the Runner's environment (project, SBATCH_*, worker environment)
>            atomate2.yaml         copy of deploy/atomate2.yaml
>            pmgrc.yaml            pymatgen data directories (PMG_CONFIG_FILE)
>            systemd/*.service     the four user units (from deploy/systemd/)
>            nginx-mpplatform.conf the nginx site (HTTPS proxy), installed by the setup scripts
>          .env: only the keys listed in ENV_KEYS (backup .env.bak-<time> first); secrets are kept,
>                and created when missing.

- `read_site()`: KEY=value lines (shell syntax subset): comments, quotes and ${KEY} expansion.
- `validate()`
- `read_env()`
- `env_dict()`
- `mongo_password()`
- `public_host()`
- `env_updates()`
- `apply_env()`
- `render()`: Replace @KEY@ placeholders; unknown placeholders are an error.
- `mpp_env()`
- `program_env()`
- `runner_env()`
- `pmgrc()`
- `nginx_conf()`
- `project_yaml()`
- `outputs()`
- `program_report()`
- `main()`

#### `scripts/setup/lib.sh`

> Shared functions of scripts/setup/setup_single_node.sh, setup_cluster.sh and setup_compute_node.sh.
> Sourced, not run. Every function is idempotent: the setup scripts can be run again safely.
> shellcheck shell=bash

#### `scripts/setup/platform_state.py`

> Small read-only queries the setup scripts need (prints one word or number).
>
>     .venv-backend/bin/python scripts/setup/platform_state.py admins   # number of administrator accounts
>     <worker-env>/bin/python  scripts/setup/platform_state.py queue    # "ready" or "empty" (jobflow-remote queue)
>
> `queue` reads the project from JFREMOTE_PROJECTS_FOLDER / JFREMOTE_PROJECT (runner.env sets both).

- `admins()`
- `queue()`

#### `scripts/setup/prepare_data.py`

> Download and prepare the programs' data in ONE folder of the project: <MPP_DATA> (default <checkout>/data).
>
>     python3 scripts/setup/prepare_data.py --all                       # QE, ABINIT, CP2K (downloads)
>     python3 scripts/setup/prepare_data.py --qe --abinit
>     python3 scripts/setup/prepare_data.py --cp2k --cp2k-source ~/cp2k-2024.1/data
>     python3 scripts/setup/prepare_data.py --vasp-potcars /path/to/potpaw_PBE.54     # licensed, never downloaded
>     python3 scripts/setup/prepare_data.py --status
>
> Layout (the generated mpp-env.sh / pmgrc.yaml point the jobs here; docs/programs-and-data.md):
>
>     data/qe/SSSP_efficiency/            SSSP 1.3.0 PBE efficiency   (QE methods pbe, pbesol)
>     data/qe/SSSP_precision/             SSSP 1.3.0 PBE precision    (QE method pbe_precision)
>     data/qe/PseudoDojo_NC_SR_PBE/       --qe-extra: norm-conserving (optics, Raman: nc_pseudo_family)
>     data/qe/PseudoDojo_NC_FR_PBE/       --qe-extra: fully relativistic (anisotropy: fr_pseudo_family)
>     data/abinit/pseudos/                PseudoDojo ONCVPSP PBE and PBEsol tables (abipy, ABIPY_PSREPOS_ROOT)
>     data/cp2k/raw/                      CP2K basis sets and GTH potentials (from the CP2K source or GitHub)
>     data/cp2k/pmg/                      the same converted for pymatgen (PMG_CP2K_DATA_DIR)
>     data/vasp/potcars/POT_GGA_PAW_PBE_54/   POTCARs in pymatgen's layout (PMG_VASP_PSP_DIR)
>     data/downloads/                     the downloaded archives (cache; --clean-downloads removes it)
>     data/MANIFEST.json                  what was installed, from where, with checksums
>
> Needs internet access for the downloads (only on the machine that runs it; on a cluster the
> folder is on the shared file system). The ABINIT and CP2K steps use the worker environment's
> abips.py and pmg (from site.conf MPP_WORKER_ENV, or --worker-env). Safe to re-run: finished
> parts are skipped unless --force.

- `log()`
- `md5sum()`
- `download()`: Fetch the first URL that works (mirrors in order, a few attempts each) and verify the MD5.
- `prepare_qe()`
- `prepare_abinit()`
- `prepare_cp2k()`
- `prepare_vasp()`: POTCARs are licensed by VASP Software GmbH: they are never downloaded, only converted.
- `prepare_lammps()`: Copy the potentials/ folder of a LAMMPS source tree (LAMMPS ships it; nothing is downloaded).
- `status()`
- `main()`

#### `scripts/setup/setup_cluster.sh`

> Setup of the Materials Modeling Platform on an HPC cluster, run on the HEAD node:
> - a shared folder for all nodes (NFS export from this node, or an existing shared file system)
> - Slurm: controller on this node, slurmd on the compute nodes (found automatically, or typed in)
> - the platform (web server, MongoDB, Runner) on this node, its files and data on the shared folder
> - a bundle that sets up each compute node (pushed over SSH when possible)
> docs/setup-cluster.md is the guide.
> scripts/setup/setup_cluster.sh --detect                      # inspect, change nothing
> sudo scripts/setup/setup_cluster.sh                          # interactive
> sudo scripts/setup/setup_cluster.sh --nodes "node[01-08]" --shared /shared --yes
> Options:
> --user NAME          platform account, same UID on every node (default: mpplatform)
> --uid N              its UID/GID if it has to be created (default: 2000, or the next free id)
> --shared DIR         the shared folder, same path on every node (default: /shared)
> --shared-mode MODE   nfs (this node exports DIR) | existing (DIR is already shared) (default: ask)
> --network CIDR       the cluster network (default: this node's network)
> --nodes "LIST"       compute nodes, e.g. "node[01-08] gpu01" (default: from Slurm, else asked)
> --nodes-file FILE    one compute node per line
> --head-compute       the head node runs jobs too
> --partition NAME     Slurm partition (default: batch)   --max-walltime HOURS (default: 48)
> --push | --no-push   set up the compute nodes over SSH (default: ask when SSH works)
> --ml  --vasp-potcars PATH  --cp2k-data DIR  --search DIR  --public-host HOST
> --reconfigure  --reconfigure-slurm  --skip-data  --no-firewall  --dry-run  --yes

#### `scripts/setup/setup_compute_node.sh`

> Set up ONE compute node of the platform's cluster. Runs from the bundle that setup_cluster.sh
> writes on the head node (/root/mpp-node-bundle.tar.gz), as root on the compute node:
> tar xzf mpp-node-bundle.tar.gz && bash mpp-node-bundle/setup_compute_node.sh [--yes]
> The bundle holds: node.conf (values of the head node), slurm.conf, cgroup.conf, munge.key, hosts.
> It installs munge + slurmd + the NFS client + the libraries the source-built programs need,
> creates the platform account with the cluster's UID/GID, mounts the shared folder at the same
> path as on the head node, and starts slurmd. Idempotent. docs/setup-cluster.md, section 5.

#### `scripts/setup/setup_single_node.sh`

> Full setup of the Materials Modeling Platform on ONE Ubuntu node: web server, MongoDB, Slurm
> (controller and compute node on the same machine), the jobflow-remote Runner and the programs'
> data. docs/setup-single-node.md is the guide.
> scripts/setup/setup_single_node.sh --detect          # inspect this node, change nothing (no sudo)
> sudo scripts/setup/setup_single_node.sh              # interactive setup
> sudo scripts/setup/setup_single_node.sh --yes        # take every default
> Options:
> --user NAME          account that runs the platform (default: the user who ran sudo)
> --app DIR            where the checkout is installed (default: this checkout if NAME owns it,
> else /opt/mpplatform/app, copied there)
> --root DIR           platform files: worker env, jobs, Runner (default: /opt/mpplatform, or
> ~NAME/mpplatform when the checkout stays in NAME's home)
> --public-host HOST   name or IP for the browser (default: this node's first IP)
> --partition NAME     Slurm partition (default: the existing default partition, else "batch")
> --reserve-mb N       memory kept from Slurm for the web services and MongoDB (default: auto)
> --ml                 add the ML force fields (CHGNet, MACE; CPU PyTorch) to the worker env
> --vasp-potcars PATH  your licensed potpaw_PBE.54 folder or archive, converted into data/
> --cp2k-data DIR      CP2K's data/ folder (default: next to the detected cp2k.psmp, else GitHub)
> --search DIR         extra directory to search for program builds (repeatable)
> --reconfigure        rewrite site.conf from the detection (it is otherwise kept)
> --reconfigure-slurm  rewrite slurm.conf even if Slurm already works
> --skip-data | --skip-slurm | --skip-mongodb | --no-firewall
> --dry-run            print what would be done
> --yes                non-interactive: accept the defaults

## Deployment checks

Checks run on the cluster after installation.

### `scripts/deploy/`

#### `scripts/deploy/check_cluster_side.py`

> Check the HPC side when the backend runs elsewhere (e.g. on Windows, docs/windows-backend.md).
>
> Run it on the head node as the service account, with the WORKER environment's python:
>
>     /opt/mpplatform/worker-env/bin/python scripts/deploy/check_cluster_side.py
>     /opt/mpplatform/worker-env/bin/python scripts/deploy/check_cluster_side.py --project mp_prod --partition materials
>
> Only the jobflow-remote/atomate2 packages are needed (no Django, no .env). It checks:
> - the worker environment, with package versions compared to requirements/worker.txt
> - the Runner's project file and the work_dir
> - MongoDB (queue database and jobstore)
> - whether the Runner is running
> - SLURM (partition, `sbatch --test-only`)
> - the atomate2 and pymatgen settings the jobs use
> - Quantum ESPRESSO (when offered): pw.x, the pseudopotential root, the post-processing programs and the
>   optional packages of the property engines (docs/modeling program/qe-properties.md)
> - ABINIT and CP2K (when offered): executables, data files and the optional packages of the property engines
>   (docs/modeling program/abinit-properties.md, docs/modeling program/cp2k-properties.md)
>
> It changes nothing. `sbatch --test-only` validates a job request without submitting it, and a
> temporary empty file is created and removed in each work_dir.
> Exit code: 0 when nothing failed (warnings allowed), 1 otherwise.

- `say()`
- `section()`
- `unquoted_exports()`: Names of exec_config exports the SLURM script would break on.
- `effective_export()`: The environment an exec_config gives a job: its ``export`` block plus whatever its ``pre_run``
- `short()`
- `run()`
- `check_host()`
- `check_versions()`
- `load_project()`
- `check_workers()`
- `check_databases()`
- `check_runner()`
- `check_slurm()`
- `check_job_settings()`
- `check_qe()`: QE property engines: read-only checks (imports, directories, executables on this node's PATH).
- `check_abinit()`: ABINIT property engines: read-only checks (abipy, executables, PseudoDojo tables, optional packages).
- `check_cp2k()`: CP2K property engines: read-only checks (executable and its build flags, D3 data, optional packages).
- `check_aims()`: FHI-aims property engines: read-only checks (executable, species defaults, optional packages).
- `check_lammps()`: LAMMPS property engines: read-only checks (executable, potentials directory and files, packages).
- `check_vasp()`: VASP property engines: read-only checks (vasp_std/vasp_ncl, platform checkout, bader, packages).
- `main()`

#### `scripts/deploy/check_head_node.py`

> Check that the HPC head node is ready to run the Materials Modeling Platform.
>
> Run it from the project root as the platform's service account, with the backend environment:
>
>     .venv-backend/bin/python scripts/deploy/check_head_node.py
>     .venv-backend/bin/python scripts/deploy/check_head_node.py --partition materials --account mpplatform
>     .venv-backend/bin/python scripts/deploy/check_head_node.py --worker-python /opt/mpplatform/worker-env/bin/python
>
> It reads `.env`, the jobflow-remote project file, MongoDB and SLURM and reports
> PASS / WARN / FAIL / SKIP for each item, with a hint on how to fix it. The guide is
> docs/hpc-connection.md; the values to collect are listed in docs/project overview/deployment-variables.md.
>
> The script changes nothing:
> * MongoDB is only read (no index creation, no seeding).
> * SLURM is only queried. `sbatch --test-only` validates a job request without submitting it.
> * In each worker's work_dir a temporary empty file is created and removed again, to check write access.
>
> Backend NOT on the head node (e.g. Windows, docs/windows-backend.md): add --remote-cluster.
> The script then checks this machine's side only: .env, MongoDB through the tunnel, the backend's
> copy of the project file, the SSH connection used for cancelling, and the Runner's heartbeat in
> the queue database. Check the head node itself with scripts/deploy/check_cluster_side.py.
>
>     .venv-backend\Scripts\python.exe scripts\deploy\check_head_node.py --remote-cluster
>
> Exit code: 0 when nothing failed (warnings allowed), 1 otherwise.

- class `Report`
- `unquoted_exports()`: Names of exec_config exports the SLURM script would break on.
- `effective_export()`: The environment an exec_config gives a job: its ``export`` block plus whatever its ``pre_run``
- `check_host()`
- `check_env_file()`
- `check_packages()`
- `load_backend_settings()`
- `check_frontend_settings()`
- `check_mongodb()`
- `load_project()`
- `check_workers()`
- `check_remote_workers()`: --remote-cluster: the backend's copy of the project, with SSH workers used only for cancelling.
- `check_runner_heartbeat()`: --remote-cluster: the Runner runs on the head node; read its registration from the queue database.
- `check_queue_and_store()`
- `check_runner()`
- `check_slurm()`
- `check_programs()`
- `check_atomate2_settings()`: The atomate2 settings file the jobs read (deploy/atomate2.yaml).
- `find_worker_python()`
- `check_worker_env()`
- `check_result_files()`
- `check_services()`
- `main()`

#### `scripts/deploy/check_lab.py`

> Check JupyterLab on the cluster from the platform host (read-only).
>
>     python scripts/deploy/check_lab.py                      # settings, MongoDB indexes, tokens
>     python scripts/deploy/check_lab.py --ldap               # + bind to LDAP and look up the lab group (read-only)
>     python scripts/deploy/check_lab.py --hub                # + the hub's API and login redirect over HTTPS
>     python scripts/deploy/check_lab.py --index-url http://pypi-host:8080/simple/   # + the private index
>
> Run it with the backend's environment (.env), as the service account. It writes nothing anywhere and never prints
> secrets (only their length). Exit code: 0 when nothing failed (warnings allowed), 1 otherwise.

- `say()`
- `section()`
- `short()`
- class `NoRedirect`
- `fetch()`
- `check_settings()`
- `check_database()`
- `check_ldap()`
- `check_hub()`
- `check_index()`
- `main()`

#### `scripts/deploy/download_wheels.py`

> Download every pinned package as wheels, for offline installs on Linux and on Windows.
>
>     python scripts/deploy/download_wheels.py            # both platforms
>     python scripts/deploy/download_wheels.py linux      # one platform
>
> Writes both platforms into one folder, ``requirements/wheels/linux/`` (see requirements/wheels/README.md): pure-Python
> wheels are shared, and each compiled package has its manylinux and its win_amd64 wheel side by side, so pip picks
> the right one on each machine. Contents per platform:
>
> * linux   - head node and HPC workers (x86_64, glibc >= 2.28: RHEL/Rocky 8+, Ubuntu 20.04+): backend.lock,
>             frontend.lock, worker.txt, dev.txt, jupyter-singleuser.txt, jupyter-hub.txt, plus gunicorn (the Linux
>             WSGI server, not in the Windows-made locks)
> * windows - Windows backend/frontend (win_amd64): backend.lock, frontend.lock, dev.txt, jupyter-singleuser.txt,
>             jupyter-hub.txt, plus waitress
>
> mpp-jupyterlab and mpp-jupyterhub are this repository's own packages: pip takes them from the bundle folder (the
> committed copies) or from requirements/wheels/_built after a rebuild (docs/project overview/jupyterlab-extensions.md,
> jupyter/hub/README.md).
>
> All for CPython 3.12 (the version of the environments and the cluster). Packages published only as
> source are built here once as wheels (pure-Python ones work on every platform) and offered to pip
> with --find-links; a source-only package with compiled code is reported, because a Linux build
> cannot be made on Windows (and the other way round).

- `requirements_for()`: The platform's requirement files merged into one, with environment markers evaluated for it.
- `wheel_fits()`: Whether a wheel (by its file name tags) installs on the platform: pure-Python or built for it.
- `download()`: Pinned packages exactly as pinned, then every dependency the target platform needs.

#### `scripts/deploy/export_worker_requirements.py`

> Write the exact versions of the workflow packages for the HPC worker environment.
>
>     .venv-backend\Scripts\python.exe scripts\deploy\export_worker_requirements.py
>
> The backend serializes atomate2 flows and the cluster runs them, so atomate2, jobflow,
> jobflow-remote, pymatgen, phonopy and their dependencies must have the same versions in both
> environments (webapp.md 2.4). This script reads them from the environment it runs in and writes
> ``requirements/worker.txt`` with:
> - every package these depend on, pinned with ``==``
> - no Windows-only packages
>
> Install it on the cluster with:
>     python3.12 -m venv /opt/mpplatform/worker-env
>     /opt/mpplatform/worker-env/bin/pip install -r requirements/worker.txt
>
> Run it again after every upgrade of the backend environment.

- `closure()`: ``{project name: version}`` for the roots and everything they need, as installed here.
- `main()`

#### `scripts/deploy/publish_to_private_pypi.py`

> Add distribution files to the private PyPI's document root (one directory per package), then re-index.
>
>     python3 scripts/deploy/publish_to_private_pypi.py --root /srv/pypi dist/*.whl            # dry run (default)
>     python3 scripts/deploy/publish_to_private_pypi.py --root /srv/pypi dist/*.whl --apply    # copy + re-index
>
> Rules, so the existing repository is never damaged:
> * copy only: source files are never moved; nothing in the repository is deleted or renamed;
> * a file that already exists with the same name is skipped when identical and refused when different
>   (a published version must never change: pip records its sha256);
> * the target directory is an existing one whose name normalizes to the project (PEP 503), so ``Foo_Bar`` and
>   ``foo-bar`` never both appear; otherwise a new directory named after the distribution's own ``Name``;
> * after an ``--apply`` that copied something, jupyter/pypi_index/mpp_simple_index.py updates ``simple/``.
>
> Standard library only; run it as the account that owns the document root.

- `project_name()`
- `target_dir()`
- `plan()`
- `main()`

#### `scripts/deploy/start_mongodb_tunnel.sh`

> Keep an SSH tunnel to the cluster's MongoDB open (Linux equivalent of start_mongodb_tunnel.ps1).
> Only needed when the backend does not run on the head node itself.
> scripts/deploy/start_mongodb_tunnel.sh --host hpc-login01.example.org --user mpplatform \
> --key ~/.ssh/id_ed25519_mpplatform [--local-port 27018] [--mongo-host 127.0.0.1] [--mongo-port 27017]

## Developer scripts

Local development servers and helper tools.

### `scripts/dev/`

#### `scripts/dev/dev_runner.py`

> Development-only jobflow-remote Runner for Windows PCs (never use on the HPC).
>
> The real Runner submits each job through the worker's shell scheduler (``bash`` +
> the ``jf`` CLI) and polls it with ``ps``. Neither works on Windows (the ``jf`` CLI
> imports ``supervisor``, which needs the Unix-only ``pwd`` module). This runner keeps
> every other Runner step (checkout, upload, download, completion, insertion of jobs
> created at runtime) and only replaces those two:
>
> * ``submit`` runs the job in this process with jobflow-remote's own
>   ``run_remote_job`` (what ``jf execution run`` calls), then marks it submitted;
> * the queue manager reports no running jobs, so finished jobs move on.
>
> Jobs therefore run one at a time on this PC. That is enough for development with
> cheap calculations (for example atomate2 force-field jobs with ASE's EMT
> potential). VASP, CP2K, ABINIT and FHI-aims jobs will fail here: the programs are
> not installed.
>
>     .venv-backend\Scripts\python.exe scripts\dev\dev_runner.py            # run until idle
>     .venv-backend\Scripts\python.exe scripts\dev\dev_runner.py --forever  # keep polling
>
> It only accepts the development project (queue database name ending in ``_dev``).

- `make_runner()`
- `run()`
- `main()`

#### `scripts/dev/gen_code_reference.py`

> Generate docs/developer/code-reference.md: one entry per source file, from the code itself.
>
>     python3 scripts/dev/gen_code_reference.py            # rewrite the reference
>     python3 scripts/dev/gen_code_reference.py --check    # exit 1 if it is out of date (CI)
>
> Each Python module is described by its module docstring and the first line of the docstring of
> every public class and function (methods of public classes included). Shell scripts and templates are
> described by their leading comment block. A module without a docstring is listed with a generic description
> for the usual Django files (urls.py, apps.py, __init__.py) and flagged otherwise, so missing documentation
> is visible. Nothing is imported: the files are parsed with ``ast``, so the script needs only the standard
> library and runs anywhere.

- `render()`
- `main()`

#### `scripts/dev/save_workflow_test.py`

> Save finished calculations as workflow test records (generated inputs, program outputs, analyzed results and
> measured resource usage) under ``examples/workflow-tests/<program>/<properties>-<calculation id>/``.
>
>     .venv-backend/bin/python scripts/dev/save_workflow_test.py calc-1234abcd [calc-...] [--out DIR]
>
> To submit new tests and save them when they finish, use ``manage.py run_workflow_tests`` instead.

- `main()`

#### `scripts/dev/setup_jobflow_remote_dev.py`

> Create a DEVELOPMENT jobflow-remote project on the local MongoDB.
>
>     .venv-backend\Scripts\python.exe scripts\dev\setup_jobflow_remote_dev.py
>
> This writes ``<folder>/mp_dev.yaml`` and initializes the queue database
> ``jobflow_remote_dev``.
> * Workers ``vasp_single`` and ``vasp_multi`` are local shell workers.
> * Nothing actually runs, because no Runner is started on a development PC.
> * This lets the backend submit flows and read their states for real.
>
> Production uses the project generated on the HPC head node (``jf project generate``,
> configured by the HPC administrator). Never run this script against a production database.

- `main()`

#### `scripts/dev/start_backend.sh`

> Start the Django REST backend for local development (Linux/macOS).
> Bash equivalent of start_backend.ps1. Checks MongoDB first; --init also creates the
> indexes and loads the default catalog (both idempotent).
> scripts/dev/start_backend.sh [--init] [--port 8000] [--host 127.0.0.1]

#### `scripts/dev/start_frontend.sh`

> Start the Dash frontend for local development (Linux/macOS). Equivalent of start_frontend.ps1.

#### `scripts/dev/start_jupyterlab.py`

> Start JupyterLab with the MPP extension on this machine, using the private PyPI named in .env.
>
>     .venv-lab\Scripts\python scripts\dev\start_jupyterlab.py            # Windows
>     .venv-lab/bin/python scripts/dev/start_jupyterlab.py                 # Linux
>     ... start_jupyterlab.py --port 8889 --projects D:/mpp/projects       # other port / projects folder
>
> MPP_INDEX_URL comes from the environment or, if not set there, from .env (for example the local test server
> http://127.0.0.1:8765/simple/, served with
> ``python -m http.server 8765 --bind 127.0.0.1 --directory requirements/virtual-pypi``). The Package Manager,
> terminals and ``%pip`` then install only from it. The server configuration is jupyter/config/jupyter_server_config.py,
> the same file the cluster sessions use. Anything after ``--`` is passed to ``jupyter lab``.
>
> The top-bar logo links back to the platform: MPP_PLATFORM_WEB_URL (environment or .env), else the local Dash
> frontend at FRONTEND_HOST:FRONTEND_PORT from .env (on the cluster the hub sets it).

- `read_dotenv()`: KEY=VALUE lines of a .env file (comments and blank lines skipped; surrounding quotes removed).
- `index_reachable()`: '' when the index's packages.json answers, else the problem.
- `platform_web_url()`: Where the top-bar logo leads: MPP_PLATFORM_WEB_URL, else the local platform frontend from .env.
- `main()`

#### `scripts/dev/start_mongodb.sh`

> Start a development MongoDB in the foreground, bound to 127.0.0.1, without authentication.
> Development only. Uses `mongod` from PATH (apt package mongodb-org) or $MONGOD.
> scripts/dev/start_mongodb.sh [--root ~/.local/share/mongodb] [--port 27017]

## Deployment templates

Templates rendered by scripts/setup/configure.py and server settings.

### `deploy/`

#### `deploy/atomate2.yaml`

> atomate2 settings for the platform's jobs (service account, HPC).
> Install as the service account:
> cp deploy/atomate2.yaml ~/.atomate2.yaml
> atomate2 reads it on the compute nodes when a job runs, so the home directory must be visible
> there. If it is not, put the file on the shared file system and add
> export ATOMATE2_CONFIG_FILE=/opt/mpplatform/config/atomate2.yaml
> to the workers' pre_run in the jobflow-remote project file.
> Program COMMANDS are not set here. They are set per program in the project file
> (exec_config.<program>.export.ATOMATE2_*_CMD), next to the modules they need. Environment
> variables override this file, so a command written here would be silently ignored.
> Every key is optional; the values below are atomate2 0.1.7's defaults unless a comment says
> otherwise. All keys: python -c "from atomate2.settings import Atomate2Settings as S; print(S())"

### `deploy/gunicorn/`

#### `deploy/gunicorn/backend.conf.py`

> gunicorn settings for the Django REST backend: gunicorn -c deploy/gunicorn/backend.conf.py backend.config.wsgi

#### `deploy/gunicorn/frontend.conf.py`

> gunicorn settings for the Dash frontend: gunicorn -c deploy/gunicorn/frontend.conf.py frontend.wsgi:application

#### `deploy/gunicorn/mpp_gunicorn_common.py`

> Shared gunicorn settings for the platform's web services (imported by backend.conf.py and frontend.conf.py).
>
> Worker counts are sized from the machine: the web server shares the head node with MongoDB, the
> jobflow-remote Runner and, on a single-node install, the calculations themselves. Override them with
> MPP_BACKEND_WORKERS / MPP_FRONTEND_WORKERS (and *_THREADS) in .env or site/site.conf.

- `memory_gb()`
- `auto_workers()`: Processes the node can afford: at most one per CPU, at most ``cap``, and no more than a quarter of

### `deploy/jfremote/`

#### `deploy/jfremote/mp_prod.windows.yaml`

> jobflow-remote project for a backend that runs on WINDOWS (not on the head node).
> See docs/windows-backend.md.
> This is the backend's copy. The Runner on the head node uses its own copy,
> site/generated/jfremote/mp_prod.yaml (scripts/setup/configure.py renders it from
> deploy/jfremote/mp_prod.yaml), which has the real work_dir, pre_run and program environments.
> Both copies must have:
> - the same name (mp_prod)
> - the same worker names (vasp_single, vasp_multi)
> - the same exec_config names (vasp, cp2k, ...)
> - the same queue database and jobstore
> What the backend does with this file:
> - adds flows to the queue database and reads job states and outputs (MongoDB, through the
> SSH tunnel: host localhost, port 27018)
> - cancels jobs that are already in SLURM: jobflow-remote connects to the head node over SSH
> with the worker's host/user/key and runs scancel there
> It never runs jobs, so work_dir, pre_run and the exec_config contents are not used here.
> Install (PowerShell):
> $dir = "$env:LOCALAPPDATA\materials_platform\jfremote-prod"
> New-Item -ItemType Directory -Force $dir
> Copy-Item deploy\jfremote\mp_prod.windows.yaml "$dir\mp_prod.yaml"
> The file name must be mp_prod.yaml (= name below = JOBFLOW_REMOTE_PROJECT in .env).

#### `deploy/jfremote/mp_prod.yaml`

> jobflow-remote project of the Materials Modeling Platform -- TEMPLATE, rendered by
> scripts/setup/configure.py   (values from site/site.conf, see deploy/site.conf.example)
> into  site/generated/jfremote/mp_prod.yaml  (mode 600: it contains the MongoDB password).
> Do not edit the rendered file by hand; change site.conf and run configure.py again.
> The file is the same on every site. Everything site-specific (paths, MPI launcher, program
> installations, modules, data directories) lives in generated shell files that the jobs source:
> @MPP_ETC@/mpp-env.sh          every job: worker environment, PYTHONPATH, data directories
> @MPP_ETC@/programs/<id>.sh    jobs of program <id>: modules/PATH and the run commands
> so the exec_config entries below never change. Their names are the catalog's program ids; a
> program uses the entry of its own id unless an administrator names another one (Admin > Catalog).
> docs/programs-and-data.md explains the files.

### `deploy/`

#### `deploy/site.conf.example`

> Site configuration of the Materials Modeling Platform -- the ONE file to edit per installation.
> cp deploy/site.conf.example site/site.conf      (the setup scripts write it for you)
> python3 scripts/setup/configure.py              (renders every configuration file from it)
> Shell syntax (KEY=value, no spaces around =). Values may use ${OTHER_KEY} of keys defined above.
> Empty = not used. docs/programs-and-data.md describes every key.

### `deploy/systemd/`

#### `deploy/systemd/mpp-jupyterhub.service`

> /etc/systemd/system/mpp-jupyterhub.service -- TEMPLATE (runs on the hub host, not the platform host) (docs/project overview/lab-operations.md, section 5)

#### `deploy/systemd/mpplatform-backend.service`

> systemd user unit for the Django REST backend -- TEMPLATE rendered by scripts/setup/configure.py
> into site/generated/systemd/ and installed by the setup scripts:
> cp site/generated/systemd/*.service ~/.config/systemd/user/
> systemctl --user daemon-reload && systemctl --user enable --now mpplatform-backend
> sudo loginctl enable-linger <platform account>   # keep user services running without a login

#### `deploy/systemd/mpplatform-frontend.service`

> systemd user unit for the Dash frontend -- TEMPLATE (see mpplatform-backend.service).

#### `deploy/systemd/mpplatform-runner.service`

> systemd user unit for the jobflow-remote Runner -- TEMPLATE (see mpplatform-backend.service).
> `jf runner start` daemonizes itself (supervisord), so the unit is of type forking.
> runner.env (generated) uses `export` lines, so bash sources it; EnvironmentFile cannot read it.
> The worker environment's jf runs the Runner: same package versions as the jobs.

#### `deploy/systemd/mpplatform-ws.service`

> systemd user unit for the Python Lab's WebSockets (Django Channels on daphne, ASGI) -- TEMPLATE
> (see mpplatform-backend.service). The REST API stays on gunicorn; this process serves only /ws/.
> The reverse proxy must send /ws/ here with the WebSocket upgrade headers (the setup scripts'
> nginx site does), and .env sets FRONTEND_PYLAB_WS_URL=same-origin.
