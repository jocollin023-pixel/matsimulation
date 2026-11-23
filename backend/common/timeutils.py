"""UTC time helpers. All times are stored in MongoDB as UTC with millisecond precision."""

from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_mongo_precision(value: datetime) -> datetime:
    """MongoDB stores datetimes with millisecond precision; truncate so values round-trip exactly."""
    return value.replace(microsecond=(value.microsecond // 1000) * 1000)


def ensure_aware(value: datetime | None) -> datetime | None:
    """MongoDB stores UTC; treat naive datetimes read back as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def iso(value: datetime | None) -> str | None:
    value = ensure_aware(value)
    return value.isoformat() if value else None
