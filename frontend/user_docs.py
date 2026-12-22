"""The HTML user guide, served at /docs/ without login.

The pages are static files in ``frontend/static/docs``, generated from the Markdown in
``docs/user`` by ``scripts/dev/gen_user_docs_html.py``. They are public (see
``PUBLIC_PREFIXES`` in ``security.py``) because they only describe the platform: no
user data, no API access. ``send_from_directory`` refuses paths outside the folder.
"""

from __future__ import annotations

from pathlib import Path

from flask import Flask, redirect, send_from_directory

DOCS_URL = "/docs/"
DOCS_FOLDER = Path(__file__).resolve().parent / "static" / "docs"
# Browsers revalidate after an hour, so a regenerated guide shows up soon after a
# deployment.
CACHE_SECONDS = 3600


def init_user_docs(server: Flask) -> None:
    @server.get("/docs")
    def user_docs_root():
        return redirect(DOCS_URL, code=308)

    @server.get(DOCS_URL)
    @server.get(f"{DOCS_URL}<path:name>")
    def user_docs(name: str = "index.html"):
        if name.endswith("/"):
            name += "index.html"
        return send_from_directory(DOCS_FOLDER, name, max_age=CACHE_SECONDS)
