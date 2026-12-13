# matsimulation — Revision Spec v2

You are extending matsimulation, a materials-simulation web app. Read `README.md`,
`docs/project overview/architecture.md`, `webapp.md` and `docs/project overview/integration-contracts.md` before
starting. Keep the existing layering and conventions:

- Frontend: Dash 3 + Crystal Toolkit (`frontend/`). It talks to the backend only via `frontend/api_client/client.py`.
- Backend: Django 5.2 + DRF (`backend/`). No ORM; MongoDB via pymongo (`backend/integrations/mongodb/`, collections `app_*`).
- Request path: `views.py` → service → `repository.py` → `backend/workflow_engine/` (pure Python, no Django) / `backend/integrations/` (pure Python, no Django).
- Execution: atomate2/jobflow flows submitted through jobflow-remote (`backend/integrations/jobflow_remote/gateway.py`) to SLURM.
- Shared enums live in `shared/enums.py`.

Work in the phases below, in order. Each phase must leave the app working, with
tests in `tests/backend` / `tests/frontend`, and with `README.md` / `docs/` updated.
If a requirement is ambiguous, state your assumption in the PR/commit description
rather than guessing silently.

---

## Phase A — Platform and extensible architecture

### A1. Environment
- Mainly ubuntu. But windows is available.

### A2. Pluggable service architecture
Today the only "service" is calculations. More are coming (database exploration,
running user Python code, others not yet defined), so generalize the flow:

    user → frontend page → REST API → Service → Engine → Service → response → user

- Define a `Service` contract: id, name, required role, API routes, frontend page(s),
  and the engine(s) it uses. Register services in a registry (mirror the pattern of
  `backend/workflow_engine/adapters/registry.py`).
- Move calculations onto this contract without changing behavior. It becomes the reference implementation.
- Define an `Engine` contract for execution back-ends (jobflow-remote/SLURM today;
  e.g. a sandboxed Python runner later). Engines must not import Django.
- The frontend navigation is built from the registry, so a new service appears when it is registered.
- Deliverable: `docs/project overview/adding-a-service.md`, with a minimal "hello" example service used in tests.

---

## Phase B — Roles, approval, messaging

### B1. Roles
- Extend `UserRole` in `shared/enums.py` to `user`, `expert`, `admin`. Update
  `backend/apps/users/domain.py`, the permissions and the admin user pages so admins can assign roles.
- Permissions:
  - user: submit requests (subject to approval), view own jobs/results.
  - expert: submit without approval and see the results users share with them. [ASSUMPTION — confirm]
  - admin: everything, including approving requests and managing roles.

### B2. Approval gate
- A calculation submitted by a `user` enters a new status `pending_approval` (add it to
  `WorkflowStatus`). It is not sent to jobflow-remote until an admin approves it.
- Admin approval queue page: approve, or reject with a reason. The submitter is notified via
  `backend/apps/notifications/`.
- Approval and rejection are written to the existing audit log. The submitter can cancel a pending request.
- Submissions stay idempotent (`submission_service.py`).

### B3. Messaging
- New app `backend/apps/messaging/`: 1:1 conversations with text messages, unread
  counts and optional links to a calculation/result.
- Allowed directions: user→expert, expert→expert, user→admin, expert→admin (replies always allowed).
  user→user is not allowed.
- Delivery by polling (no websockets for now). New messages also raise a notification.
- Frontend: an inbox page and a "message an expert about this result" action on result pages.

---

## Phase C — Automatic workflow improvements

### C1. Results browser and export
- A results list page with search/filter by formula, elements, program, property, status,
  date and owner (admin/expert scope). Server-side pagination.
- Export from a single result, and in bulk from a selection:
  JSON (full normalized result), CIF (final structure) and CSV (headline scalar values, one row per job).
- Reuse `results_service.py` / `results/normalize.py`, and add the export endpoints under `/api/v1/calculations/`.

### C2. Job lifecycle UX
- Submit, monitor, cancel and retry already exist. Surface them consistently on a "My jobs" page with live status.
- Map raw failures (SLURM, jobflow-remote, code-level errors) to readable messages
  ("Out of walltime: increase time limit or use a smaller k-mesh") with an expandable raw log.
  Put the mapping table in `workflow_engine/status.py` or a sibling module.

### C3. Batch calculations
- Submit one calculation configuration over many structures (multi-file upload, a zip of CIF/POSCAR files, or a list of DB IDs).
- A batch is a parent record with child jobs. Show aggregate progress, and allow cancel/retry for
  failed children or the whole batch. The approval gate applies once per batch.
- Validate every structure up front and report per-structure errors before submission.

### C4. Import from the external materials database
- The database is a separate project. Integrate only via its HTTP API, in a new
  `backend/integrations/materials_db/` client (no Django imports, timeouts, retries, fake for tests).
- Base URL and API key come from deployment variables (document them in `docs/project overview/deployment-variables.md`).
- UI: "Import by ID" (single or a list) → preview the structure → use in a calculation or a batch.
- [NEEDS INPUT: API spec of the database project — endpoint paths, auth, response format.]

### C5. Quantum ESPRESSO via QEpy
- Add a QE adapter at `backend/workflow_engine/adapters/qe/` (`adapter.py`, `catalog.py`,
  `workflow.py`), following the existing adapters. Use QEpy
  (https://github.com/Quantum-MultiScale/QEpy) to drive pw.x from jobflow jobs.
- Initial scope: relax, static (SCF), band structure, DOS.
- Pseudopotential library config and worker requirements go in `requirements/worker*`. Document the
  build of QE+QEpy on the cluster in `HPC-environment.md`.

---

## Phase D — Manual (custom) workflows
- Users build a workflow as a DAG of steps. Each step picks a program, has an input file
  edited by hand (with a syntax-highlighted editor, prefilled from a template), and declares
  which outputs it takes from upstream steps (e.g. relaxed structure, charge density).
- Validate the DAG (acyclic, inputs satisfied) with `backend/workflow_engine/dag.py`.
- Save, name, version, duplicate and reuse workflows. Optionally share them with experts.
  Running a saved workflow follows the same approval and lifecycle rules as Phase B/C.
- Hand-edited inputs are executed as given. Show a clear warning that validation is limited.

---

## Phase E — Tools page
- **Structure editor** (Crystal Toolkit + pymatgen): load from upload, DB ID or a previous result;
  substitute elements / change composition, build supercells, create vacancy, substitution
  and interstitial defects. Preview in 3D and export as CIF/POSCAR/JSON, or send to a calculation.
- **Plotter**: plot band structure + DOS and phonon band structure + phonon DOS from a stored result,
  or from an uploaded JSON file (pymatgen `BandStructure`/`Dos`/`PhononBandStructure`/`PhononDos`
  serializations). Reuse the existing Plotly plotting code in `frontend/components/results.py`.
- The Tools page is registered as a service through the Phase A2 contract.

---

## Out of scope (for now)
- Credits/billing (former Phase 5).
- Running arbitrary user Python code and DB exploration services. Only the extension points are built in A2.
- Real-time chat (websockets).