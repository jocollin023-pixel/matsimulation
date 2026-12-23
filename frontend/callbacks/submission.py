"""Submission wizard callbacks (webapp.md 4.3).

When the program changes, selections the new program does not support are cleared
and properties, methods, profiles and parameters are reloaded (step 3 rule).
"""

from __future__ import annotations

import base64
import binascii
import uuid

from dash import ALL, Input, Output, State, callback, ctx, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components import structure_viewer
from frontend.components.common import alert, job_url
from frontend.components.submission import (
    estimate_view,
    material_option,
    material_summary,
    merge_property_values,
    method_options,
    parameter_form,
    plan_view,
    profile_options,
    property_cards,
)

DEFAULT_PROFILE = "standard"
DEFAULT_METHOD = "pbe"


def decode_upload(contents: str) -> str:
    """dcc.Upload gives 'data:<mime>;base64,<data>'; structure files are text."""
    try:
        _, encoded = contents.split(",", 1)
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("The file could not be read.") from exc
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(
        "The file is not a text file."
    )  # pragma: no cover - latin-1 decodes any bytes


# --- step 1: material ------------------------------------------------------------


@callback(
    Output("material-upload-alert", "children"),
    Output("material-select", "options"),
    Output("material-select", "value"),
    Input("material-upload", "contents"),
    State("material-upload", "filename"),
    State("material-name", "value"),
    prevent_initial_call=True,
)
def upload_material(contents, filename, name):
    if not contents or not filename:
        return no_update, no_update, no_update
    try:
        text = decode_upload(contents)
    except ValueError as exc:
        return alert(str(exc)), no_update, no_update
    try:
        client = session_client()
        result = client.upload_material(filename, text, (name or "").strip())
        materials = client.list_materials().get("results", [])
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(error_message(exc)), no_update, no_update
    material = result["material"]
    message = (
        f"This structure was already uploaded as “{material['name']}”; it has been"
        " selected."
        if result.get("duplicate")
        else f"Uploaded {material['formula']} from {filename}."
    )
    return (
        alert(message, "info" if result.get("duplicate") else "success"),
        [material_option(m) for m in materials],
        material["material_id"],
    )


HIDDEN = {"display": "none"}
SHOWN: dict = {}


@callback(
    Output("material-summary", "children"),
    Output(structure_viewer.data_id(), "data"),
    Output(structure_viewer.PLACEHOLDER_ID, "style"),
    Input("material-select", "value"),
)
def show_material(material_id):
    """Summary table and the Crystal Toolkit 3D view of the selected material.

    Crystal Toolkit ignores empty data (it keeps the previous structure), so the
    placeholder overlay is shown instead when nothing is selected or loading fails.
    The scene itself is never hidden (see ``structure_viewer.viewer_layout``).
    """
    if not material_id:
        return None, no_update, SHOWN
    try:
        client = session_client()
        return (
            material_summary(client.material(material_id)),
            client.material_structure(material_id),
            HIDDEN,
        )
    except AuthExpired:
        return session_expired(), no_update, SHOWN
    except ApiError as exc:
        return alert(exc.message), no_update, SHOWN


# --- steps 2-5: catalog selections ------------------------------------------------


@callback(
    Output("property-cards", "children"),
    Output("property-select", "data", allow_duplicate=True),
    Output("property-hint", "children"),
    Output("profile-select", "options"),
    Output("profile-select", "value"),
    Input("program-select", "value"),
    State("property-select", "data"),
    State("profile-select", "value"),
    prevent_initial_call="initial_duplicate",
)
def load_program(program_id, selected_properties, selected_profile):
    if not program_id:
        return [], [], "Select a program first.", [], None
    try:
        client = session_client()
        properties = client.program_properties(program_id)
        profiles = client.program_profiles(program_id)
    except AuthExpired:
        return [], [], session_expired(), [], None
    except ApiError as exc:
        return [], [], alert(exc.message), [], None
    available = {p["property_id"] for p in properties}
    # clear incompatible selections
    kept = [p for p in (selected_properties or []) if p in available]
    profile_ids = [p["profile_id"] for p in profiles]
    profile = (
        selected_profile
        if selected_profile in profile_ids
        else (
            DEFAULT_PROFILE
            if DEFAULT_PROFILE in profile_ids
            else (profile_ids[0] if profile_ids else None)
        )
    )
    hint = (
        "Select one or more properties. Shared stages run once."
        if properties
        else "This program has no available properties."
    )
    return (
        property_cards(properties, kept),
        kept,
        hint,
        profile_options(profiles),
        profile,
    )


@callback(
    Output("property-select", "data"),
    Input({"type": "property-group", "group": ALL}, "value"),
    State({"type": "property-group", "group": ALL}, "id"),
    prevent_initial_call=True,
)
def select_properties(values, ids):
    """The group cards' ticks, merged into one list (load_program sets it when the
    cards are rebuilt)."""
    return merge_property_values(ids or [], values or [])


@callback(
    Output("method-select", "options"),
    Output("method-select", "value"),
    Input("program-select", "value"),
    Input("property-select", "data"),
    State("method-select", "value"),
)
def load_methods(program_id, properties, selected):
    if not program_id:
        return [], None
    try:
        methods = session_client().program_methods(program_id, properties or None)
    except AuthExpired:
        return [], None
    except ApiError:
        return [], None
    ids = [m["method_id"] for m in methods]
    value = (
        selected
        if selected in ids
        else (DEFAULT_METHOD if DEFAULT_METHOD in ids else (ids[0] if ids else None))
    )
    return method_options(methods), value


# --- step 6: parameters -------------------------------------------------------------


@callback(
    Output("parameter-form", "children"),
    Output("param-schema", "data"),
    Input("program-select", "value"),
    Input("property-select", "data"),
    Input("profile-select", "value"),
)
def load_parameters(program_id, properties, profile_id):
    if not program_id or not properties or not profile_id:
        return (
            html.Div(
                "Select a program, properties and profile to see the parameters.",
                className="text-muted",
            ),
            None,
        )
    try:
        schema = session_client().parameter_schema(program_id, properties, profile_id)
    except AuthExpired:
        return session_expired(), None
    except ApiError as exc:
        return alert(exc.message), None
    return parameter_form(schema), schema


def collect_parameters(schema: dict | None, ids: list[dict], values: list) -> dict:
    """Typed parameter values from the form (only sent for editable profiles)."""
    if not schema or not schema.get("editable"):
        return {}
    specs = {s["key"]: s for s in schema.get("parameters", [])}
    out = {}
    for pid, value in zip(ids, values):
        spec = specs.get(pid["key"])
        if spec is None:
            continue
        if spec["type"] == "choice":
            value = next(
                (
                    c["value"]
                    for c in spec.get("choices", [])
                    if str(c["value"]) == str(value)
                ),
                value,
            )
        elif spec["type"] == "bool":
            value = bool(value)
        out[spec["key"]] = value
    return out


# --- steps 7-8: workflow preview, review, submit --------------------------------------


def _review_summary(payload: dict, body: dict) -> list[str]:
    request = body.get("request") or payload
    params = request.get("parameters") or {}
    return [
        f"Material: {payload['material_id']}",
        f"Program: {request['program_id'].upper()}",
        "Properties: " + ", ".join(p.replace("_", " ") for p in request["properties"]),
        f"Method: {request['method_id']} · Profile: {request['profile_id']}",
        "Parameters: " + ", ".join(f"{k}={v}" for k, v in params.items()),
    ]


PREVIEW_FIRST = "Preview the workflow first; then confirm the summary and submit."
ANSWER_REUSE = (
    "Answer the question about the optimized geometry, then confirm the summary and"
    " submit."
)


def reuse_question(candidate: dict) -> html.Div:
    """The question asked when the project already holds an identical, completed
    geometry optimization."""
    saving = candidate.get("core_hours")
    saving_text = f" (about {saving:g} core-hours)" if saving else ""
    return html.Div(
        [
            html.Strong("This geometry is already optimized. "),
            html.Span(
                [
                    "Job ",
                    html.A(
                        candidate["calculation_id"],
                        href=job_url(candidate["calculation_id"]),
                        target="_blank",
                        className="font-monospace",
                    ),
                    " in this project completed the same geometry optimization (same"
                    " structure, program, method and settings). Start from its"
                    f" optimized structure and skip the optimization{saving_text}?",
                ]
            ),
        ],
        className="small",
    )


@callback(
    Output("estimate-result", "children"),
    Output("submit-button", "disabled"),
    Output("plan-payload", "data"),
    Output("idempotency-key", "data"),
    Output("submit-hint", "children"),
    Output("reuse-relax-box", "hidden"),
    Output("reuse-relax-question", "children"),
    Output("reuse-relax-choice", "value"),
    Output("reuse-relax-candidate", "data"),
    Input("estimate-button", "n_clicks"),
    Input("reuse-relax-choice", "value"),
    State("reuse-relax-candidate", "data"),
    State("material-select", "value"),
    State("program-select", "value"),
    State("property-select", "data"),
    State("method-select", "value"),
    State("profile-select", "value"),
    State("param-schema", "data"),
    State({"type": "param", "key": ALL}, "id"),
    State({"type": "param", "key": ALL}, "value"),
    State("submit-project", "value"),
    prevent_initial_call=True,
)
def estimate(
    _clicks,
    reuse_choice,
    candidate,
    material_id,
    program_id,
    properties,
    method_id,
    profile_id,
    schema,
    param_ids,
    param_values,
    project_id=None,
):
    """Preview the request. When the project holds an identical, completed geometry
    optimization the user is asked whether to start from it; submission waits for
    the answer, and the answer re-plans the request."""
    answered = ctx.triggered_id == "reuse-relax-choice"
    if answered and not (reuse_choice and candidate):
        return (no_update,) * 9
    if not answered:
        candidate, reuse_choice = None, None
    question = (
        (no_update,) * 4
        if answered
        else (True, None, None, None)  # a new preview hides the old question
    )
    blocked = (True, None, None, PREVIEW_FIRST)
    missing = [
        label
        for label, value in (
            ("material", material_id),
            ("program", program_id),
            ("at least one property", properties),
            ("method", method_id),
            ("profile", profile_id),
        )
        if not value
    ]
    if missing:
        notice = alert("Please select: " + ", ".join(missing) + ".", "warning")
        return (notice, *blocked, True, None, None, None)
    payload = {
        "material_id": material_id,
        "program_id": program_id,
        "properties": properties,
        "method_id": method_id,
        "profile_id": profile_id,
        "parameters": collect_parameters(schema, param_ids or [], param_values or []),
    }
    if reuse_choice == "reuse":
        payload["reuse_relax_from"] = candidate["calculation_id"]
    plan_body = {**payload, "project_id": project_id} if project_id else payload
    try:
        body = session_client().plan_calculation(plan_body)
    except AuthExpired:
        return (session_expired(), *blocked, *question)
    except ApiError as exc:
        return (alert(error_message(exc)), *blocked, *question)
    view = (
        plan_view(body, _review_summary(payload, body))
        if body.get("valid")
        else estimate_view(body)
    )
    if not answered and body.get("reuse_candidate"):
        candidate = body["reuse_candidate"]
        asked = (False, reuse_question(candidate), None, candidate)
        return (view, True, None, None, ANSWER_REUSE, *asked)
    if not (body.get("valid") and body.get("submission_allowed")):
        return (view, *blocked, *question)
    # A fresh key per previewed request: re-clicking Submit for the same request is
    # idempotent.
    return (
        view,
        False,
        payload,
        uuid.uuid4().hex,
        "Ready to submit the previewed request.",
        *question,
    )


@callback(
    Output("submit-redirect", "href"),
    Output("submit-alert", "children"),
    Input("submit-button", "n_clicks"),
    State("plan-payload", "data"),
    State("idempotency-key", "data"),
    State("submit-project", "value"),
    prevent_initial_call=True,
)
def submit_calculation(n_clicks, payload, key, project_id=None):
    if not n_clicks or not payload or not key:
        return no_update, alert("Preview the workflow before submitting.", "warning")
    try:
        body = {**payload, "project_id": project_id} if project_id else payload
        calc = session_client().submit_calculation(body, key)["calculation"]
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return job_url(calc["calculation_id"]), None


@callback(
    Output("material-upload-alert", "children", allow_duplicate=True),
    Output("material-select", "options", allow_duplicate=True),
    Output("material-select", "value", allow_duplicate=True),
    Input("material-db-import", "n_clicks"),
    State("material-db-id", "value"),
    prevent_initial_call=True,
)
def import_material(n, db_id):
    """Import one structure by its materials-database ID and select it (next.md C4)."""
    if not n:
        return no_update, no_update, no_update
    if not (db_id or "").strip():
        return alert("Enter a database ID.", "warning"), no_update, no_update
    try:
        client = session_client()
        result = client.import_materials([db_id.strip()])["results"][0]
        if not result["ok"]:
            return (
                alert(f"{result['db_id']}: {result.get('error')}"),
                no_update,
                no_update,
            )
        materials = client.list_materials().get("results", [])
    except AuthExpired:
        return session_expired(), no_update, no_update
    except ApiError as exc:
        return alert(error_message(exc)), no_update, no_update
    material = result["material"]
    message = (
        f"{result['db_id']} was already imported as “{material['name']}”; it has been"
        " selected."
        if result.get("duplicate")
        else f"Imported {material['formula']} from the database ({result['db_id']})."
    )
    return (
        alert(message, "info" if result.get("duplicate") else "success"),
        [material_option(m) for m in materials],
        material["material_id"],
    )
