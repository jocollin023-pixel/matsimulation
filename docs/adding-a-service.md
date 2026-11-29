# Adding a service

A **service** is one user-facing feature of the platform. Calculations is the first one;
others (database exploration, running Python code, ...) will follow. Every service follows the
same path:

```
user → frontend page → REST API (the service's urls.py) → service module → engine → response
```

Two registries make this pluggable:

| Registry | Where | Holds |
|---|---|---|
| Services | `backend/services/` (Django) | `ServiceDescriptor`s listed in `settings.PLATFORM_SERVICES` |
| Engines | `backend/engines/` (no Django) | factories for the back-ends that do the work |

## The contracts

**`ServiceDescriptor`** (`backend/services/base.py`):

| Field | Meaning |
|---|---|
| `id`, `name`, `description` | identity, shown by `GET /api/v1/services/` |
| `required_role` | lowest role that sees the service (`shared.enums.role_at_least`) |
| `mounts` | `Mount(prefix, urlconf)` pairs, mounted at `/api/v1/<prefix>` |
| `nav` | `NavEntry(label, path, min_role, order)`: frontend navigation entries |
| `engines` | `{engine_id: factory}` registered when the service loads |

The backend still checks permissions on every endpoint. `required_role` and `min_role` only
control what is *listed*.

**Engines** (`backend/engines/base.py`) have an `engine_id` and a `health()` that never raises.
There are two shapes:

- **`WorkflowEngine`**: jobflow flows on the cluster. `gateway()` returns the
  `WorkflowGateway` (`backend/integrations/jobflow_remote/gateway.py`). The calculations
  service uses `jobflow_remote` (`backend/engines/jobflow_remote.py`).
- **`TaskEngine`**: one self-contained task: `submit(payload) -> handle`, `status(handle)`,
  `cancel(handle)` and `result(handle)`. This is the shape for a Python runner or a query engine.

Engines must not import Django. Tests replace an engine with `override_engine(id, fake)`.

## Steps

The `hello` example service (`backend/apps/hello/`, echo engine `backend/engines/echo.py`)
is the smallest complete example. It is enabled only when `ENABLE_EXAMPLE_SERVICES=true`,
which is the default under `APP_ENV=testing`.

1. **Engine** (if no existing one fits): write a class that satisfies `TaskEngine` or
   `WorkflowEngine` in `backend/engines/<name>.py` or under `backend/integrations/<name>/`.
2. **App**: `backend/apps/<service>/` with `views.py` (thin), a service module (the rules),
   `repository.py` (its MongoDB collections, registered in
   `backend/integrations/mongodb/collections.py` and `indexes.py`), `urls.py` and `apps.py`.
   Add it to `INSTALLED_APPS` if it has management commands or app config.
3. **Descriptor**: `backend/apps/<service>/service.py`:

   ```python
   SERVICE = ServiceDescriptor(
       id="pyrunner", name="Python runner", required_role=UserRole.EXPERT,
       mounts=(Mount("pyrunner/", "backend.apps.pyrunner.urls"),),
       nav=(NavEntry("Python", "/python", order=60),),
       engines={"sandbox": SandboxEngine},
   )
   ```

4. **Register** it: add `"backend.apps.<service>.service.SERVICE"` to `PLATFORM_SERVICES` in
   `backend/config/settings.py`.
5. **Frontend**: add the page module under `frontend/pages/`, register it in `frontend/app.py`,
   put the callbacks in `frontend/callbacks/` (imported from `callbacks/__init__.py`) and the API
   calls in `frontend/api_client/client.py`. The navbar entry appears by itself
   (`frontend/services.py` builds it from `GET /api/v1/services/`). It is cached in the session,
   so users see it after their next login.
6. **Tests**: follow `tests/backend/test_services.py` (registry, API round trip with
   `auth_client`) and `tests/frontend/test_services_nav.py`.
