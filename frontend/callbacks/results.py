"""Calculation page: tab switching, results (webapp.md 4.5) and job files (webapp.md
4.4)."""

from __future__ import annotations

from dash import ALL, Input, Output, State, callback, ctx, html, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.callbacks.common import session_expired
from frontend.components import results as rv
from frontend.components import structure_viewer
from frontend.components.common import alert
from frontend.components.files import files_view
from frontend.pages.calculation_detail import TABS

HIDDEN = {"display": "none"}
SHOWN: dict = {}
KIND_ORDER = (
    "energetics",
    "structure_analysis",
    "convergence",
    "band_structure",
    "band_analysis",
    "spin_orbit",
    "dos",
    "charges",
    "charge_density",
    "magnetism",
    "phonons",
    "thermal",
    "thermal_conductivity",
    "vibrational_spectra",
    "md",
    "elastic",
    "eos",
    "dielectric",
    "optics",
    "transport",
    "defects",
    "migration",
    "surface",
    "gw",
    "excitons",
    "hubbard",
)
KIND_TITLES = {
    "convergence": "Geometry optimization convergence",
    "band_structure": "Electronic band structure",
    "dos": "Density of states",
    "phonons": "Phonons",
    "elastic": "Elastic properties",
    "eos": "Equation of state",
    "dielectric": "Dielectric and piezoelectric response",
    "optics": "Optical properties",
    "structure_analysis": "Crystal structure and geometry",
    "energetics": "Energetics",
    "band_analysis": "Band edges and effective masses",
    "charges": "Atomic charges and charge transfer",
    "charge_density": "Charge density and potential",
    "magnetism": "Magnetic properties",
    "thermal": "Quasi-harmonic thermodynamics",
    "thermal_conductivity": "Lattice thermal conductivity",
    "vibrational_spectra": "Infrared and Raman spectra",
    "transport": "Electronic transport",
    "defects": "Point defects",
    "migration": "Migration barriers",
    "surface": "Surface energy, work function and adsorption",
    "spin_orbit": "Spin-orbit coupling",
    "gw": "Quasiparticle energies (G₀W₀)",
    "excitons": "Excitons and optical absorption (Bethe-Salpeter)",
    "hubbard": "DFT+U",
    "md": "Molecular dynamics",
}


@callback(
    *[Output(f"pane-{tab}", "className") for tab in TABS],
    Input("calc-tabs", "active_tab"),
)
def switch_tab(active):
    active = active if active in TABS else "overview"
    return tuple(
        "calc-pane" if tab == active else "calc-pane calc-pane-offscreen"
        for tab in TABS
    )


def _first_data(items: list[dict]) -> dict | None:
    return next((i["data"] for i in items if i.get("data")), None)


def results_views(client, calc_id: str, overview: dict) -> list:
    """Cards for every available result kind, in a fixed order."""
    fetched = {
        kind: client.calculation_result(calc_id, kind)
        for kind in overview.get("available", [])
    }
    cards = []
    bands = _first_data(fetched.get("band_structure", []))
    dos = _first_data(fetched.get("dos", []))
    builders = {
        "convergence": rv.convergence_figure,
        "band_structure": lambda d: rv.band_structure_view(d, dos),
        "dos": rv.dos_view,
        "phonons": rv.phonon_view,
        "elastic": rv.elastic_view,
        "eos": rv.eos_view,
        "dielectric": rv.dielectric_view,
        "optics": rv.optics_view,
        "structure_analysis": rv.structure_analysis_view,
        "energetics": rv.energetics_view,
        "band_analysis": rv.band_analysis_view,
        "charges": rv.charges_view,
        "charge_density": rv.charge_density_view,
        "magnetism": rv.magnetism_view,
        "thermal": rv.thermal_view,
        "thermal_conductivity": rv.thermal_conductivity_view,
        "vibrational_spectra": rv.spectra_view,
        "transport": rv.transport_view,
        "defects": rv.defects_view,
        "migration": rv.migration_view,
        "surface": rv.surface_view,
        "spin_orbit": rv.spin_orbit_view,
        "gw": rv.gw_view,
        "excitons": rv.excitons_view,
        "hubbard": rv.hubbard_view,
        "md": rv.md_view,
    }
    for kind in KIND_ORDER:
        items = fetched.get(kind, [])
        if kind in ("structure_analysis", "charges"):
            # the final structure / one set of charges
            items = [i for i in items if i.get("data")][-1:]
        for item in items:
            if not item.get("data"):
                continue
            subtitle = (
                item.get("stage_label")
                if kind in ("convergence", "structure_analysis")
                else None
            )
            if kind == "dos" and bands:
                subtitle = (
                    "element- and orbital-projected (click legend entries to show or"
                    " hide)"
                )
            if (
                kind == "dos"
                and (item["data"].get("at_fermi") or {}).get("total") is not None
            ):
                at_fermi = f"N(E_F) = {item['data']['at_fermi']['total']:.3f} states/eV"
                subtitle = f"{subtitle} · {at_fermi}" if subtitle else at_fermi
            if kind == "magnetism":
                subtitle = item.get("stage_label")
            cards.append(
                rv.card(
                    KIND_TITLES[kind], builders[kind](item["data"]), subtitle=subtitle
                )
            )
    return cards


@callback(
    Output("results-summary", "children"),
    Output("results-lattice", "children"),
    Output("results-body", "children"),
    Output(structure_viewer.data_id("result"), "data"),
    Output(structure_viewer.placeholder_id("result"), "style"),
    Input("calc-tabs", "active_tab"),
    Input("results-refresh", "n_clicks"),
    Input("calc-version", "data"),
    State("calc-id", "data"),
)
def load_results(active, _clicks, _version, calc_id):
    if active != "results" or not calc_id:
        return no_update, no_update, no_update, no_update, no_update
    try:
        client = session_client()
        overview = client.calculation_results(calc_id)
        structures = client.calculation_structures(calc_id)
        body = results_views(client, calc_id, overview)
    except AuthExpired:
        return session_expired(), None, None, no_update, SHOWN
    except ApiError as exc:
        return alert(exc.message), None, None, no_update, SHOWN

    errors = [
        alert(
            (
                f"{(e.get('stage') or '').replace('_', ' ')}: {e['message']}"
                if e.get("stage")
                else e["message"]
            ),
            "warning",
        )
        for e in overview.get("errors") or []
    ]
    has_values = overview.get("energy_ev") is not None or overview.get("available")
    summary = (
        [*errors, rv.summary_cards(overview)]
        if has_values
        else [
            *errors,
            html.Div(
                "No results yet. They appear here as soon as the first stage with"
                " results has finished (status:"
                f" {(overview.get('status') or '').replace('_', ' ')}).",
                className="text-muted mb-3",
            ),
        ]
    )
    lattice = overview.get("lattice") or {}
    lattice_card = (
        rv.card(
            "Lattice parameters",
            rv.lattice_table(lattice.get("initial"), lattice.get("final")),
            subtitle=(
                "calculated:"
                f" {(overview.get('headline_stage') or '—').replace('_', ' ')}"
            ),
        )
        if lattice.get("final")
        else None
    )
    final = structures.get("final")
    return (
        summary,
        lattice_card,
        body,
        (final if final else no_update),
        (HIDDEN if final else SHOWN),
    )


@callback(
    Output("files-data", "data"),
    Input("calc-tabs", "active_tab"),
    Input("files-refresh", "n_clicks"),
    State("calc-id", "data"),
)
def load_files(active, _clicks, calc_id):
    if active != "files" or not calc_id:
        return no_update
    try:
        return session_client().calculation_files(calc_id)
    except AuthExpired:
        auth_session.logout_session()
        return {
            "available": False,
            "reason": "Your session has ended. Please log in again.",
        }
    except ApiError as exc:
        return {"available": False, "reason": exc.message}


@callback(
    Output("files-body", "children"),
    Input("files-data", "data"),
    Input("files-category", "value"),
    Input("files-search", "value"),
    State("calc-id", "data"),
)
def render_files(listing, categories, search, calc_id):
    return files_view(calc_id, listing, categories, search)


def _folder_files(listing: dict | None, file_id: str, path: str) -> list[dict]:
    """Listed files inside ``path`` of the run directory that holds ``file_id``."""
    files = (listing or {}).get("files") or []
    sample = next((f for f in files if f["file_id"] == file_id), None)
    if sample is None:
        return []
    return [
        f
        for f in files
        if (f.get("job_name"), f.get("job_index"), f.get("stage"))
        == (sample.get("job_name"), sample.get("job_index"), sample.get("stage"))
        and f["name"].startswith(path + "/")
    ]


def delete_question(target: dict, listing: dict | None) -> str:
    """The confirmation asked before deleting a file or a folder."""
    if target.get("path"):
        count = len(_folder_files(listing, target["file_id"], target["path"]))
        plural = "s" if count != 1 else ""
        return (
            f"Delete the folder {target['path']} and everything in it ({count} listed"
            f" file{plural})? It is removed from the run directory for good."
        )
    files = (listing or {}).get("files") or []
    name = next(
        (f["name"] for f in files if f["file_id"] == target["file_id"]), "this file"
    )
    return f"Delete {name}? The file is removed from the run directory for good."


@callback(
    Output("files-delete-target", "data"),
    Output("files-delete-confirm", "message"),
    Output("files-delete-confirm", "displayed"),
    Input({"type": "file-delete", "file_id": ALL}, "n_clicks"),
    Input({"type": "folder-delete", "file_id": ALL, "path": ALL}, "n_clicks"),
    State("files-data", "data"),
    prevent_initial_call=True,
)
def ask_delete_file(file_clicks, folder_clicks, listing):
    """A delete button was pressed: remember the file or folder and ask for
    confirmation."""
    trigger = ctx.triggered_id
    if not trigger or not any([*(file_clicks or []), *(folder_clicks or [])]):
        return no_update, no_update, no_update  # buttons were just rendered
    target = {"file_id": trigger["file_id"], "path": trigger.get("path")}
    return target, delete_question(target, listing), True


@callback(
    Output("files-data", "data", allow_duplicate=True),
    Output("files-feedback", "children"),
    Input("files-delete-confirm", "submit_n_clicks"),
    State("files-delete-target", "data"),
    State("calc-id", "data"),
    prevent_initial_call=True,
)
def delete_file(confirmed, target, calc_id):
    """Delete the confirmed file or folder, then list the files again."""
    if not confirmed or not target or not calc_id:
        return no_update, no_update
    client = session_client()
    try:
        if target.get("path"):
            deleted = client.delete_calculation_folder(
                calc_id, target["file_id"], target["path"]
            )
        else:
            deleted = client.delete_calculation_file(calc_id, target["file_id"])
        listing = client.calculation_files(calc_id)
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(exc.message, "danger")
    return listing, alert(f"Deleted {deleted.get('deleted')}.", "success")
