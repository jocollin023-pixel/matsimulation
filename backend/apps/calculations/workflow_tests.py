"""Real workflow tests: submit the easiest calculation of each program through the
platform, wait for it on the real cluster, and save what it produced.

Each test goes the same way as a user's calculation (validation, plan, estimate,
submission to jobflow-remote, Slurm, status sync, results), so a passing test shows that
the whole chain works for that program and property. Properties that are still
``testing`` in the catalog run as test calculations, which only administrators may
submit.

For every test this module writes, under ``<out>/<program>/<properties>-<calculation
id>/``:

- ``calculation.json``: the API record, with the plan and the estimate
- ``results/``: the analyzed results, as the Results page receives them
- ``resource_usage.json``: the measured usage records (elapsed time, CPU time, peak
  memory, cores)
- ``jobs/<stage>/``: generated inputs and program outputs. Text files up to 2 MB are
  copied; binary files (wavefunctions, densities, NetCDF) are only listed in
  ``files.txt``
- ``README.md``: a summary

and ``<out>/REPORT.md`` lists every test of the run. Entry points: ``manage.py
run_workflow_tests`` (submit, wait, save) and ``scripts/dev/save_workflow_test.py``
(save a calculation that already finished).
"""

from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_TEXT_BYTES = 2_000_000
# the serialized job: large, and holds nothing a reader needs
SKIP_FILES = {"jfremote_in.json"}
DEFAULT_PROPERTIES = ("static",)  # the easiest task of every program
DEFAULT_PROGRAMS = ("qe", "abinit", "cp2k")

# Two-atom primitive silicon: the smallest periodic test that exercises k-points,
# pseudopotentials and SCF.
SILICON_CIF = """data_Si
_symmetry_space_group_name_H-M   'P 1'
_cell_length_a   3.86697
_cell_length_b   3.86697
_cell_length_c   3.86697
_cell_angle_alpha   60.0
_cell_angle_beta    60.0
_cell_angle_gamma   60.0
_symmetry_Int_Tables_number   1
loop_
 _symmetry_equiv_pos_as_xyz
  'x, y, z'
loop_
 _atom_site_type_symbol
 _atom_site_label
 _atom_site_fract_x
 _atom_site_fract_y
 _atom_site_fract_z
  Si  Si0  0.00  0.00  0.00
  Si  Si1  0.25  0.25  0.25
"""


@dataclass
class WorkflowCase:
    program_id: str
    properties: list[str]
    calculation_id: str | None = None
    status: str = "not submitted"
    note: str = ""
    saved_to: Path | None = None
    seconds: float = 0.0
    usage: list[dict] = field(default_factory=list)


# --- material -------------------------------------------------------------------------


def ensure_test_material(user, structure_file: Path | None = None) -> dict:
    """The user's test material (reused when the same structure was imported before)."""
    from backend.apps.materials.repository import MaterialRepository
    from backend.engines.workflow.structures import parse_structure

    filename, content = (
        (structure_file.name, structure_file.read_text())
        if structure_file
        else ("Si_primitive.cif", SILICON_CIF)
    )
    parsed = parse_structure(filename, content)
    repo = MaterialRepository()
    found = repo.find_duplicate(user.id, parsed.content_hash)
    if found:
        return found
    return repo.create(
        user.id,
        parsed,
        name=f"Workflow test: {parsed.summary['formula']}",
        filename=filename,
    )


# --- submission and waiting -----------------------------------------------------------


def submit(
    user,
    material_id: str,
    program_id: str,
    properties: list[str],
    *,
    profile: str = "quick",
    method: str | None = None,
) -> WorkflowCase:
    from backend.apps.calculations import submission_service
    from backend.apps.modeling_programs.service import CatalogService

    case = WorkflowCase(program_id, list(properties))
    catalog = CatalogService.for_user(user)
    try:
        methods = [
            m["method_id"] for m in catalog.list_methods(program_id, list(properties))
        ]
    # an unknown or disabled program is a test result, not a crash
    except Exception as exc:  # noqa: BLE001
        case.status, case.note = "skipped", f"program not available: {exc}"
        return case
    method = method or (
        "pbe" if "pbe" in methods else (methods[0] if methods else None)
    )
    if method is None:
        case.status, case.note = "skipped", "no method supports these properties"
        return case
    data = {
        "material_id": material_id,
        "program_id": program_id,
        "properties": list(properties),
        "method_id": method,
        "profile_id": profile,
        "parameters": {},
    }
    plan = submission_service.plan_request(user.id, data)
    if not plan["valid"]:
        case.status = "invalid"
        case.note = "; ".join(f"{e['field']}: {e['message']}" for e in plan["errors"])
        return case
    if not plan["submission_allowed"]:
        case.status, case.note = (
            "skipped",
            "submission not allowed (property not validated; use an admin user)",
        )
        return case
    doc, _ = submission_service.submit(user, data, f"wftest-{uuid.uuid4().hex[:16]}")
    case.calculation_id, case.status = doc["calculation_id"], doc["status"]
    return case


def wait(case: WorkflowCase, *, timeout_s: float, poll_s: float = 30.0) -> WorkflowCase:
    """Poll (and sync) until the calculation ends or ``timeout_s`` passes."""
    from backend.apps.calculations import submission_service
    from backend.apps.calculations.repository import CalculationRepository

    if not case.calculation_id:
        return case
    start = time.monotonic()
    repo = CalculationRepository()
    while True:
        doc = submission_service.sync(repo.get(case.calculation_id), force=True)
        case.status = doc["status"]
        if (
            case.status in submission_service.TERMINAL
            or case.status == "awaiting_approval"
        ):
            break
        if time.monotonic() - start > timeout_s:
            case.note = (
                f"still {case.status} after {timeout_s / 60:g} min (not cancelled)"
            )
            break
        time.sleep(poll_s)
    case.seconds = time.monotonic() - start
    if case.status == "failed":
        from backend.engines.workflow.error_messages import readable_error

        explained = readable_error(doc) or {}
        case.note = explained.get("title") or "; ".join(
            str(e) for e in (doc.get("diagnostics") or {}).get("errors", [])[:2]
        )
    return case


# --- saving ---------------------------------------------------------------------------


def _is_text(path: Path) -> bool:
    with open(path, "rb") as fh:
        return b"\0" not in fh.read(4096)


def _copy_run_dir(run_dir: Path, dest: Path) -> list[str]:
    listing = []
    for path in sorted(p for p in run_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(run_dir)
        size = path.stat().st_size
        copied = (
            path.name not in SKIP_FILES and size <= MAX_TEXT_BYTES and _is_text(path)
        )
        listing.append(f"{size:>12}  {'copied ' if copied else 'skipped'}  {rel}")
        if copied:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest / rel)
    return listing


def _api_get(owner):
    from django.conf import settings
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(user=owner)
    hosts = [
        h for h in settings.ALLOWED_HOSTS if h not in ("*",) and not h.startswith(".")
    ]
    host = hosts[0] if hosts else "localhost"

    def get(path: str):
        resp = client.get(path, HTTP_HOST=host)
        return resp.status_code, (resp.json() if resp.status_code < 500 else None)

    return get


def _dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, default=str, sort_keys=True) + "\n")


def save(calc_id: str, out: Path) -> Path:
    """Write the calculation's inputs, outputs, analyzed results and usage under
    ``out``; returns the folder."""
    from backend.apps.calculations import results_service
    from backend.apps.calculations.repository import CalculationRepository
    from backend.apps.users.repository import UserRepository
    from backend.common.db import collection
    from backend.integrations.mongodb.collections import RESOURCE_USAGE

    doc = CalculationRepository().get(calc_id)
    if doc is None:
        raise ValueError(f"{calc_id}: no such calculation")
    get = _api_get(UserRepository().get_by_id(doc["owner_id"]))
    base = f"/api/v1/calculations/{calc_id}"

    dest = Path(out) / doc["program_id"] / f"{'+'.join(doc['properties'])}-{calc_id}"
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "results").mkdir(parents=True)

    _dump(dest / "calculation.json", get(f"{base}/")[1])
    _dump(dest / "results" / "overview.json", get(f"{base}/results/")[1])
    for kind in results_service.RESULT_KINDS:
        status, body = get(f"{base}/results/{kind}/")
        if status == 200 and body and body.get("items"):
            _dump(dest / "results" / f"{kind}.json", body)
    status, body = get(f"{base}/structures/")
    if status == 200:
        _dump(dest / "results" / "structures.json", body)
    usage = list(
        collection(RESOURCE_USAGE).find({"calculation_id": calc_id}, {"_id": 0})
    )
    _dump(dest / "resource_usage.json", usage)

    files = []
    for stage in doc.get("stages", []):
        for i, job in enumerate(stage.get("jobs", [])):
            run_dir = Path(job.get("run_dir") or "")
            if not job.get("run_dir") or not run_dir.is_dir():
                continue
            name = stage["key"] if len(stage["jobs"]) == 1 else f"{stage['key']}-{i}"
            files.append(f"# {name}: {run_dir}")
            files += _copy_run_dir(run_dir, dest / "jobs" / name)
    (dest / "files.txt").write_text("\n".join(files) + "\n")

    estimate = doc.get("estimate") or {}
    lines = [
        (
            f"# {doc['program_id']} {', '.join(doc['properties'])}:"
            f" {doc['material']['formula']} ({calc_id})"
        ),
        "",
        (
            f"- Status: **{doc['status']}**; method `{doc.get('method_id')}`, profile"
            f" `{doc.get('profile_id')}`"
        ),
        f"- Test run (property not validated yet): {bool(doc.get('is_test'))}",
        (
            f"- Estimated before the run: {estimate.get('total_core_hours')} core-hours"
            f" ({(estimate.get('notes') or [''])[-1]})"
        ),
        "",
        (
            "| Stage | State | Elapsed (s) | Cores | CPU time (s) | Core-hours | Peak"
            " memory (MB) |"
        ),
        "|---|---|---|---|---|---|---|",
    ]
    for rec in sorted(usage, key=lambda r: str(r.get("finished_at") or "")):
        m = rec.get("measured") or {}
        lines.append(
            f"| {rec.get('stage')} | {rec.get('state')} | {m.get('elapsed_s')} |"
            f" {m.get('cores')} | {m.get('cpu_s')} | {rec.get('core_hours')} |"
            f" {m.get('peak_memory_mb')} |"
        )
    lines += [
        "",
        (
            "Files: `calculation.json` (the API record, with the plan and estimate),"
            " `results/` (the analyzed"
        ),
        (
            "results as the Results page receives them), `resource_usage.json` (the"
            " measured usage records),"
        ),
        (
            "`jobs/<stage>/` (generated inputs and program outputs), `files.txt` (every"
            " file of the run"
        ),
        "directories, including the binary ones that were not copied).",
    ]
    (dest / "README.md").write_text("\n".join(lines) + "\n")
    return dest


def write_report(cases: list[WorkflowCase], out: Path) -> Path:
    from backend.common.timeutils import utc_now

    lines = [
        f"# Workflow test run, {utc_now():%Y-%m-%d %H:%M} UTC",
        "",
        "| Program | Properties | Calculation | Status | Wait (min) | Note | Saved |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in cases:
        saved = (
            f"[{c.saved_to.relative_to(out)}]({c.saved_to.relative_to(out)}/README.md)"
            if c.saved_to
            else ""
        )
        lines.append(
            f"| {c.program_id} | {', '.join(c.properties)} | {c.calculation_id or ''} |"
            f" {c.status} | {c.seconds / 60:.1f} | {c.note.replace('|', '/')[:200]} |"
            f" {saved} |"
        )
    path = Path(out) / "REPORT.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return path


def property_ids(user, program_id: str, which: list[str]) -> list[list[str]]:
    """Properties to test, one calculation each. ``["all"]`` means every property the
    user can see."""
    from backend.apps.modeling_programs.service import CatalogService

    if which != ["all"]:
        return [[p] for p in which]
    return [
        [p["property_id"]]
        for p in CatalogService.for_user(user).list_properties(program_id)
    ]


def run(
    user,
    programs: list[str],
    properties: list[str],
    *,
    out: Path,
    profile: str = "quick",
    structure_file: Path | None = None,
    timeout_s: float = 3 * 3600,
    parallel: bool = False,
    log=print,
) -> list[WorkflowCase]:
    """Submit, wait and save every (program, property) test; returns the cases (also
    written to REPORT.md). By default one test runs at a time, so each job has the node
    to itself and its measured usage is clean.
    """
    material = ensure_test_material(user, structure_file)
    log(f"Test material {material['material_id']} ({material['formula']})")
    cases: list[WorkflowCase] = []
    for program_id in programs:
        for props in property_ids(user, program_id, properties):
            case = submit(
                user, material["material_id"], program_id, props, profile=profile
            )
            log(
                f"{program_id} {'+'.join(props)}: {case.status}"
                f" {case.calculation_id or ''} {case.note}"
            )
            cases.append(case)
            if not parallel:
                _finish(case, out, timeout_s, log)
    if parallel:
        for case in cases:
            _finish(case, out, timeout_s, log)
    report = write_report(cases, out)
    log(f"Report: {report}")
    return cases


def _finish(case: WorkflowCase, out: Path, timeout_s: float, log) -> None:
    if not case.calculation_id:
        return
    wait(case, timeout_s=timeout_s)
    try:
        case.saved_to = save(case.calculation_id, out)
    except Exception as exc:  # noqa: BLE001 - keep going with the other tests
        logger.warning("Could not save %s", case.calculation_id, exc_info=True)
        case.note = (case.note + f"; not saved: {exc}").strip("; ")
    log(
        f"{case.program_id} {'+'.join(case.properties)}: {case.status} after"
        f" {case.seconds / 60:.1f} min {case.note} -> {case.saved_to or ''}"
    )
