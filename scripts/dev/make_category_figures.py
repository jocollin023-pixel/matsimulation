"""Draw the property-group figures of the submit page (frontend/assets/figures/categories/<group>.svg).

Each figure is a small illustration computed from a textbook model of the property, not from platform
results: a rock-salt unit cell, tight-binding bands with a gap, an antiferromagnetic spin lattice, a
Lorentz-oscillator dielectric function, the phonon branches of a diatomic chain, a stress-strain curve, the
Seebeck coefficient and conductivity of a two-band semiconductor, and a lattice with a vacancy, an interstitial
and a surface. Run with the backend environment (matplotlib):

    python scripts/dev/make_category_figures.py
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend" / "assets" / "figures" / "categories"
COLORS = {"structural": "#0a63d1", "electronic": "#7b3fe4", "magnetic": "#c2185b", "optical": "#e08600",
          "vibrational": "#00897b", "mechanical": "#5d6d7e", "transport": "#2e7d32", "defects": "#a0522d",
          "other": "#78909c"}
INK = "#33415c"
SIZE = (3.2, 1.8)                      # inches: 16:9 thumbnails


def _axes(blank: bool = False):
    fig, ax = plt.subplots(figsize=SIZE)
    fig.subplots_adjust(0.04, 0.06, 0.96, 0.94)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#b8c0cc")
    ax.set_xticks([])
    ax.set_yticks([])
    if blank:
        ax.axis("off")
    return fig, ax


def _ball(ax, x, y, r, color, z=3, edge=None):
    ax.add_patch(Circle((x, y), r, facecolor=color, edgecolor=edge or "white", linewidth=0.8, zorder=z))
    ax.add_patch(Circle((x - r * 0.3, y + r * 0.3), r * 0.35, facecolor="white", alpha=0.45, linewidth=0, zorder=z + 0.1))


def structural(c):
    """Rock-salt unit cell in oblique projection."""
    fig, ax = _axes(blank=True)
    ox, oy = 0.42, 0.26                                    # depth offset per unit of z

    def p(x, y, z):
        return 1.2 + x * 1.15 + z * ox, 0.15 + y * 1.0 + z * oy

    edges = [((0, 0, 0), (1, 0, 0)), ((0, 0, 0), (0, 1, 0)), ((0, 0, 0), (0, 0, 1)), ((1, 0, 0), (1, 1, 0)),
             ((1, 0, 0), (1, 0, 1)), ((0, 1, 0), (1, 1, 0)), ((0, 1, 0), (0, 1, 1)), ((0, 0, 1), (1, 0, 1)),
             ((0, 0, 1), (0, 1, 1)), ((1, 1, 0), (1, 1, 1)), ((1, 0, 1), (1, 1, 1)), ((0, 1, 1), (1, 1, 1))]
    for a, b in edges:
        (x1, y1), (x2, y2) = p(*a), p(*b)
        ax.plot([x1, x2], [y1, y2], color="#9aa5b5", lw=1, zorder=1)
    sites = [(x, y, z) for x in (0, .5, 1) for y in (0, .5, 1) for z in (0, .5, 1)]
    for x, y, z in sorted(sites, key=lambda s: -s[2]):
        anion = round(2 * (x + y + z)) % 2 == 0
        px, py = p(x, y, z)
        _ball(ax, px, py, 0.13 if anion else 0.085, c if anion else "#f2a541", z=3 + (1 - z))
    ax.set_xlim(0.6, 3.6)
    ax.set_ylim(0, 1.6)
    ax.set_aspect("equal")
    return fig


def electronic(c):
    """Tight-binding valence and conduction bands along a path, gap shaded."""
    fig, ax = _axes()
    k = np.linspace(-np.pi, np.pi, 200)
    for e0, w in ((-1.6, 0.9), (-2.4, 0.5), (-3.0, 0.35)):
        ax.plot(k, e0 + w * np.cos(k), color=INK, lw=1.6)
    for e0, w in ((1.4, -1.0), (2.6, -0.5), (3.2, 0.4)):
        ax.plot(k, e0 + w * np.cos(k + (0.0 if w < 0 else np.pi / 2)), color=c, lw=1.6)
    ax.axhspan(-0.7, 0.4, color=c, alpha=0.08, lw=0)
    ax.axhline(-0.15, color="#9aa5b5", lw=0.8, ls="--")
    for x in (-np.pi, 0, np.pi):
        ax.axvline(x, color="#d4d9e1", lw=0.8)
    ax.set_xlim(-np.pi, np.pi)
    ax.set_ylim(-3.6, 3.8)
    return fig


def magnetic(c):
    """Antiferromagnetic square lattice: moments alternate up and down."""
    fig, ax = _axes(blank=True)
    for i in range(5):
        for j in range(2):
            x, y = 0.55 + i * 1.05, 0.5 + j * 0.95
            up = (i + j) % 2 == 0
            _ball(ax, x, y, 0.2, c if up else "#5c6bc0")
            dy = 0.4 if up else -0.4
            ax.add_patch(FancyArrowPatch((x, y - dy), (x, y + dy), arrowstyle="-|>", mutation_scale=14, lw=2.2,
                                         color=INK, zorder=5))
    ax.set_xlim(0, 5.3)
    ax.set_ylim(0, 1.95)
    ax.set_aspect("equal")
    return fig


def optical(c):
    """Lorentz-oscillator dielectric function: ε₁ (dispersive) and ε₂ (absorption peaks)."""
    fig, ax = _axes()
    w = np.linspace(0.2, 10, 400)
    eps = 1 + sum(f * w0 ** 2 / (w0 ** 2 - w ** 2 - 1j * g * w) for f, w0, g in ((6, 3.4, 0.5), (3, 5.6, 0.8),
                                                                                  (1.5, 7.8, 1.0)))
    ax.fill_between(w, 0, eps.imag, color=c, alpha=0.18, lw=0)
    ax.plot(w, eps.imag, color=c, lw=1.8)
    ax.plot(w, eps.real, color=INK, lw=1.4)
    ax.axhline(0, color="#d4d9e1", lw=0.8)
    ax.set_xlim(0.2, 10)
    return fig


def vibrational(c):
    """Phonon dispersion of a diatomic chain (acoustic and optical branches) with the phonon DOS."""
    fig, ax = _axes()
    q = np.linspace(-np.pi, np.pi, 300)
    m1, m2, k = 1.0, 2.2, 1.0
    s = k * (1 / m1 + 1 / m2)
    root = np.sqrt(s ** 2 - 4 * k ** 2 * np.sin(q / 2) ** 2 / (m1 * m2))
    acoustic, optic = np.sqrt(s - root), np.sqrt(s + root)
    ax.plot(q, acoustic, color=INK, lw=1.8)
    ax.plot(q, optic, color=c, lw=1.8)
    freqs = np.concatenate([acoustic, optic])
    centers = np.linspace(0, freqs.max() * 1.05, 200)
    dos = np.exp(-((centers[:, None] - freqs[None, :]) / 0.03) ** 2).sum(axis=1)       # Gaussian-broadened
    dos = dos / dos.max() * 1.1
    ax.fill_betweenx(centers, np.pi + 0.15, np.pi + 0.15 + dos, color=c, alpha=0.25, lw=0)
    ax.axvline(np.pi, color="#d4d9e1", lw=0.8)
    ax.set_xlim(-np.pi, np.pi + 1.4)
    ax.set_ylim(0, freqs.max() * 1.08)
    return fig


def mechanical(c):
    """Stress-strain curve: linear elastic region (slope = Young's modulus), yield and hardening."""
    fig, ax = _axes()
    e = np.linspace(0, 1, 300)
    stress = np.where(e < 0.25, 3.2 * e, 0.8 + 0.55 * (1 - np.exp(-(e - 0.25) * 4)) - 0.15 * np.maximum(e - 0.85, 0) * 6)
    ax.plot(e, stress, color=INK, lw=1.8)
    ax.plot(e[e < 0.25], stress[e < 0.25], color=c, lw=3)
    ax.plot([0.06, 0.18, 0.18], [0.19, 0.19, 0.576], color=c, lw=1, ls="--")
    ax.set_xlim(0, 1.02)
    ax.set_ylim(0, 1.6)
    return fig


def transport(c):
    """Two-band semiconductor: Seebeck coefficient (changes sign across the gap) and conductivity vs μ."""
    fig, ax = _axes()
    mu = np.linspace(-1, 1, 300)
    sigma = np.exp((mu - 0.45) / 0.12) + np.exp(-(mu + 0.45) / 0.12)
    seebeck = np.tanh(-mu / 0.25) * (1 - 0.4 * mu ** 2)
    ax.plot(mu, seebeck, color=c, lw=1.8)
    ax.plot(mu, np.log10(sigma) / 4 - 0.2, color=INK, lw=1.4)
    ax.axhline(0, color="#d4d9e1", lw=0.8)
    ax.axvline(0, color="#d4d9e1", lw=0.8)
    ax.set_xlim(-1, 1)
    ax.set_ylim(-1.2, 1.2)
    return fig


def defects(c):
    """Crystal with a vacancy, an interstitial and a free surface on top."""
    fig, ax = _axes(blank=True)
    nx, ny, a = 9, 3, 0.55
    for i in range(nx):
        for j in range(ny):
            x, y = 0.35 + i * a, 0.3 + j * a
            if (i, j) == (2, 1):
                ax.add_patch(Circle((x, y), 0.15, facecolor="none", edgecolor=c, lw=1.4, ls=(0, (2, 2)), zorder=3))
                continue
            dx = 0.04 if (i, j) == (3, 1) else 0.0
            _ball(ax, x - dx, y, 0.15, "#8a96a8")
    _ball(ax, 0.35 + 5.5 * a, 0.3 + 0.5 * a, 0.1, c)            # interstitial
    _ball(ax, 0.35 + 6.5 * a, 0.3 + 2 * a + 0.42, 0.13, c)      # adatom in a hollow of the surface
    ax.set_xlim(0, 0.35 + nx * a)
    ax.set_ylim(0, 1.95)
    ax.set_aspect("equal")
    return fig


def other(c):
    fig, ax = _axes(blank=True)
    for i, r in enumerate((0.18, 0.24, 0.18)):
        _ball(ax, 1.2 + i * 0.8, 0.9, r, c)
    ax.set_xlim(0, 4.4)
    ax.set_ylim(0, 1.8)
    ax.set_aspect("equal")
    return fig


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    plt.rcParams["svg.fonttype"] = "none"
    for name, draw in (("structural", structural), ("electronic", electronic), ("magnetic", magnetic),
                       ("optical", optical), ("vibrational", vibrational), ("mechanical", mechanical),
                       ("transport", transport), ("defects", defects), ("other", other)):
        fig = draw(COLORS[name])
        fig.savefig(OUT / f"{name}.svg", transparent=True, metadata={"Date": None})
        plt.close(fig)
        print(OUT / f"{name}.svg")


if __name__ == "__main__":
    main()
