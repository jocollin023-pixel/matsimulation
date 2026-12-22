"""3D crystal structure viewer: Crystal Toolkit's StructureMoleculeComponent (webapp.md
2.4).

Crystal Toolkit components register their callbacks once per app and keep their
state in hidden ``dcc.Store`` elements that must be part of the layout. Its
``CrystalToolkitPlugin`` would do that, but it freezes the app layout (ours is
built per request, for the session-dependent navbar) and loads Bulma and Font
Awesome from a CDN. So the wiring is done here instead:

- ``viewer()`` creates the single component instance at startup. Component ids
  must be unique, so it is never created inside a page layout.
- ``install(app)`` generates the component callbacks with a server-side cache.
- ``stores()`` returns the hidden stores; ``serve_layout`` adds them to every page.

Pages put ``viewer_layout()`` in their layout and fill the viewer with a callback
that outputs a pymatgen ``Structure.as_dict()`` to ``Output(data_id(), "data")``.
"""

from __future__ import annotations

from functools import cache
from itertools import chain

from crystal_toolkit.components.structure import StructureMoleculeComponent
from crystal_toolkit.core.mpcomponent import MPComponent
from dash import html
from flask_caching import Cache
from pymatgen.analysis.graphs import MoleculeGraph, StructureGraph

# Compatibility: crystal-toolkit 2026.7.20 still calls the graph constructors that
# pymatgen renamed from with_* to from_*. Without these aliases bonding fails and the
# viewer stays empty. Remove once crystal-toolkit uses the new names.
for _cls in (StructureGraph, MoleculeGraph):
    for _old, _new in (
        ("with_local_env_strategy", "from_local_env_strategy"),
        ("with_empty_graph", "from_empty_graph"),
        ("with_edges", "from_edges"),
    ):
        if not hasattr(_cls, _old) and hasattr(_cls, _new):
            setattr(_cls, _old, getattr(_cls, _new))

# One Crystal Toolkit component per place it is shown. Ids must be unique and callbacks
# are registered once, so every viewer is created at startup (``install``), never inside
# a layout.
VIEWERS = {
    "material": "material-structure",  # Submit page: the uploaded / selected material
    # Calculation page: the calculated (optimized) structure
    "result": "result-structure",
    "tools": "tools-structure",  # Tools page: the structure being edited (next.md E)
}
CACHE_TIMEOUT_SECONDS = 600


def viewer(name: str = "material") -> StructureMoleculeComponent:
    # One cache key per name: viewer() and viewer("material") must return the same
    # instance, otherwise Crystal Toolkit renames the duplicate (e.g.
    # "material-structure-1").
    return _viewer(name)


@cache
def _viewer(name: str) -> StructureMoleculeComponent:
    return StructureMoleculeComponent(
        id=VIEWERS[name],
        className="ctk-viewer",
        bonding_strategy="CrystalNN",
        color_scheme="VESTA",
        bonded_sites_outside_unit_cell=True,
        hide_incomplete_bonds=True,
        show_compass=True,
        show_position_button=False,
    )


def data_id(name: str = "material") -> str:
    """Id of the store that holds the displayed structure (Crystal Toolkit prefixes
    ids with "CT")."""
    return viewer(name).id()


def container_id(name: str = "material") -> str:
    return "structure-viewer" if name == "material" else f"{name}-structure-viewer"


def placeholder_id(name: str = "material") -> str:
    return f"{container_id(name)}-placeholder"


def _all_viewers() -> None:
    for name in VIEWERS:
        viewer(name)


def cache_config() -> dict:
    """Crystal Toolkit keeps viewer state between callbacks in this cache. Production
    runs several gunicorn workers, and the next callback may reach another one, so
    the cache must be shared: a directory on the local disk (FRONTEND_CACHE_DIR,
    default <tmp>/mpplatform-frontend-cache). Tests and development may use the
    in-process cache with FRONTEND_CACHE_DIR=memory."""
    import os
    import tempfile

    where = os.environ.get("FRONTEND_CACHE_DIR", "").strip()
    if where == "memory":
        return {
            "CACHE_TYPE": "SimpleCache",
            "CACHE_DEFAULT_TIMEOUT": CACHE_TIMEOUT_SECONDS,
        }
    where = where or os.path.join(tempfile.gettempdir(), "mpplatform-frontend-cache")
    os.makedirs(where, mode=0o700, exist_ok=True)
    return {
        "CACHE_TYPE": "FileSystemCache",
        "CACHE_DIR": where,
        "CACHE_THRESHOLD": 2000,
        "CACHE_DEFAULT_TIMEOUT": CACHE_TIMEOUT_SECONDS,
    }


def install(app) -> None:
    """Register Crystal Toolkit callbacks on ``app`` (call once, after the app is
    created)."""
    _all_viewers()
    cache = Cache(config=cache_config())
    cache.init_app(app.server)
    for component in list(MPComponent._callbacks_to_generate):
        component.generate_callbacks(app, cache)


def stores() -> list:
    """Hidden stores that hold the Crystal Toolkit component state (must be in every
    layout)."""
    _all_viewers()
    return list(chain.from_iterable(MPComponent._app_stores_dict.values()))


PLACEHOLDER_ID = placeholder_id("material")


def viewer_layout(
    placeholder: str = "Upload or select a material to see its structure.",
    name: str = "material",
) -> html.Div:
    """The Crystal Toolkit 3D view. Its colour legend and display options (bonding,
    colours, radii, unit cell) are built into the scene: the gear button opens them.
    They must not be rendered a second time, because Dash requires unique component ids.

    The scene must never be hidden with ``display: none``: its camera controls measure
    the canvas when they start, and a 0 x 0 canvas breaks rotation for good. Instead, an
    overlay (``placeholder_id(name)``) covers the scene while no structure is shown;
    pages toggle its style.
    """
    return html.Div(
        html.Div(
            [
                viewer(name)._sub_layouts["struct"],
                html.Div(
                    placeholder, id=placeholder_id(name), className="ctk-placeholder"
                ),
            ],
            className="ctk-scene",
        ),
        id=container_id(name),
        className="structure-viewer",
    )
