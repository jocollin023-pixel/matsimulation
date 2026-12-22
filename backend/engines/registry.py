"""Engine registry (no Django imports).

Engines are registered as zero-argument factories, so nothing connects to a back-end
until a service asks for it. ``override_engine`` replaces one engine in tests.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from backend.engines.base import Engine

_factories: dict[str, Callable[[], Engine]] = {}
_instances: dict[str, Engine] = {}
_overrides: dict[str, Engine] = {}
_lock = threading.Lock()


class UnknownEngine(KeyError):
    pass


def register_engine(
    engine_id: str, factory: Callable[[], Engine], *, replace: bool = False
) -> None:
    with _lock:
        if engine_id in _factories and not replace:
            raise ValueError(f"Engine {engine_id!r} is already registered.")
        _factories[engine_id] = factory
        _instances.pop(engine_id, None)


def get_engine(engine_id: str) -> Engine:
    if engine_id in _overrides:
        return _overrides[engine_id]
    instance = _instances.get(engine_id)
    if instance is not None:
        return instance
    with _lock:
        if engine_id not in _instances:
            try:
                factory = _factories[engine_id]
            except KeyError:
                raise UnknownEngine(engine_id) from None
            _instances[engine_id] = factory()
        return _instances[engine_id]


def engine_ids() -> list[str]:
    return sorted(_factories)


def override_engine(engine_id: str, engine: Engine | None) -> None:
    """Install a fake engine (tests only). Pass None to remove it."""
    if engine is None:
        _overrides.pop(engine_id, None)
    else:
        _overrides[engine_id] = engine
