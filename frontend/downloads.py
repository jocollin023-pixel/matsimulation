"""File download proxy (webapp.md 4.4 Files).

The browser never holds the JWT (it lives in the signed server-side session), so it
cannot call the backend download endpoint itself. This Flask route streams the file
from the backend with the session's access token. It is a plain GET to the same
origin, so the session login guard (``security.py``) applies; ids are validated
before they are put into the backend URL.
"""

from __future__ import annotations

import re

from flask import Flask, Response, abort, stream_with_context

from frontend import session as auth_session
from frontend.api_client import ApiError, session_client

DOWNLOAD_PREFIX = "/downloads/calculations"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FORWARDED_HEADERS = ("Content-Type", "Content-Length", "Content-Disposition")
CHUNK = 256 * 1024


def download_url(calculation_id: str, file_id: str) -> str:
    return f"{DOWNLOAD_PREFIX}/{calculation_id}/files/{file_id}"


def init_downloads(server: Flask) -> None:
    @server.route(f"{DOWNLOAD_PREFIX}/<calculation_id>/files/<file_id>")
    def download_job_file(calculation_id: str, file_id: str):
        if not auth_session.is_logged_in():
            abort(401)
        if not _ID.match(calculation_id) or not _ID.match(file_id):
            abort(404)
        try:
            upstream = session_client().open_file_download(calculation_id, file_id)
        except ApiError as exc:
            abort(exc.status if exc.status in (401, 403, 404, 413) else 502)

        def body():
            try:
                yield from upstream.iter_content(CHUNK)
            finally:
                upstream.close()

        headers = {
            k: upstream.headers[k] for k in _FORWARDED_HEADERS if k in upstream.headers
        }
        headers["X-Content-Type-Options"] = "nosniff"
        headers["Cache-Control"] = "no-store"
        return Response(stream_with_context(body()), status=200, headers=headers)
