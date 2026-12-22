"""Django-side access to the MongoDB integration, configured from
``settings.MONGODB``."""

from __future__ import annotations

from django.conf import settings
from pymongo.collection import Collection
from pymongo.database import Database

from backend.integrations.mongodb.client import (
    MongoSettings,
    get_app_collection,
    get_app_database,
)


def mongo_settings() -> MongoSettings:
    cfg = settings.MONGODB
    return MongoSettings(
        uri=cfg["URI"],
        app_db=cfg["APP_DB"],
        collection_prefix=cfg["COLLECTION_PREFIX"],
        server_selection_timeout_ms=cfg["SERVER_SELECTION_TIMEOUT_MS"],
        tls_ca_file=cfg["TLS_CA_FILE"],
    )


def app_db() -> Database:
    return get_app_database(mongo_settings())


def collection(logical_name: str) -> Collection:
    return get_app_collection(mongo_settings(), logical_name)
