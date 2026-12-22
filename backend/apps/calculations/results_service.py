"""Result retrieval and normalization (webapp.md 4.4, 4.5, Phase 4).

Request-driven like status synchronization (webapp.md 2.3): when a client asks for
results, every completed stage that provides results is looked up, its job output is
loaded once from the jobflow jobstore, normalized (``backend.engines.workflow.results``)
and cached in ``app_results``. The cache key includes the job uuid and run index, so a
retried job is read again. Raw atomate2 documents stay in the jobstore; only bounded,
plot-ready data is stored here.
"""

from __future__ import annotations

import logging
from typing import Any

from backend.apps.calculations.submission_service import _gateway
from backend.common.db import collection
from backend.common.timeutils import utc_now
from backend.engines.workflow.adapters.registry import get_adapter
from backend.engines.workflow.results.normalize import (
    NORMALIZERS,
    NormalizationError,
    normalize,
)
from backend.integrations.mongodb.collections import CALCULATIONS, MATERIALS, RESULTS

logger = logging.getLogger(__name__)

RESULT_KINDS = tuple(NORMALIZERS)  # every kind the normalizers produce
# Preferred stage for the headline values (energy, band gap, final structure), most
# specific first.
SUMMARY_PRIORITY = ("static", "bands", "relax")


def _select_job(stage: dict, name_fragment: str | None) -> dict | None:
    """The completed job whose output holds the stage's results (latest run index
    wins)."""
    jobs = [j for j in stage.get("jobs") or [] if j.get("state") == "COMPLETED"]
    if name_fragment:
        jobs = [j for j in jobs if name_fragment in (j.get("name") or "").lower()]
    else:
        own = [j for j in jobs if (j.get("name") or "") == stage["key"]]
        jobs = own or jobs
    return (
        max(jobs, key=lambda j: (j.get("index") or 0, str(j.get("end_time") or "")))
        if jobs
        else None
    )


def collect(doc: dict) -> list[str]:
    """Normalize and cache results of newly completed stages. Returns problems (never
    raises)."""
    adapter = get_adapter((doc.get("workflow") or {}).get("implementation"))
    if adapter is None or not hasattr(adapter, "result_sources"):
        return []
    sources = adapter.result_sources()
    col = collection(RESULTS)
    problems: list[str] = []
    cached = {
        (r["stage"], r["kind"]): r
        for r in col.find(
            {"calculation_id": doc["calculation_id"]},
            {"_id": 0, "stage": 1, "kind": 1, "source": 1},
        )
    }
    gateway = None
    for stage in doc.get("stages") or []:
        if stage.get("state") != "completed" or stage["key"] not in sources:
            continue
        kinds, fragment = sources[stage["key"]]
        job = _select_job(stage, fragment)
        if job is None:
            continue
        source = {"uuid": job["uuid"], "index": job.get("index") or 1}
        if all(
            (cached.get((stage["key"], k)) or {}).get("source") == source for k in kinds
        ):
            continue
        try:
            gateway = gateway or _gateway()
            output = gateway.job_output(source["uuid"], source["index"])
        # jobstore unreachable: try again on the next request
        except Exception as exc:  # noqa: BLE001
            logger.warning("Loading output of %s failed", source, exc_info=True)
            problems.append(
                f"{stage['label']}: the job output could not be loaded"
                f" ({type(exc).__name__})."
            )
            continue
        for kind in kinds:
            entry: dict[str, Any] = {
                "calculation_id": doc["calculation_id"],
                "stage": stage["key"],
                "stage_label": stage["label"],
                "kind": kind,
                "source": source,
                "created_at": utc_now(),
            }
            try:
                data = normalize(kind, output)
                if data is None:
                    continue
                entry["data"], entry["error"] = data, None
            except NormalizationError as exc:
                entry["data"], entry["error"] = None, str(exc)
            # a malformed output must not break the page
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "Normalizing %s/%s of %s failed",
                    stage["key"],
                    kind,
                    doc["calculation_id"],
                )
                entry["data"], entry["error"] = (
                    None,
                    f"Post-processing failed ({type(exc).__name__}).",
                )
            col.replace_one(
                {
                    "calculation_id": doc["calculation_id"],
                    "stage": stage["key"],
                    "kind": kind,
                },
                entry,
                upsert=True,
            )
    return problems


def results_for(calculation_id: str, kind: str | None = None) -> list[dict]:
    query: dict = {"calculation_id": calculation_id}
    if kind:
        query["kind"] = kind
    return list(
        collection(RESULTS)
        .find(query, {"_id": 0, "calculation_id": 0})
        .sort("stage", 1)
    )


def _public(entry: dict) -> dict:
    return {
        "stage": entry["stage"],
        "stage_label": entry.get("stage_label"),
        "data": entry.get("data"),
        "error": entry.get("error"),
    }


def _strip_private(summary: dict | None) -> dict | None:
    if not summary:
        return summary
    return {k: v for k, v in summary.items() if k != "dir_name"}


def overview(doc: dict) -> dict:
    """Headline results (webapp.md 4.4 Results) plus what can be plotted."""
    problems = collect(doc)
    entries = results_for(doc["calculation_id"])
    summaries = {
        e["stage"]: e["data"]
        for e in entries
        if e["kind"] == "summary" and e.get("data")
    }
    headline_stage = next((s for s in SUMMARY_PRIORITY if s in summaries), None)
    headline = _strip_private(summaries.get(headline_stage)) if headline_stage else None
    band_gap = None
    for e in entries:
        if e["kind"] == "band_structure" and e.get("data"):
            band_gap = e["data"].get("band_gap")
    if band_gap is None and headline and headline.get("bandgap_ev") is not None:
        band_gap = {
            "energy_ev": headline["bandgap_ev"],
            "direct": headline.get("is_gap_direct"),
            "transition": None,
        }
    available = sorted({e["kind"] for e in entries if e.get("data")} - {"summary"})
    _store_result_summary(doc, headline, band_gap, available)
    return {
        "status": doc.get("status"),
        "headline_stage": headline_stage,
        "energy_ev": headline.get("energy_ev") if headline else None,
        "energy_per_atom_ev": headline.get("energy_per_atom_ev") if headline else None,
        "band_gap": band_gap,
        "is_metal": headline.get("is_metal") if headline else None,
        "efermi_ev": headline.get("efermi_ev") if headline else None,
        "max_force_ev_per_angstrom": (
            headline.get("max_force_ev_per_angstrom") if headline else None
        ),
        "stages": {stage: _strip_private(data) for stage, data in summaries.items()},
        "lattice": {
            "initial": (
                (doc.get("material") or {}).get("lattice") or _initial_lattice(doc)
            ),
            "final": headline.get("lattice") if headline else None,
        },
        "available": available,
        "errors": (
            [
                {"stage": e["stage"], "kind": e["kind"], "message": e["error"]}
                for e in entries
                if e.get("error")
            ]
            + [{"stage": None, "kind": None, "message": p} for p in problems]
        ),
    }


def result_summary(
    headline: dict | None, band_gap: dict | None, available: list[str]
) -> dict:
    """Scalar headline values kept on the calculation record for search and CSV
    export."""
    headline = headline or {}
    return {
        "energy_ev": headline.get("energy_ev"),
        "energy_per_atom_ev": headline.get("energy_per_atom_ev"),
        "band_gap_ev": (band_gap or {}).get("energy_ev"),
        "is_metal": headline.get("is_metal"),
        "efermi_ev": headline.get("efermi_ev"),
        "max_force_ev_per_angstrom": headline.get("max_force_ev_per_angstrom"),
        "available": available,
    }


def _store_result_summary(doc: dict, headline, band_gap, available) -> None:
    summary = result_summary(headline, band_gap, available)
    if headline is None and not available:
        return
    if doc.get("result_summary") != summary:
        collection(CALCULATIONS).update_one(
            {"calculation_id": doc["calculation_id"]},
            {"$set": {"result_summary": summary}},
        )
        doc["result_summary"] = summary


def kind_results(doc: dict, kind: str) -> list[dict]:
    collect(doc)
    items = [_public(e) for e in results_for(doc["calculation_id"], kind)]
    if kind == "summary":
        items = [{**i, "data": _strip_private(i["data"])} for i in items]
    return items


def _material_doc(doc: dict) -> dict | None:
    material_id = (doc.get("material") or {}).get("material_id")
    if not material_id:
        return None
    return collection(MATERIALS).find_one(
        {"material_id": material_id, "owner_id": doc.get("owner_id")}, {"_id": 0}
    )


def _initial_lattice(doc: dict) -> dict | None:
    from backend.engines.workflow.results.normalize import lattice_summary

    material = _material_doc(doc)
    if not material or not material.get("structure"):
        return None
    try:
        return lattice_summary(material["structure"])
    except Exception:  # noqa: BLE001
        return None


def structures(doc: dict) -> dict:
    """Initial (uploaded) and calculated structures, as pymatgen dicts (webapp.md 8:
    structures/)."""
    collect(doc)
    material = _material_doc(doc)
    by_stage = {
        e["stage"]: e["data"]["structure"]
        for e in results_for(doc["calculation_id"], "summary")
        if e.get("data") and e["data"].get("structure")
    }
    final_stage = next((s for s in ("relax", "static", "bands") if s in by_stage), None)
    return {
        "initial": material.get("structure") if material else None,
        "stages": by_stage,
        "final_stage": "relax" if "relax" in by_stage else final_stage,
        "final": (
            by_stage.get("relax")
            or (by_stage.get(final_stage) if final_stage else None)
        ),
    }
