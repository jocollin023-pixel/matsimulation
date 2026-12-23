"""Calculation request validation and estimation (webapp.md 4.3 steps 1-7, 6.1 steps
3-11).

All validation happens here, on the backend. The frontend's checks are only for
convenience. Errors and warnings are field-addressed lists, so the submission
wizard can show each one next to the step it belongs to.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace

from django.conf import settings
from rest_framework import serializers

from backend.apps.materials.repository import MaterialRepository
from backend.apps.modeling_programs.service import (
    VALIDATED,
    CatalogService,
    method_supports,
)
from backend.engines.workflow.adapters.base import (
    CalculationRequest,
    ClusterLimits,
    Issue,
    StructureFacts,
)
from backend.engines.workflow.adapters.registry import get_adapter
from backend.engines.workflow.parameters import (
    resolve_defaults,
    schema_for,
    validate_parameters,
)

_ID = r"^[a-z0-9_\-]{1,64}$"


class CalculationRequestSerializer(serializers.Serializer):
    material_id = serializers.RegexField(r"^[A-Za-z0-9_\-]{1,64}$")
    program_id = serializers.RegexField(_ID)
    properties = serializers.ListField(
        child=serializers.RegexField(_ID), min_length=1, max_length=10
    )
    method_id = serializers.RegexField(_ID)
    profile_id = serializers.RegexField(_ID)
    parameters = serializers.DictField(required=False, default=dict)
    # an earlier calculation whose geometry optimization this one starts from
    reuse_relax_from = serializers.RegexField(
        r"^calc-[A-Za-z0-9]{1,40}$", required=False, allow_null=True
    )

    def validate_properties(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError(
                "Each property may be selected only once."
            )
        return value

    def validate_parameters(self, value):
        if len(value) > 50:
            raise serializers.ValidationError("Too many parameters.")
        return value


# Changes to the limits for the current context only (override_cluster_limits).
_LIMITS_OVERRIDE: ContextVar[dict | None] = ContextVar("limits_override", default=None)


def cluster_limits() -> ClusterLimits:
    """Resource policy for estimates and checks: administrator settings over the
    environment defaults, then any override_cluster_limits of this context."""
    from backend.apps.administration import policies

    p = policies.current()
    limits = ClusterLimits(
        cores_per_node=int(p["cores_per_node"]),
        max_nodes=int(p["max_nodes"]),
        max_concurrent_jobs=int(p["max_concurrent_jobs"]),
        max_walltime_hours=float(p["max_walltime_hours"]),
        single_node_walltime_hours=float(p["single_node_walltime_hours"]),
    )
    changes = _LIMITS_OVERRIDE.get()
    return replace(limits, **changes) if changes else limits


@contextmanager
def override_cluster_limits(**changes) -> Iterator[None]:
    """Use other limits (ClusterLimits field names) for the code run inside, without
    touching the stored policy. Used by the workflow tests (``--cores``), so a test run
    can use fewer cores than users' calculations."""
    unknown = set(changes) - set(ClusterLimits.__dataclass_fields__)
    if unknown:
        raise ValueError(f"Unknown cluster limits: {sorted(unknown)}")
    token = _LIMITS_OVERRIDE.set(changes)
    try:
        yield
    finally:
        _LIMITS_OVERRIDE.reset(token)


@dataclass
class ValidationReport:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    request: CalculationRequest | None = None
    normalized: dict | None = None
    admin: bool = False  # the requesting user is an administrator
    test_run: bool = (
        False  # some property is not validated yet: recorded as a test calculation
    )

    @property
    def valid(self) -> bool:
        return not self.errors and self.request is not None

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "request": self.normalized,
        }


def is_admin(user_id: str) -> bool:
    """Administrators may submit ``testing`` properties as test runs (validation on
    the cluster)."""
    from backend.apps.users.repository import UserRepository

    user = UserRepository().get_by_id(user_id)
    return bool(user and user.is_admin)


def validate_request(user_id: str, data: dict) -> ValidationReport:
    report = ValidationReport()
    admin = is_admin(user_id)
    catalog = CatalogService(include_unvalidated=True if admin else None)
    err = report.errors.append

    material = MaterialRepository().get_owned(user_id, data["material_id"])
    if material is None:
        err(Issue("material_id", "Material not found."))

    program = catalog.repo.program(data["program_id"])
    if not catalog.program_usable(program):
        err(Issue("program_id", "This modeling program is not available."))
        return report
    adapter = get_adapter(program["workflow_implementation"])
    pid = program["program_id"]

    visible = {p["property_id"]: p for p in catalog.visible_properties(pid)}
    properties = []
    for prop_id in data["properties"]:
        if prop_id not in visible:
            err(
                Issue(
                    "properties", f"'{prop_id}' is not available for {program['name']}."
                )
            )
        else:
            properties.append(visible[prop_id])
    property_ids = [p["property_id"] for p in properties]

    method = next(
        (
            m
            for m in catalog.repo.methods(pid)
            if m["method_id"] == data["method_id"] and m.get("enabled")
        ),
        None,
    )
    if method is None:
        err(Issue("method_id", f"This method is not available for {program['name']}."))
    elif property_ids and not method_supports(method, property_ids):
        unsupported = [
            p
            for p in property_ids
            if p not in (method.get("supported_properties") or [])
        ]
        err(
            Issue(
                "method_id",
                f"{method['name']} does not support: {', '.join(unsupported)}.",
            )
        )

    profile = catalog.get_profile(pid, data["profile_id"])
    if profile is None:
        err(Issue("profile_id", "This calculation profile is not available."))

    params: dict = {}
    if properties and profile is not None:
        schema = schema_for(program.get("parameter_schema", []), property_ids)
        defaults = resolve_defaults(schema, profile.get("defaults", {}))
        overrides = data.get("parameters") or {}
        if not profile.get("editable"):
            changed = [
                k for k, v in overrides.items() if k not in defaults or v != defaults[k]
            ]
            if changed:
                err(
                    Issue(
                        "parameters",
                        "Parameters can only be changed with the Custom profile "
                        f"(changed: {', '.join(sorted(changed))}).",
                    )
                )
                overrides = {}
        result = validate_parameters(schema, defaults, overrides)
        report.errors.extend(Issue(e.field, e.message) for e in result.errors)
        params = result.values

    if report.errors:
        return report

    request = CalculationRequest(
        program=program,
        properties=properties,
        method=method,
        profile=profile,
        parameters=params,
        structure=StructureFacts.from_dict(material["facts"]),
    )
    errors, warnings = adapter.check_request(request, cluster_limits())
    report.errors.extend(errors)
    report.warnings.extend(warnings)
    unvalidated = [
        p["name"] for p in properties if p.get("validation_status") != VALIDATED
    ]
    if unvalidated:
        tail = (
            ". It runs as a test calculation (validation run)."
            if admin
            else ". Submission will be enabled after validation."
        )
        report.warnings.append(
            Issue(
                "properties",
                "Not yet validated on this cluster: " + ", ".join(unvalidated) + tail,
            )
        )
    report.test_run = bool(unvalidated)
    report.admin = admin
    report.request = request
    report.normalized = {
        "material_id": material["material_id"],
        "program_id": pid,
        "properties": property_ids,
        "method_id": method["method_id"],
        "profile_id": profile["profile_id"],
        "parameters": params,
    }
    if data.get("reuse_relax_from"):
        report.normalized["reuse_relax_from"] = data["reuse_relax_from"]
    return report


def estimate_request(user_id: str, data: dict) -> dict:
    report = validate_request(user_id, data)
    body = report.to_dict()
    body["estimate"] = None
    if report.valid:
        adapter = get_adapter(report.request.program["workflow_implementation"])
        body["estimate"] = adapter.estimate(report.request, cluster_limits()).to_dict()
        body["estimate"]["credits_enabled"] = settings.FEATURES["CREDITS_ENABLED"]
    return body
