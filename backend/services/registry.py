"""Service registry.

Services are listed in ``settings.PLATFORM_SERVICES`` as dotted paths to
:class:`~backend.services.base.ServiceDescriptor` objects. Adding a service = writing its
descriptor and adding one line to that setting. The registry imports them once, registers
their engines, and hands their URL mounts to backend/config/urls.py.
"""

from __future__ import annotations

import threading

from django.conf import settings
from django.urls import include, path
from django.utils.module_loading import import_string

from backend.engines.registry import engine_ids, register_engine
from backend.services.base import ServiceDescriptor

_services: dict[str, ServiceDescriptor] = {}
_loaded = False
_lock = threading.Lock()


def register(service: ServiceDescriptor) -> ServiceDescriptor:
    if service.id in _services and _services[service.id] is not service:
        raise ValueError(f"Service {service.id!r} is already registered.")
    _services[service.id] = service
    known = set(engine_ids())
    for engine_id, factory in service.engines.items():
        if engine_id not in known:
            register_engine(engine_id, factory)
    return service


def _configured_paths() -> list[str]:
    paths = list(getattr(settings, "PLATFORM_SERVICES", []))
    if getattr(settings, "ENABLE_EXAMPLE_SERVICES", False):
        paths.append("backend.apps.hello.service.SERVICE")
    return paths


def load_services() -> dict[str, ServiceDescriptor]:
    global _loaded
    if not _loaded:
        with _lock:
            if not _loaded:
                for dotted in _configured_paths():
                    register(import_string(dotted))
                _loaded = True
    return _services


def get_service(service_id: str) -> ServiceDescriptor | None:
    return load_services().get(service_id)


def visible_services(role: str | None) -> list[ServiceDescriptor]:
    return [s for s in load_services().values() if s.visible_to(role)]


def service_urlpatterns() -> list:
    patterns = []
    seen: set[str] = set()
    for service in load_services().values():
        for mount in service.mounts:
            if mount.prefix in seen:
                raise ValueError(f"API prefix {mount.prefix!r} is mounted twice.")
            seen.add(mount.prefix)
            patterns.append(path(f"api/v1/{mount.prefix}", include(mount.urlconf)))
    return patterns
