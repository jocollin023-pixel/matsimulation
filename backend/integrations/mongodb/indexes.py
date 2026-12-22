"""Idempotent index setup for application collections (webapp.md 7).

Index setup is the only schema operation, because there are no ORM migrations.
It only ever touches collections whose names start with the application prefix,
and it never drops anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.database import Database

from backend.integrations.mongodb import collections as c

INDEX_SPECS: dict[str, list[IndexModel]] = {
    c.USERS: [
        IndexModel(
            [("username_normalized", ASCENDING)], unique=True, name="uniq_username"
        ),
        IndexModel([("role", ASCENDING), ("status", ASCENDING)], name="role_status"),
    ],
    c.AUTH_SESSIONS: [
        IndexModel([("sid", ASCENDING)], unique=True, name="uniq_sid"),
        IndexModel([("user_id", ASCENDING)], name="user_id"),
        IndexModel(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_expires_at"
        ),
    ],
    c.CALCULATIONS: [
        IndexModel(
            [("calculation_id", ASCENDING)], unique=True, name="uniq_calculation_id"
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("submitted_at", DESCENDING)],
            name="owner_submitted",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("status", ASCENDING)], name="owner_status"
        ),
        IndexModel([("material.elements", ASCENDING)], name="material_elements"),
        IndexModel([("batch_id", ASCENDING)], name="batch_id"),
        IndexModel(
            [
                ("owner_id", ASCENDING),
                ("project_id", ASCENDING),
                ("submitted_at", DESCENDING),
            ],
            name="owner_project_submitted",
        ),
        IndexModel([("properties", ASCENDING)], name="properties"),
        IndexModel([("shared_with", ASCENDING)], name="shared_with"),
    ],
    c.MATERIALS: [
        IndexModel([("material_id", ASCENDING)], unique=True, name="uniq_material_id"),
        IndexModel(
            [("owner_id", ASCENDING), ("created_at", DESCENDING)], name="owner_created"
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("content_hash", ASCENDING)], name="owner_hash"
        ),
    ],
    c.MODELING_PROGRAMS: [
        IndexModel([("program_id", ASCENDING)], unique=True, name="uniq_program_id"),
    ],
    c.PROPERTIES: [
        IndexModel(
            [("program_id", ASCENDING), ("property_id", ASCENDING)],
            unique=True,
            name="uniq_program_property",
        ),
    ],
    c.METHODS: [
        IndexModel(
            [("program_id", ASCENDING), ("method_id", ASCENDING)],
            unique=True,
            name="uniq_program_method",
        ),
    ],
    c.PROFILES: [
        IndexModel(
            [("program_id", ASCENDING), ("profile_id", ASCENDING)],
            unique=True,
            name="uniq_program_profile",
        ),
    ],
    c.CONVERSATIONS: [
        IndexModel(
            [("conversation_id", ASCENDING)], unique=True, name="uniq_conversation_id"
        ),
        IndexModel([("pair_key", ASCENDING)], unique=True, name="uniq_pair_subject"),
        IndexModel(
            [("participants", ASCENDING), ("last_message_at", DESCENDING)],
            name="participant_recent",
        ),
    ],
    c.CUSTOM_WORKFLOWS: [
        IndexModel([("workflow_id", ASCENDING)], unique=True, name="uniq_workflow_id"),
        IndexModel(
            [("owner_id", ASCENDING), ("updated_at", DESCENDING)], name="owner_updated"
        ),
        IndexModel([("shared_with", ASCENDING)], name="shared_with"),
    ],
    c.RESOURCE_USAGE: [
        IndexModel([("key", ASCENDING)], unique=True, name="uniq_job_run"),
        IndexModel(
            [
                ("program_id", ASCENDING),
                ("stage", ASCENDING),
                ("state", ASCENDING),
                ("role", ASCENDING),
                ("finished_at", DESCENDING),
            ],
            name="training",
        ),
        IndexModel([("calculation_id", ASCENDING)], name="calculation_id"),
        IndexModel([("recorded_at", DESCENDING)], name="recorded_at"),
    ],
    c.PYLAB_NOTEBOOKS: [
        IndexModel([("notebook_id", ASCENDING)], unique=True, name="uniq_notebook_id"),
        IndexModel(
            [("owner_id", ASCENDING), ("updated_at", DESCENDING)], name="owner_updated"
        ),
    ],
    # One Unix account per platform user; names and numbers are never reused (accounts
    # are never deleted).
    c.LAB_HPC_ACCOUNTS: [
        IndexModel([("user_id", ASCENDING)], unique=True, name="uniq_user_id"),
        IndexModel(
            [("unix_username", ASCENDING)], unique=True, name="uniq_unix_username"
        ),
        IndexModel([("uid", ASCENDING)], unique=True, name="uniq_uid"),
    ],
    c.LAB_TICKETS: [
        IndexModel([("ticket_hash", ASCENDING)], unique=True, name="uniq_ticket_hash"),
        IndexModel(
            [("expires_at", ASCENDING)], expireAfterSeconds=3600, name="ttl_expires_at"
        ),
    ],
    c.LAB_TOKENS: [
        IndexModel([("token_hash", ASCENDING)], unique=True, name="uniq_token_hash"),
        IndexModel(
            [("user_id", ASCENDING), ("revoked_at", ASCENDING)], name="user_revoked"
        ),
        IndexModel([("sid", ASCENDING)], name="sid"),
        IndexModel(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=7 * 86400,
            name="ttl_expires_at",
        ),
    ],
    c.LAB_NONCES: [
        IndexModel([("nonce", ASCENDING)], unique=True, name="uniq_nonce"),
        IndexModel(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_expires_at"
        ),
    ],
    c.PROJECTS: [
        IndexModel([("project_id", ASCENDING)], unique=True, name="uniq_project_id"),
        IndexModel(
            [("owner_id", ASCENDING), ("name_normalized", ASCENDING)],
            unique=True,
            name="uniq_owner_name",
        ),
    ],
    c.BATCHES: [
        IndexModel([("batch_id", ASCENDING)], unique=True, name="uniq_batch_id"),
        IndexModel(
            [("owner_id", ASCENDING), ("idempotency_key", ASCENDING)],
            unique=True,
            name="uniq_owner_key",
        ),
        IndexModel(
            [("owner_id", ASCENDING), ("created_at", DESCENDING)], name="owner_created"
        ),
    ],
    c.MESSAGES: [
        IndexModel(
            [("conversation_id", ASCENDING), ("created_at", DESCENDING)],
            name="conversation_created",
        ),
    ],
    c.NOTIFICATIONS: [
        IndexModel(
            [("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_created"
        ),
        IndexModel([("user_id", ASCENDING), ("read", ASCENDING)], name="user_read"),
    ],
    c.AUDIT_LOGS: [
        IndexModel([("created_at", DESCENDING)], name="created_at"),
        IndexModel(
            [("actor_id", ASCENDING), ("created_at", DESCENDING)], name="actor_created"
        ),
        IndexModel(
            [("action", ASCENDING), ("created_at", DESCENDING)], name="action_created"
        ),
    ],
    c.IDEMPOTENCY_KEYS: [
        IndexModel(
            [("user_id", ASCENDING), ("key", ASCENDING)],
            unique=True,
            name="uniq_user_key",
        ),
        IndexModel(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_expires_at"
        ),
    ],
    c.RATE_LIMITS: [
        IndexModel([("key", ASCENDING)], unique=True, name="uniq_key"),
        IndexModel(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_expires_at"
        ),
    ],
    c.CLUSTER_CACHE: [
        IndexModel([("key", ASCENDING)], unique=True, name="uniq_key"),
        IndexModel(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_expires_at"
        ),
    ],
    # Normalized results, one document per (calculation, stage, kind); rebuilt when the
    # source job changes. Administrator-editable application settings (resource and
    # submission policies), one document per key.
    c.SETTINGS: [IndexModel([("key", ASCENDING)], unique=True, name="uniq_key")],
    c.RESULTS: [
        IndexModel(
            [("calculation_id", ASCENDING), ("stage", ASCENDING), ("kind", ASCENDING)],
            unique=True,
            name="uniq_calc_stage_kind",
        ),
    ],
}


@dataclass
class DatabaseInspection:
    """What exists in the database before any index setup (webapp.md 7: inspect
    first)."""

    database: str
    application_collections: list[str] = field(default_factory=list)
    planned_new_collections: list[str] = field(default_factory=list)
    other_collections: list[str] = field(default_factory=list)


def _require_prefix(prefix: str) -> None:
    if not prefix or not prefix.strip():
        raise ValueError(
            "A non-empty collection prefix is required for application collections."
        )


def inspect_database(db: Database, prefix: str) -> DatabaseInspection:
    _require_prefix(prefix)
    existing = sorted(db.list_collection_names())
    targets = {prefix + name for name in INDEX_SPECS}
    return DatabaseInspection(
        database=db.name,
        application_collections=[n for n in existing if n in targets],
        planned_new_collections=sorted(targets - set(existing)),
        other_collections=[n for n in existing if n not in targets],
    )


def ensure_indexes(db: Database, prefix: str) -> dict[str, list[str]]:
    """Create the application indexes. Safe to run repeatedly; never drops anything."""
    _require_prefix(prefix)
    created: dict[str, list[str]] = {}
    for logical_name, models in INDEX_SPECS.items():
        physical = prefix + logical_name
        # defensive: never touch foreign collections
        if not physical.startswith(prefix):
            raise RuntimeError(
                f"Refusing to index non-application collection {physical!r}."
            )
        created[physical] = db[physical].create_indexes(models)
    return created
