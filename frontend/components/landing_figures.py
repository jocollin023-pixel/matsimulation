"""Figures of the public landing page (design: Landing page.png): silicon as the worked
example.

The curves are computed from small textbook models rather than drawn by hand, so they
have the right shape (indirect gap, degeneracies at Γ, acoustic branches going to zero):

* electronic bands: the sp3s* nearest-neighbour tight-binding model of Vogl, Hjalmarson
  and Dow, J. Phys. Chem. Solids 44, 365 (1983), with their silicon parameters;
* phonons: a nearest-neighbour Born–von Kármán model of the diamond lattice (one
  bond-stretching and one bond-bending force constant), scaled to the measured optical
  frequency at Γ (15.5 THz);
* crystal structure: the conventional diamond-cubic cell (Fd-3m, a = 5.43 Å) in an
  oblique projection.

They are illustrations of what the platform shows, not results of a calculation on the
cluster, and are labelled as such on the page. Everything is computed once, at import.
"""

from __future__ import annotations

import itertools
from functools import cache

import numpy as np
import plotly.graph_objects as go
from dash import dcc

from frontend.theme import ACCENT, GREEN, GRID, MUTED, SAGE, register

register()
TEMPLATE = "plotly_white+msp"
STATIC = {"staticPlot": True, "displayModeBar": False}
INTERACTIVE = {"displayModeBar": False, "scrollZoom": False}

# Special points of the fcc Brillouin zone, in units of 2π/a.
POINTS = {
    "Γ": (0, 0, 0),
    "X": (1, 0, 0),
    "W": (1, 0.5, 0),
    "K": (0.75, 0.75, 0),
    "L": (0.5, 0.5, 0.5),
}


def k_path(
    labels: list[str], density: int = 60
) -> tuple[np.ndarray, np.ndarray, list[float]]:
    """Points along a path through the named special points: (k vectors, distance
    along path, tick positions)."""
    ks, dist, ticks, total = [], [], [0.0], 0.0
    for a, b in itertools.pairwise(labels):
        start, end = np.array(POINTS[a], float), np.array(POINTS[b], float)
        length = float(np.linalg.norm(end - start))
        n = max(int(density * length), 8)
        for t in np.linspace(0, 1, n, endpoint=False):
            ks.append(start + t * (end - start))
            dist.append(total + t * length)
        total += length
        ticks.append(total)
    ks.append(np.array(POINTS[labels[-1]], float))
    dist.append(total)
    return np.array(ks), np.array(dist), ticks


# --- electronic bands: sp3s* tight binding (Vogl et al. 1983, silicon) ----------------

ES, EP, ES_STAR = -4.2000, 1.7150, 6.6850
VSS, VXX, VXY, VSP, VS_STAR_P = -8.3000, 1.7150, 4.5750, 5.7292, 5.3749


def _tb_hamiltonian(k: np.ndarray) -> np.ndarray:
    """10×10 Hamiltonian; basis s, px, py, pz, s* on atom a, then the same on atom c.
    k in 2π/a."""
    x, y, z = np.pi * np.asarray(k) / 2  # k·a/4 with k in units of 2π/a
    cx, cy, cz, sx, sy, sz = (
        np.cos(x),
        np.cos(y),
        np.cos(z),
        np.sin(x),
        np.sin(y),
        np.sin(z),
    )
    g0 = cx * cy * cz - 1j * sx * sy * sz
    g1 = -cx * sy * sz + 1j * sx * cy * cz
    g2 = -sx * cy * sz + 1j * cx * sy * cz
    g3 = -sx * sy * cz + 1j * cx * cy * sz
    g = (g1, g2, g3)
    block = np.zeros((5, 5), complex)  # <atom a | H | atom c>
    block[0, 0] = VSS * g0
    for i in range(3):
        block[0, 1 + i] = VSP * g[i]
        block[1 + i, 0] = -VSP * g[i]
        block[4, 1 + i] = VS_STAR_P * g[i]
        block[1 + i, 4] = -VS_STAR_P * g[i]
        block[1 + i, 1 + i] = VXX * g0
        for j in range(3):
            if j != i:
                block[1 + i, 1 + j] = VXY * g[3 - i - j]
    onsite = np.diag([ES, EP, EP, EP, ES_STAR]).astype(complex)
    return np.block([[onsite, block], [block.conj().T, onsite]])


@cache
def silicon_bands(labels: tuple[str, ...] = ("Γ", "X", "W", "K", "Γ")):
    """(path distance, energies relative to the valence-band maximum [n_k × 10], tick
    positions)."""
    ks, dist, ticks = k_path(list(labels))
    energies = np.array([np.linalg.eigvalsh(_tb_hamiltonian(k)) for k in ks])
    vbm = np.linalg.eigvalsh(_tb_hamiltonian(np.zeros(3)))[3]
    return dist, energies - vbm, ticks


# --- phonons: nearest-neighbour Born–von Kármán model of diamond ----------------------

# in units of a
BONDS = np.array([(1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1)], float) / 4
ALPHA, BETA = 1.0, 0.75  # bond-stretching and bond-bending force constants (relative)
SI_OPTICAL_GAMMA_THZ = 15.5


def _dynamical_matrix(k: np.ndarray) -> np.ndarray:
    phase_k = 2 * np.pi * np.asarray(k)
    off = np.zeros((3, 3), complex)
    for d in BONDS:
        s = np.sign(d)
        phi = np.array(
            [
                [ALPHA, BETA * s[0] * s[1], BETA * s[0] * s[2]],
                [BETA * s[1] * s[0], ALPHA, BETA * s[1] * s[2]],
                [BETA * s[2] * s[0], BETA * s[2] * s[1], ALPHA],
            ]
        )
        off -= phi * np.exp(1j * phase_k @ d)
    onsite = 4 * ALPHA * np.eye(3)
    return np.block([[onsite, off], [off.conj().T, onsite]])


@cache
def silicon_phonons(labels: tuple[str, ...] = ("Γ", "X", "W", "K", "Γ", "L")):
    """(path distance, frequencies in THz [n_k × 6], tick positions)."""
    ks, dist, ticks = k_path(list(labels))
    w2 = np.array([np.linalg.eigvalsh(_dynamical_matrix(k)) for k in ks])
    freq = np.sqrt(np.clip(w2, 0, None))
    freq *= SI_OPTICAL_GAMMA_THZ / np.sqrt(
        np.linalg.eigvalsh(_dynamical_matrix(np.zeros(3)))[-1]
    )
    return dist, freq, ticks


# --- crystal structure: conventional diamond-cubic cell -------------------------------


def silicon_cell() -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Atoms of the conventional cell (fractional coordinates, boundary images
    included) and their bonds."""
    fcc = [(0, 0, 0), (0, 0.5, 0.5), (0.5, 0, 0.5), (0.5, 0.5, 0)]
    atoms = set()
    for base in fcc:
        for shift in np.ndindex(2, 2, 2):
            for offset in ((0, 0, 0), (0.25, 0.25, 0.25)):
                p = np.array(base) + np.array(offset) + np.array(shift)
                if np.all(p <= 1 + 1e-9):
                    atoms.add(tuple(np.round(p, 3)))
    pos = np.array(sorted(atoms))
    bond = np.sqrt(3) / 4
    pairs = [
        (i, j)
        for i in range(len(pos))
        for j in range(i + 1, len(pos))
        if abs(np.linalg.norm(pos[i] - pos[j]) - bond) < 1e-3
    ]
    return pos, pairs


def _project(p: np.ndarray) -> np.ndarray:
    """Oblique view of fractional coordinates (slightly rotated about z, tilted
    towards the viewer)."""
    rz, rx = np.radians(22), np.radians(-18)
    rot_z = np.array(
        [[np.cos(rz), -np.sin(rz), 0], [np.sin(rz), np.cos(rz), 0], [0, 0, 1]]
    )
    rot_x = np.array(
        [[1, 0, 0], [0, np.cos(rx), -np.sin(rx)], [0, np.sin(rx), np.cos(rx)]]
    )
    q = (np.atleast_2d(p) - 0.5) @ (rot_x @ rot_z).T
    return q[:, [0, 2]], q[:, 1]  # screen (x, y), depth


def structure_figure(height: int = 240) -> go.Figure:
    pos, pairs = silicon_cell()
    xy, depth = _project(pos)
    fig = go.Figure()
    corners = np.array(list(np.ndindex(2, 2, 2)), float)
    edges = [
        (i, j)
        for i in range(8)
        for j in range(i + 1, 8)
        if np.abs(corners[i] - corners[j]).sum() == 1
    ]
    cxy, _ = _project(corners)
    ex, ey = [], []
    for i, j in edges:
        ex += [cxy[i, 0], cxy[j, 0], None]
        ey += [cxy[i, 1], cxy[j, 1], None]
    fig.add_trace(
        go.Scatter(
            x=ex,
            y=ey,
            mode="lines",
            line={"color": MUTED, "width": 1, "dash": "dot"},
            hoverinfo="skip",
        )
    )
    bx, by = [], []
    for i, j in pairs:
        bx += [xy[i, 0], xy[j, 0], None]
        by += [xy[i, 1], xy[j, 1], None]
    fig.add_trace(
        go.Scatter(
            x=bx,
            y=by,
            mode="lines",
            line={"color": SAGE, "width": 2.5},
            hoverinfo="skip",
        )
    )
    order = np.argsort(depth)[::-1]  # far atoms first
    near = (depth.max() - depth[order]) / (np.ptp(depth) or 1)
    fig.add_trace(
        go.Scatter(
            x=xy[order, 0],
            y=xy[order, 1],
            mode="markers",
            hoverinfo="skip",
            marker={
                "size": 9 + 5 * near,
                "color": ACCENT,
                "line": {"color": "rgba(255,255,255,.7)", "width": 1},
            },
        )
    )
    fig.update_layout(
        template=TEMPLATE,
        height=height,
        showlegend=False,
        margin={"l": 0, "r": 0, "t": 0, "b": 0},
        xaxis={"visible": False},
        yaxis={"visible": False, "scaleanchor": "x"},
    )
    return fig


# --- plots ----------------------------------------------------------------------------


def _band_lines(
    fig: go.Figure, dist, values, colors, width=1.6, names=None, unit="eV"
) -> None:
    for n in range(values.shape[1]):
        color, name = colors(n), names(n) if names else None
        fig.add_trace(
            go.Scatter(
                x=dist,
                y=values[:, n],
                mode="lines",
                line={"color": color, "width": width},
                name=name,
                legendgroup=name,
                showlegend=False,
                hovertemplate=f"%{{y:.2f}} {unit}<extra></extra>",
            )
        )


def _k_axes(
    fig: go.Figure,
    ticks,
    labels,
    ytitle: str | None,
    yrange,
    height: int,
    *,
    compact=False,
) -> go.Figure:
    fig.update_layout(
        template=TEMPLATE,
        height=height,
        showlegend=False,
        hovermode="x unified" if not compact else False,
        margin={"l": 8 if compact else 44, "r": 8, "t": 8, "b": 8 if compact else 30},
    )
    fig.update_xaxes(
        tickvals=ticks,
        ticktext=labels,
        range=[ticks[0], ticks[-1]],
        showgrid=not compact,
        gridcolor=GRID,
        zeroline=False,
        visible=not compact,
        showspikes=False,
    )
    fig.update_yaxes(
        title=ytitle,
        range=yrange,
        zeroline=False,
        gridcolor=GRID,
        visible=not compact,
        title_font={"size": 11},
    )
    return fig


def band_figure(height: int = 250, *, compact: bool = False) -> go.Figure:
    labels = ("Γ", "X", "W", "K", "Γ")
    dist, e, ticks = silicon_bands(labels)
    fig = go.Figure()
    keep = slice(0, 8)  # valence bands and the lowest conduction bands
    _band_lines(
        fig,
        dist,
        e[:, keep],
        lambda n: GREEN if n < 4 else ACCENT,
        width=1.3 if compact else 1.6,
        names=lambda n: "Valence bands" if n < 4 else "Conduction bands",
    )
    if not compact:
        fig.add_hline(y=0, line={"color": MUTED, "width": 1, "dash": "dot"})
    return _k_axes(
        fig,
        ticks,
        list(labels),
        "E − E<sub>VBM</sub> (eV)",
        [-5, 5] if not compact else [-3.5, 3.5],
        height,
        compact=compact,
    )


def phonon_figure(height: int = 300, *, compact: bool = False) -> go.Figure:
    labels = ("Γ", "X", "W", "K", "Γ", "L")
    dist, f, ticks = silicon_phonons(labels)
    fig = go.Figure()
    _band_lines(
        fig,
        dist,
        f,
        lambda n: GREEN if n < 3 else ACCENT,
        width=1.3 if compact else 1.6,
        names=lambda n: "Acoustic modes" if n < 3 else "Optical modes",
        unit="THz",
    )
    return _k_axes(
        fig, ticks, list(labels), "Frequency (THz)", [0, 17], height, compact=compact
    )


def graph(
    fig: go.Figure, *, interactive: bool = False, class_name: str = ""
) -> dcc.Graph:
    return dcc.Graph(
        figure=fig,
        config=INTERACTIVE if interactive else STATIC,
        className=class_name,
        style={"height": f"{fig.layout.height}px"},
    )
