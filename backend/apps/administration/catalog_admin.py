"""Catalog administration: programs, properties, methods, profiles (webapp.md 5.2, 5.3,
5.5).

Administrators change catalog *data* only. Workflow code stays in version-controlled
adapters (``backend/engines/workflow/adapters``), so:

* stages a property may use, and parameter keys, must already exist in the program's
  adapter; new parameters or stages cannot be invented here;
* method ``program_settings`` (functional switches mapped to program input) are
  read-only;
* nothing is executable, and every value is type- and range-checked before it is stored.

Publishing a property (``validation_status = "validated"``) makes it visible to users in
production; it is audit-logged as a workflow publication change. Every update records
the changed fields and their previous values in the audit log.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.common.db import collection
from backend.common.exceptions import NotFound
from backend.common.timeutils import utc_now
from backend.engines.workflow.adapters.registry import ADAPTERS, get_adapter
from backend.engines.workflow.parameters import validate_parameters, validate_schema
from backend.integrations.mongodb.collections import (
    METHODS,
    MODELING_PROGRAMS,
    PROFILES,
    PROPERTIES,
)

VALIDATION_STATUSES = ("testing", "validated", "deprecated")
CATEGORIES = ("structural", "electronic", "vibrational", "advanced")
RELAXATION_RULES = ("always", "optional", "never")
EXEC_CONFIG = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
SCHEMA_EDITABLE = (
    "label",
    "description",
    "default",
    "recommended",
    "min",
    "max",
    "advanced",
    "unit",
)
KINDS = {
    "programs": (MODELING_PROGRAMS, None),
    "properties": (PROPERTIES, "property_id"),
    "methods": (METHODS, "method_id"),
    "profiles": (PROFILES, "profile_id"),
}


# --- helpers --------------------------------------------------------------------------


def _text(
    value, field: str, errors: dict, *, max_len: int = 2000, allow_empty: bool = False
) -> str | None:
    if not isinstance(value, str):
        errors[field] = ["Must be text."]
        return None
    value = value.strip()
    if not value and not allow_empty:
        errors[field] = ["Must not be empty."]
        return None
    if len(value) > max_len:
        errors[field] = [f"At most {max_len} characters."]
        return None
    return value


def _number(
    value, field: str, errors: dict, *, minimum: float = 0.0, strict: bool = False
) -> float | None:
    if value is None or value == "":
        errors[field] = [
            (
                f"A value is required (at least {minimum:g})."
                if not strict
                else f"A value greater than {minimum:g} is required."
            )
        ]
        return None
    if isinstance(value, bool):
        errors[field] = ["Must be a number."]
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        errors[field] = ["Must be a number."]
        return None
    if number < minimum or (strict and number == minimum):
        errors[field] = [
            f"Must be {'greater than' if strict else 'at least'} {minimum:g}."
        ]
        return None
    return number


def _bool(value, field: str, errors: dict) -> bool | None:
    if not isinstance(value, bool):
        errors[field] = ["Must be true or false."]
        return None
    return value


def _choice(value, field: str, options, errors: dict):
    if value not in options:
        errors[field] = [f"Must be one of: {', '.join(map(str, options))}."]
        return None
    return value


def _program(program_id: str) -> dict:
    doc = collection(MODELING_PROGRAMS).find_one({"program_id": program_id}, {"_id": 0})
    if doc is None:
        raise NotFound("Program not found.")
    return doc


def _adapter(program: dict):
    return get_adapter(program.get("workflow_implementation"))


def _apply(
    name: str,
    query: dict,
    current: dict,
    changes: dict,
    *,
    actor_id: str,
    action: str,
    target: str,
    ip: str | None,
) -> dict:
    """Store validated changes and audit-log old and new values."""
    if not changes:
        return current
    before = {k: _dig(current, k) for k in changes}
    collection(name).update_one(query, {"$set": {**changes, "updated_at": utc_now()}})
    AuditLog().record(
        action,
        actor_id=actor_id,
        target_type=name,
        target_id=target,
        details={
            "changes": {k: {"from": before[k], "to": v} for k, v in changes.items()}
        },
        ip=ip,
    )
    published = [
        k for k in changes if k == "validation_status" and changes[k] == "validated"
    ]
    if published and before.get("validation_status") != "validated":
        AuditLog().record(
            "workflow.published",
            actor_id=actor_id,
            target_type=name,
            target_id=target,
            details={"from": before.get("validation_status")},
            ip=ip,
        )
    return collection(name).find_one(query, {"_id": 0})


def _dig(doc: dict, dotted: str):
    for part in dotted.split("."):
        if not isinstance(doc, dict):
            return None
        doc = doc.get(part)
    return copy.deepcopy(doc)


# --- read -----------------------------------------------------------------------------


def catalog_overview() -> dict:
    """Everything, including disabled and unvalidated entries, for the admin catalog
    page."""
    programs = list(
        collection(MODELING_PROGRAMS)
        .find({}, {"_id": 0})
        .sort([("order", 1), ("program_id", 1)])
    )
    out = []
    for p in programs:
        pid = p["program_id"]
        adapter = _adapter(p)
        out.append(
            {
                **p,
                "adapter_registered": adapter is not None,
                "adapter_stages": (
                    dict(adapter.stage_labels)
                    if adapter is not None and hasattr(adapter, "stage_labels")
                    else {}
                ),
                "properties": list(
                    collection(PROPERTIES)
                    .find({"program_id": pid}, {"_id": 0})
                    .sort("order", 1)
                ),
                "methods": list(
                    collection(METHODS)
                    .find({"program_id": pid}, {"_id": 0})
                    .sort("order", 1)
                ),
                "profiles": list(
                    collection(PROFILES)
                    .find({"program_id": pid}, {"_id": 0})
                    .sort("order", 1)
                ),
            }
        )
    return {
        "programs": out,
        "registered_adapters": sorted(ADAPTERS),
        "options": {
            "validation_status": VALIDATION_STATUSES,
            "category": CATEGORIES,
            "relaxation": RELAXATION_RULES,
        },
    }


# --- programs -------------------------------------------------------------------------


def update_program(
    program_id: str, data: dict, *, actor_id: str, ip: str | None = None
) -> dict:
    program = _program(program_id)
    adapter = _adapter(program)
    errors: dict = {}
    changes: dict[str, Any] = {}
    for key, value in data.items():
        if key == "name":
            changes["name"] = _text(value, key, errors, max_len=100)
        elif key in ("description", "version_info"):
            changes[key] = _text(value, key, errors, allow_empty=True)
        elif key == "enabled":
            changes["enabled"] = _bool(value, key, errors)
        elif key == "validation_status":
            changes[key] = _choice(value, key, VALIDATION_STATUSES, errors)
        elif key == "max_sites":
            n = _number(value, key, errors, minimum=1)
            changes["resource_constraints.max_sites"] = (
                int(n) if n is not None else None
            )
        elif key == "credits_per_core_hour":
            changes["pricing.credits_per_core_hour"] = _number(value, key, errors)
        elif key == "exec_config":
            if value in (None, ""):
                changes["execution.exec_config"] = None
            elif isinstance(value, str) and EXEC_CONFIG.match(value):
                changes["execution.exec_config"] = value
            else:
                errors[key] = [
                    "Letters, digits, '.', '_' and '-' only (max. 64), or empty."
                ]
        elif key == "estimation_model":
            changes.update(_estimation_model_changes(program, adapter, value, errors))
        elif key == "parameter_schema":
            schema = _schema_changes(program, value, errors)
            if schema is not None:
                changes["parameter_schema"] = schema
        else:
            errors[key] = ["This field cannot be changed here."]
    if errors:
        raise ValidationError(errors)
    return _apply(
        MODELING_PROGRAMS,
        {"program_id": program_id},
        program,
        dict(changes),
        actor_id=actor_id,
        action="catalog.program_updated",
        target=program_id,
        ip=ip,
    )


def _estimation_model_changes(program: dict, adapter, value, errors: dict) -> dict:
    """Numeric coefficients only; stage costs only for stages the adapter knows."""
    if not isinstance(value, dict):
        errors["estimation_model"] = ["Must be an object."]
        return {}
    model = program.get("estimation_model") or {}
    stages = set(getattr(adapter, "stage_labels", {}) or {})
    out = {}
    for key, v in value.items():
        if key == "stage_core_hours":
            if not isinstance(v, dict):
                errors["estimation_model.stage_core_hours"] = ["Must be an object."]
                continue
            for stage, hours in v.items():
                if stage not in stages:
                    errors[f"estimation_model.stage_core_hours.{stage}"] = [
                        "Unknown stage for this program."
                    ]
                    continue
                n = _number(
                    hours,
                    f"estimation_model.stage_core_hours.{stage}",
                    errors,
                    minimum=0,
                    strict=True,
                )
                if n is not None:
                    out[f"estimation_model.stage_core_hours.{stage}"] = n
        elif key == "basis_factors" and isinstance(model.get(key), dict):
            for level, factor in (v or {}).items():
                if level not in model[key]:
                    errors[f"estimation_model.basis_factors.{level}"] = [
                        "Unknown basis level."
                    ]
                    continue
                n = _number(
                    factor,
                    f"estimation_model.basis_factors.{level}",
                    errors,
                    minimum=0,
                    strict=True,
                )
                if n is not None:
                    out[f"estimation_model.basis_factors.{level}"] = n
        elif (
            key in model
            and isinstance(model[key], (int, float))
            and not isinstance(model[key], bool)
        ):
            n = _number(v, f"estimation_model.{key}", errors, minimum=0, strict=True)
            if n is not None:
                out[f"estimation_model.{key}"] = n
        else:
            errors[f"estimation_model.{key}"] = ["Unknown coefficient."]
    return out


def _schema_changes(program: dict, value, errors: dict) -> list[dict] | None:
    """Edit labels, descriptions, defaults and bounds of existing parameters; keys
    and types are fixed."""
    if not isinstance(value, list):
        errors["parameter_schema"] = ["Must be a list of parameter updates."]
        return None
    schema = copy.deepcopy(program.get("parameter_schema") or [])
    by_key = {s["key"]: s for s in schema}
    for item in value:
        key = item.get("key") if isinstance(item, dict) else None
        if key not in by_key:
            errors[f"parameter_schema.{key}"] = [
                "Unknown parameter (parameters are defined in code)."
            ]
            continue
        spec = by_key[key]
        for attr, v in item.items():
            if attr == "key":
                continue
            if attr not in SCHEMA_EDITABLE:
                errors[f"parameter_schema.{key}.{attr}"] = [
                    "This attribute cannot be changed."
                ]
                continue
            if attr in ("min", "max") and spec["type"] in ("float", "int"):
                n = _number(v, f"parameter_schema.{key}.{attr}", errors, minimum=-1e12)
                if n is not None:
                    spec[attr] = int(n) if spec["type"] == "int" else n
            elif attr == "advanced":
                b = _bool(v, f"parameter_schema.{key}.{attr}", errors)
                if b is not None:
                    spec[attr] = b
            elif attr in ("label", "description", "unit"):
                t = _text(
                    v,
                    f"parameter_schema.{key}.{attr}",
                    errors,
                    max_len=500,
                    allow_empty=attr != "label",
                )
                if t is not None:
                    spec[attr] = t
            else:  # default / recommended: checked by validate_schema below
                spec[attr] = v
        if (
            spec.get("type") in ("float", "int")
            and spec.get("min") is not None
            and spec.get("max") is not None
            and spec["min"] > spec["max"]
        ):
            errors[f"parameter_schema.{key}"] = ["min must not exceed max."]
        for attr in ("default", "recommended"):
            v = spec.get(attr)
            numeric = (
                spec.get("type") in ("float", "int")
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
            )
            below = spec.get("min") is not None and numeric and v < spec["min"]
            above = spec.get("max") is not None and numeric and v > spec["max"]
            if below or above:
                errors[f"parameter_schema.{key}.{attr}"] = [
                    "Outside the allowed range."
                ]
    problems = validate_schema(schema)
    if problems:
        errors["parameter_schema"] = problems
    return schema


# --- properties, methods, profiles ----------------------------------------------------


def _item(kind: str, program_id: str, item_id: str) -> tuple[str, dict, dict]:
    name, id_field = KINDS[kind]
    query = {"program_id": program_id, id_field: item_id}
    doc = collection(name).find_one(query, {"_id": 0})
    if doc is None:
        raise NotFound(f"{kind[:-1].capitalize()} not found.")
    return name, query, doc


def update_property(
    program_id: str,
    property_id: str,
    data: dict,
    *,
    actor_id: str,
    ip: str | None = None,
) -> dict:
    program = _program(program_id)
    adapter = _adapter(program)
    name, query, prop = _item("properties", program_id, property_id)
    errors: dict = {}
    changes: dict[str, Any] = {}
    for key, value in data.items():
        if key == "name":
            changes[key] = _text(value, key, errors, max_len=100)
        elif key == "description":
            changes[key] = _text(value, key, errors, allow_empty=True)
        elif key == "enabled":
            changes[key] = _bool(value, key, errors)
        elif key == "validation_status":
            changes[key] = _choice(value, key, VALIDATION_STATUSES, errors)
        elif key == "category":
            changes[key] = _choice(value, key, CATEGORIES, errors)
        elif key == "relaxation":
            changes[key] = _choice(value, key, RELAXATION_RULES, errors)
        elif key == "base_credits":
            changes["pricing.base_credits"] = _number(value, key, errors)
        elif key == "stages":
            stages = getattr(adapter, "stage_labels", {}) or {}
            costs = (program.get("estimation_model") or {}).get(
                "stage_core_hours"
            ) or {}
            if (
                not isinstance(value, list)
                or not value
                or not all(isinstance(s, str) for s in value)
            ):
                errors[key] = ["Must be a non-empty list of stage names."]
            elif bad := [s for s in value if s not in stages or s not in costs]:
                errors[key] = [f"Unknown stages for this program: {', '.join(bad)}."]
            else:
                changes[key] = list(dict.fromkeys(value))
        else:
            errors[key] = ["This field cannot be changed here."]
    if errors:
        raise ValidationError(errors)
    return _apply(
        name,
        query,
        prop,
        changes,
        actor_id=actor_id,
        action="catalog.property_updated",
        target=f"{program_id}/{property_id}",
        ip=ip,
    )


def update_method(
    program_id: str, method_id: str, data: dict, *, actor_id: str, ip: str | None = None
) -> dict:
    _program(program_id)
    name, query, method = _item("methods", program_id, method_id)
    property_ids = {
        p["property_id"]
        for p in collection(PROPERTIES).find({"program_id": program_id})
    }
    errors: dict = {}
    changes: dict[str, Any] = {}
    for key, value in data.items():
        if key == "name":
            changes[key] = _text(value, key, errors, max_len=100)
        elif key == "description":
            changes[key] = _text(value, key, errors, allow_empty=True)
        elif key == "enabled":
            changes[key] = _bool(value, key, errors)
        elif key == "cost_factor":
            changes[key] = _number(value, key, errors, minimum=0, strict=True)
        elif key == "supported_properties":
            if value is None:
                changes[key] = None
            elif not isinstance(value, list) or any(
                p not in property_ids for p in value
            ):
                errors[key] = [
                    "Must be null (all properties) or a list of this program's property"
                    " ids."
                ]
            else:
                changes[key] = list(dict.fromkeys(value))
        else:
            errors[key] = [
                "This field cannot be changed here (program settings are defined in"
                " code)."
            ]
    if errors:
        raise ValidationError(errors)
    return _apply(
        name,
        query,
        method,
        changes,
        actor_id=actor_id,
        action="catalog.method_updated",
        target=f"{program_id}/{method_id}",
        ip=ip,
    )


def update_profile(
    program_id: str,
    profile_id: str,
    data: dict,
    *,
    actor_id: str,
    ip: str | None = None,
) -> dict:
    program = _program(program_id)
    name, query, profile = _item("profiles", program_id, profile_id)
    errors: dict = {}
    changes: dict[str, Any] = {}
    for key, value in data.items():
        if key == "name":
            changes[key] = _text(value, key, errors, max_len=100)
        elif key == "description":
            changes[key] = _text(value, key, errors, allow_empty=True)
        elif key == "enabled":
            changes[key] = _bool(value, key, errors)
        elif key == "defaults":
            if not isinstance(value, dict):
                errors[key] = ["Must be an object of parameter values."]
                continue
            schema = program.get("parameter_schema") or []
            result = validate_parameters(
                schema, {s["key"]: s.get("default") for s in schema}, value
            )
            if result.errors:
                errors[key] = [f"{e.field}: {e.message}" for e in result.errors]
            else:
                changes[key] = {
                    **(profile.get("defaults") or {}),
                    **{k: result.values[k] for k in value if k in result.values},
                }
        else:
            errors[key] = ["This field cannot be changed here."]
    if errors:
        raise ValidationError(errors)
    return _apply(
        name,
        query,
        profile,
        changes,
        actor_id=actor_id,
        action="catalog.profile_updated",
        target=f"{program_id}/{profile_id}",
        ip=ip,
    )
