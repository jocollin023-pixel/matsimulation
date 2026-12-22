"""Molecular-dynamics analysis: averages and drift, g(r), coordination, mean-square
displacement and diffusion coefficients.
"""

from __future__ import annotations

import numpy as np

MAX_SERIES_POINTS = 2000


RDF_FRAMES = 100


RDF_BIN = 0.05


RDF_MAX = 8.0


MSD_LAGS = 200


A2_PER_FS_TO_CM2_PER_S = 0.1


AMU_G = 1.66053906660e-24


def _series(values, n: int, digits: int) -> list:
    idx = np.unique(
        np.linspace(0, len(values) - 1, min(len(values), n)).round().astype(int)
    )
    return [round(float(values[i]), digits) for i in idx]


def unwrap(positions: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """Continuous trajectories: frame-to-frame jumps across the cell removed (minimum
    image)."""
    out = np.empty_like(positions)
    out[0] = positions[0]
    for t in range(1, len(positions)):
        inv = np.linalg.inv(cells[t])
        step = (positions[t] - positions[t - 1]) @ inv
        step -= np.round(step)
        out[t] = out[t - 1] + step @ cells[t]
    return out


def msd(positions: np.ndarray, symbols: list[str], dt_fs: float) -> dict:
    """{element: (lags fs, MSD Å²)} averaged over time origins and atoms of that
    element."""
    n_frames = len(positions)
    max_lag = max(1, n_frames // 2)
    lags = np.unique(
        np.linspace(1, max_lag, min(max_lag, MSD_LAGS)).round().astype(int)
    )
    out = {}
    for element in sorted(set(symbols)):
        idx = [i for i, s in enumerate(symbols) if s == element]
        p = positions[:, idx, :]
        values = [float(((p[lag:] - p[:-lag]) ** 2).sum(axis=2).mean()) for lag in lags]
        out[element] = (lags * dt_fs, np.asarray(values))
    return out


def diffusion(
    t_fs: np.ndarray, values: np.ndarray
) -> tuple[float | None, float | None]:
    """(D in cm²/s, R² of the fit) from the linear part (20-80 % of the lag window)
    of MSD = 6Dt + c."""
    if len(t_fs) < 5:
        return None, None
    lo, hi = int(0.2 * len(t_fs)), max(int(0.8 * len(t_fs)), int(0.2 * len(t_fs)) + 3)
    x, y = t_fs[lo:hi], values[lo:hi]
    slope, intercept = np.polyfit(x, y, 1)
    fit = slope * x + intercept
    r2 = 1.0 - float(((y - fit) ** 2).sum()) / max(
        float(((y - y.mean()) ** 2).sum()), 1e-30
    )
    return float(slope / 6.0 * A2_PER_FS_TO_CM2_PER_S), r2


def rdf(positions: np.ndarray, cells: np.ndarray, symbols: list[str]) -> dict:
    """g(r) of every element pair and of all atoms, averaged over up to RDF_FRAMES
    frames (minimum image)."""
    from ase.geometry import get_distances

    r_max = min(RDF_MAX, 0.5 * min(widths(cells[0])))
    edges = np.arange(0.0, r_max + RDF_BIN / 2, RDF_BIN)
    centers = (edges[:-1] + edges[1:]) / 2
    shell = 4.0 / 3.0 * np.pi * (edges[1:] ** 3 - edges[:-1] ** 3)
    elements = sorted(set(symbols))
    pairs = [(a, b) for i, a in enumerate(elements) for b in elements[i:]]
    frames = np.unique(
        np.linspace(0, len(positions) - 1, min(len(positions), RDF_FRAMES))
        .round()
        .astype(int)
    )
    hist = {pair: np.zeros(len(centers)) for pair in [*pairs, ("all", "all")]}
    volume = 0.0
    sym = np.asarray(symbols)
    for t in frames:
        _, dist = get_distances(positions[t], cell=cells[t], pbc=True)
        volume += abs(np.linalg.det(cells[t]))
        for a, b in [*pairs, ("all", "all")]:
            rows = np.ones(len(sym), bool) if a == "all" else sym == a
            cols = np.ones(len(sym), bool) if b == "all" else sym == b
            d = dist[np.ix_(rows, cols)]
            d = d[d > 1e-8]
            hist[a, b] += np.histogram(d, bins=edges)[0]
    volume /= len(frames)
    out = {"r_a": [round(float(r), 3) for r in centers], "pairs": []}
    for a, b in [*pairs, ("all", "all")]:
        n_a = len(sym) if a == "all" else int((sym == a).sum())
        n_b = len(sym) if b == "all" else int((sym == b).sum())
        n_pairs = n_a * (n_b - (1 if a == b else 0))
        if n_pairs == 0:
            continue
        g = hist[a, b] / len(frames) / (n_pairs / volume * shell)
        out["pairs"].append(
            {
                "pair": "all" if a == "all" else f"{a}-{b}",
                "g": [round(float(v), 4) for v in g],
                **first_shell(centers, g, n_b / volume),
            }
        )
    return out


def widths(matrix) -> list[float]:
    """Perpendicular widths of a cell (Å)."""
    m = np.asarray(matrix, dtype=float)
    v = abs(np.linalg.det(m))
    return [
        v / np.linalg.norm(np.cross(m[(i + 1) % 3], m[(i + 2) % 3])) for i in range(3)
    ]


def first_shell(r: np.ndarray, g: np.ndarray, density: float) -> dict:
    """First-peak position and coordination number (∫ 4πρ g r² dr up to the following
    minimum)."""
    if not np.any(g > 0):
        return {"first_peak_a": None, "first_minimum_a": None, "coordination": None}
    peak = int(np.argmax(g))
    after = g[peak:]
    minimum = peak + int(np.argmin(after))
    for i in range(peak + 1, len(g) - 1):
        if g[i] <= g[i - 1] and g[i] <= g[i + 1] and g[i] < 0.7 * g[peak]:
            minimum = i
            break
    dr = r[1] - r[0] if len(r) > 1 else RDF_BIN
    coordination = float(
        np.sum(4 * np.pi * density * g[: minimum + 1] * r[: minimum + 1] ** 2) * dr
    )
    return {
        "first_peak_a": round(float(r[peak]), 3),
        "first_minimum_a": round(float(r[minimum]), 3),
        "coordination": round(coordination, 2),
    }


def md_document(
    symbols: list[str],
    positions: np.ndarray,
    cells: np.ndarray,
    energies: dict,
    dt_fs: float,
    settings: dict,
) -> dict:
    """Analysis of an MD trajectory (positions Å per frame, one cell per frame,
    energies of ``read_energies``)."""
    from pymatgen.core import Composition

    n_frames, n_atoms = positions.shape[:2]
    start = int(round(float(settings["md_equilibration"]) * n_frames))
    start = min(start, max(0, n_frames - 10))
    prod_pos, prod_cells = positions[start:], cells[start:]
    time_ps = np.asarray(energies["time_fs"]) / 1000.0
    e_start = int(round(float(settings["md_equilibration"]) * len(time_ps)))
    prod = slice(e_start, None)
    temps = np.asarray(energies["temperature_k"])
    potential, conserved = np.asarray(energies["potential_ev"]), np.asarray(
        energies["conserved_ev"]
    )
    drift = None
    if len(time_ps[prod]) > 2:
        # meV/atom/ps
        drift = (
            float(np.polyfit(time_ps[prod], conserved[prod], 1)[0]) / n_atoms * 1000.0
        )
    volumes = np.abs(np.linalg.det(cells))
    mass_g = Composition(" ".join(symbols)).weight * AMU_G
    unwrapped = unwrap(prod_pos, prod_cells)
    diffusion_rows = []
    msd_out = {}
    for element, (t_fs, values) in msd(unwrapped, symbols, dt_fs).items():
        d, r2 = diffusion(t_fs, values)
        diffusion_rows.append(
            {
                "element": element,
                "count": symbols.count(element),
                "diffusion_cm2_per_s": None if d is None else float(f"{d:.4e}"),
                "fit_r2": None if r2 is None else round(r2, 4),
                "msd_final_a2": round(float(values[-1]), 4),
            }
        )
        msd_out[element] = {
            "time_ps": [round(float(t) / 1000.0, 5) for t in t_fs],
            "msd_a2": [round(float(v), 5) for v in values],
        }
    n = len(time_ps)
    ensemble = str(settings["md_ensemble"]).upper()
    return {
        "ensemble": ensemble,
        "target_temperature_k": float(settings["md_temperature"]),
        "target_pressure_gpa": (
            float(settings["md_pressure"]) if ensemble == "NPT_I" else None
        ),
        "timestep_fs": dt_fs,
        "n_steps": int(energies["step"][-1]) if n else 0,
        "n_atoms": n_atoms,
        "simulated_time_ps": round(float(time_ps[-1]) if n else 0.0, 4),
        "equilibration_ps": round(float(time_ps[e_start]) if n > e_start else 0.0, 4),
        "time_ps": _series(time_ps, MAX_SERIES_POINTS, 5),
        "temperature_k": _series(temps, MAX_SERIES_POINTS, 2),
        "potential_energy_ev": _series(potential, MAX_SERIES_POINTS, 5),
        "conserved_energy_ev": _series(conserved, MAX_SERIES_POINTS, 5),
        "kinetic_energy_ev": _series(
            np.asarray(energies["kinetic_ev"]), MAX_SERIES_POINTS, 5
        ),
        "volume_a3": _series(volumes, MAX_SERIES_POINTS, 3),
        "volume_time_ps": _series(
            np.arange(n_frames) * dt_fs / 1000.0, MAX_SERIES_POINTS, 5
        ),
        "averages": {
            "temperature_k": round(float(temps[prod].mean()), 2),
            "temperature_std_k": round(float(temps[prod].std()), 2),
            "potential_energy_ev": round(float(potential[prod].mean()), 5),
            "potential_energy_std_ev": round(float(potential[prod].std()), 5),
            "volume_a3": round(float(volumes[start:].mean()), 4),
            "density_g_cm3": round(mass_g / (float(volumes[start:].mean()) * 1e-24), 4),
            "conserved_drift_mev_per_atom_ps": (
                None if drift is None else round(drift, 4)
            ),
        },
        "rdf": rdf(prod_pos, prod_cells, symbols),
        "msd": msd_out,
        "diffusion": diffusion_rows,
        "method": (
            f"Born-Oppenheimer MD (CP2K, {ensemble}, CSVR thermostat) in a Γ-point"
            f" supercell; the first {float(settings['md_equilibration']):.0%} of the"
            " run is discarded as equilibration. Diffusion coefficients from the"
            " Einstein relation (linear fit of the mean-square displacement)."
        ),
    }
