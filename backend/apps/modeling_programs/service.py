"""Catalog rules: what users may see and select (webapp.md 4.3 steps 2-6, 5.2-5.3).

* A program is usable when it is enabled and its ``workflow_implementation`` has
  a registered code adapter.
* A property is shown when it is enabled and validated. In development
  (``CATALOG_INCLUDE_UNVALIDATED``), unvalidated properties are also shown, with
  a flag.
* Methods are filtered to those that support every selected property.
* Parameter schemas come from the selected program only, filtered to the
  selected properties, with defaults from the selected profile.
"""

from __future__ import annotations

from django.conf import settings

from backend.apps.modeling_programs.repository import CatalogRepository
from backend.common.exceptions import NotFound
from backend.engines.workflow.adapters.registry import get_adapter
from backend.engines.workflow.parameters import resolve_defaults, schema_for

VALIDATED = "validated"


def program_public(doc: dict, n_properties: int) -> dict:
    return {
        "program_id": doc["program_id"],
        "name": doc["name"],
        "description": doc.get("description", ""),
        "version_info": doc.get("version_info", ""),
        "validation_status": doc.get("validation_status"),
        "n_properties": n_properties,
    }


def property_public(doc: dict) -> dict:
    return {
        "property_id": doc["property_id"],
        "name": doc["name"],
        "description": doc.get("description", ""),
        "category": doc.get("category"),
        "validation_status": doc.get("validation_status"),
        "validated": doc.get("validation_status") == VALIDATED,
        "relaxation": doc.get("relaxation"),
        "expected_outputs": doc.get("expected_outputs", []),
        "visualization_types": doc.get("visualization_types", []),
    }


def method_public(doc: dict) -> dict:
    return {
        "method_id": doc["method_id"],
        "name": doc["name"],
        "category": doc.get("category"),
        "description": doc.get("description", ""),
        "cost_factor": doc.get("cost_factor", 1.0),
        "supported_properties": doc.get("supported_properties"),
    }


def profile_public(doc: dict) -> dict:
    return {
        "profile_id": doc["profile_id"],
        "name": doc["name"],
        "description": doc.get("description", ""),
        "editable": bool(doc.get("editable")),
        "defaults": doc.get("defaults", {}),
    }


def method_supports(method: dict, property_ids: list[str]) -> bool:
    supported = method.get("supported_properties")
    return supported is None or all(p in supported for p in property_ids)


class CatalogService:
    def __init__(self, *, include_unvalidated: bool | None = None) -> None:
        self.repo = CatalogRepository()
        self.include_unvalidated = (
            settings.CATALOG["INCLUDE_UNVALIDATED"]
            if include_unvalidated is None
            else include_unvalidated
        )

    @classmethod
    def for_user(cls, user) -> CatalogService:
        """The catalog as ``user`` sees it: administrators also see the ``testing``
        properties, so they can run the validation calculations in production (those are
        recorded as test runs).
        """
        admin = bool(getattr(user, "is_admin", False))
        return cls(include_unvalidated=settings.CATALOG["INCLUDE_UNVALIDATED"] or admin)

    # --- visibility -----------------------------------------------------------
    @staticmethod
    def program_usable(doc: dict | None) -> bool:
        return bool(
            doc
            and doc.get("enabled")
            and get_adapter(doc.get("workflow_implementation"))
        )

    def property_visible(self, doc: dict) -> bool:
        return bool(doc.get("enabled")) and (
            doc.get("validation_status") == VALIDATED or self.include_unvalidated
        )

    def get_program(self, program_id: str) -> dict:
        doc = self.repo.program(program_id)
        if not self.program_usable(doc):
            raise NotFound("Modeling program not found.")
        return doc

    def visible_properties(self, program_id: str) -> list[dict]:
        return [p for p in self.repo.properties(program_id) if self.property_visible(p)]

    # --- listings -------------------------------------------------------------
    def list_programs(self) -> list[dict]:
        out = []
        for doc in self.repo.programs():
            if self.program_usable(doc):
                props = self.visible_properties(doc["program_id"])
                if props:
                    out.append(program_public(doc, len(props)))
        return out

    def list_properties(self, program_id: str) -> list[dict]:
        self.get_program(program_id)
        return [property_public(p) for p in self.visible_properties(program_id)]

    def list_methods(
        self, program_id: str, property_ids: list[str] | None = None
    ) -> list[dict]:
        self.get_program(program_id)
        methods = [m for m in self.repo.methods(program_id) if m.get("enabled")]
        if property_ids:
            methods = [m for m in methods if method_supports(m, property_ids)]
        return [method_public(m) for m in methods]

    def list_profiles(self, program_id: str) -> list[dict]:
        self.get_program(program_id)
        return [
            profile_public(p)
            for p in self.repo.profiles(program_id)
            if p.get("enabled")
        ]

    def get_profile(self, program_id: str, profile_id: str) -> dict | None:
        return next(
            (
                p
                for p in self.repo.profiles(program_id)
                if p["profile_id"] == profile_id and p.get("enabled")
            ),
            None,
        )

    def parameter_schema(
        self, program_id: str, property_ids: list[str], profile_id: str | None
    ) -> dict:
        program = self.get_program(program_id)
        visible = {p["property_id"] for p in self.visible_properties(program_id)}
        unknown = [p for p in property_ids if p not in visible]
        if unknown:
            raise NotFound(f"Unknown property for this program: {', '.join(unknown)}.")
        profile = self.get_profile(program_id, profile_id) if profile_id else None
        if profile_id and profile is None:
            raise NotFound("Calculation profile not found.")
        schema = schema_for(program.get("parameter_schema", []), property_ids)
        defaults = resolve_defaults(schema, (profile or {}).get("defaults", {}))
        return {
            "program_id": program_id,
            "properties": property_ids,
            "profile_id": profile_id,
            "editable": bool(profile and profile.get("editable")),
            "parameters": [
                {**spec, "default": defaults[spec["key"]]} for spec in schema
            ],
        }
