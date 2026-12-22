"""Add many structures at once for a batch (next.md C3).

Sources, in one request: structure files as text (CIF/POSCAR/CONTCAR), a ZIP of such
files (base64), and IDs of the external materials database. Every structure goes through
the same ``parse_structure`` checks as a single upload and is de-duplicated against the
user's library. The answer has one item per structure, in input order, so the user sees
exactly which structures failed and why.
"""

from __future__ import annotations

import base64
import binascii
import io
import zipfile
from pathlib import PurePosixPath

from rest_framework.exceptions import ValidationError

from backend.apps.administration.audit import AuditLog
from backend.apps.materials import import_service
from backend.apps.materials.repository import MaterialRepository, to_public
from backend.engines.workflow.structures import (
    StructureError,
    detect_format,
    parse_structure,
)

MAX_ZIP_BYTES = 20 * 1024 * 1024
MAX_ZIP_MEMBER_BYTES = 2 * 1024 * 1024


def _zip_files(data: str) -> tuple[list[dict], list[dict]]:
    """(files, errors) from a base64 ZIP; non-structure members are reported, not
    fatal."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError({"zip": ["Not valid base64."]}) from None
    if len(raw) > MAX_ZIP_BYTES:
        raise ValidationError(
            {"zip": [f"ZIP files are limited to {MAX_ZIP_BYTES // (1024 * 1024)} MB."]}
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ValidationError({"zip": ["Not a ZIP file."]}) from None
    files, errors = [], []
    for info in archive.infolist():
        if info.is_dir() or PurePosixPath(info.filename).name.startswith(
            (".", "__MACOSX")
        ):
            continue
        name = PurePosixPath(info.filename).name
        if "__MACOSX" in info.filename:
            continue
        try:
            detect_format(name)
        except StructureError:
            errors.append(
                {
                    "label": info.filename,
                    "ok": False,
                    "error": "Not a CIF or POSCAR file; skipped.",
                }
            )
            continue
        # checked before reading: no zip bombs
        if info.file_size > MAX_ZIP_MEMBER_BYTES:
            errors.append(
                {"label": info.filename, "ok": False, "error": "File too large."}
            )
            continue
        try:
            files.append(
                {"filename": name, "content": archive.read(info).decode("utf-8")}
            )
        except UnicodeDecodeError:
            errors.append(
                {"label": info.filename, "ok": False, "error": "Not a text file."}
            )
    return files, errors


def add_structures(user, data: dict, *, limits, max_items: int) -> list[dict]:
    files = data.get("files") or []
    db_ids = data.get("db_ids") or []
    if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
        raise ValidationError({"files": ["Must be a list of {filename, content}."]})
    if not isinstance(db_ids, list) or not all(isinstance(i, str) for i in db_ids):
        raise ValidationError({"db_ids": ["Must be a list of IDs."]})
    results: list[dict] = []
    if data.get("zip"):
        zip_files, zip_errors = _zip_files(data["zip"])
        files = files + zip_files
        results.extend(zip_errors)
    db_ids = [i.strip() for i in db_ids if i.strip()]
    if not files and not db_ids:
        raise ValidationError(
            {"files": ["Add at least one structure file, ZIP or database ID."]}
        )
    if len(files) + len(db_ids) > max_items:
        raise ValidationError(
            {"files": [f"A batch is limited to {max_items} structures."]}
        )

    repo = MaterialRepository()
    for f in files:
        filename, content = str(f.get("filename") or ""), f.get("content")
        if not filename or not isinstance(content, str):
            results.append(
                {
                    "label": filename or "(unnamed)",
                    "ok": False,
                    "error": "Missing file name or content.",
                }
            )
            continue
        try:
            parsed = parse_structure(filename, content, limits)
        except StructureError as exc:
            results.append({"label": filename, "ok": False, "error": str(exc)})
            continue
        existing = repo.find_duplicate(user.id, parsed.content_hash)
        if existing:
            results.append(
                {
                    "label": filename,
                    "ok": True,
                    "duplicate": True,
                    "material": to_public(existing),
                }
            )
            continue
        doc = repo.create(
            user.id, parsed, name=parsed.summary["reduced_formula"], filename=filename
        )
        AuditLog().record(
            "material.uploaded",
            actor_id=user.id,
            target_type="material",
            target_id=doc["material_id"],
            details={"formula": doc["formula"], "batch": True},
        )
        results.append(
            {
                "label": filename,
                "ok": True,
                "duplicate": False,
                "material": to_public(doc),
            }
        )
    if db_ids:
        for item in import_service.import_by_ids(user, db_ids, limits=limits):
            results.append(
                {
                    "label": item["db_id"],
                    **{k: v for k, v in item.items() if k != "db_id"},
                }
            )
    return results
