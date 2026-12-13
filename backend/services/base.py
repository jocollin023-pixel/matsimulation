"""Service contract.

A *service* is one user-facing feature (calculations today; database exploration, a Python
runner and others later). The request path is always

    frontend page -> REST API (the service's urlconf) -> service module -> engine -> response

A service declares, in one :class:`ServiceDescriptor`:

* ``mounts``: the REST API it adds, as ``(prefix, urlconf)`` pairs mounted under ``/api/v1/``;
* ``nav``: the frontend navigation entries it contributes (the frontend registers the pages);
* ``engines``: engine factories it needs (see backend/engines), registered on load;
* ``required_role``: the lowest role that sees the service at all.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from shared.enums import UserRole, role_at_least


@dataclass(frozen=True)
class NavEntry:
    label: str
    path: str
    min_role: str = UserRole.USER
    order: int = 100


@dataclass(frozen=True)
class Mount:
    prefix: str            # e.g. "calculations/" -> /api/v1/calculations/
    urlconf: str           # dotted module path of a urls.py


@dataclass(frozen=True)
class ServiceDescriptor:
    id: str
    name: str
    description: str = ""
    required_role: str = UserRole.USER
    mounts: tuple[Mount, ...] = ()
    nav: tuple[NavEntry, ...] = ()
    engines: dict[str, Callable] = field(default_factory=dict)

    def visible_to(self, role: str | None) -> bool:
        return role_at_least(role, self.required_role)

    def to_public_dict(self, role: str | None) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "nav": [
                {"label": n.label, "path": n.path, "order": n.order}
                for n in sorted(self.nav, key=lambda n: (n.order, n.label))
                if role_at_least(role, n.min_role)
            ],
        }
