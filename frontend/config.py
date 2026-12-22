"""Frontend configuration from environment variables (webapp.md 10)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]

_TRUE = {"1", "true", "yes", "on"}


class ConfigError(RuntimeError):
    pass


def _get(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


def _bool(name: str, default: bool) -> bool:
    value = _get(name)
    return default if value is None else value.lower() in _TRUE


@dataclass(frozen=True)
class FrontendSettings:
    app_env: str
    debug: bool
    secret_key: str
    backend_api_url: str
    api_timeout_seconds: float
    session_cookie_secure: bool
    session_lifetime_hours: int
    allowed_origins: tuple[str, ...]
    behind_proxy: bool
    host: str
    port: int
    # Public base of the Python Lab's WebSocket (daphne): "ws(s)://host[:port]", or
    # "same-origin" when the reverse proxy sends /ws/ to daphne on the frontend's own
    # address. Empty: derived from BACKEND_API_URL.
    pylab_ws_url: str = ""

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def load_settings() -> FrontendSettings:
    load_dotenv(ROOT_DIR / ".env", override=False)
    app_env = _get("APP_ENV", "development")
    if app_env not in {"development", "testing", "production"}:
        raise ConfigError("APP_ENV must be one of: development, testing, production.")
    prod = app_env == "production"

    secret = _get("FRONTEND_SECRET_KEY")
    if secret is None:
        if prod:
            raise ConfigError("FRONTEND_SECRET_KEY is required in production.")
        secret = "insecure-development-frontend-key"
    debug = _bool("FRONTEND_DEBUG", app_env == "development")
    if prod and debug:
        raise ConfigError("FRONTEND_DEBUG must be false in production.")

    origins = tuple(
        o.strip().rstrip("/")
        for o in (_get("FRONTEND_ALLOWED_ORIGINS", "") or "").split(",")
        if o.strip()
    )
    return FrontendSettings(
        app_env=app_env,
        debug=debug,
        secret_key=secret,
        backend_api_url=(
            _get("BACKEND_API_URL", "http://127.0.0.1:8000/api/v1") or ""
        ).rstrip("/"),
        api_timeout_seconds=float(_get("BACKEND_API_TIMEOUT", "15")),
        session_cookie_secure=_bool("SESSION_COOKIE_SECURE", prod),
        session_lifetime_hours=int(_get("SESSION_LIFETIME_HOURS", "12")),
        allowed_origins=origins,
        behind_proxy=_bool("FRONTEND_BEHIND_PROXY", prod),
        host=_get("FRONTEND_HOST", "127.0.0.1"),
        port=int(_get("FRONTEND_PORT", "8050")),
        pylab_ws_url=(_get("FRONTEND_PYLAB_WS_URL", "") or "").rstrip("/"),
    )


_settings: FrontendSettings | None = None


def pylab_ws_base(settings: FrontendSettings) -> str:
    """Where browsers open the Python Lab's WebSocket ("" = the page's own origin)."""
    value = settings.pylab_ws_url
    if value == "same-origin":
        return ""
    if value:
        return value
    # development: the backend itself (runserver = daphne)
    from urllib.parse import (
        urlsplit,
    )

    parts = urlsplit(settings.backend_api_url)
    scheme = "wss" if parts.scheme == "https" else "ws"
    return f"{scheme}://{parts.netloc}"


def get_settings() -> FrontendSettings:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def set_settings(settings: FrontendSettings) -> None:
    """Install explicit settings (app factory and tests)."""
    global _settings
    _settings = settings
