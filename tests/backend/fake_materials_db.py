"""In-memory stand-in for the external materials database (next.md C4)."""

from backend.integrations.materials_db.client import (
    DbStructure,
    MaterialNotFound,
    MaterialsDbUnavailable,
)


class FakeMaterialsDb:
    def __init__(self, entries: dict[str, dict] | None = None):
        self.entries = dict(entries or {})  # id -> pymatgen Structure dict
        self.unavailable = False
        self.calls: list[tuple[str, object]] = []

    def _check(self):
        if self.unavailable:
            raise MaterialsDbUnavailable(
                "The materials database is unreachable: ConnectionError."
            )

    def get_structure(self, material_id):
        self._check()
        self.calls.append(("get", material_id))
        if material_id not in self.entries:
            raise MaterialNotFound(material_id)
        return self._entry(material_id)

    def get_structures(self, ids):
        self._check()
        self.calls.append(("batch", list(ids)))
        found = [self._entry(i) for i in ids if i in self.entries]
        return found, [i for i in ids if i not in self.entries]

    def _entry(self, material_id):
        structure = self.entries[material_id]
        return DbStructure(
            id=material_id,
            formula="",
            structure=structure,
            source="fake-db",
            updated_at="2026-11-01T00:00:00Z",
        )
