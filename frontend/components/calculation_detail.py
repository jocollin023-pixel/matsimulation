"""Calculation detail view (webapp.md 4.4) from the backend's normalized calculation
record."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend.components.common import fmt_time, status_badge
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


def actions(calc: dict) -> html.Div:
    buttons = []
    if calc.get("can_cancel"):
        buttons.append(
            dcc.ConfirmDialogProvider(
                dbc.Button("Cancel calculation", color="outline-danger", size="sm"),
                id="calc-cancel",
                message=(
                    f"Cancel {calc['calculation_id']}? Running jobs will be stopped."
                ),
            )
        )
    # Ask an expert about this calculation (next.md B3).
    buttons.append(
        dcc.Link(
            dbc.Button(
                "Ask an expert", color="outline-secondary", size="sm", className="ms-2"
            ),
            href=f"/messages?calculation={calc['calculation_id']}",
        )
    )
    if calc.get("can_retry"):
        buttons.append(
            dbc.Button(
                "Retry failed jobs",
                id="calc-retry",
                color="outline-primary",
                size="sm",
                n_clicks=0,
                className="ms-2",
            )
        )
    return html.Div(buttons, className="d-flex")


def error_alert(readable: dict | None):
    """Readable failure explanation with the raw log behind a toggle (next.md C2)."""
    if not readable:
        return None
    stage = readable.get("failed_stage")
    raw = readable.get("raw")
    return dbc.Alert(
        [
            html.Div(
                [
                    html.Strong(readable["title"]),
                    html.Span(f" (stage: {stage})" if stage else "", className="small"),
                ]
            ),
            html.Div(readable.get("hint"), className="small"),
            (
                html.Details(
                    [
                        html.Summary("Show the raw error log", className="small"),
                        html.Pre(
                            raw,
                            className="small bg-white p-2 mt-2 mb-0",
                            style={
                                "whiteSpace": "pre-wrap",
                                "maxHeight": "240px",
                                "overflowY": "auto",
                            },
                        ),
                    ],
                    className="mt-1",
                )
                if raw
                else None
            ),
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


def _hms(seconds) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _sacct_table(usage: dict):
    rows = [
        html.Tr(
            [
                html.Td(j["job_id"]),
                html.Td(j.get("name")),
                html.Td(j.get("state")),
                html.Td(_hms(j.get("elapsed_seconds"))),
                html.Td(j.get("allocated_cpus")),
                html.Td(j.get("nodes")),
                html.Td(
                    f"{j['cpu_efficiency'] * 100:.0f}%"
                    if j.get("cpu_efficiency") is not None
                    else "—"
                ),
                html.Td(
                    f"{j['max_rss_bytes'] / 1024 ** 3:.2f} GB"
                    if j.get("max_rss_bytes")
                    else "—"
                ),
            ]
        )
        for j in usage["jobs"]
    ]
    return dbc.Table(
        [
            html.Thead(
                html.Tr(
                    [
                        html.Th(h)
                        for h in (
                            "SLURM job",
                            "Name",
                            "State",
                            "Elapsed",
                            "CPUs",
                            "Nodes",
                            "CPU efficiency",
                            "Max memory",
                        )
                    ]
                )
            ),
            html.Tbody(rows),
        ],
        size="sm",
        responsive=True,
        className="mb-0",
    )


def _num(value, fmt="{:.2f}") -> str:
    return "—" if value in (None, "") else fmt.format(value)


def usage_view(usage: dict | None, calc: dict | None = None):
    """Estimated resources per stage next to what the jobs actually used (measured
    inside each Slurm job), plus Slurm accounting when the cluster has it."""
    from frontend.components.submission import basis_badge, memory_text

    estimate = {
        s.get("key"): s
        for s in ((calc or {}).get("estimate") or {}).get("stages") or []
    }
    measured = [
        r
        for r in (usage or {}).get("measured") or []
        if r.get("role", "compute") == "compute"
    ]
    by_stage: dict[str, list[dict]] = {}
    for rec in measured:
        by_stage.setdefault(rec.get("stage") or "other", []).append(rec)
    if not estimate and not measured and not (usage or {}).get("jobs"):
        return None

    rows = []
    for key in list(estimate) + [k for k in by_stage if k not in estimate]:
        est = estimate.get(key, {})
        recs = by_stage.get(key) or [None]
        for i, rec in enumerate(recs):
            m = (rec or {}).get("measured") or {}
            rows.append(
                html.Tr(
                    [
                        html.Td(est.get("label") or key if i == 0 else ""),
                        html.Td(_num(est.get("core_hours_per_job")) if i == 0 else ""),
                        html.Td(
                            memory_text(est.get("memory_mb_per_job")) if i == 0 else ""
                        ),
                        html.Td(basis_badge(est) if i == 0 and est else ""),
                        html.Td(rec.get("state", "").title() if rec else "—"),
                        html.Td(_hms(m.get("elapsed_s")) if rec else "—"),
                        html.Td(m.get("cores") or "—"),
                        html.Td(_num(rec.get("core_hours")) if rec else "—"),
                        html.Td(
                            f"{rec['cpu_efficiency'] * 100:.0f}%"
                            if rec and rec.get("cpu_efficiency") is not None
                            else "—"
                        ),
                        html.Td(memory_text(m.get("peak_memory_mb")) if rec else "—"),
                    ]
                )
            )
    head = html.Thead(
        [
            html.Tr(
                [
                    html.Th(""),
                    html.Th("Estimated", colSpan=3, className="text-center border-end"),
                    html.Th("Measured", colSpan=6, className="text-center"),
                ]
            ),
            html.Tr(
                [
                    html.Th(h)
                    for h in (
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
                ]
            ),
        ]
    )
    parts = [
        dbc.Table(
            [head, html.Tbody(rows)],
            size="sm",
            responsive=True,
            className="mb-2 msp-usage-table",
        )
    ]
    parts.append(
        html.Div(
            "Measured inside each Slurm job (cgroup CPU time and peak memory). Every"
            " finished job improves the estimates of later calculations.",
            className="small text-muted",
        )
    )
    if (usage or {}).get("available") and usage.get("jobs"):
        parts += [html.H6("Slurm accounting", className="mt-3"), _sacct_table(usage)]
    return dbc.Card(
        [dbc.CardHeader("Resources"), dbc.CardBody(parts)], className="shadow-sm mb-3"
    )


def detail_view(calc: dict, usage: dict | None = None) -> html.Div:
    outcome = calc.get("outcome")
    header = html.Div(
        [
            html.Div(
                [
                    html.H2(
                        [html.Code(calc["calculation_id"]), " "],
                        className="mb-1 d-inline",
                    ),
                    status_badge(calc["status"]),
                    (
                        dbc.Badge(
                            outcome.replace("_", " "),
                            color=OUTCOME_COLORS.get(outcome, "danger"),
                            className="ms-2",
                        )
                        if outcome
                        else None
                    ),
                    html.Div(
                        f"{(calc.get('material') or {}).get('name')} ·"
                        f" {(calc.get('material') or {}).get('formula')}",
                        className="text-muted",
                    ),
                ]
            ),
            actions(calc),
        ],
        className="d-flex justify-content-between align-items-start mb-3",
    )

    sync_error = (
        dbc.Alert(calc["sync_error"], color="warning", className="py-2")
        if calc.get("sync_error")
        else None
    )
    approval = approval_alert(calc)
    readable = error_alert(calc.get("readable_error"))
    custom = calc.get("custom_workflow")
    custom_note = (
        dbc.Alert(
            [
                "Custom workflow ",
                dcc.Link(custom["name"], href=f"/workflows/{custom['workflow_id']}"),
                f" (version {custom['version']}). ",
                *calc.get("warnings", []),
            ],
            color="info",
            className="py-2 small",
        )
        if custom
        else None
    )
    sub_error = (
        dbc.Alert(
            f"Submission problem: {calc['submission_error']}",
            color="warning",
            className="py-2",
        )
        if calc.get("submission_error") and calc["status"] == "recovery_required"
        else None
    )

    params = calc.get("parameters") or {}
    info = dbc.Card(
        [
            dbc.CardHeader("Calculation"),
            dbc.CardBody(
                dbc.Table(
                    html.Tbody(
                        [
                            _row(
                                "Material",
                                f"{(calc.get('material') or {}).get('name')}"
                                f" ({(calc.get('material') or {}).get('formula')})",
                            ),
                            _row("Program", (calc.get("program") or "").upper()),
                            _row(
                                "Properties",
                                ", ".join(
                                    p.replace("_", " ")
                                    for p in calc.get("properties", [])
                                ),
                            ),
                            _row("Method", calc.get("method")),
                            _row("Profile", calc.get("profile_id")),
                            _row(
                                "Parameters",
                                html.Small(
                                    ", ".join(f"{k}={v}" for k, v in params.items())
                                ),
                            ),
                            _row("Estimated credits", calc.get("credits")),
                        ]
                    ),
                    size="sm",
                    borderless=True,
                    className="mb-0",
                )
            ),
        ],
        className="shadow-sm h-100",
    )

    execution = dbc.Card(
        [
            dbc.CardHeader("Execution"),
            dbc.CardBody(
                dbc.Table(
                    html.Tbody(
                        [
                            _row(
                                "Workflow ID", html.Code(calc.get("workflow_id") or "—")
                            ),
                            _row("Workflow version", calc.get("workflow_version")),
                            _row(
                                "SLURM job IDs",
                                ", ".join(calc.get("slurm_job_ids") or []) or "—",
                            ),
                            _row("Submitted", fmt_time(calc.get("submitted_at"))),
                            _row("Started", fmt_time(calc.get("started_at"))),
                            _row("Completed", fmt_time(calc.get("completed_at"))),
                            _row("Last status check", fmt_time(calc.get("synced_at"))),
                            _row("Retries", calc.get("retry_count", 0)),
                        ]
                    ),
                    size="sm",
                    borderless=True,
                    className="mb-0",
                )
            ),
        ],
        className="shadow-sm h-100",
    )

    states = {s["key"]: s.get("state", "pending") for s in calc.get("stages", [])}
    graph = dbc.Card(
        [
            dbc.CardHeader("Workflow"),
            dbc.CardBody(
                dcc.Graph(
                    figure=workflow_figure(calc["plan"], states, height=280),
                    config={"displayModeBar": False},
                )
                if calc.get("plan")
                else "—"
            ),
        ],
        className="shadow-sm mb-3",
    )

    stage_rows = []
    for s in calc.get("stages", []):
        jobs = s.get("jobs") or []
        job_text = html.Div(
            [
                html.Div(
                    [
                        html.Code(j.get("name")),
                        " ",
                        dbc.Badge(j.get("state"), color="light", text_color="dark"),
                        html.Small(
                            (
                                f" SLURM {j['slurm_job_id']}"
                                if j.get("slurm_job_id")
                                else ""
                            ),
                            className="ms-1",
                        ),
                        html.Small(
                            f" · {j['worker']}" if j.get("worker") else "",
                            className="text-muted",
                        ),
                    ]
                )
                for j in jobs[:12]
            ]
            + (
                [html.Small(f"… and {len(jobs) - 12} more", className="text-muted")]
                if len(jobs) > 12
                else []
            )
        )
        properties = ", ".join(p.replace("_", " ") for p in s["properties"])
        stage_rows.append(
            html.Tr(
                [
                    html.Td(s["label"]),
                    html.Td(properties),
                    html.Td(_stage_badge(s.get("state", "pending"))),
                    html.Td(job_text),
                ]
            )
        )
    stages = dbc.Card(
        [
            dbc.CardHeader("Stages"),
            dbc.CardBody(
                dbc.Table(
                    [
                        html.Thead(
                            html.Tr(
                                [html.Th(h) for h in ("Stage", "For", "Status", "Jobs")]
                            )
                        ),
                        html.Tbody(stage_rows),
                    ],
                    size="sm",
                    responsive=True,
                    className="mb-0 align-middle",
                )
            ),
        ],
        className="shadow-sm mb-3",
    )

    diag = calc.get("diagnostics") or {}
    diagnostics = (
        dbc.Card(
            [
                dbc.CardHeader("Diagnostics"),
                dbc.CardBody(
                    [
                        (
                            html.Div(
                                ["Failed stage: ", html.Code(diag.get("failed_stage"))]
                            )
                            if diag.get("failed_stage")
                            else None
                        ),
                        (
                            html.Div(
                                f"Failure classification: {outcome.replace('_', ' ')}"
                            )
                            if outcome and outcome != "success"
                            else None
                        ),
                        html.Pre(
                            "\n\n".join(diag.get("errors") or []),
                            className="small bg-light p-2 mt-2 mb-0",
                            style={
                                "whiteSpace": "pre-wrap",
                                "maxHeight": "240px",
                                "overflowY": "auto",
                            },
                        ),
                    ]
                ),
            ],
            className="shadow-sm mb-3 border-danger",
        )
        if diag.get("errors")
        else None
    )

    done = calc.get("completed_properties") or []
    results = dbc.Card(
        [
            dbc.CardHeader("Results"),
            dbc.CardBody(
                html.Div(
                    [
                        "Completed properties: ",
                        ", ".join(p.replace("_", " ") for p in done),
                        html.Div(
                            "See the Results tab for values and plots, and the Files tab"
                            " for downloads.",
                            className="small text-muted",
                        ),
                    ]
                )
                if done
                else html.Div("No results yet.", className="text-muted")
            ),
        ],
        className="shadow-sm mb-3",
    )

    history = dbc.Card(
        [
            dbc.CardHeader("History"),
            dbc.CardBody(
                html.Ul(
                    [
                        html.Li(
                            [
                                html.Small(
                                    fmt_time(h.get("at")), className="text-muted me-2"
                                ),
                                h.get("event", ""),
                                html.Small(
                                    f" → {h['status']}" if h.get("status") else ""
                                ),
                            ]
                        )
                        for h in reversed(calc.get("history", []))
                    ],
                    className="small mb-0",
                )
            ),
        ],
        className="shadow-sm mb-3",
    )

    return html.Div(
        [
            header,
            approval,
            readable,
            custom_note,
            sync_error,
            sub_error,
            dbc.Row(
                [
                    dbc.Col(info, lg=6, className="mb-3"),
                    dbc.Col(execution, lg=6, className="mb-3"),
                ]
            ),
            graph,
            stages,
            usage_view(usage, calc),
            diagnostics,
            results,
            history,
        ]
    )
