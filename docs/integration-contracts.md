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

## 3. REST API implemented in Phase 1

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
| `GET /api/v1/notifications/`, `POST /api/v1/notifications/mark-read/` | access JWT | |

Error format: `{"error": {"code": "...", "message": "...", "details": {...} | null}}`.

## 4. Versions verified (2026-11-22)

- Dash 4.5.1, dash-bootstrap-components 2.0.4, plotly 7.1.0, dash-mp-components 0.5.2.
  - `CrystalToolkitScene` imports, serializes, and its JS bundle is served under Dash 4.5.1.
  - Visual confirmation in a browser is still needed: open `/dev/scene-check`.
- Django 5.2.19, DRF 3.18.3, PyJWT 2.15.1, pymongo 4.10.1 (kept below 4.11 for jobflow-remote 1.0.1).
- MongoDB 8.0.38 for local development.
- The `crystal-toolkit` package is not used: every release requires `dash<4`.

## 5. Open items for later phases

- Read the jobflow-remote project configuration and the jobstore collection names (Phase 3).
- Map jobflow-remote states to `WorkflowStatus` for the installed release (Phase 3).
- Detect the SLURM version and whether accounting is available on the head node (Phase 3/4).
- Add an admin API and UI for password resets and enabling or disabling accounts (Phase 6).
