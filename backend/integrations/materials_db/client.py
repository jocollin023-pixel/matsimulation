"""Client for the external materials database (next.md C4). No Django imports.

The database is a separate project; this platform only talks to it over HTTP. The
contract (docs/project overview/integration-contracts.md, "Materials database") is:

    GET  {base}/api/v1/structures/{id}           -> 200 {id, formula, structure, source,
         updated_at} | 404
    POST {base}/api/v1/structures/batch {ids}    -> 200 {results: [<same as above>],
                                                 missing: [id, ...]}

``structure`` is a pymatgen ``Structure.as_dict()``. Authentication is an ``X-API-Key``
header.

The backend depends on the :class:`MaterialsDb` protocol; tests install a fake through
:func:`override_client`. Errors are split into "not found", "unavailable" (connection,
timeout, 5xx, not configured: try later) and "bad response" (the other side broke the
contract).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any, Protocol

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

MAX_BATCH = 100
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,99}$")


class MaterialsDbError(RuntimeError):
    """The database answered, but not as the contract says."""


class MaterialsDbUnavailable(MaterialsDbError):
    """The database cannot be reached right now (or is not configured)."""


class MaterialNotFound(MaterialsDbError):
    pass


@dataclass(frozen=True)
class MaterialsDbSettings:
    base_url: str
    api_key: str = ""
    timeout: float = 10.0
    verify_tls: bool = True

    @property
    def configured(self) -> bool:
        return bool(self.base_url)


@dataclass(frozen=True)
class DbStructure:
    id: str
    formula: str
    structure: dict
    source: str | None = None
    updated_at: str | None = None


class MaterialsDb(Protocol):
    def get_structure(self, material_id: str) -> DbStructure: ...

    def get_structures(self, ids: list[str]) -> tuple[list[DbStructure], list[str]]: ...


def valid_id(material_id: Any) -> bool:
    return isinstance(material_id, str) and bool(ID_PATTERN.match(material_id))


def _parse(item: Any) -> DbStructure:
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("structure"), dict)
        or not valid_id(item.get("id"))
    ):
        raise MaterialsDbError(
            "The materials database returned an entry without a valid id and structure."
        )
    if item["structure"].get("@class") not in (None, "Structure"):
        raise MaterialsDbError(f"Entry {item['id']} is not a crystal structure.")
    return DbStructure(
        id=item["id"],
        formula=str(item.get("formula") or ""),
        structure=item["structure"],
        source=item.get("source"),
        updated_at=item.get("updated_at"),
    )


class HttpMaterialsDb:
    def __init__(
        self, settings: MaterialsDbSettings, session: requests.Session | None = None
    ):
        self.settings = settings
        self.session = session or self._session()

    @staticmethod
    def _session() -> requests.Session:
        session = requests.Session()
        # Both calls only read, so retrying them is safe (POST batch included).
        retry = Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=(502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
            raise_on_status=False,
        )
        session.mount("http://", HTTPAdapter(max_retries=retry))
        session.mount("https://", HTTPAdapter(max_retries=retry))
        return session

    def _call(self, method: str, path: str, **kwargs) -> requests.Response:
        if not self.settings.configured:
            raise MaterialsDbUnavailable(
                "The materials database is not configured (MATERIALS_DB_URL)."
            )
        headers = {"Accept": "application/json"}
        if self.settings.api_key:
            headers["X-API-Key"] = self.settings.api_key
        url = f"{self.settings.base_url.rstrip('/')}/api/v1/{path}"
        try:
            resp = self.session.request(
                method,
                url,
                headers=headers,
                timeout=self.settings.timeout,
                verify=self.settings.verify_tls,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise MaterialsDbUnavailable(
                f"The materials database is unreachable: {exc.__class__.__name__}."
            ) from exc
        if resp.status_code >= 500:
            raise MaterialsDbUnavailable(
                f"The materials database failed (HTTP {resp.status_code})."
            )
        if resp.status_code in (401, 403):
            raise MaterialsDbUnavailable("The materials database refused the API key.")
        return resp

    @staticmethod
    def _json(resp: requests.Response) -> Any:
        try:
            return resp.json()
        except ValueError as exc:
            raise MaterialsDbError(
                "The materials database did not return JSON."
            ) from exc

    def get_structure(self, material_id: str) -> DbStructure:
        if not valid_id(material_id):
            raise MaterialNotFound(material_id)
        resp = self._call("GET", f"structures/{material_id}")
        if resp.status_code == 404:
            raise MaterialNotFound(material_id)
        if resp.status_code != 200:
            raise MaterialsDbError(
                "Unexpected answer from the materials database (HTTP"
                f" {resp.status_code})."
            )
        return _parse(self._json(resp))

    def get_structures(self, ids: list[str]) -> tuple[list[DbStructure], list[str]]:
        wanted = [i for i in dict.fromkeys(ids) if valid_id(i)]
        invalid = [i for i in ids if not valid_id(i)]
        found: list[DbStructure] = []
        missing: list[str] = list(invalid)
        for start in range(0, len(wanted), MAX_BATCH):
            chunk = wanted[start : start + MAX_BATCH]
            resp = self._call("POST", "structures/batch", json={"ids": chunk})
            if resp.status_code != 200:
                raise MaterialsDbError(
                    "Unexpected answer from the materials database (HTTP"
                    f" {resp.status_code})."
                )
            body = self._json(resp)
            if not isinstance(body, dict) or not isinstance(body.get("results"), list):
                raise MaterialsDbError(
                    "The materials database returned a malformed batch answer."
                )
            items = [_parse(item) for item in body["results"]]
            got = {item.id for item in items}
            found.extend(item for item in items if item.id in chunk)
            missing.extend(i for i in chunk if i not in got)
        return found, missing


_override: MaterialsDb | None = None
_default: HttpMaterialsDb | None = None
_lock = threading.Lock()


def get_client(settings: MaterialsDbSettings) -> MaterialsDb:
    global _default
    if _override is not None:
        return _override
    if _default is None or _default.settings != settings:
        with _lock:
            if _default is None or _default.settings != settings:
                _default = HttpMaterialsDb(settings)
    return _default


def override_client(client: MaterialsDb | None) -> None:
    """Install a fake client (tests only). Pass None to remove it."""
    global _override
    _override = client
