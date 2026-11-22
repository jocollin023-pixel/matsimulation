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
  The logical names are defined in `integrations/mongodb/collections.py`.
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
- **Scene:** the backend builds the scene JSON for `CrystalToolkitScene`
  (spheres, unit-cell lines, half-bond cylinders) with pymatgen, without the
  `crystal-toolkit` package.

### Catalog rules

- **Seeding:** `manage.py seed_catalog` loads the version-controlled defaults from
  `workflow_engine/adapters/vasp/catalog.py`. Existing documents are left
  unchanged unless `--update` is passed.
- **Program visibility:** a program is usable only when it is `enabled` and its
  `workflow_implementation` names an adapter registered in
  `workflow_engine/adapters/registry.py`.
- **Property visibility:** a property is visible when it is `enabled` and has
  `validation_status == "validated"`. `CATALOG_INCLUDE_UNVALIDATED` (development
  only) also shows unvalidated properties, flagged in the UI and returned as a
  validation warning. Every seeded property is `testing` until Phase 3 validates it on the cluster.
- **Parameters:**
  - Parameters are declared per program (`parameter_schema`), each with `applies_to` property IDs.
  - Undeclared parameters are rejected.
  - Values are type-checked and range-checked.
  - Non-Custom profiles reject any change from their defaults.

### Estimation model (VASP)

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
    header. Dash 4's renderer sends this header automatically.
  - An Origin check applies to every state-changing request.
  - The token is rotated on login.
- **Account enumeration:** a failed login returns the same error and takes
  similar time, whether or not the username exists.

## 3. REST API implemented in Phases 1–2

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
| `GET /api/v1/materials/` and `{id}/`, `{id}/structure/`, `{id}/scene/` | access JWT | Owner only; other users' materials return 404 |
| `GET /api/v1/modeling-programs/` and `{program}/` | access JWT | Usable programs with at least one visible property |
| `GET /api/v1/modeling-programs/{program}/properties/`, `methods/?properties=a,b`, `profiles/` | access JWT | Methods are filtered to those that support every selected property |
| `GET /api/v1/modeling-programs/{program}/parameters/?properties=a,b&profile=p` and `parameters/{property}/` | access JWT | Merged schema, with defaults resolved from the profile, plus `editable` |
| `POST /api/v1/calculations/validate/` | access JWT | `{material_id, program_id, properties[], method_id, profile_id, parameters{}}` → `{valid, errors[], warnings[], request}` |
| `POST /api/v1/calculations/estimate/` | access JWT | The validation report plus `estimate` (stages, total core-hours, runtime, credits) |
| `GET /api/v1/notifications/`, `POST /api/v1/notifications/mark-read/` | access JWT | |

Error format: `{"error": {"code": "...", "message": "...", "details": {...} | null}}`.

## 4. Versions verified (2026-11-22)

- Dash 4.5.1, dash-bootstrap-components 2.0.4, plotly 7.1.0, dash-mp-components 0.5.2.
  - `CrystalToolkitScene` imports, serializes, and its JS bundle is served under Dash 4.5.1.
  - Visual confirmation in a browser is still needed: open `/dev/scene-check`.
- Django 5.2.19, DRF 3.18.3, PyJWT 2.15.1, pymongo 4.10.1 (kept below 4.11 for jobflow-remote 1.0.1).
- pymatgen 2026.10.24 for development. In Phase 3, pin it to the version installed on the HPC.
- MongoDB 8.0.38 for local development.
- The `crystal-toolkit` package is not used: every release requires `dash<4`.

## 5. Open items for later phases

- Read the jobflow-remote project configuration and the jobstore collection names (Phase 3).
- Map jobflow-remote states to `WorkflowStatus` for the installed release (Phase 3).
- Detect the SLURM version and whether accounting is available on the head node (Phase 3/4).
- Add an admin API and UI for password resets and enabling or disabling accounts (Phase 6).
- Materials search in external databases (`GET /materials/search/`, for example Materials
  Project). Needs a decision on API keys and outbound network access from the head node.
- Workflow preview DAG and the submit button (Phase 3). The estimate stages already
  carry `depends_on`, which the DAG will use.
- Calibrate the estimation coefficients against real accounting data.
