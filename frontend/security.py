"""Security for the Dash/Flask server (webapp.md 2.2, 9).

* Session cookie: signed, HttpOnly, Secure (production), SameSite=Lax.
* CSRF: double-submit token. Dash's renderer reads the ``_csrf_token``
  cookie and sends it in the ``X-CSRFToken`` header on every callback; the
  server compares it with the value stored in the signed session.
* Origin check on every state-changing request.
* Unauthenticated full-page loads are redirected to ``/login``.
"""

from __future__ import annotations

import hmac
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Flask, abort, redirect, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

from frontend import session as auth_session
from frontend.config import FrontendSettings

CSRF_COOKIE = "_csrf_token"
CSRF_HEADER = "X-CSRFToken"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# "/" is the public landing page for visitors (pages/dashboard.py shows it when logged
# out).
PUBLIC_PATHS = frozenset({"/", "/login", "/register", "/healthz", "/docs"})
# The user guide (user_docs.py): static pages that describe the platform.
PUBLIC_PREFIXES = ("/docs/",)
_FRAMEWORK_PREFIXES = ("/_dash", "/_reload", "/_favicon", "/assets/")
# Request body limits: 5 MB for everyone (MAX_CONTENT_LENGTH); logged-in users may send
# more, because a Python Lab upload (up to PYLAB_MAX_UPLOAD_MB, 20 MB by default)
# travels base64-encoded in one Dash request.
LOGGED_IN_MAX_REQUEST_BYTES = 32 * 1024 * 1024


def _origin_of(url: str) -> str | None:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def _origin_allowed(settings: FrontendSettings) -> bool:
    origin = request.headers.get("Origin")
    if origin is None:
        referer = request.headers.get("Referer")
        if referer is None:
            return True  # non-browser client; the CSRF token still applies
        origin = _origin_of(referer)
    if not origin or origin == "null":
        return False
    allowed = {o.lower() for o in settings.allowed_origins} or {
        request.host_url.rstrip("/").lower()
    }
    return origin.rstrip("/").lower() in allowed


def init_security(server: Flask, settings: FrontendSettings) -> None:
    server.secret_key = settings.secret_key
    server.config.update(
        SESSION_COOKIE_NAME="mp_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=settings.session_cookie_secure,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=settings.session_lifetime_hours),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    )
    if settings.behind_proxy:
        server.wsgi_app = ProxyFix(server.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @server.before_request
    def _request_size_limit():
        if auth_session.is_logged_in():
            request.max_content_length = LOGGED_IN_MAX_REQUEST_BYTES
        return None

    @server.before_request
    def _csrf_and_origin():
        if request.method in SAFE_METHODS:
            return None
        if not _origin_allowed(settings):
            abort(403, description="Cross-origin request rejected.")
        expected = session.get("csrf")
        sent = request.headers.get(CSRF_HEADER, "")
        if not expected or not hmac.compare_digest(expected, sent):
            abort(403, description="CSRF token missing or invalid.")
        return None

    @server.before_request
    def _require_login_for_pages():
        if request.method != "GET":
            return None
        path = request.path
        is_public = (
            path in PUBLIC_PATHS
            or path.startswith(PUBLIC_PREFIXES)
            or path.startswith(_FRAMEWORK_PREFIXES)
        )
        if is_public:
            return None
        if not auth_session.is_logged_in():
            return redirect("/login")
        return None

    @server.after_request
    def _security_headers(response):
        token = session.get("csrf")
        if not token:
            token = secrets.token_urlsafe(32)
            session["csrf"] = token
        if request.cookies.get(CSRF_COOKIE) != token:
            # Readable by JS on purpose (double-submit); it is not a credential.
            response.set_cookie(
                CSRF_COOKIE,
                token,
                secure=settings.session_cookie_secure,
                httponly=False,
                samesite="Lax",
                path="/",
            )
        response.headers.setdefault("X-Frame-Options", "DENY")
        # The platform is never framed (also not by the lab origin, where user code
        # runs).
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @server.get("/healthz")
    def _healthz():
        return {"status": "ok"}
