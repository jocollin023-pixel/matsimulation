"""Calculation detail view (webapp.md 4.4), built from the backend's normalized
calculation record."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend.components.common import fmt_time, status_badge
from frontend.components.submission import reused_stages_note
from frontend.components.workflow_graph import STATE_COLORS, workflow_figure

TERMINAL = {"completed", "partially_completed", "failed", "cancelled", "rejected"}
OUTCOME_COLORS = {"success": "success", "partial_success": "warning"}


def _row(label, value):
    return html.Tr(
        [
            html.Th(label, className="text-muted fw-normal small text-nowrap"),
            html.Td(value),
        ]
    )


def _stage_badge(state: str):
    return dbc.Badge(
        state, style={"backgroundColor": STATE_COLORS.get(state, "#adb5bd")}
    )


SCROLLING_PRE_STYLE = {
    "whiteSpace": "pre-wrap",
    "maxHeight": "240px",
    "overflowY": "auto",
}
MAX_JOBS_SHOWN = 12
SACCT_COLUMNS = (
    "SLURM job",
    "Name",
    "State",
    "Elapsed",
    "CPUs",
    "Nodes",
    "CPU efficiency",
    "Max memory",
)
USAGE_COLUMNS = (
    "Stage",
    "Core-h / job",
    "Memory / job",
    "Based on",
    "State",
    "Elapsed",
    "Cores",
    "Core-h",
    "CPU eff.",
    "Peak memory",
)
STAGE_COLUMNS = ("Stage", "For", "Status", "Jobs")


def _readable(names) -> str:
    """Property or stage ids as words: ``band_structure`` -> ``band structure``."""
    return ", ".join(name.replace("_", " ") for name in names)


def _percent(fraction) -> str:
    return "—" if fraction is None else f"{fraction * 100:.0f}%"


def _card(title: str, body, class_name: str = "shadow-sm mb-3") -> dbc.Card:
    return dbc.Card(
        [
            dbc.CardHeader(title),
            dbc.CardBody(body),
        ],
        className=class_name,
    )


def _header_row(columns) -> html.Tr:
    return html.Tr([html.Th(column) for column in columns])


# --- alerts and actions -----------------------------------------------------------


def actions(calc: dict) -> html.Div:
    calculation_id = calc["calculation_id"]
    buttons = []
    if calc.get("can_cancel"):
        cancel = dcc.ConfirmDialogProvider(
            dbc.Button("Cancel calculation", color="outline-danger", size="sm"),
            id="calc-cancel",
            message=f"Cancel {calculation_id}? Running jobs will be stopped.",
        )
        buttons.append(cancel)

    # Ask an expert about this calculation (next.md B3).
    ask_expert = dcc.Link(
        dbc.Button(
            "Ask an expert",
            color="outline-secondary",
            size="sm",
            className="ms-2",
        ),
        href=f"/messages?calculation={calculation_id}",
    )
    buttons.append(ask_expert)

    if calc.get("can_retry"):
        retry = dbc.Button(
            "Retry failed jobs",
            id="calc-retry",
            color="outline-primary",
            size="sm",
            n_clicks=0,
            className="ms-2",
        )
        buttons.append(retry)
    return html.Div(buttons, className="d-flex")


def error_alert(readable: dict | None):
    """Readable failure explanation with the raw log behind a toggle (next.md C2)."""
    if not readable:
        return None
    stage = readable.get("failed_stage")
    raw = readable.get("raw")

    title = html.Div(
        [
            html.Strong(readable["title"]),
            html.Span(f" (stage: {stage})" if stage else "", className="small"),
        ]
    )
    raw_log = None
    if raw:
        raw_log = html.Details(
            [
                html.Summary("Show the raw error log", className="small"),
                html.Pre(
                    raw,
                    className="small bg-white p-2 mt-2 mb-0",
                    style=SCROLLING_PRE_STYLE,
                ),
            ],
            className="mt-1",
        )
    return dbc.Alert(
        [
            title,
            html.Div(readable.get("hint"), className="small"),
            raw_log,
        ],
        color="danger",
        className="py-2",
    )


def approval_alert(calc: dict):
    """Approval state for calculations that needed it (next.md B2)."""
    if calc.get("status") == "pending_approval":
        return dbc.Alert(
            "Waiting for an administrator's approval. Nothing has been sent to the"
            " cluster yet; you can still cancel it.",
            color="warning",
            className="py-2",
        )
    approval = calc.get("approval") or {}
    if approval.get("decision") == "rejected":
        return dbc.Alert(
            [html.Strong("Not approved. "), approval.get("reason") or ""],
            color="danger",
            className="py-2",
        )
    return None


def _custom_workflow_note(calc: dict):
    custom = calc.get("custom_workflow")
    if not custom:
        return None
    workflow_link = dcc.Link(
        custom["name"],
        href=f"/workflows/{custom['workflow_id']}",
    )
    return dbc.Alert(
        [
            "Custom workflow ",
            workflow_link,
            f" (version {custom['version']}). ",
            *calc.get("warnings", []),
        ],
        color="info",
        className="py-2 small",
    )


def _sync_error_alert(calc: dict):
    if not calc.get("sync_error"):
        return None
    return dbc.Alert(calc["sync_error"], color="warning", className="py-2")


def _submission_error_alert(calc: dict):
    if not calc.get("submission_error") or calc["status"] != "recovery_required":
        return None
    return dbc.Alert(
        f"Submission problem: {calc['submission_error']}",
        color="warning",
        className="py-2",
    )


# --- resources --------------------------------------------------------------------


def _hms(seconds) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _sacct_row(job: dict) -> html.Tr:
    max_rss = job.get("max_rss_bytes")
    max_memory = f"{max_rss / 1024 ** 3:.2f} GB" if max_rss else "—"
    return html.Tr(
        [
            html.Td(job["job_id"]),
            html.Td(job.get("name")),
            html.Td(job.get("state")),
            html.Td(_hms(job.get("elapsed_seconds"))),
            html.Td(job.get("allocated_cpus")),
            html.Td(job.get("nodes")),
            html.Td(_percent(job.get("cpu_efficiency"))),
            html.Td(max_memory),
        ]
    )


def _sacct_table(usage: dict):
    rows = [_sacct_row(job) for job in usage["jobs"]]
    return dbc.Table(
        [
            html.Thead(_header_row(SACCT_COLUMNS)),
            html.Tbody(rows),
        ],
        size="sm",
        responsive=True,
        className="mb-0",
    )


def _num(value, fmt="{:.2f}") -> str:
    return "—" if value in (None, "") else fmt.format(value)


def _usage_row(stage_key, estimate: dict, record: dict | None, first: bool):
    """One measured job of a stage; the estimate columns only on the stage's first
    row."""
    from frontend.components.submission import basis_badge, memory_text

    if first:
        estimate_cells = [
            html.Td(estimate.get("label") or stage_key),
            html.Td(_num(estimate.get("core_hours_per_job"))),
            html.Td(memory_text(estimate.get("memory_mb_per_job"))),
            html.Td(basis_badge(estimate) if estimate else ""),
        ]
    else:
        estimate_cells = [html.Td(""), html.Td(""), html.Td(""), html.Td("")]

    if record:
        measured = record.get("measured") or {}
        efficiency = record.get("cpu_efficiency")
        measured_cells = [
            html.Td(record.get("state", "").title()),
            html.Td(_hms(measured.get("elapsed_s"))),
            html.Td(measured.get("cores") or "—"),
            html.Td(_num(record.get("core_hours"))),
            html.Td(_percent(efficiency)),
            html.Td(memory_text(measured.get("peak_memory_mb"))),
        ]
    else:
        measured_cells = [
            html.Td("—"),
            html.Td("—"),
            html.Td("—"),
            html.Td("—"),
            html.Td("—"),
            html.Td("—"),
        ]
    return html.Tr(estimate_cells + measured_cells)


def _usage_table(estimates: dict, records_by_stage: dict) -> dbc.Table:
    unestimated_stages = [key for key in records_by_stage if key not in estimates]
    rows = []
    for stage_key in list(estimates) + unestimated_stages:
        estimate = estimates.get(stage_key, {})
        records = records_by_stage.get(stage_key) or [None]
        for index, record in enumerate(records):
            rows.append(_usage_row(stage_key, estimate, record, first=index == 0))

    group_row = html.Tr(
        [
            html.Th(""),
            html.Th("Estimated", colSpan=3, className="text-center border-end"),
            html.Th("Measured", colSpan=6, className="text-center"),
        ]
    )
    head = html.Thead([group_row, _header_row(USAGE_COLUMNS)])
    return dbc.Table(
        [head, html.Tbody(rows)],
        size="sm",
        responsive=True,
        className="mb-2 msp-usage-table",
    )


def usage_view(usage: dict | None, calc: dict | None = None):
    """Estimated resources per stage next to what the jobs actually used (measured
    inside each Slurm job), plus Slurm accounting when the cluster has it."""
    usage = usage or {}
    calc_estimate = (calc or {}).get("estimate") or {}

    # --- data ---
    estimates = {stage.get("key"): stage for stage in calc_estimate.get("stages") or []}
    compute_records = [
        record
        for record in usage.get("measured") or []
        if record.get("role", "compute") == "compute"
    ]
    records_by_stage: dict[str, list[dict]] = {}
    for record in compute_records:
        stage_key = record.get("stage") or "other"
        records_by_stage.setdefault(stage_key, []).append(record)
    if not estimates and not compute_records and not usage.get("jobs"):
        return None

    # --- UI ---
    parts = [
        _usage_table(estimates, records_by_stage),
        html.Div(
            "Measured inside each Slurm job (cgroup CPU time and peak memory). Every"
            " finished job improves the estimates of later calculations.",
            className="small text-muted",
        ),
    ]
    if usage.get("available") and usage.get("jobs"):
        parts += [
            html.H6("Slurm accounting", className="mt-3"),
            _sacct_table(usage),
        ]
    return _card("Resources", parts)


# --- detail cards -----------------------------------------------------------------


def _material_label(calc: dict, template: str) -> str:
    material = calc.get("material") or {}
    return template.format(name=material.get("name"), formula=material.get("formula"))


def _title(calc: dict) -> html.Div:
    outcome = calc.get("outcome")
    outcome_badge = None
    if outcome:
        outcome_badge = dbc.Badge(
            outcome.replace("_", " "),
            color=OUTCOME_COLORS.get(outcome, "danger"),
            className="ms-2",
        )
    heading = html.Div(
        [
            html.H2(
                [html.Code(calc["calculation_id"]), " "],
                className="mb-1 d-inline",
            ),
            status_badge(calc["status"]),
            outcome_badge,
            html.Div(
                _material_label(calc, "{name} · {formula}"),
                className="text-muted",
            ),
        ]
    )
    return html.Div(
        [heading, actions(calc)],
        className="d-flex justify-content-between align-items-start mb-3",
    )


def _key_value_card(title: str, rows: list) -> dbc.Card:
    table = dbc.Table(
        html.Tbody(rows),
        size="sm",
        borderless=True,
        className="mb-0",
    )
    return _card(title, table, class_name="shadow-sm h-100")


def _calculation_card(calc: dict) -> dbc.Card:
    parameters = calc.get("parameters") or {}
    parameter_text = ", ".join(f"{key}={value}" for key, value in parameters.items())
    rows = [
        _row("Material", _material_label(calc, "{name} ({formula})")),
        _row("Program", (calc.get("program") or "").upper()),
        _row("Properties", _readable(calc.get("properties", []))),
        _row("Method", calc.get("method")),
        _row("Profile", calc.get("profile_id")),
        _row("Parameters", html.Small(parameter_text)),
        _row("Estimated credits", calc.get("credits")),
    ]
    return _key_value_card("Calculation", rows)


def _execution_card(calc: dict) -> dbc.Card:
    slurm_job_ids = ", ".join(calc.get("slurm_job_ids") or []) or "—"
    rows = [
        _row("Workflow ID", html.Code(calc.get("workflow_id") or "—")),
        _row("Workflow version", calc.get("workflow_version")),
        _row("SLURM job IDs", slurm_job_ids),
        _row("Submitted", fmt_time(calc.get("submitted_at"))),
        _row("Started", fmt_time(calc.get("started_at"))),
        _row("Completed", fmt_time(calc.get("completed_at"))),
        _row("Last status check", fmt_time(calc.get("synced_at"))),
        _row("Retries", calc.get("retry_count", 0)),
    ]
    return _key_value_card("Execution", rows)


def _workflow_card(calc: dict) -> dbc.Card:
    if not calc.get("plan"):
        return _card("Workflow", "—")
    stage_states = {
        stage["key"]: stage.get("state", "pending") for stage in calc.get("stages", [])
    }
    graph = dcc.Graph(
        figure=workflow_figure(calc["plan"], stage_states, height=280),
        config={"displayModeBar": False},
    )
    reused = reused_stages_note(calc["plan"].get("reused_stages") or [])
    return _card("Workflow", [graph, reused])


def _job_line(job: dict) -> html.Div:
    slurm_id = job.get("slurm_job_id")
    worker = job.get("worker")
    return html.Div(
        [
            html.Code(job.get("name")),
            " ",
            dbc.Badge(job.get("state"), color="light", text_color="dark"),
            html.Small(f" SLURM {slurm_id}" if slurm_id else "", className="ms-1"),
            html.Small(f" · {worker}" if worker else "", className="text-muted"),
        ]
    )


def _stage_jobs(jobs: list[dict]) -> html.Div:
    lines = [_job_line(job) for job in jobs[:MAX_JOBS_SHOWN]]
    hidden = len(jobs) - MAX_JOBS_SHOWN
    if hidden > 0:
        lines.append(html.Small(f"… and {hidden} more", className="text-muted"))
    return html.Div(lines)


def _stages_card(calc: dict) -> dbc.Card:
    rows = []
    for stage in calc.get("stages", []):
        row = html.Tr(
            [
                html.Td(stage["label"]),
                html.Td(_readable(stage["properties"])),
                html.Td(_stage_badge(stage.get("state", "pending"))),
                html.Td(_stage_jobs(stage.get("jobs") or [])),
            ]
        )
        rows.append(row)
    table = dbc.Table(
        [
            html.Thead(_header_row(STAGE_COLUMNS)),
            html.Tbody(rows),
        ],
        size="sm",
        responsive=True,
        className="mb-0 align-middle",
    )
    return _card("Stages", table)


def _diagnostics_card(calc: dict):
    diagnostics = calc.get("diagnostics") or {}
    if not diagnostics.get("errors"):
        return None
    outcome = calc.get("outcome")

    failed_stage = None
    if diagnostics.get("failed_stage"):
        failed_stage = html.Div(
            ["Failed stage: ", html.Code(diagnostics.get("failed_stage"))]
        )
    classification = None
    if outcome and outcome != "success":
        classification = html.Div(
            f"Failure classification: {outcome.replace('_', ' ')}"
        )
    errors = html.Pre(
        "\n\n".join(diagnostics.get("errors") or []),
        className="small bg-light p-2 mt-2 mb-0",
        style=SCROLLING_PRE_STYLE,
    )
    return _card(
        "Diagnostics",
        [failed_stage, classification, errors],
        class_name="shadow-sm mb-3 border-danger",
    )


def _results_card(calc: dict) -> dbc.Card:
    completed = calc.get("completed_properties") or []
    if not completed:
        return _card("Results", html.Div("No results yet.", className="text-muted"))
    summary = html.Div(
        [
            "Completed properties: ",
            _readable(completed),
            html.Div(
                "See the Results tab for values and plots, and the Files tab for"
                " downloads.",
                className="small text-muted",
            ),
        ]
    )
    return _card("Results", summary)


def _history_card(calc: dict) -> dbc.Card:
    entries = []
    for event in reversed(calc.get("history", [])):
        status = event.get("status")
        entry = html.Li(
            [
                html.Small(fmt_time(event.get("at")), className="text-muted me-2"),
                event.get("event", ""),
                html.Small(f" → {status}" if status else ""),
            ]
        )
        entries.append(entry)
    return _card("History", html.Ul(entries, className="small mb-0"))


def detail_view(calc: dict, usage: dict | None = None) -> html.Div:
    summary_row = dbc.Row(
        [
            dbc.Col(_calculation_card(calc), lg=6, className="mb-3"),
            dbc.Col(_execution_card(calc), lg=6, className="mb-3"),
        ]
    )
    return html.Div(
        [
            # header and alerts
            _title(calc),
            approval_alert(calc),
            error_alert(calc.get("readable_error")),
            _custom_workflow_note(calc),
            _sync_error_alert(calc),
            _submission_error_alert(calc),
            # what was asked and how it ran
            summary_row,
            _workflow_card(calc),
            _stages_card(calc),
            usage_view(usage, calc),
            # outcome
            _diagnostics_card(calc),
            _results_card(calc),
            _history_card(calc),
        ]
    )
