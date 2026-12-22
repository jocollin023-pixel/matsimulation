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


def files_view(calculation_id: str, listing: dict | None, categories=None, search=None):
    if not listing:
        return html.Div("Open this tab to list the job files.", className="text-muted")
    if not listing.get("available"):
        return dbc.Alert(
            listing.get("reason") or "Job files are not available.", color="secondary"
        )
    files = filter_files(listing.get("files") or [], categories, search)
    note = (
        dbc.Alert(listing["note"], color="light", className="py-2 small")
        if listing.get("note")
        else None
    )
    if not files:
        return html.Div(
            [
                note,
                html.Div(
                    (
                        "No files."
                        if not listing.get("files")
                        else "No files match the filter."
                    ),
                    className="text-muted",
                ),
            ]
        )
    rows = [
        html.Tr(
            [
                html.Td(
                    html.A(
                        f["name"],
                        href=download_url(calculation_id, f["file_id"]),
                        download=True,
                        className="font-monospace small",
                    )
                ),
                html.Td(f.get("stage", "").replace("_", " "), className="small"),
                html.Td(html.Small(f.get("job_name"), className="text-muted")),
                html.Td(
                    dbc.Badge(
                        f.get("category"),
                        color=CATEGORY_COLORS.get(f.get("category"), "light"),
                        text_color=(
                            "dark"
                            if f.get("category") in ("other", "restart")
                            else None
                        ),
                    )
                ),
                html.Td(
                    human_size(f.get("size")), className="text-end small text-nowrap"
                ),
                html.Td(
                    _modified(f.get("modified")),
                    className="small text-muted text-nowrap",
                ),
            ]
        )
        for f in files
    ]
    total = sum(f.get("size") or 0 for f in files)
    return html.Div(
        [
            note,
            html.Div(
                f"{len(files)} files · {human_size(total)}. POTCAR files are never shown"
                " (licensed).",
                className="small text-muted mb-1",
            ),
            dbc.Table(
                [
                    html.Thead(
                        html.Tr(
                            [
                                html.Th(h)
                                for h in (
                                    "File",
                                    "Stage",
                                    "Job",
                                    "Type",
                                    "Size",
                                    "Modified",
                                )
                            ]
                        )
                    ),
                    html.Tbody(rows),
                ],
                size="sm",
                hover=True,
                responsive=True,
                className="align-middle",
            ),
        ]
    )
