"""Python Lab WebSocket tickets for the browser.

The notebook page (assets/lab-notebook.js) talks to its IPython kernel over a WebSocket
served by the backend (Django Channels). The browser never holds the JWT (it lives in
the signed server-side session), so before each connection it asks this route for a
short-lived ticket, which the frontend gets from the backend with the session's access
token. The route is a same-origin GET guarded by the session login; the JSON answer
cannot be read by other sites.
"""

from __future__ import annotations

import re

from flask import Flask, abort, jsonify

from frontend import session as auth_session
from frontend.api_client import ApiError, session_client
from frontend.config import get_settings, pylab_ws_base

TICKET_PREFIX = "/pylab-ws/ticket"
_ID = re.compile(r"^nb-[A-Za-z0-9]{1,40}$")


def init_lab_ws(server: Flask) -> None:
    @server.route(f"{TICKET_PREFIX}/<notebook_id>")
    def lab_ws_ticket(notebook_id: str):
        if not auth_session.is_logged_in():
            abort(401)
        if not _ID.match(notebook_id):
            abort(404)
        try:
            body = session_client().lab_ticket(notebook_id)
        except ApiError as exc:
            abort(exc.status if exc.status in (401, 403, 404) else 502)
        response = jsonify(
            {
                "ticket": body["ticket"],
                "ws_base": pylab_ws_base(get_settings()),
                "path": f"/ws/pylab/{notebook_id}/",
            }
        )
        response.headers["Cache-Control"] = "no-store"
        return response
