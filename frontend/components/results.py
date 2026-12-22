"""Reusable result views (webapp.md 4.5). Every function takes the backend's
normalized result data (``backend.engines.workflow.results.normalize``) and returns
Dash components; none of them knows which program produced the data."""

from __future__ import annotations

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import dcc, html
from plotly.subplots import make_subplots

from frontend.theme import ACCENT, COLORWAY, GREEN, register

register()  # the "msp" Plotly template (light and dark pages)
PLOT_TEMPLATE = "plotly_white+msp"

GRAPH_CONFIG = {
    "displaylogo": False,
    "toImageButtonOptions": {"format": "png", "scale": 2},
}
UP, DOWN = GREEN, ACCENT  # design system (frontend/theme.py)
PALETTE = COLORWAY
LATTICE_ROWS = [
    ("a", "a (Å)", 4),
    ("b", "b (Å)", 4),
    ("c", "c (Å)", 4),
    ("alpha", "α (°)", 2),
    ("beta", "β (°)", 2),
    ("gamma", "γ (°)", 2),
    ("volume", "Volume (Å³)", 3),
    ("density", "Density (g/cm³)", 4),
]


def _fmt(value, digits: int = 4, unit: str = "") -> str:
    if value is None:
        return "—"
    if isinstance(value, (int, float)):
        return f"{value:.{digits}f}{(' ' + unit) if unit else ''}"
    return str(value)


def _graph(fig: go.Figure, height: int = 420) -> dcc.Graph:
    fig.update_layout(
        height=height,
        margin={"l": 60, "r": 20, "t": 30, "b": 50},
        template=PLOT_TEMPLATE,
        legend={"orientation": "h", "y": -0.18},
    )
    return dcc.Graph(figure=fig, config=GRAPH_CONFIG)


def card(title: str, body, *, subtitle: str | None = None) -> dbc.Card:
    header = [html.Span(title, className="fw-semibold")]
    if subtitle:
        header.append(html.Small(f" · {subtitle}", className="text-muted"))
    return dbc.Card(
        [dbc.CardHeader(header), dbc.CardBody(body)], className="shadow-sm mb-3"
    )


# --- headline values and lattice ------------------------------------------------------


def _stat(label: str, value: str, hint: str | None = None) -> dbc.Col:
    return dbc.Col(
        html.Div(
            [
                html.Div(label, className="small text-muted"),
                html.Div(value, className="fs-5 fw-semibold"),
                html.Div(hint, className="small text-muted") if hint else None,
            ],
            className="border rounded p-2 h-100 bg-white",
        ),
        xs=6,
        md=4,
        lg=2,
        className="mb-2",
    )


def summary_cards(overview: dict) -> dbc.Row:
    gap = overview.get("band_gap") or {}
    gap_text, gap_hint = "—", None
    if gap.get("energy_ev") is not None:
        gap_text = (
            "metal"
            if overview.get("is_metal") and not gap["energy_ev"]
            else f"{gap['energy_ev']:.3f} eV"
        )
        gap_hint = (
            ("direct" if gap.get("direct") else "indirect")
            if gap["energy_ev"]
            else None
        )
    stage = (overview.get("headline_stage") or "").replace("_", " ")
    return dbc.Row(
        [
            _stat(
                "Total energy", _fmt(overview.get("energy_ev"), 4, "eV"), stage or None
            ),
            _stat("Energy per atom", _fmt(overview.get("energy_per_atom_ev"), 4, "eV")),
            _stat("Band gap", gap_text, gap_hint),
            _stat("Fermi level", _fmt(overview.get("efermi_ev"), 3, "eV")),
            _stat(
                "Max. force", _fmt(overview.get("max_force_ev_per_angstrom"), 4, "eV/Å")
            ),
            _stat(
                "Space group",
                (
                    ((overview.get("lattice") or {}).get("final") or {})
                    .get("spacegroup", {})
                    .get("symbol")
                    if ((overview.get("lattice") or {}).get("final") or {}).get(
                        "spacegroup"
                    )
                    else "—"
                ),
            ),
        ],
        className="g-2 mb-2",
    )


def lattice_table(initial: dict | None, final: dict | None) -> dbc.Table:
    rows = []
    for key, label, digits in LATTICE_ROWS:
        a = (initial or {}).get(key)
        b = (final or {}).get(key)
        change = (
            f"{(b - a) / a * 100:+.2f} %"
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a
            else "—"
        )
        rows.append(
            html.Tr(
                [
                    html.Th(label, className="fw-normal text-muted"),
                    html.Td(_fmt(a, digits)),
                    html.Td(_fmt(b, digits)),
                    html.Td(change, className="text-muted"),
                ]
            )
        )
    return dbc.Table(
        [
            html.Thead(
                html.Tr(
                    [
                        html.Th(""),
                        html.Th("Uploaded"),
                        html.Th("Calculated"),
                        html.Th("Change"),
                    ]
                )
            ),
            html.Tbody(rows),
        ],
        size="sm",
        className="mb-0",
        responsive=True,
    )


# --- relaxation -----------------------------------------------------------------------


def convergence_figure(data: dict) -> dcc.Graph:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=data["step"],
            y=data["energy_ev"],
            mode="lines+markers",
            name="Energy (eV)",
            line={"color": UP},
        ),
        secondary_y=False,
    )
    forces = list(data.get("max_force_ev_per_angstrom") or [])
    if any(f is not None for f in forces):
        fig.add_trace(
            go.Scatter(
                x=data["step"],
                y=forces,
                mode="lines+markers",
                name="Max. force (eV/Å)",
                line={"color": PALETTE[1], "dash": "dot"},
            ),
            secondary_y=True,
        )
    fig.update_xaxes(title_text="Ionic step")
    fig.update_yaxes(title_text="Energy (eV)", secondary_y=False)
    fig.update_yaxes(
        title_text="Max. force (eV/Å)", secondary_y=True, rangemode="tozero"
    )
    return _graph(fig, 340)


# --- electronic structure -------------------------------------------------------------


def _band_traces(fig, bs: dict, row: int = 1, col: int = 1) -> None:
    shown = {"up": False, "down": False}
    for seg in bs["segments"]:
        for spin, bands in seg["energies"].items():
            for band in bands:
                fig.add_trace(
                    go.Scatter(
                        x=seg["distances"],
                        y=band,
                        mode="lines",
                        hoverinfo="y",
                        line={"color": UP if spin == "up" else DOWN, "width": 1.4},
                        name=(
                            "spin down"
                            if spin == "down"
                            else ("spin up" if bs.get("spin_polarized") else "bands")
                        ),
                        legendgroup=spin,
                        showlegend=not shown[spin],
                    ),
                    row=row,
                    col=col,
                )
                shown[spin] = True
    ticks = bs.get("ticks") or {}
    for x in ticks.get("distances", []):
        fig.add_vline(x=x, line={"color": "#bbb", "width": 1}, row=row, col=col)
    fig.update_xaxes(
        tickvals=ticks.get("distances"),
        ticktext=ticks.get("labels"),
        row=row,
        col=col,
        range=(
            [min(ticks["distances"]), max(ticks["distances"])]
            if ticks.get("distances")
            else None
        ),
    )


def _dos_traces(
    fig, dos: dict, shift: float = 0.0, *, horizontal: bool, row: int = 1, col: int = 1
) -> None:
    energies = [e + shift for e in dos["energies_ev"]]

    def add(name, values, color, dash=None, visible=True):
        xy = (
            {"x": values, "y": energies} if horizontal else {"x": energies, "y": values}
        )
        fig.add_trace(
            go.Scatter(
                **xy,
                mode="lines",
                name=name,
                line={"color": color, "width": 1.3, "dash": dash},
                visible=True if visible else "legendonly",
            ),
            row=row,
            col=col,
        )

    add("Total", dos["total"]["up"], "#333")
    if "down" in dos["total"]:
        add("Total (down)", dos["total"]["down"], "#333", "dot")
    for i, (el, d) in enumerate(sorted((dos.get("elements") or {}).items())):
        add(el, d["up"], PALETTE[i % len(PALETTE)])
        if "down" in d:
            add(f"{el} (down)", d["down"], PALETTE[i % len(PALETTE)], "dot")
    for i, (orb, d) in enumerate(sorted((dos.get("orbitals") or {}).items())):
        add(
            f"{orb} orbitals",
            d["up"],
            PALETTE[(i + 4) % len(PALETTE)],
            "dash",
            visible=False,
        )


def _zero_label(data: dict) -> str:
    ref = data.get("energy_reference") or "Fermi level"
    return (
        "E − E<sub>F</sub> (eV)" if ref == "Fermi level" else "E − E<sub>VBM</sub> (eV)"
    )


def band_structure_view(bs: dict, dos: dict | None = None) -> html.Div:
    """Band structure, with the DOS alongside on the same energy axis when available."""
    if dos:
        fig = make_subplots(
            rows=1,
            cols=2,
            shared_yaxes=True,
            column_widths=[0.72, 0.28],
            horizontal_spacing=0.02,
        )
        _band_traces(fig, bs)
        # Put the DOS on the band-structure energy zero (Fermi level or VBM).
        shift = (dos.get("zero_energy_ev") or 0.0) - (bs.get("zero_energy_ev") or 0.0)
        _dos_traces(fig, dos, shift, horizontal=True, row=1, col=2)
        fig.update_xaxes(title_text="DOS (states/eV)", row=1, col=2)
    else:
        fig = make_subplots(rows=1, cols=1)
        _band_traces(fig, bs)
    fig.add_hline(y=0, line={"color": "#888", "dash": "dash", "width": 1})
    fig.update_yaxes(title_text=_zero_label(bs), range=[-6, 6], row=1, col=1)
    gap = bs.get("band_gap") or {}
    note = (
        "Metal"
        if bs.get("is_metal")
        else (
            f"Band gap {gap.get('energy_ev', 0):.3f} eV"
            f" ({'direct' if gap.get('direct') else 'indirect'}"
            f"{', ' + gap['transition'] if gap.get('transition') else ''})"
        )
    )
    return html.Div(
        [html.Div(note, className="small text-muted mb-1"), _graph(fig, 480)]
    )


def dos_view(dos: dict) -> dcc.Graph:
    fig = make_subplots(rows=1, cols=1)
    _dos_traces(fig, dos, horizontal=False)
    fig.add_vline(x=0, line={"color": "#888", "dash": "dash", "width": 1})
    fig.update_xaxes(title_text=_zero_label(dos), range=[-8, 8])
    fig.update_yaxes(title_text="DOS (states/eV)")
    return _graph(fig, 400)


# --- vibrational ----------------------------------------------------------------------


def phonon_view(ph: dict) -> html.Div:
    parts = []
    if ph.get("has_imaginary_modes"):
        parts.append(
            dbc.Alert(
                "Imaginary modes found: the structure may be dynamically unstable, or"
                " the supercell / relaxation is not converged.",
                color="warning",
                className="py-2",
            )
        )
    bands, dos = ph.get("bands"), ph.get("dos")
    cols = 2 if bands and dos else 1
    fig = make_subplots(
        rows=1,
        cols=cols,
        shared_yaxes=True,
        horizontal_spacing=0.02,
        column_widths=[0.72, 0.28] if cols == 2 else None,
    )
    if bands:
        for seg in bands["segments"]:
            for band in seg["frequencies"]:
                fig.add_trace(
                    go.Scatter(
                        x=seg["distances"],
                        y=band,
                        mode="lines",
                        line={"color": UP, "width": 1.3},
                        hoverinfo="y",
                        showlegend=False,
                    ),
                    row=1,
                    col=1,
                )
        ticks = bands["ticks"]
        for x in ticks["distances"]:
            fig.add_vline(x=x, line={"color": "#bbb", "width": 1}, row=1, col=1)
        fig.update_xaxes(
            tickvals=ticks["distances"],
            ticktext=ticks["labels"],
            row=1,
            col=1,
            range=[min(ticks["distances"]), max(ticks["distances"])],
        )
    if dos:
        fig.add_trace(
            go.Scatter(
                x=dos["densities"],
                y=dos["frequencies"],
                mode="lines",
                fill="tozerox",
                line={"color": "#333", "width": 1.2},
                showlegend=False,
            ),
            row=1,
            col=cols,
        )
        fig.update_xaxes(title_text="DOS", row=1, col=cols)
    fig.add_hline(y=0, line={"color": "#888", "width": 1})
    fig.update_yaxes(title_text="Frequency (THz)", row=1, col=1)
    parts.append(_graph(fig, 460))
    thermo = ph.get("thermo")
    if thermo:
        t = make_subplots(specs=[[{"secondary_y": True}]])
        t.add_trace(
            go.Scatter(
                x=thermo["temperature_k"],
                y=thermo["heat_capacity"],
                name="Heat capacity C<sub>v</sub>",
                line={"color": UP},
            ),
            secondary_y=False,
        )
        t.add_trace(
            go.Scatter(
                x=thermo["temperature_k"],
                y=thermo["entropy"],
                name="Entropy S",
                line={"color": PALETTE[1]},
            ),
            secondary_y=False,
        )
        t.add_trace(
            go.Scatter(
                x=thermo["temperature_k"],
                y=[f / 1000 for f in thermo["free_energy"]],
                name="Free energy F (kJ/mol)",
                line={"color": PALETTE[2], "dash": "dash"},
            ),
            secondary_y=True,
        )
        t.update_xaxes(title_text="Temperature (K)")
        t.update_yaxes(title_text="J/(K·mol)", secondary_y=False)
        t.update_yaxes(title_text="F (kJ/mol)", secondary_y=True)
        parts.append(html.H6("Harmonic thermodynamics", className="mt-3"))
        parts.append(_graph(t, 340))
    stability = ph.get("stability")
    if stability:
        matrix = ph.get("supercell_matrix")
        supercell = (
            " · supercell " + "x".join(str(r[i]) for i, r in enumerate(matrix))
            if matrix
            else ""
        )
        parts.insert(
            0,
            html.Div(
                f"{'Dynamically stable' if stability.get('dynamically_stable') else 'Dynamically unstable'}"
                f" · lowest frequency {stability.get('min_frequency_thz', 0):.3f} THz"
                f" (tolerance {stability.get('tolerance_thz')} THz){supercell}",
                className="small text-muted mb-1",
            ),
        )
    facts = []
    if ph.get("zero_point_energy_ev") is not None:
        facts.append(f"Zero-point energy {ph['zero_point_energy_ev']:.4f} eV/cell")
    if ph.get("q_mesh"):
        facts.append(f"DFPT q-mesh {'x'.join(map(str, ph['q_mesh']))}")
    if ph.get("method"):
        facts.append(ph["method"])
    if facts:
        parts.append(html.Div(" · ".join(facts), className="small text-muted mt-1"))
    if ph.get("gamma_modes"):
        parts.append(html.H6("Modes at Γ", className="mt-3"))
        parts.append(
            _rows(
                ["Modes", "Degeneracy", "Frequency (THz)", "Frequency (cm⁻¹)", "Kind"],
                [
                    [
                        m["modes"],
                        m["degeneracy"],
                        f"{m['frequency_thz']:.3f}",
                        f"{m['frequency_cm-1']:.1f}",
                        m["kind"],
                    ]
                    for m in ph["gamma_modes"]
                ],
                numeric_from=1,
            )
        )
    return html.Div(parts)


# --- mechanical -----------------------------------------------------------------------

DERIVED_LABELS = [
    ("k_vrh", "Bulk modulus K (VRH)", "GPa"),
    ("g_vrh", "Shear modulus G (VRH)", "GPa"),
    ("y_mod", "Young's modulus", "GPa"),
    ("homogeneous_poisson", "Poisson's ratio", ""),
    ("universal_anisotropy", "Universal anisotropy", ""),
    ("debye_temperature", "Debye temperature", "K"),
    ("k_voigt", "K (Voigt)", "GPa"),
    ("k_reuss", "K (Reuss)", "GPa"),
    ("g_voigt", "G (Voigt)", "GPa"),
    ("g_reuss", "G (Reuss)", "GPa"),
]


def elastic_view(el: dict) -> dbc.Row:
    c = el["voigt_gpa"]
    labels = ["1 (xx)", "2 (yy)", "3 (zz)", "4 (yz)", "5 (xz)", "6 (xy)"]
    fig = go.Figure(
        go.Heatmap(
            z=c,
            x=labels,
            y=labels,
            colorscale="RdBu",
            zmid=0,
            text=[[f"{v:.1f}" for v in row] for row in c],
            texttemplate="%{text}",
            colorbar={"title": "GPa"},
        )
    )
    fig.update_yaxes(autorange="reversed")
    derived = el.get("derived") or {}
    y_mod = derived.get("y_mod")
    rows = []
    for key, label, unit in DERIVED_LABELS:
        value = derived.get(key)
        if key == "y_mod" and y_mod is not None and y_mod > 1e6:
            value = y_mod / 1e9  # pymatgen reports Young's modulus in Pa
        if value is not None:
            rows.append(
                html.Tr(
                    [
                        html.Th(label, className="fw-normal text-muted"),
                        html.Td(_fmt(value, 3, unit)),
                    ]
                )
            )
    warnings = [
        dbc.Alert(w, color="warning", className="py-1 small")
        for w in el.get("warnings") or []
    ]
    stability = el.get("mechanical_stability")
    verdict = None
    if stability:
        lowest = min(stability.get("eigenvalues_gpa") or [0])
        verdict = html.Div(
            [
                html.Span(
                    (
                        "Mechanically stable"
                        if stability["stable"]
                        else "Mechanically unstable"
                    ),
                    className="fw-semibold "
                    + ("text-success" if stability["stable"] else "text-danger"),
                ),
                html.Div(
                    f"{stability.get('criterion', '')} Lowest eigenvalue {lowest:.1f}"
                    " GPa.",
                    className="small text-muted",
                ),
            ],
            className="mb-2",
        )
    return dbc.Row(
        [
            dbc.Col(
                [
                    html.Div(
                        "Elastic tensor C (Voigt notation, GPa)",
                        className="small text-muted",
                    ),
                    _graph(fig, 380),
                ],
                lg=7,
            ),
            dbc.Col(
                [
                    *warnings,
                    verdict,
                    dbc.Table(html.Tbody(rows), size="sm", className="mb-0"),
                ],
                lg=5,
            ),
        ]
    )


def eos_view(eos: dict) -> html.Div:
    parts = []
    for job_type, data in (eos.get("datasets") or {}).items():
        fig = go.Figure(
            go.Scatter(
                x=data["volume"],
                y=data["energy_ev"],
                mode="markers",
                name="Calculated",
                marker={"size": 9, "color": "#333"},
            )
        )
        rows = []
        for i, (name, fit) in enumerate(sorted(data.get("fits", {}).items())):
            if fit.get("curve"):
                fig.add_trace(
                    go.Scatter(
                        x=fit["curve"]["volume"],
                        y=fit["curve"]["energy_ev"],
                        mode="lines",
                        name=name.replace("_", "-"),
                        line={"color": PALETTE[i % len(PALETTE)]},
                        visible=True if name == "birch_murnaghan" else "legendonly",
                    )
                )
            rows.append(
                html.Tr(
                    [
                        html.Td(name.replace("_", "-")),
                        html.Td(_fmt(fit.get("b0_gpa"), 1)),
                        html.Td(_fmt(fit.get("v0"), 3)),
                        html.Td(_fmt(fit.get("e0"), 4)),
                        html.Td(_fmt(fit.get("b1"), 2)),
                    ]
                )
            )
        fig.update_xaxes(title_text="Volume (Å³)")
        fig.update_yaxes(title_text="Energy (eV)")
        table = dbc.Table(
            [
                html.Thead(
                    html.Tr(
                        [
                            html.Th(h)
                            for h in ("Fit", "B₀ (GPa)", "V₀ (Å³)", "E₀ (eV)", "B₀′")
                        ]
                    )
                ),
                html.Tbody(rows),
            ],
            size="sm",
            className="mb-0",
        )
        parts.append(dbc.Row([dbc.Col(_graph(fig, 380), lg=7), dbc.Col(table, lg=5)]))
        if len(eos["datasets"]) > 1:
            parts.insert(-1, html.H6(job_type.capitalize()))
    parts.extend(
        dbc.Alert(w, color="warning", className="py-1 small")
        for w in eos.get("warnings") or []
    )
    side = []
    eq = eos.get("equilibrium")
    if eq and eq.get("lattice"):
        lat = eq["lattice"]
        side.append(
            html.Div(
                [
                    html.Div(
                        "Equilibrium structure (positions relaxed at V₀)",
                        className="small text-muted",
                    ),
                    dbc.Table(
                        html.Tbody(
                            [
                                html.Tr(
                                    [
                                        html.Th(
                                            label, className="fw-normal text-muted"
                                        ),
                                        html.Td(value),
                                    ]
                                )
                                for label, value in (
                                    (
                                        "a, b, c (Å)",
                                        f"{lat['a']:.4f}, {lat['b']:.4f}, {lat['c']:.4f}",
                                    ),
                                    (
                                        "α, β, γ (°)",
                                        (
                                            f"{lat['alpha']:.2f}, {lat['beta']:.2f},"
                                            f" {lat['gamma']:.2f}"
                                        ),
                                    ),
                                    ("Volume (Å³)", _fmt(eq.get("volume"), 3)),
                                    ("Energy (eV)", _fmt(eq.get("energy_ev"), 4)),
                                    (
                                        "Residual pressure (GPa)",
                                        _fmt(eq.get("pressure_gpa"), 2),
                                    ),
                                )
                            ]
                        ),
                        size="sm",
                        className="mb-0",
                    ),
                ]
            )
        )
    pressure = eos.get("pressure")
    if pressure:
        pv = go.Figure(
            go.Scatter(
                x=pressure["volume"],
                y=pressure["pressure_gpa"],
                mode="lines+markers",
                line={"color": ACCENT, "width": 2},
                marker={"size": 8},
                hovertemplate="V = %{x:.2f} Å³<br>P = %{y:.2f} GPa<extra></extra>",
            )
        )
        pv.add_hline(y=0, line={"color": "#999", "width": 1, "dash": "dot"})
        pv.update_xaxes(title_text="Volume (Å³)")
        pv.update_yaxes(title_text="Pressure (GPa)")
        parts.append(dbc.Row([dbc.Col(_graph(pv, 320), lg=7), dbc.Col(side, lg=5)]))
    elif side:
        parts.append(html.Div(side))
    return html.Div(parts)


# --- dielectric and optical -----------------------------------------------------------


def _tensor_table(title: str, tensor) -> html.Div:
    return html.Div(
        [
            html.Div(title, className="small text-muted"),
            dbc.Table(
                html.Tbody(
                    [html.Tr([html.Td(f"{v:.3f}") for v in row]) for row in tensor]
                ),
                size="sm",
                bordered=True,
                className="mb-2 text-end font-monospace",
            ),
        ]
    )


def dielectric_view(d: dict) -> dbc.Row:
    cols = []
    for key, title in (
        ("epsilon_electronic", "ε∞ (electronic)"),
        ("epsilon_ionic", "ε (ionic)"),
        ("epsilon_total", "ε₀ (total)"),
    ):
        if d.get(key):
            cols.append(dbc.Col(_tensor_table(title, d[key]), md=4))
    extra = []
    if d.get("epsilon_poly") is not None:
        extra.append(
            html.Div(
                f"Polycrystalline ε₀ = {d['epsilon_poly']:.3f}", className="fw-semibold"
            )
        )
    if d.get("born_charges"):
        extra.append(
            html.Details(
                [
                    html.Summary(
                        f"Born effective charges ({len(d['born_charges'])} sites)"
                    ),
                    html.Div(
                        [
                            _tensor_table(f"Site {i + 1}", z)
                            for i, z in enumerate(d["born_charges"])
                        ]
                    ),
                ]
            )
        )
    if d.get("piezo_c_per_m2"):
        extra.append(_tensor_table("Piezoelectric tensor (C/m²)", d["piezo_c_per_m2"]))
    if d.get("polarization_c_per_m2"):
        p, q = d["polarization_c_per_m2"], d.get("polarization_quantum_c_per_m2") or []
        extra.append(
            html.Div(
                [
                    html.Div(
                        "Berry-phase polarization (C/m²): "
                        + ", ".join(f"{v:.5f}" for v in p),
                        className="fw-semibold",
                    ),
                    html.Div(
                        "Polarization quantum along a, b, c (C/m²): "
                        + ", ".join(f"{v:.4f}" for v in q),
                        className="small text-muted",
                    ),
                ]
            )
        )
    if d.get("piezo_note"):
        extra.append(html.Div(d["piezo_note"], className="small text-muted"))
    extra += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in d.get("warnings") or []
    ]
    if d.get("method"):
        extra.append(html.Div(d["method"], className="small text-muted mt-2"))
    return dbc.Row([*cols, dbc.Col(extra, width=12)])


def optics_view(o: dict) -> html.Div:
    fig = go.Figure()
    if o.get("real"):
        fig.add_trace(
            go.Scatter(
                x=o["energy_ev"], y=o["real"], name="Re ε(ω)", line={"color": UP}
            )
        )
    if o.get("imaginary"):
        fig.add_trace(
            go.Scatter(
                x=o["energy_ev"], y=o["imaginary"], name="Im ε(ω)", line={"color": DOWN}
            )
        )
    fig.update_xaxes(title_text="Photon energy (eV)")
    fig.update_yaxes(title_text="Dielectric function (average of xx, yy, zz)")
    parts = [_graph(fig, 380)]
    if o.get("absorption_cm-1"):
        a = go.Figure(
            go.Scatter(
                x=o["energy_ev"], y=o["absorption_cm-1"], line={"color": PALETTE[2]}
            )
        )
        a.update_xaxes(title_text="Photon energy (eV)")
        a.update_yaxes(title_text="Absorption coefficient (cm⁻¹)", type="log")
        parts.append(_graph(a, 320))
    if o.get("refractive_index"):
        nk = go.Figure()
        nk.add_trace(
            go.Scatter(
                x=o["energy_ev"],
                y=o["refractive_index"],
                name="Refractive index n",
                line={"color": UP},
            )
        )
        nk.add_trace(
            go.Scatter(
                x=o["energy_ev"],
                y=o.get("extinction_coefficient"),
                name="Extinction coefficient k",
                line={"color": DOWN},
            )
        )
        nk.update_xaxes(title_text="Photon energy (eV)")
        nk.update_yaxes(title_text="n, k")
        parts.append(_graph(nk, 320))
    if o.get("reflectivity"):
        r = go.Figure(
            go.Scatter(
                x=o["energy_ev"], y=o["reflectivity"], line={"color": PALETTE[3]}
            )
        )
        r.update_xaxes(title_text="Photon energy (eV)")
        r.update_yaxes(title_text="Reflectivity R (normal incidence)", range=[0, 1])
        parts.append(_graph(r, 300))
    if o.get("conductivity_s_per_cm"):
        c = go.Figure(
            go.Scatter(
                x=o["energy_ev"],
                y=o["conductivity_s_per_cm"],
                line={"color": PALETTE[4]},
            )
        )
        c.update_xaxes(title_text="Photon energy (eV)")
        c.update_yaxes(title_text="Optical conductivity σ₁ (S/cm)")
        parts.append(_graph(c, 300))
    if o.get("eels"):
        loss = go.Figure(
            go.Scatter(
                x=o["energy_ev"], y=o["eels"], line={"color": PALETTE[5 % len(PALETTE)]}
            )
        )
        loss.update_xaxes(title_text="Energy loss (eV)")
        loss.update_yaxes(title_text="Loss function −Im(1/ε) (EELS)")
        parts.append(_graph(loss, 300))
    tr = o.get("transitions") or {}
    if o.get("eps_static") or tr:
        eps = o.get("eps_static") or {}
        parts.insert(
            0,
            dbc.Row(
                [
                    _stat(
                        "ε∞ (average)",
                        _fmt(eps.get("average"), 3),
                        (
                            "xx {} · yy {} · zz {}".format(
                                *[_fmt(eps.get(k), 2) for k in ("xx", "yy", "zz")]
                            )
                            if eps
                            else None
                        ),
                    ),
                    _stat("Refractive index n(0)", _fmt(o.get("n_static"), 3)),
                    _stat("Absorption onset", _fmt(tr.get("onset_ev"), 2, "eV")),
                    _stat(
                        "Main transitions",
                        ", ".join(
                            f"{p['energy_ev']:.2f}" for p in tr.get("peaks") or []
                        )
                        or "—",
                        "peaks of ε₂ (eV)",
                    ),
                ],
                className="g-2 mb-2",
            ),
        )
    if o.get("excitations"):
        parts += [
            html.Div(
                [
                    "Excitations (TDDFT)",
                    html.Span(
                        f" · optical gap {_fmt(o.get('optical_gap_ev'), 3, 'eV')}"
                        f" · Kohn-Sham gap {_fmt(o.get('kohn_sham_gap_ev'), 3, 'eV')}",
                        className="text-muted fw-normal",
                    ),
                ],
                className="fw-semibold small mt-2 mb-1",
            ),
            _rows(
                ["State", "Energy (eV)", "Oscillator strength"],
                [
                    [
                        e["state"],
                        f"{e['energy_ev']:.3f}",
                        f"{e['oscillator_strength']:.4g}",
                    ]
                    for e in o["excitations"][:30]
                ],
            ),
        ]
    if o.get("method"):
        parts.append(html.Div(o["method"], className="small text-muted mt-2"))
    return html.Div(parts)


# --- structure analysis and energetics ------------------------------------------------


def _rows(header: list[str], rows: list[list], *, numeric_from: int = 1) -> dbc.Table:
    return dbc.Table(
        [
            html.Thead(
                html.Tr(
                    [
                        html.Th(h, className="text-end" if i >= numeric_from else None)
                        for i, h in enumerate(header)
                    ]
                )
            ),
            html.Tbody(
                [
                    html.Tr(
                        [
                            html.Td(
                                v, className="text-end" if i >= numeric_from else None
                            )
                            for i, v in enumerate(row)
                        ]
                    )
                    for row in rows
                ]
            ),
        ],
        size="sm",
        hover=True,
        className="mb-0",
    )


def structure_analysis_view(a: dict) -> html.Div:
    """Bond lengths, bond angles, coordination and atomic positions of a calculated
    structure."""
    sg = a.get("spacegroup") or {}
    head = html.Div(
        f"{a['formula']} · {sg.get('symbol', '—')} (No."
        f" {sg.get('number', '—')}{', ' + sg['crystal_system'] if sg.get('crystal_system') else ''})"
        f" · {a['n_sites']} atoms · {a['lattice']['volume_per_atom']:.3f} Å³/atom",
        className="small text-muted mb-2",
    )
    bonds = _rows(
        ["Bond", "Bonds per cell", "Shortest (Å)", "Mean (Å)", "Longest (Å)"],
        [
            [
                b["pair"],
                b["count"],
                f"{b['min']:.4f}",
                f"{b['mean']:.4f}",
                f"{b['max']:.4f}",
            ]
            for b in a.get("bonds") or []
        ],
    )
    angles = _rows(
        ["Angle", "Values (°)"],
        [
            [
                t["triplet"],
                ", ".join(f"{v:.1f}" for v in t["values"])
                + (f" (+{t['more']} more)" if t.get("more") else ""),
            ]
            for t in a.get("angles") or []
        ],
    )
    coordination = _rows(
        ["Site", "Wyckoff", "Multiplicity", "Coordination", "Nearest neighbours"],
        [
            [
                f"{c['species']}{c['site']}",
                c.get("wyckoff") or "—",
                c["multiplicity"],
                c["cn"],
                c["neighbors"],
            ]
            for c in a.get("coordination") or []
        ],
        numeric_from=2,
    )
    positions = _rows(
        ["Atom", "x (frac)", "y (frac)", "z (frac)", "x (Å)", "y (Å)", "z (Å)"],
        [
            [
                f"{p['species']}{p['index']}",
                *[f"{v:.5f}" for v in p["frac"]],
                *[f"{v:.4f}" for v in p["cart"]],
            ]
            for p in a.get("sites") or []
        ],
    )
    return html.Div(
        [
            head,
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.Div(
                                "Bond lengths", className="fw-semibold small mb-1"
                            ),
                            bonds,
                        ],
                        lg=6,
                    ),
                    dbc.Col(
                        [
                            html.Div(
                                "Coordination", className="fw-semibold small mb-1"
                            ),
                            coordination,
                        ],
                        lg=6,
                    ),
                ],
                className="g-3 mb-3",
            ),
            html.Div(
                "Bond angles (first coordination shell)",
                className="fw-semibold small mb-1",
            ),
            angles,
            html.Details(
                [
                    html.Summary(
                        f"Atomic positions ({len(a.get('sites') or [])} of {a['n_sites']}"
                        " atoms)",
                        className="small mt-3",
                    ),
                    positions,
                ]
            ),
        ]
    )


def energetics_view(e: dict) -> html.Div:
    """Total, cohesive and formation energy, pressure, and the reference energies
    they were computed from."""
    formation = e.get("formation_energy_ev_per_atom")
    stability = e.get("stability") or {}
    tiles = dbc.Row(
        [
            _stat(
                "Total energy",
                _fmt(e.get("total_energy_ev"), 4, "eV"),
                f"{e.get('n_atoms')} atoms",
            ),
            _stat("Energy per atom", _fmt(e.get("energy_per_atom_ev"), 4, "eV")),
            _stat(
                "Cohesive energy",
                _fmt(e.get("cohesive_energy_ev_per_atom"), 3, "eV/atom"),
                "vs isolated atoms",
            ),
            _stat(
                "Formation energy", _fmt(formation, 3, "eV/atom"), "vs elemental phases"
            ),
            _stat(
                "Pressure",
                _fmt(e.get("pressure_gpa"), 2, "GPa"),
                "from the static stress",
            ),
            _stat(
                "Stability",
                (
                    "—"
                    if not stability
                    else (
                        "stable" if stability.get("stable_vs_elements") else "unstable"
                    )
                ),
                "against the elements" if stability else None,
            ),
        ],
        className="g-2 mb-2",
    )
    refs = _rows(
        ["Element", "Atoms", "Isolated atom (eV)", "Reference phase", "μ (eV/atom)"],
        [
            [
                r["element"],
                r["count"],
                _fmt(r.get("atom_energy_ev"), 4),
                r.get("reference") or "—",
                _fmt(r.get("mu_ev_per_atom"), 4),
            ]
            for r in e.get("references") or []
        ],
    )
    notes = [
        dbc.Alert(w, color="warning", className="py-1 small")
        for w in e.get("warnings") or []
    ]
    return html.Div(
        [
            tiles,
            *notes,
            html.Div("References", className="fw-semibold small mb-1"),
            refs,
            html.Div(
                [e.get("method") or "", " ", stability.get("note") or ""],
                className="small text-muted mt-2",
            ),
        ]
    )


# --- electronic structure analysis, charges and magnetism -----------------------------


def _kpoint(edge: dict | None) -> str:
    if not edge:
        return "—"
    frac = ", ".join(f"{v:g}" for v in edge.get("frac") or [])
    return f"{edge['label']} ({frac})" if edge.get("label") else f"({frac})"


def band_analysis_view(b: dict) -> html.Div:
    """Band edges, direct/indirect gap, effective masses and band widths."""
    if b.get("is_metal"):
        return html.Div(
            [
                dbc.Row(
                    [
                        _stat("Character", "metal"),
                        _stat("Fermi level", _fmt(b.get("efermi_ev"), 3, "eV")),
                        _stat(
                            "Bands crossing E_F",
                            str(b.get("bands_crossing_fermi", "—")),
                        ),
                    ],
                    className="g-2",
                )
            ]
        )
    vbm, cbm = b.get("vbm") or {}, b.get("cbm") or {}
    tiles = dbc.Row(
        [
            _stat(
                "Band gap",
                _fmt(b.get("band_gap_ev"), 3, "eV"),
                "direct" if b.get("direct") else "indirect",
            ),
            _stat(
                "Direct gap",
                _fmt(b.get("direct_gap_ev"), 3, "eV"),
                _kpoint(b.get("direct_gap_kpoint")),
            ),
            _stat("VBM", _fmt(vbm.get("energy_ev"), 3, "eV"), _kpoint(vbm)),
            _stat("CBM", _fmt(cbm.get("energy_ev"), 3, "eV"), _kpoint(cbm)),
            *[
                _stat(
                    k.replace("_band_width_ev", "").capitalize() + " band width",
                    _fmt(v, 3, "eV"),
                )
                for k, v in (b.get("dispersion") or {}).items()
            ],
        ],
        className="g-2 mb-2",
    )
    rows = []
    for carrier, label in (("electron", "Electron"), ("hole", "Hole")):
        for m in (b.get("effective_masses") or {}).get(carrier) or []:
            rows.append(
                [
                    label,
                    m["direction"],
                    m.get("spin", "up"),
                    f"{m['mass']:.3f}",
                    "non-parabolic" if m.get("nonparabolic") else "",
                ]
            )
    masses = (
        _rows(["Carrier", "Direction", "Spin", "m* (mₑ)", ""], rows, numeric_from=3)
        if rows
        else html.Div(
            "No effective mass could be fitted near the band edges.",
            className="small text-muted",
        )
    )
    return html.Div(
        [
            tiles,
            html.Div("Effective masses", className="fw-semibold small mb-1"),
            masses,
            *[
                html.Div(n, className="small text-muted mt-2")
                for n in b.get("notes") or []
            ],
        ]
    )


def charges_view(c: dict) -> html.Div:
    """Löwdin populations and charge transfer per atom."""
    rows = [
        [
            f"{s['species']}{s['site']}",
            _fmt(s.get("valence"), 2),
            _fmt(s.get("charge"), 4),
            _fmt(s.get("transfer"), 4),
            ", ".join(f"{k} {v:.3f}" for k, v in (s.get("orbitals") or {}).items()),
        ]
        for s in c.get("sites") or []
    ]
    spill = c.get("spilling")
    return html.Div(
        [
            _rows(
                [
                    "Atom",
                    "Valence",
                    "Population",
                    "Transfer (e)",
                    "Orbital populations",
                ],
                rows,
            ),
            html.Div(
                [
                    c.get("method") or "",
                    f" Spilling parameter {spill:.4f}." if spill is not None else "",
                ],
                className="small text-muted mt-2",
            ),
        ]
    )


FIELD_TITLES = {
    "density": "Electron density",
    "density_difference": "Charge-density difference",
    "potential": "Electrostatic potential",
    "elf": "Electron localization function",
    "spin_density": "Spin density",
    "hartree_potential": "Hartree potential",
    "ks_potential": "Kohn-Sham potential",
    "local_pseudopotential": "Local pseudopotential",
}


def charge_density_view(cd: dict) -> html.Div:
    """Planar averages of the real-space fields along a, b and c, with their ranges."""
    fields = cd.get("fields") or {}
    parts = [
        _rows(
            ["Field", "Unit", "Minimum", "Maximum", "File"],
            [
                [
                    FIELD_TITLES.get(k, k),
                    f.get("unit") or "—",
                    f"{f['min']:.5g}",
                    f"{f['max']:.5g}",
                    f.get("cube") or "—",
                ]
                for k, f in fields.items()
            ],
            numeric_from=2,
        )
    ]
    for key, f in fields.items():
        fig = go.Figure()
        for axis, profile in (f.get("planar") or {}).items():
            fig.add_trace(
                go.Scatter(
                    x=profile["position_angstrom"],
                    y=profile["value"],
                    mode="lines",
                    name=f"along {axis}",
                    line={"width": 2},
                )
            )
        fig.update_xaxes(title_text="Position (Å)")
        fig.update_yaxes(
            title_text=(
                f"{FIELD_TITLES.get(key, key)}{' (' + f['unit'] + ')' if f.get('unit') else ''}"
            )
        )
        parts.append(
            html.Div(
                f"{FIELD_TITLES.get(key, key)}, planar average",
                className="fw-semibold small mt-3",
            )
        )
        parts.append(_graph(fig, 300))
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in cd.get("warnings") or []
    ]
    parts.append(
        html.Div(
            "The full 3D fields are in the job files as Gaussian cube files.",
            className="small text-muted mt-2",
        )
    )
    return html.Div(parts)


def magnetism_view(m: dict) -> html.Div:
    """Magnetic configurations, anisotropy and site moments."""
    parts = []
    configs = m.get("configurations") or []
    if configs:
        afm = m.get("afm_minus_fm_mev_per_magnetic_atom")
        parts.append(
            dbc.Row(
                [
                    _stat(
                        "Ground state",
                        m.get("ground_state") or "—",
                        "among the configurations tried",
                    ),
                    _stat(
                        "E(AFM) − E(FM)",
                        _fmt(afm, 2, "meV"),
                        "per magnetic atom, lowest AFM",
                    ),
                    _stat(
                        "Magnetic species",
                        ", ".join(m.get("magnetic_species") or []) or "—",
                    ),
                ],
                className="g-2 mb-2",
            )
        )
        parts.append(
            _rows(
                [
                    "Configuration",
                    "Atoms",
                    "ΔE (meV/magnetic atom)",
                    "Total M (μB)",
                    "|M| (μB)",
                    "Note",
                ],
                [
                    [
                        c["name"],
                        c.get("n_atoms"),
                        _fmt(c.get("relative_mev_per_magnetic_atom"), 2),
                        _fmt(c.get("total_magnetization_mu_b"), 3),
                        _fmt(c.get("absolute_magnetization_mu_b"), 3),
                        c.get("note") or "",
                    ]
                    for c in configs
                ],
            )
        )
    mae = m.get("anisotropy")
    if mae:
        parts.append(
            html.Div("Magnetic anisotropy", className="fw-semibold small mt-3 mb-1")
        )
        parts.append(
            dbc.Row(
                [
                    _stat("Easy axis", mae.get("easy_axis") or "—"),
                    _stat("Hard axis", mae.get("hard_axis") or "—"),
                    _stat(
                        "MAE",
                        _fmt(mae.get("mae_mev_per_magnetic_atom"), 3, "meV"),
                        "per magnetic atom",
                    ),
                ],
                className="g-2 mb-2",
            )
        )
        parts.append(
            _rows(
                [
                    "Direction",
                    "θ (°)",
                    "φ (°)",
                    "ΔE (meV/magnetic atom)",
                    "Total M (μB)",
                ],
                [
                    [
                        r["direction"],
                        _fmt(r.get("theta_deg"), 2),
                        _fmt(r.get("phi_deg"), 2),
                        _fmt(r.get("relative_mev_per_magnetic_atom"), 4),
                        _fmt(r.get("total_magnetization_mu_b"), 3),
                    ]
                    for r in mae.get("directions") or []
                ],
            )
        )
        parts.append(
            html.Div(mae.get("method") or "", className="small text-muted mt-2")
        )
    if m.get("exchange"):
        parts.append(html.H6("Exchange coupling (energy mapping)", className="mt-3"))
        parts.append(
            _rows(
                ["Ordering", "z (opposite neighbours)", "S", "J₁ (meV)"],
                [
                    [
                        e["ordering"],
                        _fmt(e.get("z_opposite"), 2),
                        _fmt(e.get("spin"), 3),
                        _fmt(e.get("j1_mev"), 3),
                    ]
                    for e in m["exchange"]
                ],
                numeric_from=1,
            )
        )
    if m.get("spin_density"):
        sd = m["spin_density"]
        parts.append(
            html.Div(
                f"Spin density of the ground state: {sd['min']:.4g} to {sd['max']:.4g} "
                f"{sd.get('unit') or ''} (cube file {sd.get('cube')})",
                className="small mt-2",
            )
        )
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in m.get("warnings") or []
    ]
    moments = m.get("moments")
    if moments:
        parts.append(
            dbc.Row(
                [
                    _stat(
                        "Total magnetization", _fmt(moments.get("total_mu_b"), 3, "μB")
                    ),
                    _stat(
                        "Absolute magnetization",
                        _fmt(moments.get("absolute_mu_b"), 3, "μB"),
                    ),
                ],
                className="g-2 mb-2",
            )
        )
        if moments.get("sites"):
            parts.append(
                _rows(
                    ["Atom", "Moment (μB)"],
                    [
                        [
                            f"{s.get('species') or ''}{s['site']}",
                            _fmt(s.get("moment_mu_b"), 3),
                        ]
                        for s in moments["sites"]
                    ],
                )
            )
    parts += [
        html.Div(n, className="small text-muted mt-2") for n in m.get("notes") or []
    ]
    return html.Div(parts)


# --- thermal and vibrational spectroscopy ---------------------------------------------


def thermal_view(t: dict) -> html.Div:
    """Quasi-harmonic G(T), V(T), α(T), B(T) and Cp(T)."""
    temps = t["temperature_k"]
    alpha = t.get("linear_thermal_expansion_per_k") or []
    at = {
        k: (t.get(k) or [None])[-1]
        for k in ("volume_a3", "bulk_modulus_gpa", "heat_capacity_p")
    }
    tiles = dbc.Row(
        [
            _stat(
                f"α (linear) at {temps[-1]:.0f} K",
                (
                    f"{alpha[-1] * 1e6:.2f} ×10⁻⁶ K⁻¹"
                    if alpha and alpha[-1] is not None
                    else "—"
                ),
            ),
            _stat(
                f"Volume at {temps[-1]:.0f} K",
                _fmt(at["volume_a3"], 3, "Å³"),
                f"{t.get('n_atoms')} atoms",
            ),
            _stat(
                f"B at {temps[-1]:.0f} K",
                _fmt(at["bulk_modulus_gpa"], 1, "GPa"),
                (
                    f"{t['bulk_modulus_gpa'][0]:.1f} GPa at 0 K"
                    if t.get("bulk_modulus_gpa")
                    else None
                ),
            ),
            _stat(
                f"Cp at {temps[-1]:.0f} K", _fmt(at["heat_capacity_p"], 2, "J/(K·mol)")
            ),
        ],
        className="g-2 mb-2",
    )
    figs = []
    for key, title, scale in (
        ("gibbs_free_energy_ev", "Gibbs free energy G (eV/cell)", 1),
        ("linear_thermal_expansion_per_k", "Linear thermal expansion (10⁻⁶ K⁻¹)", 1e6),
        ("volume_a3", "Volume (Å³/cell)", 1),
        ("bulk_modulus_gpa", "Bulk modulus (GPa)", 1),
        ("heat_capacity_p", "Cp (J/(K·mol))", 1),
        ("heat_capacity_v", "Cv (J/(K·mol))", 1),
        ("entropy_j_per_kmol", "Entropy S (J/(K·mol))", 1),
        ("enthalpy_ev", "Enthalpy H (eV/cell)", 1),
    ):
        if t.get(key):
            f = go.Figure(
                go.Scatter(
                    x=temps,
                    y=[None if v is None else v * scale for v in t[key]],
                    line={"color": UP, "width": 2},
                )
            )
            f.update_xaxes(title_text="Temperature (K)")
            f.update_yaxes(title_text=title)
            figs.append(dbc.Col(_graph(f, 280), lg=6))
    return html.Div(
        [
            tiles,
            dbc.Row(figs, className="g-2"),
            html.Div(t.get("method") or "", className="small text-muted mt-2"),
        ]
    )


def thermal_conductivity_view(k: dict) -> html.Div:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=k["temperature_k"],
            y=k["kappa_average_w_per_mk"],
            name="κ average (xx, yy, zz)",
            line={"color": UP, "width": 2},
        )
    )
    for i, comp in enumerate((k.get("components") or [])[:3]):
        fig.add_trace(
            go.Scatter(
                x=k["temperature_k"],
                y=[row[i] for row in k["kappa_w_per_mk"]],
                name=f"κ{comp}",
                line={
                    "color": PALETTE[(i + 1) % len(PALETTE)],
                    "dash": "dot",
                    "width": 1.5,
                },
            )
        )
    fig.update_xaxes(title_text="Temperature (K)")
    fig.update_yaxes(title_text="Lattice thermal conductivity (W/(m·K))", type="log")
    near = min(
        range(len(k["temperature_k"])), key=lambda i: abs(k["temperature_k"][i] - 300)
    )
    return html.Div(
        [
            dbc.Row(
                [
                    _stat(
                        f"κ at {k['temperature_k'][near]:.0f} K",
                        _fmt(k["kappa_average_w_per_mk"][near], 2, "W/(m·K)"),
                    ),
                    _stat(
                        "q-point mesh", "x".join(map(str, k.get("q_mesh") or [])) or "—"
                    ),
                    _stat("Displacements", str(k.get("n_displacements", "—"))),
                ],
                className="g-2 mb-2",
            ),
            _graph(fig, 360),
            html.Div(k.get("method") or "", className="small text-muted mt-2"),
        ]
    )


def spectra_view(v: dict) -> html.Div:
    """Γ-point modes as infrared and Raman stick spectra plus the mode table."""
    modes = [m for m in v.get("modes") or [] if not m.get("acoustic")]
    parts = []
    for key, title, unit in (
        ("ir_intensity", "Infrared intensity", v.get("ir_units")),
        ("raman_activity", "Raman activity", v.get("raman_units")),
    ):
        if any(m.get(key) is not None for m in modes):
            fig = go.Figure(
                go.Bar(
                    x=[m["frequency_cm-1"] for m in modes],
                    y=[m.get(key) or 0 for m in modes],
                    width=4,
                    marker={"color": UP if key == "ir_intensity" else DOWN},
                    hovertemplate="%{x:.1f} cm⁻¹: %{y:.4g}<extra></extra>",
                )
            )
            fig.update_xaxes(title_text="Frequency (cm⁻¹)")
            fig.update_yaxes(title_text=f"{title} ({unit})")
            parts.append(html.Div(title, className="fw-semibold small mt-2"))
            parts.append(_graph(fig, 280))
    rows = [
        [
            m["mode"],
            f"{m['frequency_cm-1']:.2f}",
            f"{m['frequency_thz']:.3f}",
            _fmt(m.get("ir_intensity"), 4),
            _fmt(m.get("raman_activity"), 4),
            _fmt(m.get("depolarization"), 3),
            ", ".join(
                x
                for x, f in (("IR", "ir_active"), ("Raman", "raman_active"))
                if m.get(f)
            )
            or "silent",
        ]
        for m in modes
    ]
    parts.append(
        _rows(["Mode", "cm⁻¹", "THz", "IR", "Raman", "Depol.", "Activity"], rows)
    )
    parts += [
        html.Div(n, className="small text-muted mt-2") for n in v.get("notes") or []
    ]
    return html.Div(parts)


# --- defects, surfaces and transport --------------------------------------------------

DEFECT_TYPES = {
    "vacancy": "Vacancy",
    "interstitial": "Interstitial",
    "substitution": "Substitution",
    "complex": "Dopant-vacancy pair",
}


def _num(value, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _defect_fermi_figure(defects: list[dict], gap: float | None) -> go.Figure | None:
    """Lowest formation energy versus the Fermi level (VBM = 0) for every defect
    computed in charge states."""
    charged = [r for r in defects if r.get("vs_fermi")]
    if not charged:
        return None
    fig = go.Figure()
    for i, r in enumerate(charged):
        v = r["vs_fermi"]
        fig.add_trace(
            go.Scatter(
                x=v["fermi_ev"],
                y=v["formation_energy_ev"],
                mode="lines",
                name=r["label"],
                line={"color": PALETTE[i % len(PALETTE)], "width": 2},
                customdata=v["stable_charge"],
                hovertemplate=(
                    "E_F %{x:.2f} eV<br>E_f %{y:.3f} eV<br>q = %{customdata:+d}<extra>"
                )
                + r["label"]
                + "</extra>",
            )
        )
        for lv in r.get("transition_levels") or []:
            q = lv["charges"][0]
            e_vbm = next(
                st["formation_energy_vbm_ev"]
                for st in r["charge_states"]
                if st["charge"] == q
            )
            y = e_vbm + q * lv["level_ev"]
            fig.add_trace(
                go.Scatter(
                    x=[lv["level_ev"]],
                    y=[y],
                    mode="markers",
                    showlegend=False,
                    marker={"size": 8, "color": PALETTE[i % len(PALETTE)]},
                    hovertemplate=lv["label"]
                    + " = %{x:.3f} eV<extra>"
                    + r["label"]
                    + "</extra>",
                )
            )
    fig.update_xaxes(
        title_text="Fermi level above the VBM (eV)", range=[0, gap] if gap else None
    )
    fig.update_yaxes(title_text="Formation energy (eV)")
    return fig


def defects_view(d: dict) -> html.Div:
    defects = d.get("defects") or []
    magnetic = any(r.get("magnetic_moment_mu_b") for r in defects)
    header = [
        "Defect",
        "Type",
        "Site",
        "Formation energy (eV)",
        "Relaxation (eV)",
        "Atoms",
        *(["Moment (μB)"] if magnetic else []),
    ]
    rows = [
        [
            r["label"],
            DEFECT_TYPES.get(r["type"], r["type"]),
            r.get("wyckoff")
            or (
                "(" + ", ".join(f"{x:g}" for x in r["position_frac"]) + ")"
                if r.get("position_frac")
                else "—"
            ),
            f"{r['formation_energy_ev']:.3f}",
            f"{r['relaxation_energy_ev']:.3f}",
            r["n_atoms"],
            *([_num(r.get("magnetic_moment_mu_b"), 2)] if magnetic else []),
        ]
        for r in sorted(defects, key=lambda r: r["formation_energy_ev"])
    ]
    mu = _rows(
        ["Element", "μ (eV/atom)", "Reference"],
        [
            [m["element"], f"{m['mu_ev_per_atom']:.4f}", m.get("reference") or "—"]
            for m in d.get("chemical_potentials") or []
        ],
    )
    hint = f"Supercell of {d.get('supercell_atoms')} atoms"
    if d.get("host_gap_ev") is not None:
        hint += f" · host gap {d['host_gap_ev']:.2f} eV"
    if d.get("dielectric_constant"):
        hint += f" · ε = {d['dielectric_constant']:g} (image correction)"
    parts = [
        html.Div(hint, className="small text-muted mb-1"),
        _rows(header, rows, numeric_from=3),
    ]
    states = [
        (r, s)
        for r in defects
        if len(r.get("charge_states") or []) > 1
        for s in r["charge_states"]
    ]
    if states:
        parts += [
            html.Div(
                "Charge states (E_F at the VBM)",
                className="fw-semibold small mt-3 mb-1",
            ),
            _rows(
                [
                    "Defect",
                    "q",
                    "Formation energy (eV)",
                    "Correction (eV)",
                    "Alignment (eV)",
                    "Highest occupied level (eV)",
                    "Defect level in gap",
                ],
                [
                    [
                        r["label"],
                        f"{s['charge']:+d}",
                        f"{s['formation_energy_vbm_ev']:.3f}",
                        f"{s['correction_ev']:.3f}",
                        f"{s['alignment_ev']:.3f}",
                        _num(
                            (s.get("kohn_sham_levels_ev") or {}).get("highest_occupied")
                        ),
                        "yes" if s.get("levels_in_gap") else "no",
                    ]
                    for r, s in states
                ],
                numeric_from=1,
            ),
        ]
    fig = _defect_fermi_figure(defects, d.get("host_gap_ev"))
    if fig is not None:
        parts.append(_graph(fig, 340))
    levels = [(r, lv) for r in defects for lv in r.get("transition_levels") or []]
    if levels:
        parts += [
            html.Div(
                "Charge-transition levels", className="fw-semibold small mt-3 mb-1"
            ),
            _rows(
                ["Defect", "Level", "Above the VBM (eV)"],
                [
                    [r["label"], lv["label"], f"{lv['level_ev']:.3f}"]
                    for r, lv in levels
                ],
                numeric_from=2,
            ),
        ]
    optical = [(r, o) for r in defects for o in r.get("optical_transitions") or []]
    if optical:
        parts += [
            html.Div(
                "Optical (vertical) transition levels",
                className="fw-semibold small mt-3 mb-1",
            ),
            _rows(
                [
                    "Defect",
                    "Transition",
                    "Optical level (eV)",
                    "Thermodynamic level (eV)",
                    "Franck-Condon shift (eV)",
                ],
                [
                    [
                        r["label"],
                        f"{o['from_charge']:+d} → {o['to_charge']:+d}",
                        f"{o['optical_level_ev']:.3f}",
                        f"{o['thermodynamic_level_ev']:.3f}",
                        f"{o['franck_condon_shift_ev']:.3f}",
                    ]
                    for r, o in optical
                ],
                numeric_from=2,
            ),
        ]
    bound = [r for r in defects if r.get("binding_energy_ev") is not None]
    if bound:
        parts += [
            html.Div(
                "Binding energies (positive: bound)",
                className="fw-semibold small mt-3 mb-1",
            ),
            _rows(
                ["Complex", "Parts", "Binding energy (eV)"],
                [
                    [
                        r["label"],
                        " + ".join(r.get("parts") or []),
                        f"{r['binding_energy_ev']:.3f}",
                    ]
                    for r in bound
                ],
                numeric_from=2,
            ),
        ]
    cubes = [
        r["label"]
        for r in defects
        for s in r.get("charge_states") or []
        if s["charge"] == 0 and s.get("density_difference")
    ]
    if cubes:
        parts.append(
            html.Div(
                "Density difference ρ(defect) − ρ(host) written as cube files for: "
                + ", ".join(cubes),
                className="small text-muted mt-2",
            )
        )
    parts += [
        html.Div("Chemical potentials", className="fw-semibold small mt-3 mb-1"),
        mu,
    ]
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in d.get("warnings") or []
    ]
    parts += [
        html.Div(n, className="small text-muted mt-2") for n in d.get("notes") or []
    ]
    return html.Div(parts)


def migration_view(m: dict) -> html.Div:
    fig = go.Figure()
    for i, p in enumerate(m.get("paths") or []):
        fig.add_trace(
            go.Scatter(
                x=p["reaction_coordinate_angstrom"],
                y=p["energies_ev"],
                mode="lines+markers",
                name=f"{p['species']}: {p['barrier_ev']:.2f} eV",
                line={"color": PALETTE[i % len(PALETTE)], "width": 2},
                marker={"size": 8},
            )
        )
    fig.update_xaxes(title_text="Reaction coordinate (Å)")
    fig.update_yaxes(title_text="Energy relative to the initial state (eV)")
    table = _rows(
        ["Hop", "Distance (Å)", "Barrier (eV)", "Reverse barrier (eV)", "Converged"],
        [
            [
                p["hop"],
                f"{p['distance_angstrom']:.3f}",
                f"{p['barrier_ev']:.3f}",
                f"{p['reverse_barrier_ev']:.3f}",
                "yes" if p.get("converged") else "no",
            ]
            for p in m.get("paths") or []
        ],
    )
    return html.Div(
        [
            _graph(fig, 340),
            table,
            html.Div(m.get("method") or "", className="small text-muted mt-2"),
        ]
    )


def surface_view(s: dict) -> html.Div:
    hkl = "(" + "".join(str(x) for x in s.get("miller") or []) + ")"
    ads = s.get("adsorption") or {}
    tiles = dbc.Row(
        [
            _stat(
                f"Surface energy {hkl}",
                _fmt(s.get("surface_energy_j_per_m2"), 3, "J/m²"),
                f"unrelaxed {s.get('unrelaxed_surface_energy_j_per_m2', 0):.3f} J/m²",
            ),
            _stat(
                "Work function",
                _fmt(s.get("work_function_ev"), 3, "eV"),
                (
                    f"vacuum level {s['vacuum_level_ev']:.2f} eV"
                    if s.get("vacuum_level_ev") is not None
                    else None
                ),
            ),
            _stat(
                "Slab",
                f"{s.get('n_atoms')} atoms",
                f"{s.get('area_a2', 0):.2f} Å² · "
                f"{'symmetric' if s.get('symmetric') else 'asymmetric'}",
            ),
            *(
                [
                    _stat(
                        f"Adsorption of {ads['adsorbate']}",
                        _fmt(ads.get("adsorption_energy_ev"), 3, "eV"),
                        f"{ads.get('preferred_site')} site",
                    )
                ]
                if ads
                else []
            ),
        ],
        className="g-2 mb-2",
    )
    parts = [tiles]
    profile = s.get("planar_potential")
    if profile:
        f = go.Figure(
            go.Scatter(
                x=profile["position_angstrom"],
                y=profile["value"],
                line={"color": UP, "width": 2},
                name="Planar-averaged potential",
            )
        )
        if s.get("fermi_ev") is not None:
            f.add_hline(
                y=s["fermi_ev"],
                line={"color": "#888", "dash": "dash"},
                annotation_text="E_F",
            )
        f.update_xaxes(title_text="Position along the surface normal (Å)")
        f.update_yaxes(title_text="Electrostatic potential (eV)")
        parts.append(_graph(f, 300))
    if ads:
        parts.append(
            html.Div(
                f"Adsorption sites (reference: {ads.get('reference')})",
                className="fw-semibold small mt-2 mb-1",
            )
        )
        parts.append(
            _rows(
                ["Site", "E_ads (eV)"],
                [
                    [r["site"], f"{r['adsorption_energy_ev']:.3f}"]
                    for r in ads.get("sites") or []
                ],
            )
        )
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in s.get("warnings") or []
    ]
    return html.Div(parts)


TRANSPORT_SERIES = [
    ("conductivity_s_per_m", "Conductivity σ (S/m)", "log"),
    ("seebeck_uv_per_k", "Seebeck coefficient S (μV/K)", "linear"),
    ("kappa_e_w_per_mk", "Electronic thermal conductivity κₑ (W/(m·K))", "linear"),
    ("power_factor_uw_per_cmk2", "Power factor S²σ (μW/(cm·K²))", "linear"),
    ("mobility_cm2_per_vs", "Mobility (cm²/(V·s))", "log"),
]


def transport_view(t: dict) -> html.Div:
    vt, vm = t.get("vs_temperature") or {}, t.get("vs_mu") or {}
    temps = t["temperature_k"]
    near = min(range(len(temps)), key=lambda i: abs(temps[i] - 300))
    at = {k: (vt.get(k) or [None] * len(temps))[near] for k, _, _ in TRANSPORT_SERIES}
    tiles = dbc.Row(
        [
            _stat(
                f"σ at {temps[near]:.0f} K",
                (
                    "—"
                    if at["conductivity_s_per_m"] is None
                    else f"{at['conductivity_s_per_m']:.3g} S/m"
                ),
                f"τ = {t.get('tau_s', 0) * 1e15:g} fs",
            ),
            _stat("Seebeck", _fmt(at["seebeck_uv_per_k"], 1, "μV/K")),
            _stat("κₑ", _fmt(at["kappa_e_w_per_mk"], 3, "W/(m·K)")),
            _stat(
                "Mobility",
                (
                    "—"
                    if at["mobility_cm2_per_vs"] is None
                    else f"{at['mobility_cm2_per_vs']:.3g} cm²/(V·s)"
                ),
            ),
        ],
        className="g-2 mb-2",
    )
    figs = []
    for key, title, axis in TRANSPORT_SERIES:
        if vm.get(key):
            f = go.Figure(
                go.Scatter(x=t["mu_ev"], y=vm[key], line={"color": UP, "width": 2})
            )
            f.add_vline(x=0, line={"color": "#888", "dash": "dash", "width": 1})
            f.update_xaxes(
                title_text=(
                    f"μ − E_F (eV) at {t.get('reference_temperature_k', 300):.0f} K"
                )
            )
            f.update_yaxes(title_text=title, type=axis)
            figs.append(dbc.Col(_graph(f, 280), lg=6))
    if vt.get("seebeck_uv_per_k"):
        f = go.Figure(
            go.Scatter(
                x=temps, y=vt["seebeck_uv_per_k"], line={"color": DOWN, "width": 2}
            )
        )
        f.update_xaxes(title_text="Temperature (K), μ = E_F")
        f.update_yaxes(title_text="Seebeck coefficient S (μV/K)")
        figs.append(dbc.Col(_graph(f, 280), lg=6))
    return html.Div(
        [
            tiles,
            dbc.Row(figs, className="g-2"),
            *[
                html.Div(n, className="small text-muted mt-2")
                for n in t.get("notes") or []
            ],
        ]
    )


def spin_orbit_view(so: dict) -> html.Div:
    """Gaps with and without spin-orbit coupling (ABINIT spinor band structure)."""
    parts = [
        dbc.Row(
            [
                _stat("Gap with SOC", _fmt(so.get("bandgap_soc_ev"), 3, "eV")),
                _stat(
                    "Gap without SOC",
                    _fmt(so.get("bandgap_scalar_relativistic_ev"), 3, "eV"),
                    "scalar-relativistic",
                ),
                _stat("Change", _fmt(so.get("gap_change_ev"), 3, "eV")),
            ],
            className="g-2 mb-2",
        )
    ]
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small")
        for w in so.get("warnings") or []
    ]
    if so.get("method"):
        parts.append(html.Div(so["method"], className="small text-muted"))
    return html.Div(parts)


def gw_view(g: dict) -> html.Div:
    """G₀W₀ quasiparticle gaps, corrections and the interpolated quasiparticle bands
    (ABINIT SIGRES)."""
    parts = [
        dbc.Row(
            [
                _stat("Quasiparticle gap", _fmt(g.get("qp_gap_ev"), 3, "eV"), "G₀W₀"),
                _stat("Kohn-Sham gap", _fmt(g.get("ks_gap_ev"), 3, "eV"), "DFT"),
                _stat(
                    "Gap correction",
                    _fmt(g.get("gap_correction_ev"), 3, "eV"),
                    f"VBM {_num(g.get('vbm_shift_ev'))} · CBM"
                    f" {_num(g.get('cbm_shift_ev'))} eV",
                ),
                *(
                    [
                        _stat(
                            "Direct QP gap",
                            _fmt(g["qp_direct_gap_ev"], 3, "eV"),
                            f"Kohn-Sham {_num(g.get('ks_direct_gap_ev'))} eV",
                        )
                    ]
                    if g.get("qp_direct_gap_ev") is not None
                    else []
                ),
            ],
            className="g-2 mb-2",
        )
    ]
    bands = g.get("qp_bands")
    if bands:
        fig = go.Figure()
        for i, energies in enumerate(bands["bands_ev"]):
            fig.add_trace(
                go.Scatter(
                    x=bands["distance"],
                    y=energies,
                    mode="lines",
                    showlegend=i == 0,
                    name="quasiparticle bands",
                    line={"color": PALETTE[0], "width": 2},
                    hovertemplate="%{y:.3f} eV<extra>band "
                    + str(bands["first_band"] + i)
                    + "</extra>",
                )
            )
        for tick in bands.get("labels") or []:
            fig.add_vline(
                x=tick["distance"], line={"color": "rgba(128,128,128,0.4)", "width": 1}
            )
        fig.update_xaxes(
            tickvals=[t["distance"] for t in bands.get("labels") or []],
            ticktext=[t["label"] for t in bands.get("labels") or []],
            showgrid=False,
        )
        fig.update_yaxes(title_text=f"E − {bands.get('reference', 'VBM')} (eV)")
        parts.append(_graph(fig, 380))
    edge = sorted(g.get("quasiparticles") or [], key=lambda r: (r["kpoint"], r["band"]))
    if edge:
        parts += [
            html.Div(
                "Quasiparticle corrections", className="fw-semibold small mt-2 mb-1"
            ),
            _rows(
                ["k-point", "Band", "E_KS (eV)", "E_QP (eV)", "E_QP − E_KS (eV)", "Z"],
                [
                    [
                        "(" + ", ".join(f"{x:g}" for x in r["kpoint"]) + ")",
                        r["band"],
                        f"{r['e_ks_ev']:.3f}",
                        f"{r['e_qp_ev']:.3f}",
                        f"{r['correction_ev']:+.3f}",
                        f"{r['z']:.3f}",
                    ]
                    for r in edge[:40]
                ],
                numeric_from=1,
            ),
        ]
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in g.get("warnings") or []
    ]
    if g.get("method"):
        parts.append(html.Div(g["method"], className="small text-muted mt-2"))
    return html.Div(parts)


def excitons_view(x: dict) -> html.Div:
    """Bethe-Salpeter absorption with and without the electron-hole interaction
    (ABINIT MDF)."""
    parts = [
        dbc.Row(
            [
                _stat("First excitonic peak", _fmt(x.get("first_peak_ev"), 3, "eV")),
                _stat(
                    "Exciton binding (estimate)",
                    _fmt(x.get("exciton_binding_ev"), 3, "eV"),
                    "red shift of the first peak",
                ),
                _stat(
                    "ε∞ (BSE)",
                    _fmt(x.get("eps_static"), 2),
                    f"model ε∞ {x.get('epsinf_model', 0):g}",
                ),
                _stat(
                    "Scissor",
                    _fmt(x.get("scissor_ev"), 2, "eV"),
                    "bands " + "–".join(str(b) for b in x.get("band_range") or []),
                ),
            ],
            className="g-2 mb-2",
        )
    ]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=x["energy_ev"],
            y=x["imaginary"],
            mode="lines",
            name="with excitons (BSE)",
            line={"color": PALETTE[0], "width": 2},
        )
    )
    for i, (key, label) in enumerate(
        (("qp_rpa", "without e-h interaction (QP RPA)"), ("ks_rpa", "Kohn-Sham RPA")),
        start=1,
    ):
        if x.get(key):
            fig.add_trace(
                go.Scatter(
                    x=x[key]["energy_ev"],
                    y=x[key]["imaginary"],
                    mode="lines",
                    name=label,
                    line={"color": PALETTE[i], "width": 2},
                )
            )
    fig.update_xaxes(title_text="Photon energy (eV)")
    fig.update_yaxes(title_text="ε₂ (Im ε)")
    parts.append(_graph(fig, 360))
    parts += [
        dbc.Alert(w, color="warning", className="py-1 small mt-2")
        for w in x.get("warnings") or []
    ]
    if x.get("method"):
        parts.append(html.Div(x["method"], className="small text-muted mt-2"))
    return html.Div(parts)


def hubbard_view(h: dict) -> html.Div:
    """DFT+U against plain DFT (ABINIT PAW)."""
    a, b = h.get("gga") or {}, h.get("gga_plus_u") or {}
    shells = ", ".join(f"{s['element']} {s['l']}" for s in h.get("shells") or [])
    parts = [
        dbc.Row(
            [
                _stat(
                    "U_eff",
                    _fmt(h.get("u_eff_ev"), 2, "eV"),
                    f"U {h.get('u_ev', 0):g} · J {h.get('j_ev', 0):g} eV · " + shells,
                ),
                _stat("Gap change", _fmt(h.get("gap_change_ev"), 3, "eV")),
                _stat(
                    "Moment change",
                    _fmt(h.get("moment_change_mu_b"), 3, "μB"),
                    "absolute magnetization",
                ),
            ],
            className="g-2 mb-2",
        )
    ]
    rows = [
        [label, _num(a.get(key), digits), _num(b.get(key), digits)]
        for label, key, digits in (
            ("Band gap (eV)", "bandgap_ev", 3),
            ("VBM (eV)", "vbm_ev", 3),
            ("CBM (eV)", "cbm_ev", 3),
            ("Total magnetization (μB)", "total_magnetization_mu_b", 3),
            ("Absolute magnetization (μB)", "absolute_magnetization_mu_b", 3),
        )
    ]
    parts.append(_rows(["", "DFT (U = 0)", "DFT+U"], rows))
    moments_a, moments_b = a.get("site_moments") or [], b.get("site_moments") or []
    if moments_b:
        parts += [
            html.Div("Site moments (μB)", className="fw-semibold small mt-2 mb-1"),
            _rows(
                ["Site", "DFT", "DFT+U"],
                [
                    [i + 1, _num(moments_a[i] if i < len(moments_a) else None), _num(m)]
                    for i, m in enumerate(moments_b)
                ],
            ),
        ]
    if h.get("method"):
        parts.append(html.Div(h["method"], className="small text-muted mt-2"))
    return html.Div(parts)


def _sci(value) -> str:
    return "—" if value is None else f"{value:.3e}"


def md_view(m: dict) -> html.Div:
    """Molecular dynamics: thermodynamic traces, g(r), mean-square displacements and
    diffusion coefficients."""
    avg = m.get("averages") or {}
    drift = avg.get("conserved_drift_mev_per_atom_ps")
    parts = [
        dbc.Row(
            [
                _stat(
                    "Simulated time",
                    _fmt(m.get("simulated_time_ps"), 2, "ps"),
                    f"{m.get('n_steps', 0)} steps of {m.get('timestep_fs', 0):g} fs ·"
                    f" {m.get('n_atoms', 0)} atoms",
                ),
                _stat(
                    "Temperature",
                    _fmt(avg.get("temperature_k"), 1, "K"),
                    f"± {avg.get('temperature_std_k', 0):.1f} K · target"
                    f" {m.get('target_temperature_k', 0):g} K",
                ),
                _stat(
                    "Ensemble",
                    m.get("ensemble") or "—",
                    (
                        None
                        if m.get("target_pressure_gpa") is None
                        else f"P = {m['target_pressure_gpa']:g} GPa"
                    ),
                ),
                _stat(
                    "Density",
                    _fmt(avg.get("density_g_cm3"), 4, "g/cm³"),
                    f"V = {avg.get('volume_a3', 0):.2f} Å³",
                ),
                _stat("Conserved-energy drift", _fmt(drift, 3, "meV/atom/ps")),
            ],
            className="g-2 mb-2",
        )
    ]
    eq = m.get("equilibration_ps")
    t = go.Figure(
        go.Scatter(
            x=m["time_ps"],
            y=m.get("temperature_k"),
            mode="lines",
            name="temperature",
            line={"color": PALETTE[0], "width": 2},
        )
    )
    t.add_hline(
        y=m.get("target_temperature_k"),
        line={"color": "rgba(128,128,128,0.6)", "dash": "dot", "width": 1},
    )
    if eq:
        t.add_vrect(
            x0=0,
            x1=eq,
            fillcolor="rgba(128,128,128,0.12)",
            line_width=0,
            annotation_text="equilibration",
            annotation_position="top left",
        )
    t.update_xaxes(title_text="Time (ps)")
    t.update_yaxes(title_text="Temperature (K)")
    parts.append(_graph(t, 300))
    e = go.Figure()
    for i, (key, label) in enumerate(
        (
            ("potential_energy_ev", "potential energy"),
            ("conserved_energy_ev", "conserved quantity"),
        )
    ):
        if m.get(key):
            e.add_trace(
                go.Scatter(
                    x=m["time_ps"],
                    y=m[key],
                    mode="lines",
                    name=label,
                    line={"color": PALETTE[i + 1], "width": 2},
                )
            )
    e.update_xaxes(title_text="Time (ps)")
    e.update_yaxes(title_text="Energy (eV)")
    parts.append(_graph(e, 300))
    if m.get("ensemble") == "NPT_I" and m.get("volume_a3"):
        v = go.Figure(
            go.Scatter(
                x=m.get("volume_time_ps"),
                y=m["volume_a3"],
                mode="lines",
                name="volume",
                line={"color": PALETTE[3], "width": 2},
            )
        )
        v.update_xaxes(title_text="Time (ps)")
        v.update_yaxes(title_text="Cell volume (Å³)")
        parts.append(_graph(v, 280))
    rdf = m.get("rdf") or {}
    if rdf.get("pairs"):
        g = go.Figure()
        for i, pair in enumerate(rdf["pairs"]):
            g.add_trace(
                go.Scatter(
                    x=rdf["r_a"],
                    y=pair["g"],
                    mode="lines",
                    name=pair["pair"],
                    line={"color": PALETTE[i % len(PALETTE)], "width": 2},
                    visible=(
                        True
                        if pair["pair"] != "all" or len(rdf["pairs"]) == 1
                        else "legendonly"
                    ),
                )
            )
        g.update_xaxes(title_text="r (Å)")
        g.update_yaxes(title_text="g(r)")
        parts += [
            html.Div(
                "Radial distribution functions", className="fw-semibold small mt-2 mb-1"
            ),
            _graph(g, 340),
            _rows(
                ["Pair", "First peak (Å)", "First minimum (Å)", "Coordination"],
                [
                    [
                        p["pair"],
                        _num(p.get("first_peak_a")),
                        _num(p.get("first_minimum_a")),
                        _num(p.get("coordination"), 2),
                    ]
                    for p in rdf["pairs"]
                ],
            ),
        ]
    if m.get("msd"):
        d = go.Figure()
        for i, (element, series) in enumerate(sorted(m["msd"].items())):
            d.add_trace(
                go.Scatter(
                    x=series["time_ps"],
                    y=series["msd_a2"],
                    mode="lines",
                    name=element,
                    line={"color": PALETTE[i % len(PALETTE)], "width": 2},
                )
            )
        d.update_xaxes(title_text="Lag time (ps)")
        d.update_yaxes(title_text="Mean-square displacement (Å²)")
        parts += [
            html.Div(
                "Mean-square displacement and self-diffusion",
                className="fw-semibold small mt-2 mb-1",
            ),
            _graph(d, 320),
            _rows(
                [
                    "Element",
                    "Atoms",
                    "D (cm²/s)",
                    "Fit R²",
                    "MSD at the longest lag (Å²)",
                ],
                [
                    [
                        r["element"],
                        r["count"],
                        _sci(r.get("diffusion_cm2_per_s")),
                        _num(r.get("fit_r2"), 3),
                        _num(r.get("msd_final_a2"), 3),
                    ]
                    for r in m.get("diffusion") or []
                ],
            ),
        ]
    if m.get("method"):
        parts.append(html.Div(m["method"], className="small text-muted mt-2"))
    return html.Div(parts)
