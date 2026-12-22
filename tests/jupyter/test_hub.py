"""mpp-jupyterhub (jupyter/hub): authenticator, Slurm spawner, signing and platform
client.

Runs in the lab venv (jupyterhub + batchspawner): ``.venv-lab/Scripts/python -m pytest
tests/jupyter``. On Windows a stand-in ``pwd`` module is provided (BatchSpawner imports
it; the hub itself runs on Linux).
"""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import types
from collections import namedtuple
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "jupyter" / "hub"))
try:
    import pwd  # noqa: F401
except ImportError:  # Windows
    fake = types.ModuleType("pwd")

    def _missing(name):
        raise KeyError(name)

    fake.getpwnam = _missing
    sys.modules["pwd"] = fake

from tornado import web  # noqa: E402

from mpp_jupyterhub import auth as hub_auth  # noqa: E402
from mpp_jupyterhub import signing  # noqa: E402
from mpp_jupyterhub import spawner as sp  # noqa: E402
from mpp_jupyterhub.platform import PlatformAPI, PlatformUnavailable  # noqa: E402

Passwd = namedtuple(
    "Passwd", "pw_name pw_passwd pw_uid pw_gid pw_gecos pw_dir pw_shell"
)
VECTOR_SIGNATURE = (
    "v1="
    + __import__("hmac")
    .new(
        b"k" * 32,
        b"1700000000\nabcdefghijklmnop\nPOST\n/api/v1/lab/hub/redeem/\n"
        + b'{"ticket": "t"}',
        "sha256",
    )
    .hexdigest()
)


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# --- signing --------------------------------------------------------------------------
def test_signature_vector():
    v = signing.TEST_VECTOR
    assert (
        signing.signature(
            v["secret"], v["ts"], v["nonce"], v["method"], v["path"], v["body"]
        )
        == VECTOR_SIGNATURE
    )
    headers = signing.signed_headers("x" * 32, "GET", "/api/v1/lab/hub/policy/")
    assert set(headers) == {
        "X-MPP-Hub-Timestamp",
        "X-MPP-Hub-Nonce",
        "X-MPP-Hub-Signature",
    }


def test_platform_client_signs_requests_the_platform_can_verify():
    secret = "z" * 40
    seen = {}

    class Handler(web.RequestHandler):
        def _check(self):
            h = self.request.headers
            expected = signing.signature(
                secret.encode(),
                h["X-MPP-Hub-Timestamp"],
                h["X-MPP-Hub-Nonce"],
                self.request.method,
                self.request.uri,
                self.request.body,
            )
            seen["ok"] = expected == h["X-MPP-Hub-Signature"]
            seen["path"] = self.request.uri
            return seen["ok"]

        def get(self, *_):
            self.write({"policy": {"max_cores": 4}} if self._check() else {})

        def post(self, *_):
            if not self._check():
                self.set_status(403)
            self.write({"echo": json.loads(self.request.body)})

    async def scenario():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        app = web.Application([(r"/api/v1/lab/hub/(.*)", Handler)])
        server = app.listen(port, address="127.0.0.1")
        try:
            api = PlatformAPI(f"http://127.0.0.1:{port}/api/v1", secret)
            status, body = await api.policy()
            assert status == 200 and body["policy"]["max_cores"] == 4 and seen["ok"]
            status, body = await api.user("alice")
            assert seen["path"] == "/api/v1/lab/hub/users/alice/"
            status, body = await api.redeem("tkt")
            assert status == 200 and body["echo"] == {"ticket": "tkt"} and seen["ok"]
            assert "z" * 40 not in repr(api)
        finally:
            server.stop()
        dead = PlatformAPI(f"http://127.0.0.1:{port}/api/v1", secret, timeout=2)
        with pytest.raises(PlatformUnavailable):
            await dead.policy()

    run(scenario())
    with pytest.raises(ValueError):
        PlatformAPI("https://p/api/v1", "short")


# --- spawner: pure rules --------------------------------------------------------------
def test_limits_and_profiles_follow_policy_and_node_size():
    lim = sp.limits(
        {"max_cores": 4, "max_memory_gb": 16, "max_hours": 8, "cores_per_node": 16},
        16,
        32,
        4,
    )
    assert lim == {"cores": 4, "memory_gb": 16.0, "hours": 8.0}
    offered = sp.allowed_profiles(sp.DEFAULT_PROFILES, lim)
    # large/node cut to medium -> merged away
    assert [(p["name"], p["cores"], p["memory_gb"], p["hours"]) for p in offered] == [
        ("small", 2, 8.0, 4.0),
        ("medium", 4, 16.0, 8.0),
    ]
    generous = sp.limits(
        {"max_cores": 64, "max_memory_gb": 512, "max_hours": 48}, 16, 32, 4
    )
    assert generous == {"cores": 16, "memory_gb": 28.0, "hours": 48.0}
    node = sp.allowed_profiles(sp.DEFAULT_PROFILES, generous)[-1]
    assert node["cores"] == 16 and node["memory_gb"] == 28.0
    assert sp.limits(None, 16, 32, 4)["cores"] == 4  # no policy: conservative fallback


def test_slurm_time():
    assert (
        sp.slurm_time(8) == "08:00:00"
        and sp.slurm_time(0.25) == "00:15:00"
        and sp.slurm_time(1.51) == "01:31:00"
    )


def test_form_escapes_and_lists_partitions():
    form = sp.render_form(
        [{"name": 'x"><script>', "label": "<b>big</b>"}], ["lab", "debug"]
    )
    assert (
        "<script>" not in form and "&lt;b&gt;big" in form and 'name="partition"' in form
    )
    assert 'name="partition"' not in sp.render_form(
        [{"name": "s", "label": "S"}], ["lab"]
    )


# --- spawner: object ------------------------------------------------------------------
class FakeUser:
    name = "alice"
    url = "/user/alice/"
    escaped_name = "alice"
    id = 7
    server = None
    settings: dict = {}

    def __init__(self, state=None):
        self.state = state or {}
        self.saved = None

    async def get_auth_state(self):
        return dict(self.state)

    async def save_auth_state(self, state):
        self.saved = state


@pytest.fixture
def spawner(monkeypatch):
    import batchspawner.batchspawner as bs

    fake_pwd = types.SimpleNamespace(
        getpwnam=lambda n: Passwd(
            n, "x", 5001, 5001, "", f"/shared/home/{n}", "/bin/bash"
        )
    )
    monkeypatch.setattr(sp, "pwd", fake_pwd)
    monkeypatch.setattr(bs, "pwd", fake_pwd)
    from jupyterhub.objects import Hub

    s = sp.MppSlurmSpawner(
        user=FakeUser(),
        hub=Hub(),
        partitions=["lab", "debug"],
        req_qos="lab-interactive",
        index_url="http://pypi:8080/simple/",
        base_python="/usr/bin/python3.12",
    )
    s.set_platform_context(
        policy={
            "max_cores": 8,
            "max_memory_gb": 24,
            "max_hours": 8,
            "cores_per_node": 16,
        },
        identity={"uid": 5001, "gid": 5001, "home": "/shared/home/alice"},
    )
    return s


def test_resolve_options_sets_slurm_request(spawner):
    spawner.user_options = {"profile": "large", "partition": "debug"}
    prof = spawner.resolve_options()
    assert prof["cores"] == 8
    assert (
        spawner.req_nprocs,
        spawner.req_memory,
        spawner.req_runtime,
        spawner.req_partition,
    ) == ("8", "24576M", "08:00:00", "debug")
    assert spawner.user_options == {"profile": "large", "partition": "debug"}
    spawner.user_options = {}
    assert (
        spawner.resolve_options()["name"] == "small" and spawner.req_partition == "lab"
    )


@pytest.mark.parametrize(
    "opts",
    [
        {"profile": "huge"},
        {"profile": "small", "partition": "gpu"},
        {"profile": "small", "partition": "lab; scancel -u root"},
        {"profile": "small$(id)"},
    ],
)
def test_resolve_options_refuses_anything_not_offered(spawner, opts):
    spawner.user_options = opts
    with pytest.raises(sp.SpawnRefused):
        spawner.resolve_options()


def test_identity_checks(spawner, monkeypatch):
    spawner.check_identity()
    spawner.set_platform_context(policy={}, identity={"uid": 6000, "gid": 5001})
    with pytest.raises(sp.SpawnRefused, match="does not match"):
        spawner.check_identity()
    monkeypatch.setattr(
        sp,
        "pwd",
        types.SimpleNamespace(
            getpwnam=lambda n: Passwd(n, "x", 0, 0, "", "/root", "/bin/bash")
        ),
    )
    spawner.set_platform_context(policy={}, identity={})
    with pytest.raises(sp.SpawnRefused, match="system account"):
        spawner.check_identity()

    def missing(name):
        raise KeyError(name)

    monkeypatch.setattr(sp, "pwd", types.SimpleNamespace(getpwnam=missing))
    with pytest.raises(sp.SpawnRefused, match="not known"):
        spawner.check_identity()


def test_batch_script_and_commands(spawner):
    spawner.user_options = {"profile": "medium", "partition": "lab"}
    spawner.resolve_options()
    subvars = spawner.get_req_subvars()
    subvars["cmd"] = "batchspawner-singleuser jupyterhub-singleuser"
    subvars.update(spawner.user_options)
    script = run(spawner._get_batch_script(**subvars))
    for line in (
        "#SBATCH --job-name=jhub-alice",
        "#SBATCH --cpus-per-task=4",
        "#SBATCH --mem=16384M",
        "#SBATCH --time=08:00:00",
        "#SBATCH --partition=lab",
        "#SBATCH --qos=lab-interactive",
        "#SBATCH --chdir=/shared/home/alice",
        'source "/shared/sw/jupyter/current/venv/bin/activate"',
        "batchspawner-singleuser jupyterhub-singleuser",
    ):
        assert line in script, line
    assert "{{" not in script and "{%" not in script
    assert spawner.batch_submit_cmd == "/usr/bin/sbatch --parsable"
    assert spawner.exec_prefix == "sudo -E -u {username}"
    env = spawner.get_env()
    assert env["MPP_PROJECTS_ROOT"] == "/shared/home/alice/mpp/projects"
    assert (
        env["MPP_INDEX_URL"] == "http://pypi:8080/simple/"
        and env["MPP_BASE_PYTHON"] == "/usr/bin/python3.12"
    )


def test_options_form_uses_the_policy_saved_at_login(monkeypatch):
    monkeypatch.setattr(
        sp,
        "pwd",
        types.SimpleNamespace(
            getpwnam=lambda n: Passwd(n, "x", 5001, 5001, "", f"/home/{n}", "/bin/bash")
        ),
    )
    s = sp.MppSlurmSpawner(
        user=FakeUser(
            {"policy": {"max_cores": 16, "max_memory_gb": 28, "max_hours": 8}}
        )
    )
    form = run(s.options_form(s))
    assert "Whole node: 16 cores" in form


# --- authenticator --------------------------------------------------------------------
class FakeAPI:
    def __init__(self, **replies):
        self.replies = replies
        self.calls = []

    async def _reply(self, name, *args):
        self.calls.append((name, args))
        reply = self.replies[name]
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def redeem(self, ticket):
        return await self._reply("redeem", ticket)

    async def user(self, name):
        return await self._reply("user", name)

    async def renew(self, token):
        return await self._reply("renew", token)

    async def policy(self):
        return await self._reply("policy")

    async def revoke(self, name):
        return await self._reply("revoke", name)


USER_INFO = {
    "name": "alice",
    "uid": 5001,
    "gid": 5001,
    "home": "/shared/home/alice",
    "admin": False,
    "allowed": True,
    "reason": "",
    "platform_user_id": "u1",
    "platform_username": "alice",
}


def authenticator(api) -> hub_auth.MppAuthenticator:
    a = hub_auth.MppAuthenticator(
        platform_api_url="https://p.example.org/api/v1",
        platform_lab_url="https://p.example.org/lab",
    )
    a.api = api
    return a


def test_authenticate_with_a_ticket():
    api = FakeAPI(
        redeem=(
            200,
            {
                "user": USER_INFO,
                "token": "mpt_x",
                "token_expires_at": "later",
                "policy": {"max_cores": 4},
            },
        )
    )
    result = run(authenticator(api).authenticate(None, {"ticket": "t1"}))
    assert result["name"] == "alice" and result["admin"] is False
    assert (
        result["auth_state"]["token"] == "mpt_x" and result["auth_state"]["uid"] == 5001
    )
    assert api.calls == [("redeem", ("t1",))]


@pytest.mark.parametrize(
    "reply",
    [
        (403, {"error": {"code": "invalid_ticket", "message": "The link has expired"}}),
        (
            200,
            {
                "user": {**USER_INFO, "allowed": False, "reason": "locked"},
                "token": "mpt_x",
            },
        ),
        (200, {"user": {**USER_INFO, "name": "Root;rm"}, "token": "mpt_x"}),
        PlatformUnavailable("down"),
    ],
)
def test_authenticate_refusals(reply):
    a = authenticator(FakeAPI(redeem=reply))
    assert run(a.authenticate(None, {"ticket": "t1"})) is None
    assert run(a.authenticate(None, {"ticket": ""})) is None
    if isinstance(reply, tuple) and reply[0] == 403:
        assert "expired" in a.last_refusal("t1")


def test_origin_check():
    a = authenticator(FakeAPI())
    assert a.origin_allowed("https://p.example.org", None)
    assert a.origin_allowed(None, "https://p.example.org/lab")
    assert not a.origin_allowed("https://evil.example.org", None)
    assert not a.origin_allowed("null", None) and not a.origin_allowed(None, None)
    a.platform_origin = "https://platform.example.org"
    assert a.origin_allowed("https://platform.example.org", None)


def test_refresh_user():
    user = FakeUser()
    assert run(
        authenticator(
            FakeAPI(user=(200, {"user": {**USER_INFO, "admin": True}}))
        ).refresh_user(user)
    ) == {"admin": True}
    assert (
        run(
            authenticator(
                FakeAPI(user=(200, {"user": {**USER_INFO, "allowed": False}}))
            ).refresh_user(user)
        )
        is False
    )
    assert run(authenticator(FakeAPI(user=(404, {}))).refresh_user(user)) is False
    assert (
        run(authenticator(FakeAPI(user=PlatformUnavailable("x"))).refresh_user(user))
        is True
    )


def test_pre_spawn_start_renews_the_token(spawner):
    api = FakeAPI(
        renew=(200, {"token": "mpt_new", "token_expires_at": "t"}),
        policy=(200, {"policy": {"max_cores": 2, "max_memory_gb": 8, "max_hours": 4}}),
    )
    user = FakeUser(
        {"token": "mpt_old", "uid": 5001, "gid": 5001, "home": "/shared/home/alice"}
    )
    run(authenticator(api).pre_spawn_start(user, spawner))
    assert spawner.environment["MPP_PLATFORM_TOKEN"] == "mpt_new"
    assert spawner.environment["MPP_PLATFORM_API_URL"] == "https://p.example.org/api/v1"
    assert user.saved["token"] == "mpt_new" and spawner.mpp_policy["max_cores"] == 2
    assert [p["name"] for p in spawner._offer()] == ["small"]


def test_pre_spawn_start_refusals(spawner):
    with pytest.raises(web.HTTPError) as err:
        run(authenticator(FakeAPI()).pre_spawn_start(FakeUser({}), spawner))
    assert err.value.status_code == 403
    api = FakeAPI(
        renew=(403, {"error": {"message": "Your Unix account is locked"}}),
        policy=(200, {}),
    )
    with pytest.raises(web.HTTPError) as err:
        run(authenticator(api).pre_spawn_start(FakeUser({"token": "mpt_old"}), spawner))
    assert "locked" in err.value.log_message


def test_hub_config_template_parses():
    source = (ROOT / "jupyter" / "config" / "jupyterhub_config.py.template").read_text(
        encoding="utf-8"
    )
    compile(source, "jupyterhub_config.py", "exec")
    assert (
        "MPP_HUB_SECRET" in source and "c.MppAuthenticator.platform_api_url" in source
    )
