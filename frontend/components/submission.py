"""Presentation helpers for the calculation submission wizard (no API calls)."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import html

CATEGORY_LABELS = {"structural": "Structural", "electronic": "Electronic", "vibrational": "Vibrational",
                   "advanced": "Advanced"}


def step_card(number: int, title: str, body, card_id: str | None = None) -> dbc.Card:
    # Design: "01  Material & project" (accent mono number, then the title).
    header = html.Div([html.Span(f"{number:02d}", className="msp-step-num"), title], className="msp-step-title")
    kwargs = {"id": card_id} if card_id else {}
    return dbc.Card([dbc.CardHeader(header), dbc.CardBody(body)], className="shadow-sm mb-3", **kwargs)


def material_option(m: dict) -> dict:
    sg = (m.get("spacegroup") or {}).get("symbol", "?")
    return {"label": f"{m.get('name')} — {m.get('formula')} ({sg}, {m.get('n_sites')} atoms)",
            "value": m["material_id"]}


def material_summary(m: dict) -> html.Div:
    lat = m.get("lattice") or {}
    sg = m.get("spacegroup") or {}

    def row(label, value):
        return html.Tr([html.Th(label, className="text-muted fw-normal small"), html.Td(value)])

    return dbc.Table(html.Tbody([
        row("Name", m.get("name")),
        row("Formula", f"{m.get('formula')} (reduced {m.get('reduced_formula')})"),
        row("Space group", f"{sg.get('symbol')} (No. {sg.get('number')}), {sg.get('crystal_system', '')}"),
        row("Atoms", m.get("n_sites")),
        row("a, b, c (Å)", ", ".join(f"{lat.get(k, 0):.4f}" for k in ("a", "b", "c"))),
        row("α, β, γ (°)", ", ".join(f"{lat.get(k, 0):.2f}" for k in ("alpha", "beta", "gamma"))),
        row("Volume (Å³)", f"{lat.get('volume', 0):.3f}"),
        row("Density (g/cm³)", f"{m.get('density', 0):.4f}"),
        row("Source", (m.get("source") or {}).get("filename") or "—"),
    ]), size="sm", borderless=True, className="mb-0")


def property_options(properties: list[dict]) -> list[dict]:
    options = []
    for p in properties:
        badge = [] if p.get("validated") else [dbc.Badge("not validated", color="warning", text_color="dark",
                                                         className="ms-2")]
        category = CATEGORY_LABELS.get(p.get("category"), (p.get("category") or "").title())
        label = html.Span([html.Span(p["name"], className="fw-semibold"),
                           html.Small(f" · {category}", className="text-muted"), *badge,
                           html.Div(p.get("description", ""), className="small text-muted")])
        options.append({"label": label, "value": p["property_id"]})
    return options


def method_options(methods: list[dict]) -> list[dict]:
    return [{"label": html.Span([html.Span(m["name"], className="fw-semibold"),
                                 html.Small(f" · {m.get('category')} · ~{m.get('cost_factor', 1):g}x cost",
                                            className="text-muted"),
                                 html.Div(m.get("description", ""), className="small text-muted")]),
             "value": m["method_id"]} for m in methods]


def profile_options(profiles: list[dict]) -> list[dict]:
    return [{"label": html.Span([html.Span(p["name"], className="fw-semibold"),
                                 html.Div(p.get("description", ""), className="small text-muted")]),
             "value": p["profile_id"]} for p in profiles]


def _range_text(spec: dict) -> str:
    unit = f" {spec['unit']}" if spec.get("unit") else ""
    if spec["type"] == "choice":
        return "Allowed: " + ", ".join(f"{c['label']} ({c['value']})" for c in spec.get("choices", []))
    if spec["type"] == "bool":
        return "Allowed: on / off"
    return f"Allowed: {spec.get('min')} – {spec.get('max')}{unit}"


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    return f"{value:g}" if isinstance(value, float) else str(value)


def parameter_input(spec: dict, editable: bool):
    pid = {"type": "param", "key": spec["key"]}
    value = spec.get("default")
    if spec["type"] == "bool":
        return dbc.Switch(id=pid, value=bool(value), disabled=not editable, label=spec["label"])
    if spec["type"] == "choice":
        return dbc.Select(id=pid, value=str(value), disabled=not editable,
                          options=[{"label": c["label"], "value": str(c["value"])} for c in spec.get("choices", [])])
    return dbc.Input(id=pid, type="number", value=value, disabled=not editable, min=spec.get("min"),
                     max=spec.get("max"), step=1 if spec["type"] == "int" else "any")


def parameter_form(schema: dict) -> html.Div:
    editable = schema.get("editable", False)
    rows = []
    for spec in schema.get("parameters", []):
        unit = f" ({spec['unit']})" if spec.get("unit") else ""
        program_key = f" · {spec['program_key']}" if spec.get("program_key") else ""
        label = None if spec["type"] == "bool" else dbc.Label([spec["label"], html.Small(unit, className="text-muted")],
                                                             className="mb-1")
        help_text = html.Div([
            html.Div(spec.get("description", "")),
            html.Div(f"Default {_fmt(spec.get('default'))} · Recommended {_fmt(spec.get('recommended'))} · "
                     f"{_range_text(spec)}{program_key}"),
        ], className="small text-muted")
        rows.append(dbc.Col(html.Div([label, parameter_input(spec, editable), help_text], className="mb-3"), md=6))
    note = None if editable else dbc.Alert("These values come from the selected profile. Choose the Custom profile "
                                           "to change them.", color="light", className="py-2 small")
    return html.Div([note, dbc.Row(rows)])


def issues_list(issues: list[dict], color: str) -> dbc.Alert | None:
    if not issues:
        return None
    return dbc.Alert(html.Ul([html.Li([html.Code(i["field"]), " — ", i["message"]]) for i in issues],
                             className="mb-0"), color=color, className="mb-2")


def plan_view(body: dict, payload_summary: list) -> html.Div:
    """Workflow preview (webapp.md 4.3 step 7) and review summary (step 8)."""
    from dash import dcc

    from frontend.components.workflow_graph import workflow_figure

    plan = body.get("plan")
    if not plan:
        return estimate_view(body)
    reusable = [s for s in plan["stages"] if s.get("reusable_from")]
    legend = html.Div([
        dbc.Badge("shared stage", color="primary", className="me-1", style={"backgroundColor": "#6f42c1"}),
        dbc.Badge("single property", color="primary", className="me-1"),
        dbc.Badge("identical completed stage exists", color="success", className="me-1",
                  style={"backgroundColor": "#20c997"}),
    ], className="small mb-1")
    reuse_note = dbc.Alert(
        [html.Strong("Compatible results found: "),
         ", ".join(f"{s['label']} ({s['reusable_from']})" for s in reusable),
         ". They are listed for reference; this calculation still runs every stage."],
        color="info", className="py-2 small") if reusable else None
    review = dbc.Card(dbc.CardBody([html.H6("Review", className="mb-2"),
                                    html.Ul([html.Li(item) for item in payload_summary], className="small mb-0")]),
                      className="mb-3 bg-light")
    not_allowed = None if body.get("submission_allowed") else dbc.Alert(
        "One or more selected properties are not yet validated on the cluster, so submission is disabled.",
        color="warning", className="py-2")
    return html.Div([
        legend,
        dcc.Graph(figure=workflow_figure(plan), config={"displayModeBar": False}),
        reuse_note, review, not_allowed,
        estimate_view({**body, "estimate": {**plan["estimate"], "credits_enabled": False}}),
    ])


def estimate_view(body: dict) -> html.Div:
    est = body.get("estimate")
    parts = [issues_list(body.get("errors", []), "danger"), issues_list(body.get("warnings", []), "warning")]
    if not est:
        return html.Div([p for p in parts if p])
    rows = [html.Tr([
        html.Td(s["label"]), html.Td(", ".join(p.replace("_", " ") for p in s["properties"])),
        html.Td(s["jobs"]), html.Td(f"{s['nodes']} × {s['cores'] // max(1, s['nodes'])}" if s["cores"] > 1 else "1 core"),
        html.Td(f"{s['walltime_hours_per_job']:g} h"), html.Td(f"{s['core_hours']:g}"),
        html.Td(", ".join(s["depends_on"]) or "—"),
    ]) for s in est["stages"]]
    table = dbc.Table([html.Thead(html.Tr([html.Th(h) for h in ("Stage", "For", "Jobs", "Nodes × cores",
                                                                "Walltime / job", "Core-hours", "After")])),
                       html.Tbody(rows)], size="sm", responsive=True, className="align-middle")
    credits = f"{est['credits']:g}" + ("" if est.get("credits_enabled") else " (credits not enabled yet)")
    totals = dbc.Row([
        dbc.Col(html.Div([html.Div("Total core-hours", className="small text-muted"),
                          html.H4(f"{est['total_core_hours']:g}")]), md=4),
        dbc.Col(html.Div([html.Div("Estimated runtime", className="small text-muted"),
                          html.H4(f"{est['estimated_runtime_hours']:.1f} h")]), md=4),
        dbc.Col(html.Div([html.Div("Estimated credits", className="small text-muted"), html.H4(credits)]), md=4),
    ], className="mb-2")
    notes = html.Ul([html.Li(n) for n in est.get("notes", [])], className="small text-muted mb-0")
    return html.Div([p for p in parts if p] + [dbc.Alert("The request is valid.", color="success", className="py-2"),
                                               totals, table, notes])
