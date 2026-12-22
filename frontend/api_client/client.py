"""HTTP client for the Django REST API (the frontend's only data source).

Authenticated clients carry a JWT access token and the refresh token. When the
access token is about to expire, or the API answers 401, the client refreshes
once, reports the new pair through ``on_tokens`` (so the browser session is
updated), and retries the request.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import requests

from frontend import session as auth_session
from frontend.config import get_settings


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


class AuthExpired(ApiError):
    """The session expired or was revoked; the user must log in again."""


def error_message(exc: ApiError) -> str:
    """Human-readable message, including field-level validation errors."""
    if isinstance(exc.details, dict) and exc.details:
        parts = []
        for field, messages in exc.details.items():
            if isinstance(messages, list):
                messages = " ".join(str(m) for m in messages)
            label = (
                field.replace("_", " ").capitalize()
                if field != "non_field_errors"
                else ""
            )
            parts.append(f"{label}: {messages}" if label else str(messages))
        return " ".join(parts)
    return exc.message


class ApiClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        *,
        refresh_token: str | None = None,
        on_tokens: Callable[[dict], None] | None = None,
        timeout: float = 15.0,
        http: requests.Session | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.refresh_token = refresh_token
        self.on_tokens = on_tokens
        self.timeout = timeout
        self.http = http or requests.Session()

    # --- transport ----------------------------------------------------------
    def _send(
        self,
        method: str,
        path: str,
        *,
        json: dict | None,
        params: dict | None,
        token: str | None,
        extra_headers: dict | None = None,
        timeout: float | None = None,
        stream: bool = False,
    ):
        headers = {"Accept": "application/json", **(extra_headers or {})}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            return self.http.request(
                method,
                f"{self.base_url}/{path.lstrip('/')}",
                json=json,
                params=params,
                headers=headers,
                timeout=timeout or self.timeout,
                stream=stream,
            )
        except requests.RequestException as exc:
            raise ApiError(
                503,
                "backend_unreachable",
                "The backend service is unreachable. Please try again.",
            ) from exc

    @staticmethod
    def _parse(resp):
        if resp.status_code == 204:
            return None
        try:
            return resp.json()
        except ValueError:
            return {}

    def _error(self, resp, body, *, auth_expired: bool) -> ApiError:
        err = body.get("error", {}) if isinstance(body, dict) else {}
        cls = AuthExpired if auth_expired else ApiError
        return cls(
            resp.status_code,
            err.get("code", "error"),
            err.get("message") or f"Request failed ({resp.status_code}).",
            err.get("details"),
        )

    def refresh(self) -> dict:
        """Exchange the refresh token for a new pair and adopt it."""
        if not self.refresh_token:
            raise AuthExpired(401, "not_authenticated", "Please log in.")
        resp = self._send(
            "POST",
            "auth/refresh/",
            json={"refresh": self.refresh_token},
            params=None,
            token=None,
        )
        body = self._parse(resp)
        if not resp.ok:
            raise self._error(resp, body, auth_expired=resp.status_code == 401)
        self.token, self.refresh_token = body["access"], body["refresh"]
        if self.on_tokens:
            self.on_tokens(body)
        return body

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        params: dict | None = None,
        headers: dict | None = None,
        timeout: float | None = None,
    ):
        resp = self._send(
            method,
            path,
            json=json,
            params=params,
            token=self.token,
            extra_headers=headers,
            timeout=timeout,
        )
        if resp.status_code == 401 and self.token and self.refresh_token:
            self.refresh()
            resp = self._send(
                method,
                path,
                json=json,
                params=params,
                token=self.token,
                extra_headers=headers,
                timeout=timeout,
            )
        body = self._parse(resp)
        if resp.ok:
            return body
        raise self._error(
            resp, body, auth_expired=resp.status_code == 401 and bool(self.token)
        )

    # --- auth -------------------------------------------------------------
    def register(
        self,
        *,
        username: str,
        password: str,
        full_name: str,
        company: str = "",
        position: str = "",
    ) -> dict:
        return self._request(
            "POST",
            "auth/register/",
            json={
                "username": username,
                "password": password,
                "full_name": full_name,
                "company": company,
                "position": position,
            },
        )

    def login(self, username: str, password: str) -> dict:
        return self._request(
            "POST", "auth/login/", json={"username": username, "password": password}
        )

    def logout(self) -> None:
        self._request("POST", "auth/logout/")

    def me(self) -> dict:
        return self._request("GET", "auth/me/")["user"]

    def update_me(self, **fields) -> dict:
        return self._request("PATCH", "auth/me/", json=fields)["user"]

    def change_password(self, current_password: str, new_password: str) -> dict:
        return self._request(
            "POST",
            "auth/change-password/",
            json={"current_password": current_password, "new_password": new_password},
        )

    # --- dashboard / calculations ------------------------------------------
    def services(self) -> list[dict]:
        return self._request("GET", "services/")["services"]

    # --- messaging (next.md B3) ------------------------------------------------------
    def conversations(self) -> dict:
        return self._request("GET", "messaging/conversations/")

    def start_conversation(
        self, recipient: str, body: str, *, calculation_id: str | None = None
    ) -> dict:
        payload = {"recipient": recipient, "body": body}
        if calculation_id:
            payload["calculation_id"] = calculation_id
        return self._request("POST", "messaging/conversations/", json=payload)

    def conversation_messages(
        self, conversation_id: str, *, before: str | None = None
    ) -> dict:
        return self._request(
            "GET",
            f"messaging/conversations/{conversation_id}/messages/",
            params={"before": before} if before else None,
        )

    def send_message(self, conversation_id: str, body: str) -> dict:
        return self._request(
            "POST",
            f"messaging/conversations/{conversation_id}/messages/",
            json={"body": body},
        )["message"]

    def mark_conversation_read(self, conversation_id: str) -> None:
        self._request("POST", f"messaging/conversations/{conversation_id}/read/")

    def message_contacts(self, search: str = "") -> list[dict]:
        return self._request(
            "GET", "messaging/contacts/", params={"search": search} if search else None
        )["results"]

    def unread_messages(self) -> int:
        return self._request("GET", "messaging/unread/")["unread"]

    def dashboard_summary(self) -> dict:
        return self._request("GET", "dashboard/summary/")

    def list_calculations(
        self,
        *,
        search: str = "",
        status: str | None = None,
        page: int = 1,
        page_size: int = 25,
        project: str | None = None,
    ) -> dict:
        params = {"page": page, "page_size": page_size}
        if project:
            params["project"] = project
        if search:
            params["search"] = search
        if status:
            params["status"] = status
        return self._request("GET", "calculations/", params=params)

    def notifications(self) -> dict:
        return self._request("GET", "notifications/")

    # --- materials ------------------------------------------------------------
    def upload_material(self, filename: str, content: str, name: str = "") -> dict:
        return self._request(
            "POST",
            "materials/upload/",
            json={"filename": filename, "content": content, "name": name},
        )

    def materials_import_enabled(self) -> bool:
        return bool(self._request("GET", "materials/import/").get("enabled"))

    def import_materials(self, ids: list[str]) -> dict:
        """Import structures from the external materials database (next.md C4)."""
        return self._request(
            "POST", "materials/import/", json={"ids": ids}, timeout=self.RESULTS_TIMEOUT
        )

    def bulk_materials(self, payload: dict) -> dict:
        """Add many structures (files, a base64 ZIP, database IDs) at once (next.md
        C3)."""
        return self._request(
            "POST", "materials/bulk/", json=payload, timeout=self.RESULTS_TIMEOUT
        )

    # --- batches (next.md C3) ------------------------------------------------------
    def validate_batch(self, config: dict, material_ids: list[str]) -> dict:
        return self._request(
            "POST",
            "calculations/batches/validate/",
            json={"config": config, "material_ids": material_ids},
            timeout=self.RESULTS_TIMEOUT,
        )

    def submit_batch(
        self,
        config: dict,
        material_ids: list[str],
        idempotency_key: str,
        name: str = "",
        project_id: str | None = None,
    ) -> dict:
        return self._request(
            "POST",
            "calculations/batches/",
            json={
                "config": config,
                "material_ids": material_ids,
                "name": name,
                "project_id": project_id,
            },
            headers={"Idempotency-Key": idempotency_key},
            timeout=self.RESULTS_TIMEOUT,
        )

    def batches(self) -> dict:
        return self._request("GET", "calculations/batches/")

    def batch(self, batch_id: str) -> dict:
        return self._request(
            "GET", f"calculations/batches/{batch_id}/", timeout=self.RESULTS_TIMEOUT
        )["batch"]

    def cancel_batch(self, batch_id: str) -> dict:
        return self._request(
            "POST",
            f"calculations/batches/{batch_id}/cancel/",
            timeout=self.RESULTS_TIMEOUT,
        )

    def retry_batch(self, batch_id: str) -> dict:
        return self._request(
            "POST",
            f"calculations/batches/{batch_id}/retry/",
            timeout=self.RESULTS_TIMEOUT,
        )

    def admin_approve_batch(self, batch_id: str) -> dict:
        return self._request(
            "POST",
            f"admin/approvals/batches/{batch_id}/approve/",
            timeout=self.RESULTS_TIMEOUT,
        )

    def admin_reject_batch(self, batch_id: str, reason: str) -> dict:
        return self._request(
            "POST",
            f"admin/approvals/batches/{batch_id}/reject/",
            json={"reason": reason},
        )

    def list_materials(self, search: str = "", page_size: int = 100) -> dict:
        params = {"page_size": page_size}
        if search:
            params["search"] = search
        return self._request("GET", "materials/", params=params)

    def material(self, material_id: str) -> dict:
        return self._request("GET", f"materials/{material_id}/")["material"]

    def material_structure(self, material_id: str) -> dict:
        """pymatgen ``Structure.as_dict()`` of an uploaded material."""
        return self._request("GET", f"materials/{material_id}/structure/")["structure"]

    # --- catalog ---------------------------------------------------------------
    def programs(self) -> list[dict]:
        return self._request("GET", "modeling-programs/")["results"]

    def program_properties(self, program_id: str) -> list[dict]:
        return self._request("GET", f"modeling-programs/{program_id}/properties/")[
            "results"
        ]

    def program_methods(
        self, program_id: str, properties: list[str] | None = None
    ) -> list[dict]:
        params = {"properties": ",".join(properties)} if properties else None
        return self._request(
            "GET", f"modeling-programs/{program_id}/methods/", params=params
        )["results"]

    def program_profiles(self, program_id: str) -> list[dict]:
        return self._request("GET", f"modeling-programs/{program_id}/profiles/")[
            "results"
        ]

    def parameter_schema(
        self, program_id: str, properties: list[str], profile_id: str | None
    ) -> dict:
        params = {"properties": ",".join(properties)}
        if profile_id:
            params["profile"] = profile_id
        return self._request(
            "GET", f"modeling-programs/{program_id}/parameters/", params=params
        )

    # --- request validation / estimation ---------------------------------------
    def validate_calculation(self, payload: dict) -> dict:
        return self._request("POST", "calculations/validate/", json=payload)

    def estimate_calculation(self, payload: dict) -> dict:
        return self._request("POST", "calculations/estimate/", json=payload)

    def plan_calculation(self, payload: dict) -> dict:
        return self._request("POST", "calculations/plan/", json=payload)

    def submit_calculation(self, payload: dict, idempotency_key: str) -> dict:
        return self._request(
            "POST",
            "calculations/submit/",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )

    # --- projects (groups of calculations) ---

    def projects(self) -> list[dict]:
        return self._request("GET", "projects/")["results"]

    def project(self, project_id: str) -> dict:
        return self._request("GET", f"projects/{project_id}/")["project"]

    def create_project(self, name: str, description: str = "") -> dict:
        return self._request(
            "POST", "projects/", json={"name": name, "description": description}
        )["project"]

    def update_project(self, project_id: str, **fields) -> dict:
        return self._request("PATCH", f"projects/{project_id}/", json=fields)["project"]

    def delete_project(self, project_id: str) -> dict:
        return self._request("DELETE", f"projects/{project_id}/")

    def move_to_project(self, project_id: str, calculation_ids: list[str]) -> dict:
        return self._request(
            "POST",
            f"projects/{project_id}/jobs/",
            json={"calculation_ids": calculation_ids},
        )

    def calculation(self, calculation_id: str) -> dict:
        return self._request("GET", f"calculations/{calculation_id}/")["calculation"]

    def cancel_calculation(self, calculation_id: str) -> dict:
        return self._request("POST", f"calculations/{calculation_id}/cancel/")[
            "calculation"
        ]

    def retry_calculation(self, calculation_id: str) -> dict:
        return self._request("POST", f"calculations/{calculation_id}/retry/")[
            "calculation"
        ]

    def calculation_shares(self, calculation_id: str) -> list[dict]:
        return self._request("GET", f"calculations/{calculation_id}/share/")[
            "shared_with"
        ]

    def share_calculation(
        self, calculation_id: str, usernames: list[str]
    ) -> list[dict]:
        return self._request(
            "POST",
            f"calculations/{calculation_id}/share/",
            json={"usernames": usernames},
        )["shared_with"]

    def unshare_calculation(
        self, calculation_id: str, usernames: list[str]
    ) -> list[dict]:
        return self._request(
            "DELETE",
            f"calculations/{calculation_id}/share/",
            json={"usernames": usernames},
        )["shared_with"]

    def calculation_resource_usage(self, calculation_id: str) -> dict:
        return self._request("GET", f"calculations/{calculation_id}/resource-usage/")

    # --- results and files (Phase 4) ------------------------------------------------
    # The first results request of a finished calculation normalizes its outputs, which
    # can take longer.
    RESULTS_TIMEOUT = 120.0

    def calculation_results(self, calculation_id: str) -> dict:
        return self._request(
            "GET",
            f"calculations/{calculation_id}/results/",
            timeout=self.RESULTS_TIMEOUT,
        )

    def calculation_result(self, calculation_id: str, kind: str) -> list[dict]:
        return self._request(
            "GET",
            f"calculations/{calculation_id}/results/{kind}/",
            timeout=self.RESULTS_TIMEOUT,
        )["items"]

    def calculation_structures(self, calculation_id: str) -> dict:
        return self._request(
            "GET",
            f"calculations/{calculation_id}/structures/",
            timeout=self.RESULTS_TIMEOUT,
        )

    def calculation_files(self, calculation_id: str) -> dict:
        return self._request(
            "GET", f"calculations/{calculation_id}/files/", timeout=self.RESULTS_TIMEOUT
        )

    def open_file_download(self, calculation_id: str, file_id: str):
        """Streaming response for one job file (caller must close it). Raises
        ApiError on failure."""
        path = f"calculations/{calculation_id}/files/{file_id}/download/"
        resp = self._send(
            "GET",
            path,
            json=None,
            params=None,
            token=self.token,
            stream=True,
            timeout=self.RESULTS_TIMEOUT,
        )
        if resp.status_code == 401 and self.token and self.refresh_token:
            resp.close()
            self.refresh()
            resp = self._send(
                "GET",
                path,
                json=None,
                params=None,
                token=self.token,
                stream=True,
                timeout=self.RESULTS_TIMEOUT,
            )
        if resp.ok:
            return resp
        body = self._parse(resp)
        resp.close()
        raise self._error(
            resp, body, auth_expired=resp.status_code == 401 and bool(self.token)
        )

    # --- tools (next.md E) ------------------------------------------------------------
    def tools_parse(self, filename: str, content: str) -> dict:
        return self._request(
            "POST",
            "tools/structure/parse/",
            json={"filename": filename, "content": content},
        )

    def tools_transform(self, structure: dict, ops: list[dict]) -> dict:
        return self._request(
            "POST",
            "tools/structure/transform/",
            json={"structure": structure, "ops": ops},
            timeout=self.RESULTS_TIMEOUT,
        )

    def tools_export(self, structure: dict, fmt: str) -> tuple[str, bytes]:
        return self._download_bytes(
            "POST",
            "tools/structure/export/",
            json={"structure": structure, "format": fmt},
        )

    def tools_save(self, structure: dict, name: str = "") -> dict:
        return self._request(
            "POST", "tools/structure/save/", json={"structure": structure, "name": name}
        )

    def tools_plot(self, content: str) -> dict:
        return self._request(
            "POST",
            "tools/plot/parse/",
            json={"content": content},
            timeout=self.RESULTS_TIMEOUT,
        )

    # --- custom workflows (next.md D) -------------------------------------------------
    def custom_workflows(self) -> list[dict]:
        return self._request("GET", "workflows/")["results"]

    def custom_workflow_templates(self) -> dict:
        return self._request("GET", "workflows/templates/")["programs"]

    def custom_workflow(self, workflow_id: str) -> dict:
        return self._request("GET", f"workflows/{workflow_id}/")["workflow"]

    def import_structure(self, program_id: str, material_id: str, files: dict) -> dict:
        """A material's structure written into a step's input files: {files,
        material}."""
        return self._request(
            "POST",
            "workflows/import-structure/",
            json={"program_id": program_id, "material_id": material_id, "files": files},
        )

    def validate_custom_workflow(self, steps: list[dict]) -> dict:
        return self._request("POST", "workflows/validate/", json={"steps": steps})

    def create_custom_workflow(self, payload: dict) -> dict:
        return self._request("POST", "workflows/", json=payload)["workflow"]

    def save_custom_workflow(self, workflow_id: str, payload: dict) -> dict:
        return self._request("PUT", f"workflows/{workflow_id}/", json=payload)[
            "workflow"
        ]

    def duplicate_custom_workflow(self, workflow_id: str) -> dict:
        return self._request("POST", f"workflows/{workflow_id}/duplicate/")["workflow"]

    def share_custom_workflow(self, workflow_id: str, usernames: list[str]) -> dict:
        return self._request(
            "POST", f"workflows/{workflow_id}/share/", json={"usernames": usernames}
        )["workflow"]

    # --- Python Lab (experts and administrators; cells run over the notebook's WebSocket) ---

    def lab_notebooks(self) -> list[dict]:
        return self._request("GET", "pylab/notebooks/")["results"]

    def lab_notebook(self, notebook_id: str) -> dict:
        return self._request("GET", f"pylab/notebooks/{notebook_id}/")["notebook"]

    def create_lab_notebook(self, name: str, project: str) -> dict:
        return self._request(
            "POST", "pylab/notebooks/", json={"name": name, "project": project}
        )["notebook"]

    def save_lab_notebook(self, notebook_id: str, **fields) -> dict:
        return self._request("PUT", f"pylab/notebooks/{notebook_id}/", json=fields)[
            "notebook"
        ]

    def delete_lab_notebook(self, notebook_id: str) -> None:
        self._request("DELETE", f"pylab/notebooks/{notebook_id}/")

    def lab_ticket(self, notebook_id: str) -> dict:
        return self._request("POST", f"pylab/notebooks/{notebook_id}/ticket/")

    def lab_restart(self, notebook_id: str) -> dict:
        return self._request("POST", f"pylab/notebooks/{notebook_id}/restart/")[
            "kernel"
        ]

    def lab_kernel(self, notebook_id: str) -> dict:
        return self._request("GET", f"pylab/notebooks/{notebook_id}/kernel/")["kernel"]

    def lab_files(self, notebook_id: str) -> dict:
        return self._request("GET", f"pylab/notebooks/{notebook_id}/files/")

    # base64 characters (1.8 MB of data) per request: under the API body limit
    LAB_UPLOAD_CHUNK = 2_400_000

    def lab_upload(self, notebook_id: str, path: str, content_base64: str) -> dict:
        """Upload a file in parts that each fit the backend's request size limit."""
        step = self.LAB_UPLOAD_CHUNK  # a multiple of 4, so every part is valid base64
        parts = [
            content_base64[i : i + step] for i in range(0, len(content_base64), step)
        ] or [""]
        listing = None
        for n, part in enumerate(parts):
            listing = self._request(
                "POST",
                f"pylab/notebooks/{notebook_id}/files/",
                json={"path": path, "content_base64": part, "append": n > 0},
                timeout=self.RESULTS_TIMEOUT,
            )
        return listing

    def lab_delete_file(self, notebook_id: str, path: str) -> dict:
        return self._request(
            "DELETE", f"pylab/notebooks/{notebook_id}/files/", params={"path": path}
        )

    def lab_connect(self, notebook_id: str, calculation_id: str | None) -> dict:
        return self._request(
            "POST",
            f"pylab/notebooks/{notebook_id}/connect/",
            json={"calculation_id": calculation_id},
            timeout=self.RESULTS_TIMEOUT,
        )["notebook"]

    def lab_export(self, notebook_id: str) -> dict:
        return self._request("GET", f"pylab/notebooks/{notebook_id}/export/")

    def lab_environment(self) -> dict:
        return self._request("GET", "pylab/environment/")["environment"]

    # Package Manager: the notebook's project environment, packages from the private
    # index
    def lab_packages(self, notebook_id: str) -> dict:
        return self._request("GET", f"pylab/notebooks/{notebook_id}/packages/")

    def lab_package_start(
        self, notebook_id: str, op: str, packages: list[dict] | None = None
    ) -> str:
        return self._request(
            "POST",
            f"pylab/notebooks/{notebook_id}/packages/",
            json={"op": op, "packages": packages or []},
        )["op_id"]

    def lab_package_op(self, notebook_id: str, op_id: str) -> dict:
        return self._request(
            "GET", f"pylab/notebooks/{notebook_id}/packages/ops/{op_id}/"
        )

    def lab_package_index(
        self, query: str = "", offset: int = 0, limit: int = 25
    ) -> dict:
        return self._request(
            "GET",
            "pylab/packages/",
            params={"q": query, "offset": offset, "limit": limit},
        )

    def lab_package_versions(self, name: str) -> dict:
        return self._request("GET", f"pylab/packages/{name}/")

    def custom_workflow_runs(self, workflow_id: str) -> list[dict]:
        return self._request("GET", f"workflows/{workflow_id}/runs/")["results"]

    def run_custom_workflow(
        self,
        workflow_id: str,
        material_id: str,
        idempotency_key: str,
        version: int | None = None,
    ) -> dict:
        body = {"material_id": material_id, **({"version": version} if version else {})}
        return self._request(
            "POST",
            f"workflows/{workflow_id}/runs/",
            json=body,
            headers={"Idempotency-Key": idempotency_key},
            timeout=self.RESULTS_TIMEOUT,
        )["calculation"]

    # --- export (next.md C1) ----------------------------------------------------------
    def _download_bytes(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        params: dict | None = None,
    ) -> tuple[str, bytes]:
        """(filename, content) of a file response. Raises ApiError on failure."""
        resp = self._send(
            method,
            path,
            json=json,
            params=params,
            token=self.token,
            timeout=self.RESULTS_TIMEOUT,
        )
        if resp.status_code == 401 and self.token and self.refresh_token:
            self.refresh()
            resp = self._send(
                method,
                path,
                json=json,
                params=params,
                token=self.token,
                timeout=self.RESULTS_TIMEOUT,
            )
        if not resp.ok:
            raise self._error(
                resp,
                self._parse(resp),
                auth_expired=resp.status_code == 401 and bool(self.token),
            )
        disposition = resp.headers.get("Content-Disposition", "")
        filename = (
            disposition.split("filename=", 1)[1].strip('"')
            if "filename=" in disposition
            else "export"
        )
        return filename, resp.content

    def export_calculation(self, calculation_id: str, fmt: str) -> tuple[str, bytes]:
        return self._download_bytes(
            "GET", f"calculations/{calculation_id}/export/", params={"as": fmt}
        )

    def export_calculations(self, ids: list[str], fmt: str) -> tuple[str, bytes]:
        return self._download_bytes(
            "POST", "calculations/export/", json={"ids": ids, "format": fmt}
        )

    def search_results(self, **params) -> dict:
        return self._request(
            "GET", "calculations/search/", params={k: v for k, v in params.items() if v}
        )

    # --- cluster ------------------------------------------------------------------
    def cluster_summary(self) -> dict:
        return self._request("GET", "cluster/summary/")

    # --- administration (Phase 6; the backend enforces the administrator role) --------
    def admin_users(self, **params) -> dict:
        return self._request(
            "GET", "admin/users/", params={k: v for k, v in params.items() if v}
        )

    def admin_user(self, user_id: str) -> dict:
        return self._request("GET", f"admin/users/{user_id}/")

    def admin_update_user(self, user_id: str, **fields) -> dict:
        return self._request("PATCH", f"admin/users/{user_id}/", json=fields)

    def admin_reset_password(self, user_id: str, new_password: str) -> dict:
        return self._request(
            "POST",
            f"admin/users/{user_id}/reset-password/",
            json={"new_password": new_password},
        )

    # --- JupyterLab on the cluster: Unix accounts (backend/apps/labhub) ---------------
    def admin_hpc_account(self, user_id: str) -> dict:
        return self._request("GET", f"lab/admin/users/{user_id}/hpc-account/")

    def admin_create_hpc_account(
        self, user_id: str, unix_username: str | None = None, dry_run: bool = False
    ) -> dict:
        body = {
            "dry_run": dry_run,
            **({"unix_username": unix_username} if unix_username else {}),
        }
        return self._request(
            "POST", f"lab/admin/users/{user_id}/hpc-account/", json=body
        )

    def admin_lock_hpc_account(
        self, user_id: str, locked: bool, reason: str = ""
    ) -> dict:
        return self._request(
            "POST",
            f"lab/admin/users/{user_id}/hpc-account/lock/",
            json={"locked": locked, "reason": reason},
        )

    def lab_status(self) -> dict:
        return self._request("GET", "lab/status/")

    def lab_launch(self) -> dict:
        return self._request("POST", "lab/launch/", json={})

    def admin_catalog(self) -> dict:
        return self._request("GET", "admin/catalog/")

    def admin_update_program(self, program_id: str, fields: dict) -> dict:
        return self._request(
            "PATCH", f"admin/catalog/programs/{program_id}/", json=fields
        )["program"]

    def admin_update_catalog_item(
        self, program_id: str, kind: str, item_id: str, fields: dict
    ) -> dict:
        return self._request(
            "PATCH",
            f"admin/catalog/programs/{program_id}/{kind}/{item_id}/",
            json=fields,
        )["item"]

    def admin_workflows(self) -> dict:
        return self._request("GET", "admin/workflows/")

    def admin_calculations(self, **params) -> dict:
        return self._request(
            "GET", "admin/calculations/", params={k: v for k, v in params.items() if v}
        )

    def admin_approvals(self, page: int = 1) -> dict:
        return self._request("GET", "admin/approvals/", params={"page": page})

    def admin_approve(self, calculation_id: str) -> dict:
        return self._request(
            "POST",
            f"admin/approvals/{calculation_id}/approve/",
            timeout=self.RESULTS_TIMEOUT,
        )["calculation"]

    def admin_reject(self, calculation_id: str, reason: str) -> dict:
        return self._request(
            "POST", f"admin/approvals/{calculation_id}/reject/", json={"reason": reason}
        )["calculation"]

    def admin_reconcile(self) -> dict:
        return self._request(
            "POST", "admin/calculations/reconcile/", timeout=self.RESULTS_TIMEOUT
        )

    def admin_stats(self, days: int = 30) -> dict:
        return self._request("GET", "admin/stats/", params={"days": days})

    def admin_usage(self, **params) -> dict:
        return self._request(
            "GET",
            "admin/usage/",
            params={k: v for k, v in params.items() if v},
            timeout=self.RESULTS_TIMEOUT,
        )

    def admin_resources(self, limit: int = 200) -> dict:
        return self._request(
            "GET",
            "admin/resources/",
            params={"limit": limit},
            timeout=self.RESULTS_TIMEOUT,
        )

    def admin_collect_resources(self) -> dict:
        return self._request(
            "POST", "admin/resources/collect/", timeout=self.RESULTS_TIMEOUT
        )

    def admin_policies(self) -> dict:
        return self._request("GET", "admin/policies/")

    def admin_update_policies(self, fields: dict) -> dict:
        return self._request("PATCH", "admin/policies/", json=fields)

    def admin_cluster(self, section: str, **params) -> dict:
        """section: nodes | queue | health | utilization"""
        return self._request(
            "GET",
            f"admin/cluster/{section}/",
            params={k: v for k, v in params.items() if v},
            timeout=self.RESULTS_TIMEOUT,
        )

    def admin_audit_logs(self, **params) -> dict:
        return self._request(
            "GET", "admin/audit-logs/", params={k: v for k, v in params.items() if v}
        )


def public_client() -> ApiClient:
    """Unauthenticated client (login, registration)."""
    s = get_settings()
    return ApiClient(s.backend_api_url, timeout=s.api_timeout_seconds)


def session_client() -> ApiClient:
    """Client for the current browser session; refreshed tokens are written back to
    the session."""
    s = get_settings()
    client = ApiClient(
        s.backend_api_url,
        token=auth_session.current_token(),
        refresh_token=auth_session.current_refresh_token(),
        on_tokens=auth_session.update_tokens,
        timeout=s.api_timeout_seconds,
    )
    if client.token and auth_session.access_token_expiring():
        client.refresh()  # proactive: avoids a guaranteed 401 round trip
    return client
