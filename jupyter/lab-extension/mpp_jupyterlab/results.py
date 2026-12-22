"""Copy a calculation's results from the platform into a project
(``results/<calculation>/``).

The same files as the old Python Lab's "connect result"
(backend/apps/pylab/notebook_service._export_results): ``summary.json``, ``dos.csv`` and
``bands.csv``, built from the platform's results endpoints. Calculation jobs run under
the platform's service account, so users receive copies, never the job directories
themselves.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

CALC_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _csv(header: list[str], rows) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


def bundle(
    calculation_id: str, overview: dict, dos_items: list[dict], band_items: list[dict]
) -> dict[str, str]:
    """File name -> text for the results of one calculation (pure; unit-tested)."""
    files = {
        "summary.json": json.dumps(
            {
                "calculation_id": calculation_id,
                **{
                    k: overview.get(k)
                    for k in (
                        "status",
                        "energy_ev",
                        "energy_per_atom_ev",
                        "band_gap",
                        "is_metal",
                        "efermi_ev",
                        "lattice",
                        "available",
                    )
                },
            },
            indent=2,
            default=str,
        )
    }
    dos = next((i.get("data") for i in dos_items if i.get("data")), None)
    if dos:
        total = dos.get("total") or {}
        down = total.get("down")
        header = ["energy_ev", "dos"] + (["dos_down"] if down else [])
        rows = [
            [e, up] + ([down[i]] if down else [])
            for i, (e, up) in enumerate(
                zip(dos.get("energies_ev") or [], total.get("up") or [])
            )
        ]
        files["dos.csv"] = _csv(header, rows)
    bands = next((i.get("data") for i in band_items if i.get("data")), None)
    if bands:
        rows = []
        for s, seg in enumerate(bands.get("segments") or []):
            for spin, band_list in (seg.get("energies") or {}).items():
                for b, energies in enumerate(band_list):
                    rows.extend(
                        [s, d, b, spin, e]
                        for d, e in zip(seg.get("distances") or [], energies)
                    )
        files["bands.csv"] = _csv(
            ["segment", "distance", "band", "spin", "energy_ev"], rows
        )
    return files


def write_bundle(
    project: Path, calculation_id: str, files: dict[str, str]
) -> list[str]:
    if not CALC_ID.match(calculation_id):
        raise ValueError("Invalid calculation id.")
    target = project / "results" / calculation_id
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in files.items():
        if "/" in name or "\\" in name or name.startswith("."):
            raise ValueError("Invalid file name.")
        (target / name).write_text(text, encoding="utf-8")
        written.append(f"results/{calculation_id}/{name}")
    return written
