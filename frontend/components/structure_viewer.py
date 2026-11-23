"""3D crystal structure viewer: Crystal Toolkit's StructureMoleculeComponent (webapp.md 2.4).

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

from functools import lru_cache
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
    for _old, _new in (("with_local_env_strategy", "from_local_env_strategy"),
                       ("with_empty_graph", "from_empty_graph"),
                       ("with_edges", "from_edges")):
        if not hasattr(_cls, _old) and hasattr(_cls, _new):
            setattr(_cls, _old, getattr(_cls, _new))

VIEWER_ID = "material-structure"
CACHE_TIMEOUT_SECONDS = 600


@lru_cache(maxsize=1)
def viewer() -> StructureMoleculeComponent:
    return StructureMoleculeComponent(
        id=VIEWER_ID,
        className="ctk-viewer",
        bonding_strategy="CrystalNN",
        color_scheme="VESTA",
        bonded_sites_outside_unit_cell=True,
        hide_incomplete_bonds=True,
        show_compass=True,
        show_position_button=False,
    )


def data_id() -> str:
    """Id of the store that holds the displayed structure (Crystal Toolkit prefixes ids with "CT")."""
    return viewer().id()


def install(app) -> None:
    """Register Crystal Toolkit callbacks on ``app`` (call once, after the app is created)."""
    viewer()
    cache = Cache(config={"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": CACHE_TIMEOUT_SECONDS})
    cache.init_app(app.server)
    for component in list(MPComponent._callbacks_to_generate):
        component.generate_callbacks(app, cache)


def stores() -> list:
    """Hidden stores that hold the Crystal Toolkit component state (must be in every layout)."""
    viewer()
    return list(chain.from_iterable(MPComponent._app_stores_dict.values()))


PLACEHOLDER_ID = "structure-viewer-placeholder"


def viewer_layout(placeholder: str = "Upload or select a material to see its structure.") -> html.Div:
    """The Crystal Toolkit 3D view. Its colour legend and display options (bonding, colours,
    radii, unit cell) are built into the scene: the gear button opens them. They must not be
    rendered a second time, because Dash requires unique component ids.

    The scene must never be hidden with ``display: none``: its camera controls measure the
    canvas when they start, and a 0 x 0 canvas breaks rotation for good. Instead, an overlay
    (``PLACEHOLDER_ID``) covers the scene while no structure is selected; pages toggle its style.
    """
    return html.Div(
        html.Div([
            viewer()._sub_layouts["struct"],
            html.Div(placeholder, id=PLACEHOLDER_ID, className="ctk-placeholder"),
        ], className="ctk-scene"),
        id="structure-viewer", className="structure-viewer",
    )
