"""Batch calculations (next.md C3): adding structures on the Submit page, submitting
the batch, and the batch pages."""

from __future__ import annotations

import uuid

import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, ctx, html, no_update

from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.callbacks.submission import decode_upload
from frontend.components.calculation_table import calculation_table
from frontend.components.common import alert, fmt_time, status_badge
from frontend.components.submission import material_option


def structures_table(items: list[dict]):
    if not items:
        return None
    rows = [
        html.Tr(
            [
                html.Td(i["label"]),
                html.Td((i.get("material") or {}).get("formula") or "—"),
                html.Td(
                    dbc.Badge(
                        "duplicate" if i.get("duplicate") else "added",
                        color="secondary" if i.get("duplicate") else "success",
                    )
                    if i["ok"]
                    else html.Span(i.get("error"), className="small text-danger")
                ),
            ]
        )
        for i in items
    ]
    return dbc.Table(
        [
            html.Thead(
                html.Tr([html.Th("Structure"), html.Th("Formula"), html.Th("")])
            ),
            html.Tbody(rows),
        ],
        size="sm",
        className="mb-2",
    )


def split_uploads(
    contents: list[str] | None, filenames: list[str] | None
) -> tuple[list[dict], str | None, list[str]]:
    """(text files, base64 zip or None, errors) from a multi-file dcc.Upload."""
    files, zip_data, errors = [], None, []
    for content, name in zip(contents or [], filenames or []):
        if name.lower().endswith(".zip"):
            zip_data = content.split(",", 1)[1] if "," in content else None
            continue
        try:
            files.append({"filename": name, "content": decode_upload(content)})
        except ValueError as exc:
            errors.append(f"{name}: {exc}")
    return files, zip_data, errors


# --- Submit page: structures of the batch ---------------------------------------------


@callback(
    Output("batch-structures", "data"),
    Output("batch-structures-view", "children"),
    Output("material-select", "options", allow_duplicate=True),
    Output("material-select", "value", allow_duplicate=True),
    Input("batch-add", "n_clicks"),
    State("batch-upload", "contents"),
    State("batch-upload", "filename"),
    State("batch-db-ids", "value"),
    State("batch-structures", "data"),
    prevent_initial_call=True,
)
def add_to_batch(n, contents, filenames, db_ids_text, current):
    if not n:
        return no_update, no_update, no_update, no_update
    files, zip_data, errors = split_uploads(contents, filenames)
    db_ids = [i for i in (db_ids_text or "").replace(",", " ").split() if i]
    if not files and not zip_data and not db_ids:
        return (
            no_update,
            alert(
                "Choose structure files (or a ZIP) or enter database IDs.", "warning"
            ),
            no_update,
            no_update,
        )
    payload = {"files": files, "db_ids": db_ids}
    if zip_data:
        payload["zip"] = zip_data
    try:
        client = session_client()
        results = client.bulk_materials(payload)["results"]
        materials = client.list_materials().get("results", [])
    except AuthExpired:
        return no_update, session_expired(), no_update, no_update
    except ApiError as exc:
        return no_update, alert(error_message(exc)), no_update, no_update
    results += [
        {"label": e.split(":", 1)[0], "ok": False, "error": e.split(":", 1)[-1].strip()}
        for e in errors
    ]
    known = {m["material_id"] for m in (current or [])}
    added = [
        {
            "material_id": r["material"]["material_id"],
            "label": r["label"],
            "formula": r["material"]["formula"],
        }
        for r in results
        if r["ok"] and r["material"]["material_id"] not in known
    ]
    batch = (current or []) + added
    view = html.Div(
        [
            structures_table(results),
            html.Div(
                f"{len(batch)} structure(s) in this batch. The steps below configure the "
                "calculation once for all of them; the preview uses the selected material.",
                className="small text-muted",
            ),
        ]
    )
    first = batch[0]["material_id"] if batch else no_update
    return batch, view, [material_option(m) for m in materials], first


@callback(
    Output("batch-structures", "data", allow_duplicate=True),
    Output("batch-structures-view", "children", allow_duplicate=True),
    Input("batch-clear", "n_clicks"),
    prevent_initial_call=True,
)
def clear_batch(n):
    return ([], None) if n else (no_update, no_update)


@callback(
    Output("batch-submit", "disabled"),
    Output("batch-submit", "children"),
    Input("batch-structures", "data"),
    Input("plan-payload", "data"),
)
def batch_button(structures, payload):
    n = len(structures or [])
    return not (n and payload), (
        f"Submit as a batch ({n} structures)" if n else "Submit as a batch"
    )


@callback(
    Output("submit-redirect", "href", allow_duplicate=True),
    Output("submit-alert", "children", allow_duplicate=True),
    Input("batch-submit", "n_clicks"),
    State("plan-payload", "data"),
    State("batch-structures", "data"),
    State("batch-key", "data"),
    State("submit-project", "value"),
    prevent_initial_call=True,
)
def submit_batch(n, payload, structures, key, project_id=None):
    if not n or not payload or not structures:
        return no_update, alert(
            "Add structures and preview the workflow first.", "warning"
        )
    config = {k: v for k, v in payload.items() if k != "material_id"}
    ids = [s["material_id"] for s in structures]
    try:
        client = session_client()
        report = client.validate_batch(config, ids)
        if not report["valid"]:
            bad = [
                html.Li(
                    f"{i.get('name') or i['material_id']}: {'; '.join(i['errors'])}"
                )
                for i in report["items"]
                if not i["valid"]
            ]
            return no_update, alert(
                html.Div(
                    [
                        "Some structures cannot be calculated with these settings:",
                        html.Ul(bad, className="mb-0"),
                    ]
                )
            )
        batch = client.submit_batch(
            config, ids, key or uuid.uuid4().hex, project_id=project_id
        )["batch"]
    except AuthExpired:
        return no_update, session_expired()
    except ApiError as exc:
        return no_update, alert(error_message(exc))
    return f"/batches/{batch['batch_id']}", None


# --- batch pages ----------------------------------------------------------------------


def progress(batch: dict):
    count = batch.get("count") or 1
    counts = batch.get("counts") or {}
    parts = [
        ("completed", "success"),
        ("partially_completed", "warning"),
        ("failed", "danger"),
        ("cancelled", "dark"),
        ("rejected", "dark"),
    ]
    bars = [
        dbc.Progress(
            value=100 * counts.get(s, 0) / count,
            color=color,
            bar=True,
            label=str(counts[s]),
        )
        for s, color in parts
        if counts.get(s)
    ]
    return (
        dbc.Progress(bars, className="mb-2", style={"height": "22px"})
        if bars
        else dbc.Progress(value=0, className="mb-2", style={"height": "22px"})
    )


@callback(
    Output("batches-body", "children"),
    Input("batches-refresh", "n_intervals"),
)
def load_batches(_n):
    try:
        data = session_client().batches()
    except AuthExpired:
        return session_expired()
    except ApiError as exc:
        return alert(error_message(exc))
    if not data["results"]:
        return html.Div(
            "No batches yet. Add several structures on the Submit page to create one.",
            className="text-muted",
        )
    rows = [
        html.Tr(
            [
                html.Td(
                    html.A(html.Code(b["batch_id"]), href=f"/batches/{b['batch_id']}")
                ),
                html.Td(b.get("name")),
                html.Td((b["config"].get("program_id") or "").upper()),
                html.Td(
                    ", ".join(
                        p.replace("_", " ") for p in b["config"].get("properties", [])
                    )
                ),
                html.Td(f"{b['done']}/{b['count']}"),
                html.Td(status_badge(b["status"])),
                html.Td(fmt_time(b.get("created_at")), className="small"),
            ]
        )
        for b in data["results"]
    ]
    return dbc.Table(
        [
            html.Thead(
                html.Tr(
                    [
                        html.Th(h)
                        for h in (
                            "Batch",
                            "Name",
                            "Program",
                            "Properties",
                            "Done",
                            "Status",
                            "Created",
                        )
                    ]
                )
            ),
            html.Tbody(rows),
        ],
        size="sm",
        hover=True,
        responsive=True,
    )


@callback(
    Output("batch-header", "children"),
    Output("batch-children", "children"),
    Output("batch-refresh", "disabled"),
    Input("batch-refresh", "n_intervals"),
    Input("batch-version", "data"),
    State("batch-id", "data"),
)
def load_batch(_n, _version, batch_id):
    try:
        batch = session_client().batch(batch_id)
    except AuthExpired:
        return session_expired(), None, True
    except ApiError as exc:
        return alert(error_message(exc)), None, True
    can_cancel = any(c.get("can_cancel") for c in batch["children"])
    can_retry = any(c.get("can_retry") for c in batch["children"])
    header = html.Div(
        [
            html.Div(
                [
                    html.H2(
                        [
                            html.Code(batch["batch_id"]),
                            " ",
                            status_badge(batch["status"]),
                        ],
                        className="mb-1",
                    ),
                    html.Div(
                        f"{batch.get('name')} ·"
                        f" {(batch['config'].get('program_id') or '').upper()} · "
                        f"{', '.join(p.replace('_', ' ') for p in batch['config'].get('properties', []))}",
                        className="text-muted",
                    ),
                ]
            ),
            html.Div(
                [
                    dbc.Button(
                        "Cancel all",
                        id="batch-cancel",
                        color="outline-danger",
                        size="sm",
                        n_clicks=0,
                        disabled=not can_cancel,
                        className="me-2",
                    ),
                    dbc.Button(
                        "Retry failed",
                        id="batch-retry",
                        color="outline-primary",
                        size="sm",
                        n_clicks=0,
                        disabled=not can_retry,
                    ),
                ]
            ),
        ],
        className="d-flex justify-content-between align-items-start mb-2",
    )
    body = html.Div(
        [
            progress(batch),
            html.Div(
                f"{batch['done']} of {batch['count']} finished",
                className="small text-muted mb-2",
            ),
            calculation_table(batch["children"]),
        ]
    )
    return (
        header,
        body,
        batch["status"]
        in ("completed", "failed", "cancelled", "rejected", "partially_completed"),
    )


@callback(
    Output("batch-alert", "children"),
    Output("batch-version", "data"),
    Input("batch-cancel", "n_clicks"),
    Input("batch-retry", "n_clicks"),
    State("batch-id", "data"),
    State("batch-version", "data"),
    prevent_initial_call=True,
)
def batch_action(cancel_clicks, retry_clicks, batch_id, version):
    trigger = ctx.triggered_id
    if trigger not in ("batch-cancel", "batch-retry") or not (
        cancel_clicks or retry_clicks
    ):
        return no_update, no_update
    try:
        client = session_client()
        result = (
            client.cancel_batch(batch_id)
            if trigger == "batch-cancel"
            else client.retry_batch(batch_id)
        )
    except AuthExpired:
        return session_expired(), no_update
    except ApiError as exc:
        return alert(error_message(exc)), no_update
    verb = "cancelled" if trigger == "batch-cancel" else "resubmitted"
    message = f"{len(result['done'])} calculation(s) {verb}."
    if result["errors"]:
        message += f" {len(result['errors'])} could not be: " + "; ".join(
            f"{e['calculation_id']}: {e['error']}" for e in result["errors"][:5]
        )
    return alert(message, "warning" if result["errors"] else "info"), (version or 0) + 1
