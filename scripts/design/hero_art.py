"""Draw the landing page's hero artwork (frontend/assets/hero-wave.svg): a blue-to-cyan field with a wireframe
wave surface, a network of atoms and bonds, soft discs and plus-sign grids. Deterministic (fixed seed), so
re-running it gives the same file.

    python scripts/design/hero_art.py
"""

from __future__ import annotations

import math
import random
from pathlib import Path

W, H = 1920, 760
OUT = Path(__file__).resolve().parents[2] / "frontend" / "assets" / "hero-wave.svg"


def surface(u: float, v: float) -> float:
    """Height of the wave surface at (u, v) in [0, 1]^2."""
    return (0.55 * math.sin(6.0 * u + 1.2 * v + 0.6) + 0.35 * math.sin(11.0 * u - 2.5 * v + 1.7)
            + 0.22 * math.sin(17.0 * u + 4.0 * v) + 0.30 * math.cos(3.0 * u + 5.0 * v)
            + 0.18 * math.sin(29.0 * u + 9.0 * v + 0.3) * math.sin(3.0 * v + 1.0)
            + 0.10 * math.sin(41.0 * u - 13.0 * v))


def project(u: float, v: float) -> tuple[float, float]:
    """A tilted, foreshortened view of the surface: a ribbon across the banner, thicker in the middle."""
    x = -80 + u * (W + 160) + (v - 0.5) * 140
    belly = 0.55 + 0.45 * math.sin(math.pi * u * 0.95 + 0.25)          # the ribbon swells and narrows
    y = 345 + (v - 0.5) * 360 * belly - surface(u, v) * 95 * (0.55 + 0.6 * belly) + 55 * math.sin(2.2 * u + 0.4)
    return x, y


def mesh() -> list[str]:
    nu, nv = 190, 34
    pts = [[project(i / (nu - 1), j / (nv - 1)) for i in range(nu)] for j in range(nv)]
    out = []
    for j in range(nv):                                                    # lines along the ribbon
        d = " ".join(f"{x:.0f},{y:.0f}" for x, y in pts[j])
        out.append(f'<polyline points="{d}"/>')
    for i in range(0, nu, 2):                                              # lines across it
        d = " ".join(f"{pts[j][i][0]:.0f},{pts[j][i][1]:.0f}" for j in range(nv))
        out.append(f'<polyline points="{d}"/>')
    return out


def network(rng: random.Random, n: int, box: tuple[int, int, int, int]) -> tuple[list[str], list[str]]:
    x0, y0, x1, y1 = box
    nodes = [(rng.uniform(x0, x1), rng.uniform(y0, y1)) for _ in range(n)]
    lines, dots = [], []
    for i, (x, y) in enumerate(nodes):
        near = sorted(range(n), key=lambda k: (nodes[k][0] - x) ** 2 + (nodes[k][1] - y) ** 2)[1:4]
        for k in near:
            if k > i:
                lines.append(f'<line x1="{x:.0f}" y1="{y:.0f}" x2="{nodes[k][0]:.0f}" y2="{nodes[k][1]:.0f}"/>')
        r = rng.choice((2.2, 2.6, 3.2, 4.5, 6.5)) if rng.random() < .85 else rng.uniform(8, 11)
        dots.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}"/>')
    return lines, dots


def plus_grid(x: int, y: int, cols: int, rows: int, step: int, size: int) -> str:
    h = size / 2
    return "".join(f'<path d="M{x + c * step - h} {y + r * step}h{size}M{x + c * step} {y + r * step - h}v{size}"/>'
                   for r in range(rows) for c in range(cols))


def main() -> None:
    rng = random.Random(7)
    lines = "".join(mesh())
    l1, d1 = network(rng, 26, (180, 20, 860, 300))
    l2, d2 = network(rng, 30, (1150, 300, 1920, 640))
    discs = [(1015, 120, 42, .85), (1420, 195, 64, .80), (630, 470, 68, .85), (410, 455, 14, .9), (208, 75, 10, .9),
             (685, 385, 18, .8), (1880, 465, 34, .55), (640, 735, 52, .55), (1660, 540, 13, .6), (1205, 315, 10, .6)]
    rings = [(1765, 545, 68), (1560, 210, 22)]
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMid slice">
<defs>
  <linearGradient id="bg" x1="0" y1="1" x2="1" y2="0">
    <stop offset="0" stop-color="#0a2f8f"/><stop offset=".45" stop-color="#0757b8"/>
    <stop offset=".8" stop-color="#0393d3"/><stop offset="1" stop-color="#05b6e3"/>
  </linearGradient>
  <linearGradient id="fade" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity=".55"/>
    <stop offset=".3" stop-color="#fff"/><stop offset=".75" stop-color="#fff"/>
    <stop offset="1" stop-color="#fff" stop-opacity=".5"/></linearGradient>
  <mask id="m"><rect width="{W}" height="{H}" fill="url(#fade)"/></mask>
  <filter id="soft" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.5"/></filter>
</defs>
<rect width="{W}" height="{H}" fill="url(#bg)"/>
<g fill="none" stroke="#3fd0ff" stroke-opacity=".22" stroke-width="2.4" mask="url(#m)" filter="url(#soft)">{lines}</g>
<g fill="none" stroke="#8ae6ff" stroke-opacity=".42" stroke-width=".6" mask="url(#m)">{lines}</g>
<g stroke="#7fdcff" stroke-opacity=".38" stroke-width=".9">{"".join(l1 + l2)}</g>
<g fill="#4fd0ff" fill-opacity=".75">{"".join(d1 + d2)}</g>
<g fill="#19bde8">{"".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill-opacity="{o}"/>' for x, y, r, o in discs)}</g>
<g fill="none" stroke="#5fd3ff" stroke-opacity=".4" stroke-width="1.3">{"".join(
        f'<circle cx="{x}" cy="{y}" r="{r}"/>' for x, y, r in rings)}</g>
<g stroke="#6fd8ff" stroke-opacity=".55" stroke-width="2" stroke-linecap="round">
  {plus_grid(1232, 20, 3, 4, 33, 14)}{plus_grid(1645, 270, 4, 3, 56, 22)}{plus_grid(110, 444, 3, 4, 17, 8)}
  {plus_grid(1172, 582, 3, 4, 22, 10)}
</g>
</svg>
'''
    OUT.write_text(svg, encoding="utf-8")
    print(f"{OUT} ({len(svg) // 1024} KB)")


if __name__ == "__main__":
    main()
