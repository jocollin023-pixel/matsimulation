"""HTTP client for the Django REST API (the frontend's only data source).

Authenticated clients carry a JWT access token and the refresh token. When the
access token is about to expire, or the API answers 401, the client refreshes
once, reports the new pair through ``on_tokens`` (so the browser session is
updated), and retries the request.
"""

from __future__ import annotations

from typing import Any, Callable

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
            label = field.replace("_", " ").capitalize() if field != "non_field_errors" else ""
            parts.append(f"{label}: {messages}" if label else str(messages))
        return " ".join(parts)
    return exc.message


class ApiClient:
    def __init__(self, base_url: str, token: str | None = None, *, refresh_token: str | None = None,
                 on_tokens: Callable[[dict], None] | None = None, timeout: float = 15.0,
                 http: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.refresh_token = refresh_token
        self.on_tokens = on_tokens
        self.timeout = timeout
        self.http = http or requests.Session()

    # --- transport ----------------------------------------------------------
    def _send(self, method: str, path: str, *, json: dict | None, params: dict | None, token: str | None,
              extra_headers: dict | None = None):
        headers = {"Accept": "application/json", **(extra_headers or {})}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            return self.http.request(method, f"{self.base_url}/{path.lstrip('/')}", json=json, params=params,
                                     headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise ApiError(503, "backend_unreachable", "The backend service is unreachable. Please try again.") from exc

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
        return cls(resp.status_code, err.get("code", "error"),
                   err.get("message") or f"Request failed ({resp.status_code}).", err.get("details"))

    def refresh(self) -> dict:
        """Exchange the refresh token for a new pair and adopt it."""
        if not self.refresh_token:
            raise AuthExpired(401, "not_authenticated", "Please log in.")
        resp = self._send("POST", "auth/refresh/", json={"refresh": self.refresh_token}, params=None, token=None)
        body = self._parse(resp)
        if not resp.ok:
            raise self._error(resp, body, auth_expired=resp.status_code == 401)
        self.token, self.refresh_token = body["access"], body["refresh"]
        if self.on_tokens:
            self.on_tokens(body)
        return body

    def _request(self, method: str, path: str, *, json: dict | None = None, params: dict | None = None,
                 headers: dict | None = None):
        resp = self._send(method, path, json=json, params=params, token=self.token, extra_headers=headers)
        if resp.status_code == 401 and self.token and self.refresh_token:
            self.refresh()
            resp = self._send(method, path, json=json, params=params, token=self.token, extra_headers=headers)
        body = self._parse(resp)
        if resp.ok:
            return body
        raise self._error(resp, body, auth_expired=resp.status_code == 401 and bool(self.token))

    # --- auth -------------------------------------------------------------
    def register(self, *, username: str, password: str, full_name: str, company: str = "",
                 position: str = "") -> dict:
        return self._request("POST", "auth/register/", json={
            "username": username, "password": password, "full_name": full_name,
            "company": company, "position": position,
        })

    def login(self, username: str, password: str) -> dict:
        return self._request("POST", "auth/login/", json={"username": username, "password": password})

    def logout(self) -> None:
        self._request("POST", "auth/logout/")

    def me(self) -> dict:
        return self._request("GET", "auth/me/")["user"]

    def update_me(self, **fields) -> dict:
        return self._request("PATCH", "auth/me/", json=fields)["user"]

    def change_password(self, current_password: str, new_password: str) -> dict:
        return self._request("POST", "auth/change-password/",
                             json={"current_password": current_password, "new_password": new_password})

    # --- dashboard / calculations ------------------------------------------
    def dashboard_summary(self) -> dict:
        return self._request("GET", "dashboard/summary/")

    def list_calculations(self, *, search: str = "", status: str | None = None, page: int = 1,
                          page_size: int = 25) -> dict:
        params = {"page": page, "page_size": page_size}
        if search:
            params["search"] = search
        if status:
            params["status"] = status
        return self._request("GET", "calculations/", params=params)

    def notifications(self) -> dict:
        return self._request("GET", "notifications/")

    # --- materials ------------------------------------------------------------
    def upload_material(self, filename: str, content: str, name: str = "") -> dict:
        return self._request("POST", "materials/upload/", json={"filename": filename, "content": content, "name": name})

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
        return self._request("GET", f"modeling-programs/{program_id}/properties/")["results"]

    def program_methods(self, program_id: str, properties: list[str] | None = None) -> list[dict]:
        params = {"properties": ",".join(properties)} if properties else None
        return self._request("GET", f"modeling-programs/{program_id}/methods/", params=params)["results"]

    def program_profiles(self, program_id: str) -> list[dict]:
        return self._request("GET", f"modeling-programs/{program_id}/profiles/")["results"]

    def parameter_schema(self, program_id: str, properties: list[str], profile_id: str | None) -> dict:
        params = {"properties": ",".join(properties)}
        if profile_id:
            params["profile"] = profile_id
        return self._request("GET", f"modeling-programs/{program_id}/parameters/", params=params)

    # --- request validation / estimation ---------------------------------------
    def validate_calculation(self, payload: dict) -> dict:
        return self._request("POST", "calculations/validate/", json=payload)

    def estimate_calculation(self, payload: dict) -> dict:
        return self._request("POST", "calculations/estimate/", json=payload)

    def plan_calculation(self, payload: dict) -> dict:
        return self._request("POST", "calculations/plan/", json=payload)

    def submit_calculation(self, payload: dict, idempotency_key: str) -> dict:
        return self._request("POST", "calculations/submit/", json=payload,
                             headers={"Idempotency-Key": idempotency_key})

    def calculation(self, calculation_id: str) -> dict:
        return self._request("GET", f"calculations/{calculation_id}/")["calculation"]

    def cancel_calculation(self, calculation_id: str) -> dict:
        return self._request("POST", f"calculations/{calculation_id}/cancel/")["calculation"]

    def retry_calculation(self, calculation_id: str) -> dict:
        return self._request("POST", f"calculations/{calculation_id}/retry/")["calculation"]

    def calculation_resource_usage(self, calculation_id: str) -> dict:
        return self._request("GET", f"calculations/{calculation_id}/resource-usage/")

    # --- cluster ------------------------------------------------------------------
    def cluster_summary(self) -> dict:
        return self._request("GET", "cluster/summary/")


def public_client() -> ApiClient:
    """Unauthenticated client (login, registration)."""
    s = get_settings()
    return ApiClient(s.backend_api_url, timeout=s.api_timeout_seconds)


def session_client() -> ApiClient:
    """Client for the current browser session; refreshed tokens are written back to the session."""
    s = get_settings()
    client = ApiClient(s.backend_api_url, token=auth_session.current_token(),
                       refresh_token=auth_session.current_refresh_token(),
                       on_tokens=auth_session.update_tokens, timeout=s.api_timeout_seconds)
    if client.token and auth_session.access_token_expiring():
        client.refresh()  # proactive: avoids a guaranteed 401 round trip
    return client
