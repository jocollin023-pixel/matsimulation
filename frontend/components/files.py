"""Job file browser view (webapp.md 4.4 Files)."""

from __future__ import annotations

from datetime import UTC, datetime

import dash_bootstrap_components as dbc
from dash import html

from frontend.downloads import download_url

FILE_CATEGORIES = ("input", "output", "log", "restart", "parsed", "other")
CATEGORY_COLORS = {
    "input": "primary",
    "output": "success",
    "log": "secondary",
    "restart": "warning",
    "parsed": "info",
    "other": "light",
}


def human_size(size: int | None) -> str:
    if size is None:
        return "—"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"  # pragma: no cover


def _modified(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return "—"


def filter_files(
    files: list[dict], categories: list[str] | None, search: str | None
) -> list[dict]:
    needle = (search or "").strip().lower()
    return [
        f
        for f in files
        if (not categories or f.get("category") in categories)
        and (
            not needle
            or needle in f.get("name", "").lower()
            or needle in f.get("stage", "").lower()
            or needle in (f.get("job_name") or "").lower()
        )
    ]


FILE_COLUMNS = ("File", "Stage", "Job", "Type", "Size", "Modified")


def _file_row(calculation_id: str, file: dict) -> html.Tr:
    category = file.get("category")
    download = html.A(
        file["name"],
        href=download_url(calculation_id, file["file_id"]),
        download=True,
        className="font-monospace small",
    )
    category_badge = dbc.Badge(
        category,
        color=CATEGORY_COLORS.get(category, "light"),
        text_color="dark" if category in ("other", "restart") else None,
    )
    return html.Tr(
        [
            html.Td(download),
            html.Td(file.get("stage", "").replace("_", " "), className="small"),
            html.Td(html.Small(file.get("job_name"), className="text-muted")),
            html.Td(category_badge),
            html.Td(
                human_size(file.get("size")),
                className="text-end small text-nowrap",
            ),
            html.Td(
                _modified(file.get("modified")),
                className="small text-muted text-nowrap",
            ),
        ]
    )


def files_view(calculation_id: str, listing: dict | None, categories=None, search=None):
    if not listing:
        return html.Div("Open this tab to list the job files.", className="text-muted")
    if not listing.get("available"):
        return dbc.Alert(
            listing.get("reason") or "Job files are not available.",
            color="secondary",
        )

    files = filter_files(listing.get("files") or [], categories, search)
    note = None
    if listing.get("note"):
        note = dbc.Alert(listing["note"], color="light", className="py-2 small")
    if not files:
        if listing.get("files"):
            message = "No files match the filter."
        else:
            message = "No files."
        return html.Div([note, html.Div(message, className="text-muted")])

    rows = [_file_row(calculation_id, file) for file in files]
    total = sum(file.get("size") or 0 for file in files)
    summary = html.Div(
        f"{len(files)} files · {human_size(total)}. POTCAR files are never shown"
        " (licensed).",
        className="small text-muted mb-1",
    )
    table = dbc.Table(
        [
            html.Thead(html.Tr([html.Th(column) for column in FILE_COLUMNS])),
            html.Tbody(rows),
        ],
        size="sm",
        hover=True,
        responsive=True,
        className="align-middle",
    )
    return html.Div([note, summary, table])
