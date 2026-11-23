# Web-Based Materials Modeling Platform
## Project Description and Software Requirements

## 1. Project Overview

Develop a production-quality web-based platform that allows users to submit, manage, monitor, and analyze computational materials science calculations through an intuitive web interface.

The application will act as a user-facing layer between users and an existing HPC-based computational materials science environment.

Users should not need direct access to Linux terminals, VASP, CP2K, atomate2, jobflow, MongoDB, or SLURM. They should be able to request calculations through the web application.

The application will:

1. Allow users to upload or select crystal structures.
2. Allow users to select a computational modeling program, such as VASP or CP2K.
3. Display calculation properties supported by the selected program.
4. Allow users to select calculation methods, profiles, and parameters.
5. Validate calculation requests.
6. Estimate computational resources and credit costs.
7. Generate calculation workflows using atomate2/jobflow integrations where supported.
8. Submit workflows to the HPC cluster through jobflow-remote, whose externally managed Runner submits them to SLURM.
9. Monitor workflow and job execution on demand, by reading workflow state from MongoDB.
10. Monitor cluster resource usage (nodes, CPUs, memory, partitions, queue, and job accounting) on demand, through read-only SLURM queries from the head node.
11. Retrieve, store, and display calculation results.
12. Provide account, subscription, credit, and calculation management.
13. Provide administrative tools to manage users, programs, properties, workflows, and application configuration.

**Important infrastructure boundary:** MongoDB, GridFS, atomate2, jobflow, jobflow-remote (including its Runner on the designated HPC login node), VASP, CP2K, Python environments on the HPC, and SLURM will be installed and configured separately by the system administrator. This project is only the web application and its integration layer. Do not include infrastructure installation or HPC provisioning as part of the application development scope.

---

## 2. Technology Stack and Key Design Decisions

### 2.1 Technology Stack

Use the following application technologies:

| Component | Technology |
|---|---|
| Frontend | Python Dash 3.x (see 2.4) |
| UI components | Dash Bootstrap Components 2.x |
| Structure visualization | Crystal Toolkit (`crystal-toolkit`) components |
| Plotting | Plotly |
| Backend | Django (no ORM, no SQL database) |
| REST API | Django REST Framework |
| Database access | PyMongo (the only persistence mechanism) |
| Workflow integration | atomate2 and jobflow |
| HPC submission and cancellation | jobflow-remote Python API (the backend never submits or cancels SLURM jobs directly) |
| Cluster resource monitoring | Read-only SLURM queries (`sinfo`, `squeue`, `sacct`, `sstat`, `sreport`, `scontrol show`), or `slurmrestd` if the site provides it (see 2.5) |
| File storage | Existing MongoDB GridFS storage |
| Programming language | Python 3.12 |

Use the existing MongoDB and atomate2/jobflow/jobflow-remote installations. Do not provision or reinstall them as part of this project.

The Dash frontend must communicate with the Django REST API. It must never access MongoDB directly.

### 2.2 MongoDB-Only Persistence

MongoDB is the only database. There is no SQL database of any kind, including SQLite for development or testing.

- Configure Django with `DATABASES = {}`. Do not define Django ORM models, and do not run migrations.
- Do not install `django.contrib.auth`, `django.contrib.admin`, `django.contrib.sessions`, or `django.contrib.contenttypes`. They require the ORM.
- Do not use `django-mongodb-backend` or another ORM adapter. All persistence goes through the PyMongo repository/service layer so that there is one persistence approach and no ORM migrations run against the shared scientific database.
- **Users and passwords:** store users in an application collection.
  - Users log in with a **username**. The application stores **no email address**.
  - The profile contains full name, company, and position.
  - Hash passwords with `django.contrib.auth.hashers`, which works without the ORM. Use Argon2 or PBKDF2.
  - Password validators must not depend on ORM model metadata.
- **API authentication (JWT):** implement a custom DRF authentication class with PyJWT. Do not use `djangorestframework-simplejwt`, because it depends on `django.contrib.auth` models.
  - **Access token:** short-lived (default 15 minutes), sent as `Authorization: Bearer <jwt>`.
  - **Refresh token:** exchanged at `/auth/refresh/` and rotated on every use. Its lifetime is the absolute session lifetime.
  - **Signing:** HS256 with a dedicated `JWT_SIGNING_KEY`. Pin the algorithm on decode, and validate `iss`, `aud`, `exp`, and token `type`.
  - **Revocable sessions:** both tokens carry the ID of a server-side session stored in MongoDB with a TTL index. Every request checks that the session still exists, so logout, password change, administrator actions, and account disablement take effect immediately.
  - **Replay detection:** the session stores the `jti` of the only valid refresh token. Reusing an older refresh token revokes the session. Allow a short grace window for the token replaced by the most recent rotation, so parallel browser requests are not mistaken for a replay.
  - Provide custom DRF permission classes for the regular user and administrator roles.
- **Password recovery:** there is no email, so there is no self-service password reset. Administrators reset passwords: a management command first, then the admin interface (5.1).
- **Browser sessions:** the browser talks only to the Dash server. The Dash server keeps the JWT pair in a signed, `HttpOnly`, `Secure`, `SameSite` session cookie. It never exposes the tokens to client-side JavaScript, attaches the access token to backend API calls server-side, and refreshes it transparently.
- **CSRF:** the Django API is a token-authenticated API that does not use cookies, so Django CSRF middleware does not apply. Protect the Dash server's own state-changing requests with three measures:
  - The session cookie's `SameSite` policy.
  - An origin check.
  - A double-submit CSRF token. Dash's renderer sends the `_csrf_token` cookie value in the `X-CSRFToken` header, and the server compares it with the value in the signed session. Rotate the token on login.
- **Short-lived records:** store login sessions and idempotency keys in MongoDB with TTL indexes.
- **Rate limiting:** implement DRF throttling backed by MongoDB, using counters with TTL indexes. Do not use Django's local-memory cache, because it is not shared between processes, and do not use Redis.
- **Uniqueness and atomicity:** enforce them with MongoDB unique indexes and atomic single-document operations. Use multi-document transactions only where the deployment supports them (a replica set).

### 2.3 Request-Driven Backend (No Background Processes)

The web backend runs no long-running or background processes. Do not add Celery, Redis, RQ, Dramatiq, APScheduler, cron jobs, polling threads, management-command loops, or any other worker or scheduler.

All backend work happens inside an HTTP request:

- **Submission:** inside the submit request, the backend builds the atomate2/jobflow flow and submits it through the jobflow-remote Python API. The submission is written to the jobflow-remote queue in MongoDB. The externally managed jobflow-remote Runner on the HPC login node picks it up and submits SLURM jobs. The Runner is infrastructure, not part of this application.
- **No direct SLURM job control:** the backend never runs `sbatch`, `scancel`, `scontrol update`, `scontrol hold`/`release`, or any other command that changes scheduler state. It also never connects to the HPC over SSH, because it runs on the head node (see 2.5). SLURM job IDs and workflow states come from jobflow-remote records in MongoDB.
- **Read-only cluster queries:** the cluster monitoring integration may run an allow-listed set of read-only SLURM queries inside API requests (see 2.5). This is the only permitted use of subprocesses in the backend.
- **On-demand status synchronization:** when a calculation is requested through the API (detail view, list, dashboard, or admin view), the backend reads its jobflow-remote and jobflow records, updates the application status, and records the synchronization time.
  - Each calculation is synchronized at most once per configurable minimum interval, so that repeated requests do not overload MongoDB.
  - The Dash frontend may poll the API with `dcc.Interval`, but only while a page that shows active calculations is open.
- **Credit settlement and refunds:** these happen during status synchronization, when a terminal state is first observed. They must be idempotent, because concurrent requests may observe the same transition.
- **Cancellation:** a cancel request is issued through the jobflow-remote API in the same request. The Runner carries out the actual SLURM cancellation.
- **Notifications:** in-app notifications are created when a status change is observed during synchronization. There are no email notifications, because no email addresses are stored. Completion notifications may therefore be delayed until the next API request that touches the calculation. This limitation is accepted.
- **Administrator reconciliation:** administrators get an explicit "reconcile now" action. It synchronizes all non-terminal calculations within a single request, in bounded batches.

### 2.4 Version Compatibility

The frontend uses **Dash 3.x** (`dash>=3.0,<4`), because it uses the official Crystal Toolkit package. Every `crystal-toolkit` release requires `dash<4.0.0`, up to and including 2026.7.20. Every other frontend package must be compatible with the locked Dash 3 release. Move to Dash 4 only when a `crystal-toolkit` release supports it.

**Crystal Toolkit:**

- Install `crystal-toolkit` in the frontend environment only.
- Use its components for interactive structure visualization. For structures, use `StructureMoleculeComponent`, which provides bonding, coordination polyhedra, a colour legend, and display options such as the unit cell, bonding algorithm, colour scheme and atomic radii.
- Crystal Toolkit components are created once when the app starts, because their ids must be unique. Their callbacks are registered on the app, and their hidden state stores are added to every page layout. Do not use `CrystalToolkitPlugin`: it makes the layout static, while the layout here is built per request. It also loads Bulma and Font Awesome from a CDN; style the components locally instead.
- The backend serves structures as pymatgen `Structure.as_dict()` JSON. The frontend passes them to the component, so it renders them with its own bonding and scene generation.
- The frontend pymatgen version must match the backend and HPC workflow environment.
- Known incompatibility: `crystal-toolkit` 2026.7.20 still calls the pymatgen graph constructors `with_local_env_strategy`, `with_empty_graph` and `with_edges`. Current pymatgen renamed these to `from_*`. The frontend provides aliases until Crystal Toolkit is updated.

**Separate environments:** the frontend and backend use separate Python 3.12 virtual environments with separate requirement files. The frontend environment installs pymatgen, which Crystal Toolkit requires, but not atomate2, jobflow, or jobflow-remote.

Frontend environment (`requirements/frontend.txt`):

| Package | Constraint | Notes |
|---|---|---|
| `dash` | `>=3.0,<4` | Required by `crystal-toolkit`; lock the tested release (3.4.0 at the time of writing) |
| `crystal-toolkit` | `==2026.7.20` | Structure (and later band structure, DOS, phonon) visualization |
| `dash-bootstrap-components` | `>=2.0.4,<3` | Declares `dash>=3.0.4` |
| `plotly` | `>=6,<8` | Lock the tested release (7.1.0 at the time of writing) |
| `dash-mp-components` | `>=0.5.2,<0.6` | React components used by Crystal Toolkit |
| `pymatgen` | same version as the backend | Required by Crystal Toolkit |
| `requests` or `httpx` | current | Backend API client |

Backend environment (`requirements/backend.txt`):

| Package | Constraint | Notes |
|---|---|---|
| `django` | `~=5.2` (LTS) | Django 6.x is acceptable if tested; DRF 3.18 requires Django >=5.2 |
| `djangorestframework` | `~=3.18` | |
| `pymongo` | `>=4.4,<4.11` | Constrained by jobflow-remote 1.0.1 (`<4.11`); atomate2 requires `<=4.19.0` |
| `atomate2[abinit,aims,ase]`, `jobflow`, `jobflow-remote`, `pymatgen`, `emmet-core`, `custodian` | exact versions installed in the HPC workflow environment | Record them with `pip freeze` in the HPC environment and pin the same versions here (atomate2 0.1.7, jobflow 0.4.0, and jobflow-remote 1.0.1 at the time of writing) |
| `mp-api` | compatible with the locked pymatgen | Materials Project search. mp-api 0.47.2 requires pymatgen>=2026.10.24; pin an older mp-api if the HPC lock has an older pymatgen |
| `argon2-cffi` | current | Password hashing |

Rules:
- Generate fully pinned lock files for both environments, for example with `pip-compile` or `uv pip compile`. Never upgrade production packages without testing.
- The versions of the workflow packages (atomate2, jobflow, jobflow-remote, and the custom workflow package) in the backend environment must be identical to those on the HPC. Otherwise flows serialized by the backend may not deserialize on the Runner.
- Re-verify every constraint in this section against PyPI and the installed environment before implementation. The versions above were checked on PyPI at the time of writing.

### 2.5 Head-Node Deployment and Cluster Resource Monitoring

**Deployment topology**

The Django backend runs on the HPC head (login) node, on the same host as the jobflow-remote Runner, or on another head node with the same SLURM client configuration.

- The backend runs under a dedicated, unprivileged service account. Use the same HPC user as the jobflow-remote Runner, so that the backend can query the accounting and live statistics of the platform's own SLURM jobs. Do not run the backend as `root` or as a SLURM administrator.
- The backend is itself a persistent web service on the head node. Its supervision mechanism, port, and exposure must be approved by the HPC administrator, as must the jobflow-remote Runner.
- Expose the backend only through an HTTPS reverse proxy approved by the site. Never expose it directly to the internet on the head node. The Dash frontend may run on the head node or on a separate web host.
- Keep the backend's CPU and memory footprint small: bounded worker count, request timeouts, and no heavy computation on the head node. Run scientific computation only inside SLURM jobs.

**Monitoring is possible, and it is request-driven**

Cluster resource usage can be monitored from the head node with standard read-only SLURM client commands. To stay consistent with 2.3, cluster data is queried only when an API request needs it. No background sampler or time-series collector is added.

| Data | Source | Notes |
|---|---|---|
| Node states (idle, mixed, allocated, down, drained) | `sinfo` | Per node and per partition |
| CPU counts (allocated, idle, other, total) | `sinfo` (`%C` or `--json`) | Cluster-wide and per partition |
| Memory per node (total and free) and CPU load | `sinfo -N` (`%m`, `%e`, `%O`) or `scontrol show node` | Free memory and load are as reported by `slurmd` |
| Partition limits (max walltime, nodes, state) | `sinfo` or `scontrol show partition` | |
| Queue (running and pending jobs, pending reasons) | `squeue` | Aggregated counts; details depend on role (see below) |
| Live usage of running platform jobs (CPU time, RSS) | `sstat` | Only for jobs owned by the service account |
| Accounting of finished jobs (elapsed, TotalCPU, MaxRSS, AllocCPUS, State, ExitCode) | `sacct` | Requires SLURM accounting (`slurmdbd`) |
| Historical cluster utilization for a date range | `sreport` and `sacct` | Requires SLURM accounting; replaces a home-made history collector |

**Integration rules**

- Implement this in a dedicated read-only module (`backend/integrations/slurm_monitoring/`), separate from workflow submission.
- Allow only a fixed allow-list of commands and argument templates. Never interpolate user input into arguments. Parameters such as job IDs, partition names, and dates must be validated against strict patterns or allow-lists first.
- Invoke commands with `subprocess.run([...], shell=False, timeout=...)` with a fixed environment, and use absolute command paths taken from configuration.
- Prefer machine-readable output: use `--json` where the installed SLURM version supports it. Otherwise use fixed `--noheader --parsable2` and `-o`/`--format` templates. Detect the installed SLURM version and the available output modes, and record them in the integration contract.
- Cache query results briefly in MongoDB to protect `slurmctld` from load caused by many concurrent page views. Use a configurable TTL, for example 15–60 seconds, enforced by a TTL index. The cache is filled only on demand.
- Limit query cost: bound `sacct` and `sreport` date ranges, cap the number of returned rows, and apply per-user rate limits to monitoring endpoints.
- Degrade gracefully. If accounting is disabled, a command times out, or SLURM `PrivateData` settings hide information, return a clear "unavailable" or "partial" status for that metric instead of failing the page.
- Cluster monitoring is informational. It must never be used to make scheduler decisions outside SLURM or to bypass jobflow-remote.

**Visibility and privacy**

- **Regular users** see aggregated cluster status only: node state counts, CPU and memory availability per partition, the total number of running and pending jobs, and the resource usage of their own calculations. They never see other users' usernames, job names, or job details.
- **Administrators** additionally see per-node details, the full queue (subject to what SLURM exposes to the service account), platform job accounting, and utilization reports.
- Map SLURM job IDs to application calculations through jobflow-remote records. All platform jobs run under the service account, so per-user attribution comes from application data, not from the SLURM user.

---

## 3. Application Architecture

Implement the application as logically separated components.

### 3.1 Frontend

The Dash frontend provides the user interface.

Responsibilities:
- Authentication screens.
- Dashboard.
- Structure upload and selection.
- Calculation submission.
- Calculation monitoring.
- Results visualization.
- Credit and subscription management.
- User profile management.
- Administrative interface.

### 3.2 Backend API

Django REST Framework provides the application API.

Responsibilities:
- User authentication and authorization.
- User and calculation management.
- Modeling program and property catalogs.
- Calculation validation.
- Parameter validation.
- Resource and credit estimation.
- Workflow planning.
- Workflow submission.
- On-demand workflow status synchronization (see 2.3).
- Results and file access.
- Administrative operations.

### 3.3 Workflow Integration Layer

Create a dedicated integration layer between Django and atomate2/jobflow.

Responsibilities:
- Convert validated user requests into workflow specifications.
- Select the appropriate workflow implementation.
- Construct atomate2/jobflow workflows.
- Select the jobflow-remote worker and resources. Worker names, for example a single-node worker and a multi-node worker, come from configuration, not code.
- Submit workflows through the supported jobflow-remote Python API.
- Tag every submitted flow with the application calculation ID and idempotency key in its metadata, so that it can always be found during reconciliation.
- Track application calculation IDs, jobflow flow and job identifiers, and SLURM job IDs as reported by jobflow-remote.
- Synchronize workflow status on demand from jobflow-remote and jobflow records.
- Handle failures, cancellation, and recovery through the jobflow-remote API.
- Extract and normalize calculation results.

Do not put workflow construction logic directly inside Dash callbacks or Django API views.

The integration layer must not invoke SLURM job-control commands, start subprocesses for job control, or connect to the HPC over SSH. Read-only cluster queries belong exclusively to the cluster monitoring integration (see 2.5).

### 3.4 Database and File Integration

Assume MongoDB collections and GridFS configuration done for atomate2.

The application should:
- Reuse existing atomate2/jobflow records as the source of truth for native workflow execution data.
- Store application-specific users, calculation ownership, configuration, credits, and references in application-specific collections.
- Store file references and metadata without duplicating large calculation files.
- Use the existing GridFS storage for files according to the installed environment's conventions.
- Avoid modifying or duplicating atomate2's native records unnecessarily.

---

## 4. User Interface

The application must have the following primary pages.

### 4.1 Login and Registration

Features:
- User registration: full name, username, company, position, and password. No email.
- Login with username and password, and logout.
- Password reset by an administrator (no self-service reset, because there is no email).
- Session management: JWT access and refresh tokens bound to revocable MongoDB sessions, held in a Dash server-side session cookie (see 2.2).
- Role-based access.
- Account status.

Roles:
- Regular user.
- Administrator.

### 4.2 User Dashboard

The dashboard should display:

- Total calculations.
- Running calculations.
- Queued calculations.
- Completed calculations.
- Failed calculations.
- Available credits.
- Recent calculation activity.
- Recent results.
- Notifications.

Provide searchable and filterable calculation tables.

Calculation table columns:

| Field | Description |
|---|---|
| Calculation ID | Unique application calculation ID |
| Material | Material name or formula |
| Modeling program | VASP, CP2K, etc. |
| Properties | Requested calculation properties |
| Method | Selected computational method |
| Status | Application workflow status |
| Submitted | Submission timestamp |
| Completed | Completion timestamp |
| Credits | Estimated or consumed credits |

Users must only see calculations they own or have explicitly been authorized to access.

### 4.3 Submit Calculation

This is the most important application page.

Build a guided, multi-step calculation submission interface.

#### Step 1: Select a Material

Allow users to:

- Upload a CIF file.
- Upload a POSCAR or CONTCAR file.
- Search for materials through supported external materials databases.
- Select a previously uploaded material.
- Preview the crystal structure.

Use Crystal Toolkit's `StructureMoleculeComponent` for interactive structure visualization (see 2.4). The frontend loads the structure as pymatgen JSON from the backend.

Validate:
- File type.
- File size.
- Structure readability.
- Lattice parameters.
- Atomic species.
- Periodic structure validity.

#### Step 2: Select Modeling Program

Display available computational programs.

Examples:
- VASP.
- CP2K.
- ABINIT.
- FHI-aims.
- Other programs enabled by an administrator.

Important distinction:

A modeling program is the actual computational engine. atomate2 is the workflow automation framework and is not itself a computational engine.

The application must use the appropriate workflow integration for each program.

#### Step 3: Select Calculation Properties

After the user selects a modeling program, dynamically retrieve the properties supported by that program.

Example property categories:

**Electronic properties**
- Static total energy.
- Geometry optimization.
- Band structure.
- Density of states.
- Projected density of states.
- Band gap.

**Structural properties**
- Lattice optimization.
- Elastic tensor.
- Equation of state.

**Vibrational properties**
- Phonon dispersion.
- Phonon density of states.
- Vibrational thermodynamics.

**Advanced properties**
- Dielectric properties.
- Optical properties.
- Piezoelectric properties.
- Molecular dynamics.
- Nudged elastic band calculations.
- Defect calculations.
- Surface and adsorption calculations.

This is an illustrative catalog, not a promise that every property is supported by every program.

Only expose properties that have a validated execution and result-extraction implementation for the selected program and installed environment.

Allow users to select multiple compatible properties in one calculation request.

If a user changes the selected program, clear incompatible selections and reload the available properties, methods, parameters, and profiles.

#### Step 4: Select Calculation Method

Display calculation methods appropriate to the selected program and property.

Examples may include:
- PBE.
- PBEsol.
- SCAN.
- HSE06.
- Other supported exchange-correlation or computational methods.

The available methods must be dynamically defined by the backend.

Do not hardcode the same methods for all computational programs.

#### Step 5: Select Calculation Profile

Provide predefined calculation profiles such as:

- Quick.
- Standard.
- Accurate.
- High accuracy.
- Custom.

Each profile should contain program-specific parameter defaults.

For example, VASP profiles may define INCAR, KPOINTS, and other VASP-related settings, while CP2K profiles must define their own CP2K-specific settings.

Never apply VASP parameters to CP2K or vice versa.

#### Step 6: Custom Parameters

Allow advanced users to modify supported calculation parameters.

For every parameter, display:
- Parameter name.
- Description.
- Default value.
- Recommended value.
- Allowed values or ranges.
- Unit, if applicable.
- Validation rules.

The parameter interface must update dynamically according to:
- Selected modeling program.
- Selected property.
- Selected method.
- Selected calculation profile.

Validate parameters on the backend before submission.

Do not allow arbitrary shell commands or unrestricted execution code.

#### Step 7: Workflow Preview

Before submission, show the user a workflow preview.

Display:
- Requested properties.
- Workflow stages.
- Dependencies between stages.
- Stages that can be shared between properties.
- Compatible existing results that can potentially be reused.
- Expected resource requirements.
- Current availability in the target partition: idle and allocated nodes and CPUs, and the number of pending jobs (see 2.5).
- Estimated runtime.
- Estimated credit cost.

Use a visual workflow DAG.

For example, a band structure request might contain:

1. Structure validation.
2. Geometry optimization, if required.
3. Static self-consistent calculation.
4. Non-self-consistent band structure calculation.
5. Result extraction and visualization.

A phonon request might contain:

1. Structure validation.
2. Geometry optimization.
3. Supercell generation.
4. Displacement calculations.
5. Force collection.
6. Phonon analysis.
7. Result extraction.

#### Step 8: Review and Submit

Show a complete summary of the calculation request.

The user must confirm:
- Material.
- Modeling program.
- Requested properties.
- Methods.
- Calculation profile.
- Custom parameters.
- Resource estimate.
- Credit estimate.

After confirmation:
- Validate the request.
- Check account status and available credits.
- Reserve credits if the credit system is enabled.
- Create the application calculation record.
- Generate the workflow.
- Submit it through the workflow integration layer.
- Return a unique calculation ID.

Submission must be idempotent to prevent duplicate calculations from repeated requests.

### 4.4 Calculation Detail Page

Each calculation must have a dedicated detail page.

Display:

**Calculation information**
- Calculation ID.
- User.
- Material and structure.
- Modeling program and version.
- Requested properties.
- Computational method.
- Calculation profile.
- Parameters.

**Execution information**
- Workflow ID.
- Workflow stages.
- Stage status.
- SLURM job IDs (as recorded by jobflow-remote).
- Queue information (jobflow-remote job state).
- Last status synchronization time.
- Submission timestamp.
- Start timestamp.
- Completion timestamp.
- CPU and memory usage per SLURM job: live values from `sstat` while running, and final values from `sacct` (elapsed time, TotalCPU, MaxRSS, allocated CPUs and nodes, CPU efficiency) when accounting is available.

**Results**
- Total energy.
- Optimized structure.
- Lattice parameters.
- Band gap.
- Electronic bands.
- DOS and PDOS.
- Other property-specific results.

**Files**
- Input files.
- Output files.
- Log files.
- Restart files.
- Parsed result files.

**Diagnostics**
- Error messages.
- Failed workflow stage.
- Convergence information.
- Execution logs.
- Failure classification.

Provide controls to:
- Cancel a calculation.
- Download permitted files.
- View results.
- View workflow history.
- Retry eligible failed calculations.

Sensitive or licensed files, such as VASP POTCAR files, must not be exposed for download unless explicitly authorized.

### 4.5 Results Visualization

Use Plotly and Crystal Toolkit components.

Provide visualization components for supported result types:

- Crystal structures.
- Lattice parameters.
- Geometry optimization convergence.
- Energy convergence.
- Band structures.
- Density of states.
- Phonon dispersion.
- Phonon density of states.
- Elastic properties.
- Dielectric and optical properties.
- Molecular dynamics trajectories.
- Equation-of-state curves.
- NEB energy profiles.
- Other supported property-specific results.

Visualization components should be reusable and should receive normalized result data from backend APIs.

### 4.6 Credits and Subscription

Provide a user-facing credit management page.

Features:
- Current credit balance.
- Available subscription packages.
- Credit purchase.
- Credit transaction history.
- Reserved credits.
- Consumed credits.
- Refund history.

The application should support a configurable pricing model.

Example:
- Static calculation: configurable cost.
- Geometry optimization: configurable cost.
- Band structure: configurable cost.
- Phonon calculation: configurable cost.
- Advanced calculations: configurable cost.

Credit pricing must be managed by administrators, not hardcoded in the frontend.

Use an immutable credit ledger and idempotent credit operations.

Payment processing should use a supported payment provider. Never store raw payment card information.

### 4.7 Account/Profile

Users should be able to:
- View account information: username, role, status, member since, and last login.
- Update profile information: full name, company, and position.
- Change password. This signs out all other sessions.
- View subscription.
- View credit balance.
- View calculation history.

### 4.8 Cluster Status

Provide a cluster status page for all authenticated users (aggregated view; see 2.5 for visibility rules).

Display:
- Node state summary: idle, mixed, allocated, down, and drained.
- CPU usage: allocated, idle, and total, cluster-wide and per partition.
- Memory availability per partition.
- Running and pending job counts, and the most common pending reasons.
- Partition limits, such as maximum walltime and maximum nodes.
- The resource usage of the user's own active calculations.
- The data timestamp, with a manual refresh control. Auto-refresh with `dcc.Interval` runs only while the page is open and respects the cache TTL.

Use Plotly gauges, bar charts, and per-node heatmaps. Show "unavailable" for metrics that SLURM does not expose to the service account.

---

## 5. Administrative Interface

Create a separate administrator interface with role-based access restrictions.

Administrators should be able to manage the application without directly editing database documents.

The administrator interface is part of the Dash frontend and uses the admin REST APIs. The Django admin site (`django.contrib.admin`) is not used, because it requires the ORM.

### 5.1 User Management

Features:
- View registered users.
- Search users by username, full name, company, or position.
- View user details.
- Enable or disable accounts. Disabling revokes all of the user's sessions.
- Reset a user's password (the only password-recovery path). This revokes all of the user's sessions.
- Assign roles.
- View calculation history.
- View credit balances.
- Adjust credits with an audit record.
- View account activity.

### 5.2 Modeling Program Management

Create an administrative registry for computational programs.

For each program, configure:
- Program name.
- Unique program identifier.
- Description.
- Enabled or disabled status.
- Installed version information.
- Supported calculation properties.
- Supported methods.
- Parameter schemas.
- Available profiles.
- Workflow implementation identifier.
- Resource constraints.
- Validation status.

The web application should consume program configuration through the backend.

Actual executable paths, module names, licenses, and HPC installation details are maintained outside this project by the HPC administrator. The application may read relevant integration configuration but must not attempt to install or configure computational software.

### 5.3 Property Management

Administrators must be able to manage the calculation property catalog.

For each property, define:
- Property name.
- Unique property identifier.
- Description.
- Category.
- Supported modeling programs.
- Supported methods.
- Workflow implementation.
- Required input data.
- Prerequisite stages.
- Parameter schema.
- Available profiles.
- Resource estimation rules.
- Credit pricing.
- Expected output types.
- Visualization types.
- Enabled or disabled status.
- Validation and maturity status.

A property must not be published for users until its workflow implementation has been validated.

### 5.4 Calculation Management

Administrators should be able to:
- View all calculations.
- Filter by user, program, property, status, and date.
- View workflow details.
- View SLURM job information (IDs from jobflow-remote; live and accounting data from `sstat` and `sacct`).
- View execution logs.
- Run "reconcile now" to synchronize all non-terminal calculations.
- Cancel eligible calculations.
- Retry eligible calculations.
- Inspect failed stages.
- Review resource consumption.
- Review credit consumption.

### 5.5 Workflow Management

Provide administrative tools for:
- Viewing workflow definitions.
- Enabling or disabling workflow implementations.
- Configuring property dependencies.
- Reviewing workflow stages.
- Viewing workflow execution history.
- Reviewing failure and recovery information.
- Managing workflow implementation versions.

Workflow implementation code must remain in version-controlled Python modules. Do not store executable Python code in MongoDB or allow administrators to enter arbitrary code through the web interface.

### 5.6 Resource and Credit Management

Administrators can configure:
- Credit prices.
- Resource estimation policies.
- User resource limits.
- Maximum calculation walltime.
- Maximum CPU and memory requests.
- Calculation concurrency limits.
- User submission limits.

These are application policies. Actual HPC partition and scheduler constraints remain controlled by the HPC environment and the jobflow-remote worker configuration.

### 5.7 Cluster Resource Monitoring

Provide an administrator cluster monitoring view (see 2.5) with:
- A per-node table: state, allocated and total CPUs, total and free memory, CPU load, and partitions.
- A full queue view: running and pending jobs, pending reasons, and requested resources, as far as SLURM exposes them to the service account. Highlight platform jobs and link them to application calculations.
- Platform resource consumption for a selectable, bounded date range: CPU-hours, node-hours, and memory, by user, program, and property. It is computed from `sacct` and mapped to application calculations.
- Cluster utilization reports from `sreport` for a selectable, bounded date range.
- Efficiency indicators for completed platform jobs: requested versus used CPU time and memory, to help tune resource estimation policies (5.6).
- Health indicators for the monitoring integration: detected SLURM version, whether accounting is available, the last query error, and the cache age.

All of this is read-only. No admin action in the web interface may change SLURM state directly.

### 5.8 Audit Logs

Record important administrative operations:
- User account changes.
- Role changes.
- Credit adjustments.
- Program configuration changes.
- Property configuration changes.
- Workflow publication changes.
- Calculation cancellation.
- Calculation retry.
- Pricing changes.

---

## 6. Workflow Planning and Execution

This is the central integration capability of the application.

### 6.1 Calculation Request Processing

When a user submits a calculation:

1. Authenticate the user.
2. Verify calculation ownership and permissions.
3. Validate the uploaded or selected structure.
4. Validate the selected modeling program.
5. Validate requested properties.
6. Validate methods and parameters.
7. Resolve prerequisites.
8. Generate a workflow plan.
9. Detect compatible stages that can be shared.
10. Identify eligible reusable results.
11. Estimate resources and credits.
12. Check user limits and available credits.
13. Create a durable calculation submission record.
14. Construct the atomate2/jobflow workflow.
15. Submit it through the jobflow-remote Python API, tagged with the calculation ID and idempotency key.
16. Record the jobflow flow and job identifiers.
17. Return the calculation ID. The HTTP request ends here, and steps 18–21 happen in later requests.
18. On later API requests, synchronize status from jobflow-remote and jobflow records, including SLURM job IDs once the Runner has submitted them.
19. Retrieve and normalize results once outputs are fully persisted, not merely when VASP has finished.
20. Update the calculation status.
21. Settle or refund reserved credits idempotently, according to the configured policy, when a terminal state is first observed.

### 6.2 Workflow Construction

Implement a central workflow planner.

It should support multiple requested properties in one submission.

For example, if a user requests both band structure and DOS, shared prerequisite stages should be executed once when compatible.

The planner must construct a directed acyclic graph (DAG) representing the workflow.

Use atomate2 integrations where supported by the installed environment.

For programs without a suitable atomate2 integration, use a separate validated program adapter and jobflow workflow implementation.

Do not assume every modeling program supports every property through atomate2.

### 6.3 Program Adapter Interface

Create a consistent interface for computational program integrations.

An adapter should provide:
- Program identification.
- Supported properties.
- Supported methods.
- Parameter schema.
- Input validation.
- Input generation.
- Workflow construction.
- Resource estimation.
- Output parsing.
- Result normalization.
- Software and calculation provenance.

Each program must have its own implementation and parameter definitions.

#### Default program catalog (atomate2 0.1.7)

`manage.py seed_catalog` loads the programs below. They come from the integrations in the installed atomate2 release (see https://github.com/materialsproject/atomate2). Every property starts as `testing` and is shown to users in production only after it has been validated on the cluster (5.3). Administrators can disable any program, property or method.

| Program | Properties | Methods | HPC prerequisites |
|---|---|---|---|
| VASP | Geometry optimization, static energy, band structure, DOS, phonons, elastic tensor, equation of state, dielectric and piezoelectric tensors (DFPT), optical properties | PBE, PBEsol, r²SCAN, HSE06 (hybrids: static, band structure, DOS, optics only; no DFPT for r²SCAN or hybrids) | VASP licence and binary, POTCARs |
| CP2K | Geometry and cell optimization, static energy, band structure, DOS | PBE (GTH pseudopotentials, MOLOPT basis sets) | CP2K binary, basis and potential data files |
| ABINIT | Geometry optimization, static energy, band structure, DOS | PBE, PBEsol (PseudoDojo pseudopotentials) | ABINIT binary, abipy manager configuration, PseudoDojo tables |
| FHI-aims | Geometry optimization, static energy, band structure, phonons, elastic tensor, equation of state | PBE, PBEsol; basis level light, intermediate or tight | FHI-aims licence and binary, `AIMS_SPECIES_DIR` |
| ML force fields | Geometry optimization, static energy, phonons, elastic tensor, equation of state | MACE-MP-0, CHGNet, M3GNet | `mace-torch`, `chgnet`, `matgl` in the workflow environment (single-process jobs) |

Notes:

- atomate2 also contains integrations that are not offered, because they do not fit uploaded crystal structures or need inputs the platform does not collect: Q-Chem and OpenMM (molecules), LAMMPS (force-field files), and JDFTx. AMSET transport and LOBSTER bonding analysis are VASP post-processing workflows that can be added later as VASP properties.
- Each program can name a jobflow-remote `exec_config` (`execution.exec_config` in its catalog document) for its compute jobs, for example to load the program's environment modules.
- Shared stages are planned once within a program. For example, VASP band structure, DOS and optics share one static run, and phonons, elastic, equation of state and dielectric share one relaxation. atomate2's own initial relaxations are disabled.

### 6.4 Result Reuse

The workflow planner may reuse compatible completed calculation stages.

Reuse must consider:
- Exact structure and structural configuration.
- Program and version.
- Exchange-correlation functional.
- Pseudopotential or basis set.
- Hubbard U settings.
- Spin configuration.
- K-point mesh.
- Plane-wave cutoff or equivalent basis settings.
- Convergence criteria.
- Smearing settings.
- Relevant workflow parameters.
- Software and workflow versions.

Never reuse results solely because two structures have the same chemical formula.

### 6.5 Workflow Status

Maintain application-level workflow statuses:

- Draft.
- Submitted.
- Validating.
- Queued.
- Running.
- Partially completed.
- Completed.
- Failed.
- Cancellation requested.
- Cancelled.
- Recovery required.

Application statuses are derived from jobflow-remote and jobflow state during on-demand synchronization (see 2.3). Document the mapping from jobflow-remote job and flow states to application statuses for the installed jobflow-remote release. Apply status transitions with conditional atomic updates, so that concurrent synchronizations cannot move a calculation backwards or settle it twice.

Keep workflow status separate from scientific outcome.

Scientific outcome categories may include:
- Success.
- Partial success.
- Input error.
- Convergence error.
- Execution error.
- Out of memory.
- Walltime exceeded.
- Numerical instability.
- Missing dependency.
- Post-processing error.
- Unknown/internal error.

---

## 7. MongoDB Application Data Design

Use the existing MongoDB deployment.

Do not recreate atomate2/jobflow databases, collections, or GridFS buckets.

Before development, inspect the existing MongoDB configuration and document the collections and storage conventions that the application must integrate with.

Create only the application-specific collections that are needed and do not conflict with existing collections.

Possible application collections include:

- `app_users`
- `app_user_profiles`
- `app_calculations`
- `app_materials`
- `app_modeling_programs`
- `app_properties`
- `app_methods`
- `app_profiles`
- `app_workflow_references`
- `app_credit_accounts`
- `app_credit_ledger`
- `app_subscriptions`
- `app_payments`
- `app_notifications`
- `app_audit_logs`
- `app_auth_sessions` (JWT login sessions with the current refresh-token `jti`, TTL index)
- `app_idempotency_keys` (unique index, TTL index)
- `app_rate_limits` (throttle counters, TTL index)
- `app_cluster_cache` (short-lived SLURM query results, TTL index)

These are proposed names, not mandatory names. Inspect the existing database before creating collections.

Create the indexes that the application needs (unique, TTL, and query indexes) with an explicit, idempotent index-setup script. Index setup is the only schema operation, because there are no ORM migrations. It must only ever touch application collections.

Store references to native atomate2/jobflow workflow records rather than duplicating those records.

Use GridFS for application file access through the existing storage configuration. Preserve existing atomate2 file references and metadata conventions.

Do not introduce PostgreSQL, SQLite, Redis, or another mandatory database or message broker.

---

## 8. REST API Design

Create versioned REST APIs using Django REST Framework.

### Authentication

- `POST /api/v1/auth/register/` (username, password, full name, company, position)
- `POST /api/v1/auth/login/` (returns the JWT access and refresh tokens)
- `POST /api/v1/auth/refresh/` (rotates the refresh token)
- `POST /api/v1/auth/logout/` (revokes the session)
- `GET /api/v1/auth/me/`
- `PATCH /api/v1/auth/me/` (full name, company, and position only)
- `POST /api/v1/auth/change-password/`

Password resets are performed by administrators (see 5.1). There are no email-based endpoints.

### Health, Dashboard, and Notifications

- `GET /api/v1/health/` (no authentication; reports MongoDB reachability only)
- `GET /api/v1/dashboard/summary/`
- `GET /api/v1/notifications/`
- `POST /api/v1/notifications/mark-read/`

### Materials

- `POST /api/v1/materials/upload/`
- `GET /api/v1/materials/search/`
- `GET /api/v1/materials/`
- `GET /api/v1/materials/{material_id}/`
- `GET /api/v1/materials/{material_id}/structure/` (pymatgen structure JSON, rendered by Crystal Toolkit in the frontend)

### Modeling Programs

- `GET /api/v1/modeling-programs/`
- `GET /api/v1/modeling-programs/{program_id}/`
- `GET /api/v1/modeling-programs/{program_id}/properties/`
- `GET /api/v1/modeling-programs/{program_id}/methods/`
- `GET /api/v1/modeling-programs/{program_id}/profiles/`
- `GET /api/v1/modeling-programs/{program_id}/parameters/{property_id}/`

### Calculation Submission

- `POST /api/v1/calculations/validate/`
- `POST /api/v1/calculations/estimate/`
- `POST /api/v1/calculations/plan/`
- `POST /api/v1/calculations/submit/`
- `GET /api/v1/calculations/`
- `GET /api/v1/calculations/{calculation_id}/`
- `POST /api/v1/calculations/{calculation_id}/cancel/`

### Results and Files

- `GET /api/v1/calculations/{calculation_id}/results/`
- `GET /api/v1/calculations/{calculation_id}/files/`
- `GET /api/v1/calculations/{calculation_id}/files/{file_id}/download/`
- `GET /api/v1/calculations/{calculation_id}/structures/`
- `GET /api/v1/calculations/{calculation_id}/bands/`
- `GET /api/v1/calculations/{calculation_id}/dos/`
- `GET /api/v1/calculations/{calculation_id}/resource-usage/`

### Cluster Status

- `GET /api/v1/cluster/summary/` (aggregated node, CPU, memory, and queue counts)
- `GET /api/v1/cluster/partitions/` (per-partition availability and limits)
- `GET /api/v1/admin/cluster/nodes/` (admin only)
- `GET /api/v1/admin/cluster/queue/` (admin only)
- `GET /api/v1/admin/cluster/usage/?start=&end=` (admin only; bounded range)
- `GET /api/v1/admin/cluster/health/` (admin only; monitoring integration status)

### Credits and Subscriptions

- `GET /api/v1/credits/balance/`
- `GET /api/v1/credits/transactions/`
- `GET /api/v1/subscriptions/packages/`
- `POST /api/v1/payments/create/`
- `POST /api/v1/payments/webhook/`

### Administrator APIs

Provide protected APIs for:
- User management.
- Modeling program management.
- Property management.
- Method management.
- Profile management.
- Workflow management.
- Calculation management.
- Calculation reconciliation (`POST /api/v1/admin/calculations/reconcile/`).
- Credit management.
- Pricing management.
- Audit logs.

`GET` endpoints for calculations perform on-demand status synchronization, subject to the minimum interval (see 2.3).

---

## 9. Security and Reliability

Implement production-quality security.

Requirements:
- Authentication and role-based authorization.
- Strict user ownership checks.
- Admin-only administrative APIs.
- HTTPS deployment support.
- Secure password handling.
- CSRF protection where applicable.
- Secure session management.
- Input validation.
- Structure file validation.
- Safe file upload and download.
- Protection against path traversal.
- No arbitrary user shell commands.
- No unrestricted Python execution.
- No SLURM job-control commands and no SSH from the backend. The only subprocesses allowed are the allow-listed, read-only SLURM queries in the cluster monitoring integration, run with `shell=False`, fixed argument templates, validated parameters, and timeouts.
- Head-node hardening: an unprivileged service account, a reverse proxy, bounded resource usage, and no direct internet exposure.
- No disclosure of other HPC users' job details to regular users.
- Configurable resource and submission limits.
- MongoDB access restricted to backend services.
- GridFS authorization checks.
- Audit logging.
- API rate limiting (MongoDB-backed).
- Secure secrets management.
- Backup and recovery procedures.

Treat all uploaded files and user-provided parameters as untrusted input.

### Submission reliability

The application must not assume that an HTTP request and a jobflow-remote submission are one atomic operation.

Implement:
- Durable submission intent records, written before the flow is submitted.
- Idempotency keys, enforced by a unique index.
- Submission state tracking, for example `pending`, `submitting`, `submitted`, and `failed`.
- Retry-safe submission handling.
- Reconciliation for uncertain submission outcomes. If a request was interrupted after submission began, the next request that touches the calculation (a client retry with the same idempotency key, a detail view, or an admin reconcile) must look up the jobflow-remote queue by the calculation ID in the flow metadata before deciding whether to submit again.
- Recovery for interrupted application processes, entirely request-driven, with no background recovery process.

Avoid duplicate jobflow-remote flows, and therefore duplicate SLURM jobs, when an API request is repeated or a service restarts.

---

## 10. Application Configuration

Keep application configuration separate from source code.

Use environment variables or protected configuration files for:
- Django secret key.
- MongoDB connection settings.
- Existing GridFS bucket configuration.
- atomate2/jobflow integration settings.
- jobflow-remote project name, worker names, and the path to the project configuration.
- The minimum status-synchronization interval.
- Cluster monitoring: absolute SLURM command paths, the command timeout, the cache TTL, the maximum `sacct`/`sreport` date range and row count, the partitions to display, and whether `slurmrestd` is used.
- API configuration.
- Authentication settings: the JWT signing key, issuer, audience, access and refresh lifetimes, and the refresh-reuse grace window.
- Payment provider credentials.
- Application logging.
- Feature flags.

Do not hardcode passwords, database credentials, API tokens, or cluster-specific settings.

The application should support development, testing, and production configurations.

---

## 11. Recommended Project Structure

Organize the project into maintainable modules.

```text
materials_platform/
│
├── frontend/
│   ├── app.py
│   ├── layouts/
│   ├── pages/
│   ├── components/
│   ├── callbacks/
│   ├── assets/
│   └── api_client/
│
├── backend/
│   ├── manage.py
│   ├── config/
│   ├── apps/
│   │   ├── authentication/
│   │   ├── users/
│   │   ├── materials/
│   │   ├── modeling_programs/
│   │   ├── properties/
│   │   ├── calculations/
│   │   ├── workflow_management/
│   │   ├── results/
│   │   ├── credits/
│   │   ├── subscriptions/
│   │   └── administration/
│   │
│   ├── common/
│   │
│   ├── integrations/
│   │   ├── mongodb/
│   │   ├── gridfs/
│   │   ├── atomate2/
│   │   ├── jobflow/
│   │   ├── jobflow_remote/
│   │   ├── slurm_monitoring/
│   │   └── materials_databases/
│   │
│   └── workflow_engine/
│       ├── planner/
│       ├── dag/
│       ├── registry/
│       ├── adapters/
│       │   ├── vasp/
│       │   ├── cp2k/
│       │   └── other_programs/
│       ├── execution/
│       ├── status_sync/
│       ├── recovery/
│       └── result_processing/
│
├── shared/
│   ├── schemas/
│   ├── enums/
│   └── utilities/
│
├── tests/
│   ├── frontend/
│   ├── backend/
│   ├── integrations/
│   └── workflows/
│
├── docs/
│
├── requirements/
│   ├── frontend.txt
│   ├── frontend.lock
│   ├── backend.txt
│   └── backend.lock
│
├── .env.example
└── README.md
```

Adjust the structure as needed, but preserve clear separation between the frontend, backend, workflow engine, and external integrations.

---

## 12. Development Strategy

Develop the application incrementally.

### Phase 1: Application Foundation

- Create the project structure, with separate frontend and backend environments and lock files.
- Verify version compatibility (see 2.4), including Crystal Toolkit under the locked Dash 3 release.
- Implement the Django REST backend with `DATABASES = {}`.
- Implement the Dash frontend.
- Implement MongoDB-backed authentication, tokens, sessions, and throttling.
- Connect to the existing MongoDB and create the application index-setup script.
- Create application-specific repository and service layers.
- Implement basic dashboard.

### Phase 2: Materials and Calculation Submission

- Implement structure upload.
- Implement structure preview.
- Implement modeling program registry.
- Implement property registry.
- Implement methods and profiles.
- Implement parameter schemas.
- Implement calculation validation.
- Implement calculation estimation.

### Phase 3: Workflow Integration

- Implement workflow planner.
- Implement DAG construction.
- Implement program adapter interface.
- Integrate an existing atomate2/jobflow workflow.
- Implement jobflow-remote submission integration.
- Implement on-demand status synchronization.
- Implement cancellation and request-driven recovery and reconciliation.
- Implement the read-only SLURM monitoring integration (version detection, allow-listed queries, parsing, MongoDB cache) and the cluster status page.
- Implement per-calculation resource usage from `sstat` and `sacct`.

### Phase 4: Results and Visualization

- Implement result retrieval.
- Implement result normalization.
- Implement calculation detail pages.
- Implement file browser.
- Implement structure visualization.
- Implement Plotly result visualization.

### Phase 5: Credits and Subscriptions

#- Implement credit accounts.
#- Implement credit ledger.
# - Implement reservation and settlement.
# - Implement subscription packages.
# - Integrate payment provider.

### Phase 6: Administration

- Implement program administration.
- Implement property administration.
- Implement method and profile administration.
- Implement workflow administration.
- Implement user management.
- Implement credit and pricing management.
- Implement the admin cluster monitoring view and usage reports.
- Implement audit logs.

### Phase 7: Testing and Production Readiness

- Unit tests.
- API tests.
- Workflow integration tests.
- Authorization tests.
- Submission idempotency tests.
- Failure and recovery tests.
- File access security tests.
- Load and concurrency tests.
- Production deployment documentation.

---

## 13. Instructions for Claude AI / Cursor

Act as a senior scientific software architect and full-stack Python developer with experience in computational materials science, Django, Dash, atomate2, jobflow, and jobflow-remote integration.

Follow these instructions throughout development:

1. Build the web application only. Do not implement MongoDB, atomate2, jobflow, jobflow-remote Runner, VASP, CP2K, or HPC installation procedures.
2. Treat these systems as externally installed and configured dependencies.
3. Inspect the existing Python environment and installed package versions before implementing integrations.
4. Inspect the existing atomate2/jobflow/jobflow-remote configuration and MongoDB storage conventions before accessing their data.
5. Reuse existing atomate2/jobflow collections and existing GridFS storage.
6. Never drop, clear, recreate, or overwrite existing scientific workflow data.
7. Do not introduce PostgreSQL, SQLite, Redis, or another required database or message broker. Do not use the Django ORM.
8. Do not add background workers, schedulers, cron jobs, or polling threads to the backend. All backend work happens inside HTTP requests (see 2.3).
9. Never call SLURM job-control commands or connect to the HPC over SSH from the backend. Submit and cancel only through the jobflow-remote API. Use read-only SLURM queries only inside the cluster monitoring integration, following the rules in 2.5.
10. Keep Dash on ~4.0, and keep all frontend packages compatible with it (see 2.4).
11. Keep Dash, Django, workflow planning, and program integrations logically separate.
12. Use Django REST APIs as the only interface between Dash and backend application services.
13. Use PyMongo for MongoDB application persistence.
14. Use atomate2 integrations only when the installed implementation actually supports the requested workflow.
15. Do not invent unsupported properties, methods, or workflow implementations.
16. Keep program-specific parameter schemas separate.
17. Implement validation on the backend, not only in the frontend.
18. Build workflows through a central workflow planner.
19. Share compatible prerequisite stages across multi-property requests.
20. Track application calculation IDs separately from native workflow IDs and SLURM job IDs.
21. Implement durable submission tracking, idempotency, and recovery.
22. Never expose arbitrary shell execution or Python code execution to users.
23. Use version-controlled Python modules for workflow implementation code.
24. Implement role-based authorization for every protected endpoint.
25. Write tests for every major application component.
26. Document assumptions and integration contracts.
27. Build incrementally and keep the application runnable after each development phase.

Before implementing each integration, inspect the installed API and confirm its actual behavior. Do not assume that APIs or examples from another atomate2/jobflow version are compatible.

The final application should provide a professional, reliable, extensible web interface through which materials scientists can submit and manage computational materials modeling calculations on an existing HPC cluster without needing direct command-line access.
