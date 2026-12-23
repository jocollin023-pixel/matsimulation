"""Presentation helpers for the calculation submission wizard (no API calls)."""

from __future__ import annotations

from pathlib import Path

import dash_bootstrap_components as dbc
from dash import html

from frontend.components.common import job_url

CATEGORY_LABELS = {
    "structural": "Structural",
    "electronic": "Electronic",
    "vibrational": "Vibrational",
    "advanced": "Advanced",
}

# Property groups of the "Select properties" step, in display order.
PROPERTY_GROUPS = [
    ("structural", "Structural properties"),
    ("electronic", "Electronic properties"),
    ("magnetic", "Magnetic properties"),
    ("optical", "Optical properties"),
    ("vibrational", "Vibrational and thermal properties"),
    ("mechanical", "Mechanical properties"),
    ("transport", "Transport properties"),
    ("defects", "Defects and surfaces"),
    ("other", "Other properties"),
]
# catalog category -> group, and properties whose catalog category is broader than their
# group
CATEGORY_GROUP = {
    "structural": "structural",
    "electronic": "electronic",
    "magnetic": "magnetic",
    "optical": "optical",
    "vibrational": "vibrational",
    "mechanical": "mechanical",
    "transport": "transport",
    "defects": "defects",
    "surfaces": "defects",
}
PROPERTY_GROUP = {
    "static": "structural",
    "elastic": "mechanical",
    "optics": "optical",
    "dielectric": "optical",
}

# Program tiles: the program's logo from assets/logos/programs/<id>.svg|.png (see the
# README there for their sources), otherwise a monogram.
LOGO_DIR = Path(__file__).resolve().parents[1] / "assets" / "logos" / "programs"
# Property-group card images (copied and resized from design/, see the README there).
FIGURE_DIR = Path(__file__).resolve().parents[1] / "assets" / "figures" / "categories"
PROGRAM_MONOGRAMS = {
    "vasp": ("VASP", "#1f4e9c"),
    "qe": ("QE", "#c0392b"),
    "cp2k": ("CP2K", "#2e7d32"),
    "abinit": ("Abi", "#6a1b9a"),
    "aims": ("aims", "#e67e22"),
    "forcefields": ("ML", "#00838f"),
    "lammps": ("LMP", "#455a64"),
}


def step_card(number: int, title: str, body, card_id: str | None = None) -> dbc.Card:
    # Design: "01  Material & project" (accent mono number, then the title).
    header = html.Div(
        [html.Span(f"{number:02d}", className="msp-step-num"), title],
        className="msp-step-title",
    )
    kwargs = {"id": card_id} if card_id else {}
    return dbc.Card(
        [dbc.CardHeader(header), dbc.CardBody(body)],
        className="shadow-sm mb-3",
        **kwargs,
    )


def material_option(m: dict) -> dict:
    sg = (m.get("spacegroup") or {}).get("symbol", "?")
    return {
        "label": (
            f"{m.get('name')} — {m.get('formula')} ({sg}, {m.get('n_sites')} atoms)"
        ),
        "value": m["material_id"],
    }


def material_summary(m: dict) -> html.Div:
    lat = m.get("lattice") or {}
    sg = m.get("spacegroup") or {}

    def row(label, value):
        return html.Tr(
            [html.Th(label, className="text-muted fw-normal small"), html.Td(value)]
        )

    return dbc.Table(
        html.Tbody(
            [
                row("Name", m.get("name")),
                row(
                    "Formula",
                    f"{m.get('formula')} (reduced {m.get('reduced_formula')})",
                ),
                row(
                    "Space group",
                    f"{sg.get('symbol')} (No. {sg.get('number')}),"
                    f" {sg.get('crystal_system', '')}",
                ),
                row("Atoms", m.get("n_sites")),
                row(
                    "a, b, c (Å)",
                    ", ".join(f"{lat.get(k, 0):.4f}" for k in ("a", "b", "c")),
                ),
                row(
                    "α, β, γ (°)",
                    ", ".join(
                        f"{lat.get(k, 0):.2f}" for k in ("alpha", "beta", "gamma")
                    ),
                ),
                row("Volume (Å³)", f"{lat.get('volume', 0):.3f}"),
                row("Density (g/cm³)", f"{m.get('density', 0):.4f}"),
                row("Source", (m.get("source") or {}).get("filename") or "—"),
            ]
        ),
        size="sm",
        borderless=True,
        className="mb-0",
    )


def property_group(p: dict) -> str:
    return PROPERTY_GROUP.get(p["property_id"]) or CATEGORY_GROUP.get(
        p.get("category"), "other"
    )


def property_option(p: dict) -> dict:
    badge = (
        []
        if p.get("validated")
        else [
            dbc.Badge(
                "not validated", color="warning", text_color="dark", className="ms-2"
            )
        ]
    )
    # the description shows once the property is ticked (CSS); the tooltip shows it
    # before
    label = html.Span(
        [
            html.Span(p["name"], className="fw-semibold"),
            *badge,
            html.Div(
                p.get("description", ""), className="msp-prop-desc small text-muted"
            ),
        ],
        title=p.get("description") or None,
    )
    return {"label": label, "value": p["property_id"]}


def grouped_properties(properties: list[dict]) -> list[tuple[str, str, list[dict]]]:
    """(group key, title, properties) in display order, empty groups left out."""
    groups: dict[str, list[dict]] = {}
    for p in properties:
        groups.setdefault(property_group(p), []).append(p)
    return [
        (key, title, groups[key]) for key, title in PROPERTY_GROUPS if key in groups
    ]


def _property_card(key: str, title: str, props: list[dict], selected: set) -> dbc.Col:
    """One group, one row: the group's image on the left, its checklist on the
    right."""
    checked = [prop["property_id"] for prop in props if prop["property_id"] in selected]
    checklist = dbc.Checklist(
        id={"type": "property-group", "group": key},
        options=[property_option(prop) for prop in props],
        value=checked,
        className="msp-property-select",
    )
    image = dbc.CardImg(
        src=f"/assets/figures/categories/{key}.jpg",
        alt=title,
        className="msp-prop-card-img",
    )
    body = dbc.CardBody(
        [
            html.Div(title, className="msp-prop-card-title"),
            checklist,
        ]
    )
    return dbc.Col(
        dbc.Card([image, body], className=f"msp-prop-card cat-{key}"),
        width=12,
    )


def property_cards(
    properties: list[dict], selected: list[str] | None = None
) -> list[dbc.Col]:
    """One card per property group (Structural, Electronic, ...): horizontal, the
    group's image from assets/figures/categories/<group>.jpg (supplied in design/) on
    the left, its title and a checklist of its properties on the right. The
    checklists' ids are {"type": "property-group", "group": <key>}; their values are
    merged into the ``property-select`` store by a callback."""
    selected = set(selected or [])
    return [
        _property_card(key, title, props, selected)
        for key, title, props in grouped_properties(properties)
    ]


def merge_property_values(
    group_ids: list[dict], values: list[list[str] | None]
) -> list[str]:
    """Selected property ids of all group checklists, in the cards' display order."""
    order = {key: i for i, (key, _) in enumerate(PROPERTY_GROUPS)}
    pairs = sorted(
        zip(group_ids, values), key=lambda iv: order.get(iv[0].get("group"), len(order))
    )
    return [pid for _, vals in pairs for pid in (vals or [])]


def program_logo(program_id: str, name: str) -> html.Span:
    for ext in ("svg", "png"):
        if (LOGO_DIR / f"{program_id}.{ext}").is_file():
            return html.Span(
                html.Img(
                    src=f"/assets/logos/programs/{program_id}.{ext}", alt=f"{name} logo"
                ),
                className="msp-program-logo has-image",
            )
    text, color = PROGRAM_MONOGRAMS.get(
        program_id, ((name or program_id)[:3], "#546e7a")
    )
    return html.Span(
        text,
        className="msp-program-logo",
        style={"background": color},
        title=name,
        **{"aria-hidden": "true"},
    )


def program_options(programs: list[dict]) -> list[dict]:
    return [
        {
            "label": html.Span(
                [
                    program_logo(p["program_id"], p["name"]),
                    html.Span(
                        [
                            html.Span(p["name"], className="fw-semibold"),
                            html.Div(
                                p.get("description", ""), className="small text-muted"
                            ),
                        ],
                        className="msp-program-text",
                    ),
                ],
                className="msp-program-option",
            ),
            "value": p["program_id"],
        }
        for p in programs
    ]


def method_options(methods: list[dict]) -> list[dict]:
    return [
        {
            "label": html.Span(
                [
                    html.Span(m["name"], className="fw-semibold"),
                    html.Small(
                        f" · {m.get('category')} · ~{m.get('cost_factor', 1):g}x cost",
                        className="text-muted",
                    ),
                    html.Div(m.get("description", ""), className="small text-muted"),
                ]
            ),
            "value": m["method_id"],
        }
        for m in methods
    ]


def profile_options(profiles: list[dict]) -> list[dict]:
    return [
        {
            "label": html.Span(
                [
                    html.Span(p["name"], className="fw-semibold"),
                    html.Div(p.get("description", ""), className="small text-muted"),
                ]
            ),
            "value": p["profile_id"],
        }
        for p in profiles
    ]


def _range_text(spec: dict) -> str:
    unit = f" {spec['unit']}" if spec.get("unit") else ""
    if spec["type"] == "choice":
        return "Allowed: " + ", ".join(
            f"{c['label']} ({c['value']})" for c in spec.get("choices", [])
        )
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
        return dbc.Switch(
            id=pid, value=bool(value), disabled=not editable, label=spec["label"]
        )
    if spec["type"] == "choice":
        return dbc.Select(
            id=pid,
            value=str(value),
            disabled=not editable,
            options=[
                {"label": c["label"], "value": str(c["value"])}
                for c in spec.get("choices", [])
            ],
        )
    return dbc.Input(
        id=pid,
        type="number",
        value=value,
        disabled=not editable,
        min=spec.get("min"),
        max=spec.get("max"),
        step=1 if spec["type"] == "int" else "any",
    )


def parameter_form(schema: dict) -> html.Div:
    editable = schema.get("editable", False)
    rows = []
    for spec in schema.get("parameters", []):
        unit = f" ({spec['unit']})" if spec.get("unit") else ""
        program_key = f" · {spec['program_key']}" if spec.get("program_key") else ""
        label = (
            None
            if spec["type"] == "bool"
            else dbc.Label(
                [spec["label"], html.Small(unit, className="text-muted")],
                className="mb-1",
            )
        )
        help_text = html.Div(
            [
                html.Div(spec.get("description", "")),
                html.Div(
                    f"Default {_fmt(spec.get('default'))} · Recommended"
                    f" {_fmt(spec.get('recommended'))} ·"
                    f" {_range_text(spec)}{program_key}"
                ),
            ],
            className="small text-muted",
        )
        rows.append(
            dbc.Col(
                html.Div(
                    [label, parameter_input(spec, editable), help_text],
                    className="mb-3",
                ),
                md=6,
            )
        )
    note = (
        None
        if editable
        else dbc.Alert(
            "These values come from the selected profile. Choose the Custom profile "
            "to change them.",
            color="light",
            className="py-2 small",
        )
    )
    return html.Div([note, dbc.Row(rows)])


def issues_list(issues: list[dict], color: str) -> dbc.Alert | None:
    if not issues:
        return None
    return dbc.Alert(
        html.Ul(
            [html.Li([html.Code(i["field"]), " — ", i["message"]]) for i in issues],
            className="mb-0",
        ),
        color=color,
        className="mb-2",
    )


def reused_stages_note(reused: list[dict]) -> dbc.Alert | None:
    """Stages taken from earlier calculations instead of running again."""
    if not reused:
        return None
    items = []
    for stage in reused:
        calc_id = stage["calculation_id"]
        link = html.A(calc_id, href=job_url(calc_id), className="font-monospace")
        if stage["key"] == "relax":
            items.append(
                html.Li(
                    [
                        "Starts from the optimized geometry of ",
                        link,
                        "; the geometry optimization is skipped.",
                    ]
                )
            )
        else:
            items.append(html.Li([f"{stage['label']} taken from ", link, "."]))
    return dbc.Alert(
        html.Ul(items, className="mb-0"), color="success", className="py-2 small"
    )


def plan_view(body: dict, payload_summary: list) -> html.Div:
    """Workflow preview (webapp.md 4.3 step 7) and review summary (step 8)."""
    from dash import dcc

    from frontend.components.workflow_graph import workflow_figure

    plan = body.get("plan")
    if not plan:
        return estimate_view(body)
    reusable = [s for s in plan["stages"] if s.get("reusable_from")]
    legend = html.Div(
        [
            dbc.Badge(
                "shared stage",
                color="primary",
                className="me-1",
                style={"backgroundColor": "#6f42c1"},
            ),
            dbc.Badge("single property", color="primary", className="me-1"),
            dbc.Badge(
                "identical completed stage exists",
                color="success",
                className="me-1",
                style={"backgroundColor": "#20c997"},
            ),
        ],
        className="small mb-1",
    )
    reuse_note = (
        dbc.Alert(
            [
                html.Strong("Compatible results found: "),
                ", ".join(f"{s['label']} ({s['reusable_from']})" for s in reusable),
                (
                    ". They are listed for reference; this calculation still runs every"
                    " stage."
                ),
            ],
            color="info",
            className="py-2 small",
        )
        if reusable
        else None
    )
    reused_note = reused_stages_note(plan.get("reused_stages") or [])
    review = dbc.Card(
        dbc.CardBody(
            [
                html.H6("Review", className="mb-2"),
                html.Ul(
                    [html.Li(item) for item in payload_summary], className="small mb-0"
                ),
            ]
        ),
        className="mb-3 bg-light",
    )
    not_allowed = (
        None
        if body.get("submission_allowed")
        else dbc.Alert(
            "One or more selected properties are not yet validated on the cluster, so"
            " submission is disabled.",
            color="warning",
            className="py-2",
        )
    )
    return html.Div(
        [
            legend,
            dcc.Graph(figure=workflow_figure(plan), config={"displayModeBar": False}),
            reused_note,
            reuse_note,
            review,
            not_allowed,
            estimate_view(
                {**body, "estimate": {**plan["estimate"], "credits_enabled": False}}
            ),
        ]
    )


def memory_text(mb) -> str:
    if not mb:
        return "—"
    return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"


def basis_badge(stage: dict):
    """Where a stage's numbers come from: measured jobs (how many) or the catalog's
    defaults."""
    basis = stage.get("basis") or "default"
    if basis.startswith("measured"):
        n = stage.get("samples") or 0
        return dbc.Badge(
            f"{n} measured job{'s' if n != 1 else ''}",
            color="success",
            className="fw-normal",
            title="Fitted to the resources that finished jobs actually used"
            + (" (same method)" if basis.endswith("method") else ""),
        )
    return dbc.Badge(
        "default",
        color="secondary",
        className="fw-normal",
        title="No finished job of this stage yet: the catalog's default numbers",
    )


ESTIMATE_COLUMNS = (
    "Stage",
    "For",
    "Jobs",
    "Nodes × cores",
    "Walltime / job",
    "Core-hours",
    "Memory / job",
    "Based on",
    "After",
)


def _estimate_row(stage: dict) -> html.Tr:
    if stage["cores"] > 1:
        cores_per_node = stage["cores"] // max(1, stage["nodes"])
        layout = f"{stage['nodes']} × {cores_per_node}"
    else:
        layout = "1 core"
    properties = ", ".join(name.replace("_", " ") for name in stage["properties"])
    return html.Tr(
        [
            html.Td(stage["label"]),
            html.Td(properties),
            html.Td(stage["jobs"]),
            html.Td(layout),
            html.Td(f"{stage['walltime_hours_per_job']:g} h"),
            html.Td(f"{stage['core_hours']:g}"),
            html.Td(memory_text(stage.get("memory_mb_per_job"))),
            html.Td(basis_badge(stage)),
            html.Td(", ".join(stage["depends_on"]) or "—"),
        ]
    )


def _estimate_total(label: str, value: str) -> dbc.Col:
    return dbc.Col(
        html.Div(
            [
                html.Div(label, className="small text-muted"),
                html.H4(value),
            ]
        ),
        md=4,
    )


def estimate_view(body: dict) -> html.Div:
    estimate = body.get("estimate")
    issues = [
        issues_list(body.get("errors", []), "danger"),
        issues_list(body.get("warnings", []), "warning"),
    ]
    issues = [issue for issue in issues if issue]
    if not estimate:
        return html.Div(issues)

    credits = f"{estimate['credits']:g}"
    if not estimate.get("credits_enabled"):
        credits += " (credits not enabled yet)"
    totals = dbc.Row(
        [
            _estimate_total("Total core-hours", f"{estimate['total_core_hours']:g}"),
            _estimate_total(
                "Estimated runtime",
                f"{estimate['estimated_runtime_hours']:.1f} h",
            ),
            _estimate_total("Estimated credits", credits),
        ],
        className="mb-2",
    )
    table = dbc.Table(
        [
            html.Thead(html.Tr([html.Th(column) for column in ESTIMATE_COLUMNS])),
            html.Tbody([_estimate_row(stage) for stage in estimate["stages"]]),
        ],
        size="sm",
        responsive=True,
        className="align-middle",
    )
    notes = html.Ul(
        [html.Li(note) for note in estimate.get("notes", [])],
        className="small text-muted mb-0",
    )
    return html.Div(
        [
            *issues,
            dbc.Alert("The request is valid.", color="success", className="py-2"),
            totals,
            table,
            notes,
        ]
    )
