"""Schema-driven parameter validation (webapp.md 4.3 step 6).

Every parameter a user may set is declared in the program's parameter schema.
Anything undeclared is rejected, so users can never pass arbitrary program input
(for example raw INCAR tags) or code.

A parameter spec is a plain dict, so it can be stored in MongoDB::

    {
      "key": "encut", "label": "Plane-wave cutoff", "program_key": "ENCUT",
      "description": "...", "type": "float" | "int" | "bool" | "choice",
      "unit": "eV", "min": 300, "max": 1000,           # numeric types
      "choices": [{"value": 0, "label": "Gaussian"}],  # choice type
      "default": 520, "recommended": 520,
      "applies_to": ["*"] | ["band_structure", ...],   # property ids
      "advanced": false
    }
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

PARAM_TYPES = {"float", "int", "bool", "choice"}


@dataclass
class ParameterError:
    field: str
    message: str

    def to_dict(self) -> dict:
        return {"field": self.field, "message": self.message}


@dataclass
class ParameterResult:
    values: dict[str, Any] = field(default_factory=dict)
    errors: list[ParameterError] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def applies(spec: dict, property_ids: list[str]) -> bool:
    targets = spec.get("applies_to") or ["*"]
    return "*" in targets or any(p in targets for p in property_ids)


def schema_for(program_schema: list[dict], property_ids: list[str]) -> list[dict]:
    """Parameters relevant to the selected properties, in declaration order."""
    return [spec for spec in program_schema if applies(spec, property_ids)]


def resolve_defaults(schema: list[dict], profile_defaults: dict) -> dict[str, Any]:
    """Default value per parameter: the profile's value, else the schema default."""
    return {s["key"]: profile_defaults.get(s["key"], s.get("default")) for s in schema}


def _coerce(spec: dict, value: Any) -> Any:
    """Return the value converted to the spec type, or raise ValueError with a
    message."""
    kind = spec["type"]
    if kind == "bool":
        if isinstance(value, bool):
            return value
        raise ValueError("must be true or false")
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be an integer")
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("must be an integer")
        value = int(value)
    elif kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("must be a finite number")
    elif kind == "choice":
        allowed = [c["value"] for c in spec.get("choices", [])]
        if isinstance(value, bool) or value not in allowed:
            raise ValueError(f"must be one of {allowed}")
        return value
    else:  # pragma: no cover - guarded by validate_schema
        raise ValueError(f"unsupported parameter type {kind!r}")

    unit = f" {spec['unit']}" if spec.get("unit") else ""
    if spec.get("min") is not None and value < spec["min"]:
        raise ValueError(f"must be ≥ {spec['min']}{unit}")
    if spec.get("max") is not None and value > spec["max"]:
        raise ValueError(f"must be ≤ {spec['max']}{unit}")
    return value


def validate_parameters(
    schema: list[dict], defaults: dict[str, Any], overrides: dict[str, Any] | None
) -> ParameterResult:
    """Merge user overrides onto defaults and validate every value against the
    schema."""
    result = ParameterResult()
    overrides = overrides or {}
    if not isinstance(overrides, dict):
        result.errors.append(ParameterError("parameters", "must be an object"))
        return result

    by_key = {s["key"]: s for s in schema}
    for key in overrides:
        if key not in by_key:
            result.errors.append(
                ParameterError(
                    f"parameters.{key}", "is not a supported parameter for this request"
                )
            )

    for key, spec in by_key.items():
        raw = overrides.get(key, defaults.get(key))
        if raw is None:
            result.errors.append(ParameterError(f"parameters.{key}", "is required"))
            continue
        try:
            result.values[key] = _coerce(spec, raw)
        except ValueError as exc:
            result.errors.append(
                ParameterError(f"parameters.{key}", f"{spec.get('label', key)} {exc}")
            )
    return result


def validate_schema(schema: list[dict]) -> list[str]:
    """Sanity-check a parameter schema (used for seeded/admin-edited catalog data)."""
    problems: list[str] = []
    seen: set[str] = set()
    for spec in schema:
        key = spec.get("key")
        if not key or key in seen:
            problems.append(f"missing or duplicate key: {key!r}")
            continue
        seen.add(key)
        if spec.get("type") not in PARAM_TYPES:
            problems.append(f"{key}: invalid type {spec.get('type')!r}")
            continue
        for attr in ("default", "recommended"):
            if spec.get(attr) is not None:
                try:
                    _coerce(spec, spec[attr])
                except ValueError as exc:
                    problems.append(f"{key}: {attr} {exc}")
    return problems
