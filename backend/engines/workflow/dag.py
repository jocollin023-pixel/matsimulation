"""Workflow DAG utilities (webapp.md 6.2): ordering, cycle detection, and layout for
drawing."""

from __future__ import annotations

from collections.abc import Iterable


class CycleError(ValueError):
    pass


def topological_order(nodes: dict[str, Iterable[str]]) -> list[str]:
    """Kahn's algorithm. ``nodes`` maps node -> dependencies. Insertion order breaks
    ties."""
    deps = {n: [d for d in ds if d in nodes] for n, ds in nodes.items()}
    unknown = {d for ds in nodes.values() for d in ds} - set(nodes)
    if unknown:
        raise ValueError(f"Unknown dependencies: {sorted(unknown)}")
    remaining = {n: set(ds) for n, ds in deps.items()}
    order: list[str] = []
    while remaining:
        ready = [n for n, ds in remaining.items() if not ds]
        if not ready:
            raise CycleError(f"Cycle among: {sorted(remaining)}")
        for n in ready:
            order.append(n)
            del remaining[n]
        for ds in remaining.values():
            ds.difference_update(ready)
    return order


def layers(nodes: dict[str, Iterable[str]]) -> dict[str, int]:
    """Depth of each node (longest dependency chain), used as its column when
    drawing."""
    depth: dict[str, int] = {}
    for n in topological_order(nodes):
        depth[n] = max((depth[d] + 1 for d in nodes[n]), default=0)
    return depth


def layout(nodes: dict[str, Iterable[str]]) -> dict[str, tuple[float, float]]:
    """(x, y) positions: x = layer, y spread evenly within a layer."""
    depth = layers(nodes)
    by_layer: dict[int, list[str]] = {}
    for n in topological_order(nodes):
        by_layer.setdefault(depth[n], []).append(n)
    pos = {}
    for x, members in by_layer.items():
        for i, n in enumerate(members):
            pos[n] = (float(x), float((len(members) - 1) / 2 - i))
    return pos
