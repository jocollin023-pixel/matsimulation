"""MppSlurmSpawner: one JupyterLab per user, as a Slurm job on a compute node, running
as the user's Unix account.

Built on BatchSpawner's SlurmSpawner (``sudo -E -u <user> sbatch``; the sudoers rule in
hpc/admin/ allows only sbatch/squeue/scancel and only as members of the lab group). On
top of it:

* **Profiles** (cores, memory, hours) offered in the spawn form are capped by the
  platform's lab policy (sent by the authenticator at spawn time) and by the node size
  (16 cores; 32 GB minus ``memory_reserve_gb``). Only listed profiles and partitions are
  accepted. Every value that reaches the shell command or the batch script is checked
  here, because BatchSpawner formats them into a shell command line.
* **Identity**: before submitting, the hub resolves the user (``getpwnam``, through LDAP
  like every node) and refuses if the UID differs from the one the platform created, or
  if the account is a system account.
* JupyterLab runs from the shared Jupyter environment (``req_jupyter_env``). The project
  and package settings (``MPP_*``) are passed in the job's environment.
"""

from __future__ import annotations

import html
import math
import re
from typing import Any

from traitlets import Dict as TDict
from traitlets import Float, Integer, Unicode, default
from traitlets import List as TList

from . import BATCH_SCRIPT

try:  # batchspawner needs pwd (Linux); the tests provide a stand-in
    import pwd
except ImportError:  # pragma: no cover - Windows development machines
    pwd = None  # type: ignore[assignment]

from batchspawner import SlurmSpawner  # noqa: E402

UNIX_NAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
SLURM_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
DEFAULT_PROFILES = [
    {
        "name": "small",
        "label": "Small: 2 cores, 8 GB, 4 h",
        "cores": 2,
        "memory_gb": 8,
        "hours": 4,
    },
    {
        "name": "medium",
        "label": "Medium: 4 cores, 16 GB, 8 h",
        "cores": 4,
        "memory_gb": 16,
        "hours": 8,
    },
    {
        "name": "large",
        "label": "Large: 8 cores, 24 GB, 8 h",
        "cores": 8,
        "memory_gb": 24,
        "hours": 8,
    },
    {
        "name": "node",
        "label": "Whole node: 16 cores, 28 GB, 8 h",
        "cores": 16,
        "memory_gb": 28,
        "hours": 8,
    },
]
FALLBACK_POLICY = {
    "max_cores": 4,
    "max_memory_gb": 16.0,
    "max_hours": 8.0,
    "cores_per_node": 16,
}


class SpawnRefused(RuntimeError):
    """Shown to the user by JupyterHub as the spawn failure message."""


def limits(
    policy: dict | None, node_cores: int, node_memory_gb: float, reserve_gb: float
) -> dict[str, float]:
    p = {**FALLBACK_POLICY, **(policy or {})}
    return {
        "cores": int(
            min(p["max_cores"], p.get("cores_per_node") or node_cores, node_cores)
        ),
        "memory_gb": float(min(p["max_memory_gb"], node_memory_gb - reserve_gb)),
        "hours": float(p["max_hours"]),
    }


def allowed_profiles(profiles: list[dict], lim: dict[str, float]) -> list[dict]:
    """Profiles within the limits; a profile above them is offered cut down to the
    limits (never above)."""
    out, seen = [], set()
    for prof in profiles:
        cores = max(1, min(int(prof["cores"]), int(lim["cores"])))
        mem = max(0.5, min(float(prof["memory_gb"]), lim["memory_gb"]))
        hours = max(0.25, min(float(prof["hours"]), lim["hours"]))
        key = (cores, mem, hours)
        if key in seen:
            continue
        seen.add(key)
        capped = key != (
            int(prof["cores"]),
            float(prof["memory_gb"]),
            float(prof["hours"]),
        )
        label = prof.get("label") or prof["name"]
        if capped:
            label = (
                f"{prof['name'].capitalize()}: {cores} cores, {mem:g} GB, {hours:g} h"
                " (limited by policy)"
            )
        out.append(
            {
                "name": prof["name"],
                "label": label,
                "cores": cores,
                "memory_gb": mem,
                "hours": hours,
            }
        )
    return out


def slurm_time(hours: float) -> str:
    minutes = int(math.ceil(hours * 60))
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def render_form(profiles: list[dict], partitions: list[str]) -> str:
    opts = "\n".join(
        f'<option value="{html.escape(p["name"])}"{" selected" if i == 0 else ""}>'
        f'{html.escape(p["label"])}</option>'
        for i, p in enumerate(profiles)
    )
    form = (
        '<label for="mpp-profile">Session size</label>\n<select class="form-control"'
        f' name="profile" id="mpp-profile">{opts}</select>\n'
    )
    if len(partitions) > 1:
        parts = "\n".join(
            f'<option value="{html.escape(p)}">{html.escape(p)}</option>'
            for p in partitions
        )
        form += (
            '<label for="mpp-partition">Partition</label>\n<select'
            ' class="form-control" name="partition"'
            f' id="mpp-partition">{parts}</select>\n'
        )
    form += (
        '<p class="help-block">Your JupyterLab runs as a Slurm job on a compute node,'
        " as your own Unix account. Large calculations should be submitted as separate"
        " jobs from the Simulation Center.</p>"
    )
    return form


class MppSlurmSpawner(SlurmSpawner):
    profiles = TList(
        TDict(),
        default_value=DEFAULT_PROFILES,
        config=True,
        help="Session profiles: name, label, cores, memory_gb, hours",
    )
    partitions = TList(
        Unicode(),
        default_value=["lab"],
        config=True,
        help="Partitions sessions may use; the first is the default",
    )
    node_cores = Integer(16, config=True)
    node_memory_gb = Float(32.0, config=True)
    memory_reserve_gb = Float(
        4.0, config=True, help="Memory of a node never given to a session"
    )
    min_uid = Integer(
        1000, config=True, help="Never start servers for accounts below this UID"
    )
    slurm_bin = Unicode("/usr/bin", config=True)
    req_jupyter_env = Unicode(
        "/shared/sw/jupyter/current/venv",
        config=True,
        help="The shared Jupyter environment (same path on every node)",
    )
    index_url = Unicode(
        "", config=True, help="Private PyPI simple index (MPP_INDEX_URL)"
    )
    shared_envs_root = Unicode(
        "", config=True, help="Admin-managed shared environments (MPP_SHARED_ENVS)"
    )
    base_python = Unicode(
        "", config=True, help="Interpreter for project environments (MPP_BASE_PYTHON)"
    )
    projects_dir = Unicode(
        "mpp/projects",
        config=True,
        help="Projects folder, relative to the home directory",
    )

    @default("batch_script")
    def _batch_script_default(self):
        with open(BATCH_SCRIPT, encoding="utf-8") as fh:
            return fh.read()

    @default("batch_submit_cmd")
    def _submit_default(self):
        return f"{self.slurm_bin}/sbatch --parsable"

    @default("batch_query_cmd")
    def _query_default(self):
        return f"{self.slurm_bin}/squeue -h -j {{job_id}} -o '%T %B'"

    @default("batch_cancel_cmd")
    def _cancel_default(self):
        return f"{self.slurm_bin}/scancel {{job_id}}"

    @default("req_homedir")
    def _homedir_default(self):
        return self._passwd().pw_dir

    @default("default_url")
    def _default_url(self):
        return "/lab"

    @default("start_timeout")
    def _start_timeout(self):
        return 600  # includes waiting in the Slurm queue

    @default("http_timeout")
    def _http_timeout(self):
        return 300

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.mpp_policy: dict | None = None
        self.mpp_identity: dict | None = None

    # --- called by the authenticator --------------------------------------------------
    def set_platform_context(self, *, policy: dict, identity: dict) -> None:
        self.mpp_policy = policy or None
        self.mpp_identity = identity or None

    # --- form -------------------------------------------------------------------------
    def _offer(self) -> list[dict]:
        lim = limits(
            self.mpp_policy,
            self.node_cores,
            self.node_memory_gb,
            self.memory_reserve_gb,
        )
        return allowed_profiles(self.profiles, lim)

    @default("options_form")
    def _options_form_default(self):
        async def form(spawner):
            # the form is shown before pre_spawn_start: use the policy saved at login
            # (refreshed at spawn)
            if spawner.mpp_policy is None and hasattr(spawner.user, "get_auth_state"):
                state = await spawner.user.get_auth_state() or {}
                spawner.mpp_policy = state.get("policy") or None
            return render_form(spawner._offer(), list(spawner.partitions))

        return form

    def options_from_form(self, formdata: dict[str, list[str]]) -> dict[str, str]:
        return {
            "profile": (formdata.get("profile") or [""])[0][:40],
            "partition": (formdata.get("partition") or [""])[0][:64],
        }

    def resolve_options(self) -> dict[str, Any]:
        """Validate user_options against the offered profiles and partitions; set the
        req_* traits."""
        offered = self._offer()
        if not offered:
            raise SpawnRefused("No session size is available under the current policy.")
        opts = self.user_options or {}
        name = opts.get("profile") or offered[0]["name"]
        profile = next((p for p in offered if p["name"] == name), None)
        if profile is None:
            raise SpawnRefused(f"Unknown session size {name!r}.")
        partitions = [p for p in self.partitions if SLURM_NAME.match(p)]
        partition = opts.get("partition") or (partitions[0] if partitions else "")
        if partitions and partition not in partitions:
            raise SpawnRefused(
                f"Partition {partition!r} is not available for JupyterLab."
            )
        if self.req_qos and not SLURM_NAME.match(self.req_qos):
            raise SpawnRefused("Invalid QOS configured.")
        self.req_nprocs = str(profile["cores"])
        self.req_memory = f"{int(profile['memory_gb'] * 1024)}M"
        self.req_runtime = slurm_time(profile["hours"])
        self.req_partition = partition
        # BatchSpawner merges user_options into the template variables: keep only
        # validated values.
        self.user_options = {"profile": profile["name"], "partition": partition}
        return profile

    # --- identity ---------------------------------------------------------------------
    def _passwd(self):
        if pwd is None:
            raise SpawnRefused("This hub must run on Linux.")
        name = self.user.name
        if not UNIX_NAME.match(name):
            raise SpawnRefused("Invalid user name.")
        try:
            return pwd.getpwnam(name)
        except KeyError:
            raise SpawnRefused(
                f"The Unix account {name!r} is not known on the hub host (LDAP)."
            ) from None

    def check_identity(self) -> None:
        entry = self._passwd()
        if entry.pw_uid < self.min_uid:
            raise SpawnRefused("JupyterLab cannot run as a system account.")
        ident = self.mpp_identity or {}
        if ident.get("uid") is not None and int(ident["uid"]) != entry.pw_uid:
            raise SpawnRefused(
                "Your Unix account does not match the platform's records; contact an"
                " administrator."
            )
        if ident.get("gid") is not None and int(ident["gid"]) != entry.pw_gid:
            raise SpawnRefused(
                "Your Unix group does not match the platform's records; contact an"
                " administrator."
            )

    # --- environment and start --------------------------------------------------------
    def get_env(self) -> dict[str, str]:
        env = super().get_env()
        home = self.req_homedir
        env.update(
            {
                k: v
                for k, v in {
                    "MPP_PROJECTS_ROOT": f"{home}/{self.projects_dir}".rstrip("/"),
                    "MPP_INDEX_URL": self.index_url,
                    "MPP_SHARED_ENVS": self.shared_envs_root,
                    "MPP_BASE_PYTHON": self.base_python,
                }.items()
                if v
            }
        )
        return env

    async def start(self):
        self.check_identity()
        self.resolve_options()
        self.log.info(
            "Starting JupyterLab for %s: %s cores, %s, %s on %s",
            self.user.name,
            self.req_nprocs,
            self.req_memory,
            self.req_runtime,
            self.req_partition or "the default partition",
        )
        return await super().start()
