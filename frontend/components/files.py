"""Job file browser view (webapp.md 4.4 Files)."""

from __future__ import annotations

from dataclasses import dataclass, field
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


# --- tree: stage > job (when a stage has several) > folders > files ------------------


@dataclass
class _Folder:
    folders: dict[str, _Folder] = field(default_factory=dict)
    files: list[dict] = field(default_factory=list)
    # path inside the job's run directory; None for the stage and job folders
    run_path: str | None = None

    def add(self, parts: list[str], file: dict) -> None:
        if len(parts) == 1:
            self.files.append(file)
            return
        name = parts[0]
        if name not in self.folders:
            run_path = f"{self.run_path}/{name}" if self.run_path else name
            self.folders[name] = _Folder(run_path=run_path)
        self.folders[name].add(parts[1:], file)

    def all_files(self) -> list[dict]:
        nested = [f for folder in self.folders.values() for f in folder.all_files()]
        return self.files + nested


def build_tree(files: list[dict]) -> dict[str, _Folder]:
    """Top-level folders: one per stage (in listing order), holding one folder per job
    when the stage ran several jobs, then the folders of the job's run directory."""
    jobs_per_stage: dict[str, set] = {}
    for file in files:
        jobs_per_stage.setdefault(file.get("stage") or "other", set()).add(
            _job_label(file)
        )

    stages: dict[str, _Folder] = {}
    for file in files:
        stage = file.get("stage") or "other"
        parts = [p for p in (file.get("name") or "").split("/") if p]
        job_folder = stages.setdefault(stage, _Folder())
        if len(jobs_per_stage[stage]) > 1:
            job_folder = job_folder.folders.setdefault(_job_label(file), _Folder())
        job_folder.add(parts or ["?"], file)
    return stages


def _job_label(file: dict) -> str:
    index = file.get("job_index")
    name = file.get("job_name") or "job"
    return f"{name} #{index}" if index is not None else name


def file_delete_id(file_id: str) -> dict:
    """Pattern-matching ID of a file's delete button."""
    return {"type": "file-delete", "file_id": file_id}


def _delete_button(file: dict) -> html.Button:
    name = file.get("name") or ""
    return html.Button(
        "🗑",
        id=file_delete_id(file["file_id"]),
        n_clicks=0,
        title=f"Delete {name}",
        className="btn btn-sm btn-link text-danger ms-2 p-0 msp-file-delete",
        **{"aria-label": f"Delete {name}"},
    )


def _file_line(calculation_id: str, file: dict, *, can_delete: bool) -> html.Li:
    category = file.get("category")
    download = html.A(
        (file.get("name") or "").rsplit("/", 1)[-1],
        href=download_url(calculation_id, file["file_id"]),
        download=True,
        title=f"Download {file.get('name')}",
        className="font-monospace small msp-file-name",
    )
    category_badge = dbc.Badge(
        category,
        color=CATEGORY_COLORS.get(category, "light"),
        text_color="dark" if category in ("other", "restart") else None,
        className="ms-2",
    )
    details = html.Span(
        [
            html.Span(human_size(file.get("size")), className="text-nowrap"),
            html.Span(_modified(file.get("modified")), className="text-nowrap ms-3"),
        ],
        className="small text-muted ms-auto ps-3",
    )
    return html.Li(
        [
            html.Span("📄", className="me-1", **{"aria-hidden": "true"}),
            download,
            category_badge,
            details,
            _delete_button(file) if can_delete else None,
        ],
        className="msp-file d-flex align-items-center",
    )


def folder_delete_id(file_id: str, path: str) -> dict:
    """Pattern-matching ID of a folder's delete button: any listed file in the folder
    names the job, ``path`` is the folder inside the job's run directory."""
    return {"type": "folder-delete", "file_id": file_id, "path": path}


def _folder_delete_button(folder: _Folder) -> html.Button | None:
    contents = folder.all_files()
    if folder.run_path is None or not contents:
        return None  # stage and job folders are whole run directories
    return html.Button(
        "🗑",
        id=folder_delete_id(contents[0]["file_id"], folder.run_path),
        n_clicks=0,
        title=f"Delete the folder {folder.run_path}",
        className="btn btn-sm btn-link text-danger ms-2 p-0 msp-file-delete",
        **{"aria-label": f"Delete the folder {folder.run_path}"},
    )


def _file_name(file: dict) -> str:
    return file.get("name") or ""


def _folder_summary(label: str, folder: _Folder, *, can_delete: bool) -> html.Summary:
    contents = folder.all_files()
    total = sum(file.get("size") or 0 for file in contents)
    plural = "s" if len(contents) != 1 else ""
    return html.Summary(
        [
            html.Span("📁", className="me-1", **{"aria-hidden": "true"}),
            html.Span(label, className="fw-semibold"),
            html.Span(
                f"{len(contents)} file{plural} · {human_size(total)}",
                className="small text-muted ms-2",
            ),
            _folder_delete_button(folder) if can_delete else None,
        ]
    )


def _folder_node(
    calculation_id: str,
    label: str,
    folder: _Folder,
    *,
    is_open: bool,
    expand_all: bool,
    can_delete: bool,
) -> html.Li:
    contents = _tree_list(
        calculation_id,
        folder,
        expand_all=expand_all,
        can_delete=can_delete,
    )
    details = html.Details(
        [
            _folder_summary(label, folder, can_delete=can_delete),
            contents,
        ],
        open=is_open,
    )
    return html.Li(details, className="msp-folder")


def _tree_list(
    calculation_id: str,
    folder: _Folder,
    *,
    expand_all: bool,
    can_delete: bool,
) -> html.Ul:
    folder_nodes = [
        _folder_node(
            calculation_id,
            name,
            child,
            is_open=expand_all,
            expand_all=expand_all,
            can_delete=can_delete,
        )
        for name, child in sorted(folder.folders.items())
    ]
    file_lines = [
        _file_line(calculation_id, file, can_delete=can_delete)
        for file in sorted(folder.files, key=_file_name)
    ]
    return html.Ul([*folder_nodes, *file_lines], className="msp-file-tree")


def file_tree(
    calculation_id: str,
    files: list[dict],
    *,
    expand_all: bool,
    can_delete: bool = False,
) -> html.Ul:
    """Stages are open; folders inside a job are closed unless ``expand_all`` (a
    filter is active, so every match is visible). ``can_delete`` adds a delete button
    to every file."""
    stage_nodes = [
        _folder_node(
            calculation_id,
            stage.replace("_", " "),
            folder,
            is_open=True,
            expand_all=expand_all,
            can_delete=can_delete,
        )
        for stage, folder in build_tree(files).items()
    ]
    return html.Ul(stage_nodes, className="msp-file-tree msp-file-tree-root")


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

    total = sum(file.get("size") or 0 for file in files)
    summary = html.Div(
        f"{len(files)} files · {human_size(total)}. POTCAR files are never shown"
        " (licensed).",
        className="small text-muted mb-1",
    )
    filtered = bool(categories) or bool((search or "").strip())
    tree = file_tree(
        calculation_id,
        files,
        expand_all=filtered,
        can_delete=bool(listing.get("can_delete")),
    )
    return html.Div([note, summary, tree])
