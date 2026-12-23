"""Read-only browser for job run directories (webapp.md 4.4 Files, Phase 4).

The backend runs on the HPC head node, where the jobflow-remote workers' run
directories are mounted. For each job of a calculation, the files in its run
directory are listed and can be downloaded, with these safeguards:

* only run directories below the allowed roots (``RESULTS["FILE_ROOTS"]``, default:
  the workers' ``work_dir``) are read; symbolic links leading outside them are skipped;
* licensed or sensitive files (``POTCAR*`` by default) are never listed or served;
* a file is addressed by an opaque id derived from the calculation, job and relative
  path; downloads resolve the id by listing again, so only listed files can be served;
* listing depth, number of files and download size are bounded.

Server paths are never returned to clients.
"""

from __future__ import annotations

import fnmatch
import hashlib
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from backend.apps.calculations.submission_service import _gateway

logger = logging.getLogger(__name__)

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "log",
        (
            "*.log",
            "*.err",
            "*.error",
            "std_err*",
            "std_out*",
            "queue.out",
            "queue.err",
            "custodian.json",
            "jfremote_*",
            "FW_*",
            "*.out.txt",
            "OSZICAR*",
        ),
    ),
    (
        "restart",
        (
            "WAVECAR*",
            "CHGCAR*",
            "CHG",
            "CHG.*",
            "WAVEDER*",
            "*.wfn",
            "*_WFK*",
            "*_DEN*",
            "*restart*",
            "*.bak",
            "*.h5",
        ),
    ),
    (
        "input",
        (
            "INCAR*",
            "KPOINTS*",
            "POSCAR*",
            "*.inp",
            "control.in*",
            "geometry.in*",
            "run.abi*",
            "*.abi",
            "*.files",
            "inputs.json*",
            "MPRelaxSet*",
        ),
    ),
    (
        "output",
        (
            "OUTCAR*",
            "vasprun.xml*",
            "CONTCAR*",
            "*.out",
            "aims.out*",
            "run.abo*",
            "*.abo",
            "DOSCAR*",
            "EIGENVAL*",
            "PROCAR*",
            "*.xyz",
            "*.cif",
            "*.traj",
            "*.pdos",
            "*bands*",
        ),
    ),
    ("parsed", ("*.json", "*.json.gz", "*.yaml", "*.yml")),
]


@dataclass(frozen=True)
class JobFile:
    file_id: str
    job_uuid: str
    job_index: int
    job_name: str
    stage: str
    relpath: str
    size: int
    modified: float
    category: str
    path: Path  # server path (symlinks resolved), never serialized
    link_path: Path  # the entry in the run directory itself, never serialized
    run_dir: Path  # the job's run directory (resolved), never serialized

    def public(self) -> dict:
        return {
            "file_id": self.file_id,
            "name": self.relpath,
            "size": self.size,
            "modified": self.modified,
            "category": self.category,
            "stage": self.stage,
            "job_name": self.job_name,
            "job_index": self.job_index,
        }


def _cfg() -> dict:
    return settings.RESULTS


def _denied(name: str) -> bool:
    lname = name.lower()
    return any(fnmatch.fnmatch(lname, p.lower()) for p in _cfg()["FILE_DENY_PATTERNS"])


def category_of(name: str) -> str:
    base = Path(name).name
    for category, patterns in CATEGORY_RULES:
        if any(
            fnmatch.fnmatch(base, p) or fnmatch.fnmatch(base.lower(), p.lower())
            for p in patterns
        ):
            return category
    return "other"


def allowed_roots() -> list[Path]:
    roots = _cfg()["FILE_ROOTS"]
    if not roots:
        try:
            roots = _gateway().worker_roots()
        except Exception:  # noqa: BLE001
            logger.warning(
                "Could not read the worker directories from jobflow-remote",
                exc_info=True,
            )
            roots = []
    out = []
    for root in roots:
        try:
            out.append(Path(root).resolve())
        except OSError:
            continue
    return out


def _inside(path: Path, roots: list[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def file_id(calculation_id: str, job_uuid: str, job_index: int, relpath: str) -> str:
    raw = f"{calculation_id}|{job_uuid}|{job_index}|{relpath}".encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def _walk(run_dir: Path, roots: list[Path]):
    max_depth, limit = _cfg()["MAX_LIST_DEPTH"], _cfg()["MAX_FILES_PER_JOB"]
    count = 0
    for current, dirs, files in os.walk(run_dir, followlinks=False):
        here = Path(current)
        depth = len(here.relative_to(run_dir).parts)
        dirs[:] = [
            d
            for d in sorted(dirs)
            if depth + 1 < max_depth and not _denied(d) and not d.startswith(".")
        ]
        for name in sorted(files):
            if _denied(name) or name.startswith("."):
                continue
            path = here / name
            try:
                resolved = path.resolve()
                if not _inside(resolved, roots) or not resolved.is_file():
                    continue  # e.g. a symlink pointing outside the work directories
                stat = resolved.stat()
            except OSError:
                continue
            yield path.relative_to(run_dir).as_posix(), resolved, stat
            count += 1
            if count >= limit:
                return


def list_files(doc: dict) -> dict:
    """Files of every job of the calculation, grouped by stage order."""
    roots = allowed_roots()
    if not roots:
        return {
            "available": False,
            "reason": "No job directories are configured for file access.",
            "files": [],
        }
    files: list[JobFile] = []
    missing = 0
    for stage in doc.get("stages") or []:
        for job in stage.get("jobs") or []:
            run_dir = job.get("run_dir")
            if not run_dir:
                continue
            try:
                resolved = Path(run_dir).resolve()
            except OSError:
                missing += 1
                continue
            if not _inside(resolved, roots) or not resolved.is_dir():
                missing += 1
                continue
            for relpath, path, stat in _walk(resolved, roots):
                files.append(
                    JobFile(
                        file_id=file_id(
                            doc["calculation_id"],
                            job["uuid"],
                            job.get("index") or 1,
                            relpath,
                        ),
                        job_uuid=job["uuid"],
                        job_index=job.get("index") or 1,
                        job_name=job.get("name") or "",
                        stage=stage["key"],
                        relpath=relpath,
                        size=stat.st_size,
                        modified=stat.st_mtime,
                        category=category_of(relpath),
                        path=path,
                        link_path=resolved / relpath,
                        run_dir=resolved,
                    )
                )
    result = {"available": True, "files": files}
    if missing:
        result["note"] = (
            f"{missing} job director{'y is' if missing == 1 else 'ies are'} not"
            " accessible from the web server (not created yet, cleaned up, or on"
            " another file system)."
        )
    return result


def find_file(doc: dict, wanted_id: str) -> JobFile | None:
    listing = list_files(doc)
    return next((f for f in listing["files"] if f.file_id == wanted_id), None)


def delete_file(found: JobFile) -> None:
    """Remove one listed file from its job's run directory. A symlink is removed as a
    link (its target, possibly another job's file, is kept); the entry must still lie
    inside the configured job roots."""
    entry = found.link_path
    roots = allowed_roots()
    if not _inside(entry.parent.resolve(), roots):
        raise FileNotFoundError(entry.name)
    if entry.is_symlink() or entry.is_file():
        entry.unlink()
        return
    raise FileNotFoundError(entry.name)


def folder_of(found: JobFile, folder: str) -> str | None:
    """``folder`` normalized, if it is a folder of the run directory that holds the
    file (a proper ancestor of its path); None otherwise."""
    parts = [p for p in (folder or "").strip("/").split("/") if p]
    if not parts or any(p in (".", "..") or p.startswith(".") for p in parts):
        return None
    normalized = "/".join(parts)
    return normalized if found.relpath.startswith(normalized + "/") else None


def delete_folder(found: JobFile, folder: str) -> None:
    """Remove ``folder`` (see folder_of) of the file's run directory with everything
    in it. A symlinked folder is removed as a link; nothing outside the run directory
    is touched (shutil.rmtree does not follow links inside the tree)."""
    entry = found.run_dir / folder
    if entry.is_symlink():
        entry.unlink()
        return
    try:
        entry.resolve().relative_to(found.run_dir)
    except ValueError:
        raise FileNotFoundError(folder) from None
    if not entry.is_dir() or not _inside(entry.resolve(), allowed_roots()):
        raise FileNotFoundError(folder)
    shutil.rmtree(entry)


def max_download_bytes() -> int:
    return _cfg()["MAX_DOWNLOAD_BYTES"]
