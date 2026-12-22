"""MppAuthenticator: sign in to the hub only through the platform.

Flow:
1. The platform's Lab page posts a single-use ticket to ``/hub/mpp-login`` (form POST,
   new tab).
2. ``MppLoginHandler.post`` checks the request's Origin (the platform's origin only,
   which blocks login CSRF), then redeems the ticket server to server. The platform
   answers with the Unix identity, the admin flag, the lab policy and a scoped service
   token.
3. The hub user is named after the **Unix account** (it is what BatchSpawner runs as).
   The token and identity are kept in the encrypted ``auth_state``
   (``JUPYTERHUB_CRYPT_KEY``).
4. ``refresh_user`` asks the platform every ``auth_refresh_age`` seconds whether the
   person may still use the lab (disabled, demoted, account locked -> sign in again,
   which the platform refuses).
5. ``pre_spawn_start`` renews the token and hands it to the spawner. ``post_spawn_stop``
   revokes the user's tokens.

``/hub/login`` sends people to the platform's Lab page: there is no password form on the
hub.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlparse

from jupyterhub.auth import Authenticator
from jupyterhub.handlers import BaseHandler
from jupyterhub.utils import url_path_join
from tornado import web
from traitlets import Bool, Integer, Unicode, default

from .platform import PlatformAPI, PlatformUnavailable

UNIX_NAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def _origin(url: str) -> str:
    p = urlparse(url or "")
    return f"{p.scheme}://{p.netloc}".lower() if p.scheme and p.netloc else ""


class MppLoginHandler(BaseHandler):
    """GET: send people to the platform. POST: redeem the platform's ticket."""

    def check_xsrf_cookie(self):
        # The form comes from the platform (another origin), so it cannot carry the
        # hub's XSRF token. The ticket is unguessable, single-use and short-lived, and
        # the Origin header is checked in post().
        return None

    async def get(self):
        user = self.current_user
        if user:
            self.redirect(self.get_next_url(user))
            return
        self.redirect(self.authenticator.platform_lab_url or "/")

    async def post(self):
        if not self.authenticator.origin_allowed(
            self.request.headers.get("Origin"), self.request.headers.get("Referer")
        ):
            self.log.warning(
                "mpp-login refused: origin %r", self.request.headers.get("Origin")
            )
            raise web.HTTPError(403, "Open JupyterLab from the platform.")
        ticket = self.get_body_argument("ticket", default="", strip=True)
        user = await self.login_user({"ticket": ticket})
        if user is None:
            raise web.HTTPError(
                403,
                self.authenticator.last_refusal(ticket)
                or "This link has expired. Open JupyterLab again from the platform.",
            )
        self.redirect(self.get_next_url(user))


class MppAuthenticator(Authenticator):
    platform_api_url = Unicode(
        os.environ.get("MPP_PLATFORM_API_URL", ""),
        config=True,
        help="The platform's API, e.g. https://platform.example.org/api/v1",
    )
    platform_lab_url = Unicode(
        "", config=True, help="The platform's Lab page (where /hub/login sends people)"
    )
    platform_origin = Unicode(
        "",
        config=True,
        help=(
            "Origin allowed to post tickets, e.g. https://platform.example.org "
            "(default: the origin of platform_lab_url)"
        ),
    )
    platform_ca_file = Unicode(
        "",
        config=True,
        help="CA bundle for the platform's certificate (default: system)",
    )
    platform_timeout = Integer(15, config=True)
    unavailable_keeps_session = Bool(
        True,
        config=True,
        help=(
            "If the platform cannot be reached, keep existing sessions (the token "
            "still has to pass the platform's own checks) instead of signing "
            "everyone out."
        ),
    )

    @default("auto_login")
    def _auto_login(self):
        return True

    @default("login_service")
    def _login_service(self):
        return "the Materials Simulation Platform"

    @default("enable_auth_state")
    def _auth_state(self):
        return True

    @default("refresh_pre_spawn")
    def _refresh_pre_spawn(self):
        return True

    @default("auth_refresh_age")
    def _refresh_age(self):
        return 300

    @default("allow_all")
    def _allow_all(self):
        return True  # who may log in is decided by the platform at redeem time

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._api: PlatformAPI | None = None
        self._refusals: dict = {}

    # --- helpers ----------------------------------------------------------------------
    @property
    def api(self) -> PlatformAPI:
        if self._api is None:
            self._api = PlatformAPI(
                self.platform_api_url,
                os.environ.get("MPP_HUB_SECRET", ""),
                timeout=self.platform_timeout,
                ca_file=self.platform_ca_file or None,
            )
        return self._api

    @api.setter
    def api(self, value: PlatformAPI) -> None:  # tests
        self._api = value

    def origin_allowed(self, origin: str | None, referer: str | None) -> bool:
        allowed = (
            (self.platform_origin or _origin(self.platform_lab_url)).rstrip("/").lower()
        )
        if not allowed:
            return False
        seen = (
            _origin(origin) if origin and origin != "null" else _origin(referer or "")
        )
        return seen == allowed

    def last_refusal(self, ticket: str) -> str:
        return self._refusals.pop(ticket, "")

    def login_url(self, base_url):
        return url_path_join(base_url, "mpp-login")

    def get_handlers(self, app):
        return [(r"/mpp-login", MppLoginHandler)]

    # --- authentication ---------------------------------------------------------------
    async def authenticate(self, handler, data):
        ticket = (data or {}).get("ticket", "")
        if not ticket or len(ticket) > 128:
            return None
        try:
            status, body = await self.api.redeem(ticket)
        except PlatformUnavailable as exc:
            self.log.error("mpp-login: %s", exc)
            self._refusals[ticket] = (
                "The platform cannot be reached right now; try again in a minute."
            )
            return None
        if status != 200:
            message = (body.get("error") or {}).get("message", "")
            self.log.warning(
                "mpp-login refused by the platform (%s): %s", status, message
            )
            if message:
                self._refusals[ticket] = message
            return None
        info = body.get("user") or {}
        name = info.get("name") or ""
        if not info.get("allowed") or not UNIX_NAME.match(name):
            self.log.warning(
                "mpp-login: platform user %r not allowed (%s)",
                info.get("platform_username"),
                info.get("reason"),
            )
            return None
        return {
            "name": name,
            "admin": bool(info.get("admin")),
            "auth_state": {
                "token": body.get("token"),
                "token_expires_at": body.get("token_expires_at"),
                "uid": info.get("uid"),
                "gid": info.get("gid"),
                "home": info.get("home"),
                "platform_user_id": info.get("platform_user_id"),
                "policy": body.get("policy") or {},
            },
        }

    async def refresh_user(self, user, handler=None):
        try:
            status, body = await self.api.user(user.name)
        except PlatformUnavailable as exc:
            self.log.warning("refresh_user(%s): %s", user.name, exc)
            return self.unavailable_keeps_session
        if status != 200 or not (body.get("user") or {}).get("allowed"):
            self.log.info(
                "refresh_user(%s): no longer allowed (%s)",
                user.name,
                (body.get("user") or {}).get("reason") or status,
            )
            return False
        return {"admin": bool(body["user"].get("admin"))}

    async def pre_spawn_start(self, user, spawner):
        state = await user.get_auth_state() or {}
        if not state.get("token"):
            raise web.HTTPError(
                403, "Sign in again from the platform to start JupyterLab."
            )
        try:
            status, body = await self.api.renew(state["token"])
            _, policy = await self.api.policy()
        except PlatformUnavailable as exc:
            raise web.HTTPError(
                503, "The platform cannot be reached; try again in a minute."
            ) from exc
        if status != 200:
            raise web.HTTPError(
                403,
                (body.get("error") or {}).get("message")
                or "Sign in again from the platform to start JupyterLab.",
            )
        state.update(
            token=body["token"],
            token_expires_at=body.get("token_expires_at"),
            policy=policy.get("policy") or state.get("policy") or {},
        )
        await user.save_auth_state(state)
        spawner.environment = {
            **(spawner.environment or {}),
            "MPP_PLATFORM_API_URL": self.platform_api_url,
            "MPP_PLATFORM_TOKEN": body["token"],
            "MPP_PLATFORM_WEB_URL": _origin(self.platform_lab_url),
        }
        if hasattr(spawner, "set_platform_context"):
            spawner.set_platform_context(
                policy=state["policy"],
                identity={
                    "uid": state.get("uid"),
                    "gid": state.get("gid"),
                    "home": state.get("home"),
                },
            )

    async def post_spawn_stop(self, user, spawner):
        try:
            await self.api.revoke(user.name)
        except PlatformUnavailable as exc:
            self.log.warning("could not revoke %s's lab tokens: %s", user.name, exc)
