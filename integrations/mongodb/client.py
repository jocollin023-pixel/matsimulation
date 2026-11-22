"""Process-wide PyMongo client.

The client is created lazily on first use, so it is never shared across a fork
(for example, gunicorn pre-forking workers). Framework-independent: callers
pass a :class:`MongoSettings` instance.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.database import Database


@dataclass(frozen=True)
class MongoSettings:
    uri: str
    app_db: str
    collection_prefix: str = "app_"
    server_selection_timeout_ms: int = 5000
    tls_ca_file: str | None = None
    app_name: str = "materials-platform"

    def __post_init__(self) -> None:
        if not self.collection_prefix or not self.collection_prefix.strip():
            # A prefix keeps application collections apart from atomate2/jobflow ones.
            raise ValueError("MongoDB collection prefix must be a non-empty string.")


_lock = threading.Lock()
_client: MongoClient | None = None
_override: MongoClient | None = None


def get_client(settings: MongoSettings) -> MongoClient:
    global _client
    if _override is not None:
        return _override
    if _client is None:
        with _lock:
            if _client is None:
                kwargs: dict = {
                    "serverSelectionTimeoutMS": settings.server_selection_timeout_ms,
                    "tz_aware": True,
                    "appname": settings.app_name,
                }
                if settings.tls_ca_file:
                    kwargs["tlsCAFile"] = settings.tls_ca_file
                _client = MongoClient(settings.uri, **kwargs)
    return _client


def get_app_database(settings: MongoSettings) -> Database:
    return get_client(settings)[settings.app_db]


def get_app_collection(settings: MongoSettings, logical_name: str) -> Collection:
    """Return the application collection for a logical name, e.g. ``users`` -> ``app_users``."""
    return get_app_database(settings)[settings.collection_prefix + logical_name]


def override_client(client: MongoClient | None) -> None:
    """Replace the client (tests only). Pass ``None`` to remove the override."""
    global _override
    _override = client


def close_client() -> None:
    global _client
    with _lock:
        if _client is not None:
            _client.close()
            _client = None
