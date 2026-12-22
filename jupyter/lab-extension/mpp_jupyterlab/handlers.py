"""HTTP API of the server extension, under ``<base_url>/mpp/api/`` (Jupyter login +
XSRF required)."""

from __future__ import annotations

import json
import re
import sys
import uuid

import tornado.web
from jupyter_server.base.handlers import APIHandler
from jupyter_server.utils import url_path_join

from . import hpc, projects, results
from .envs import EnvBusy, EnvError, ProjectEnv
from .package_index import IndexError_
from .platform_client import PlatformError

PROJECT = r"(?P<project>[a-z0-9][a-z0-9-]{0,49})"


class MppHandler(APIHandler):
    @property
    def mpp(self):
        return self.settings["mpp"]

    def body(self) -> dict:
        try:
            data = json.loads(self.request.body or b"{}")
        except ValueError:
            raise tornado.web.HTTPError(400, "Invalid JSON.") from None
        if not isinstance(data, dict):
            raise tornado.web.HTTPError(400, "Expected a JSON object.")
        return data

    def fail(self, status: int, message: str, code: str = "error") -> None:
        self.set_status(status)
        self.finish(json.dumps({"error": {"code": code, "message": message}}))

    def write_error(self, status_code, **kwargs):
        exc = kwargs.get("exc_info", (None, None, None))[1]
        message = getattr(exc, "log_message", None) or self._reason
        self.finish(json.dumps({"error": {"code": "error", "message": message}}))

    def guarded(self, fn, *args, **kwargs):
        """Run ``fn`` and map known errors to clean JSON responses."""
        try:
            return fn(*args, **kwargs)
        except EnvBusy as exc:
            self.fail(409, str(exc), "busy")
        except (projects.ProjectError, EnvError, ValueError) as exc:
            self.fail(400, str(exc), "invalid")
        except IndexError_ as exc:
            self.fail(503, str(exc), "index_unavailable")
        except KeyError:
            self.fail(404, "Not found.", "not_found")
        return None

    def env(self, project: str) -> ProjectEnv:
        path = projects.find_project(self.mpp.projects_root, project)
        return ProjectEnv(
            path,
            self.mpp.index,
            base_python=self.mpp.base_python,
            max_env_mb=self.mpp.max_env_mb,
            timeout=self.mpp.op_timeout,
            audit=self.mpp.audit_event,
        )


class HealthHandler(MppHandler):
    @tornado.web.authenticated
    def get(self):
        self.finish(
            json.dumps(
                {
                    "status": "ok",
                    "platform_connected": self.mpp.platform.configured,
                    "index_url": self.mpp.index.index_url,
                }
            )
        )


class ConfigHandler(MppHandler):
    @tornado.web.authenticated
    def get(self):
        self.finish(
            json.dumps(
                {
                    "platform_connected": self.mpp.platform.configured,
                    "platform_url": self.mpp.platform_web_url,
                    "index_url": self.mpp.index.index_url,
                    "projects_root": str(self.mpp.projects_root),
                    "projects_dir_rel": self.mpp.projects_dir_rel,
                    "python": ".".join(map(str, sys.version_info[:3])),
                }
            )
        )


class ProjectsHandler(MppHandler):
    @tornado.web.authenticated
    def get(self):
        self.finish(
            json.dumps({"projects": projects.list_projects(self.mpp.projects_root)})
        )

    @tornado.web.authenticated
    def post(self):
        data = self.body()
        created = self.guarded(
            projects.create_project,
            self.mpp.projects_root,
            data.get("name"),
            data.get("template") or "blank",
        )
        if created is not None:
            self.mpp.audit_event(
                "project.create",
                {"project": created["slug"], "template": created["template"]},
            )
            self.set_status(201)
            rel = self.mpp.projects_dir_rel
            parts = (rel, created["slug"], "notebooks", "start.ipynb")
            start = "/".join(p for p in parts if p) if rel is not None else ""
            self.finish(json.dumps({"project": created, "open": start}))


class EnvHandler(MppHandler):
    @tornado.web.authenticated
    def get(self, project):
        status = self.guarded(lambda: self.env(project).status())
        if status is not None:
            self.finish(json.dumps(status))

    @tornado.web.authenticated
    def post(self, project):
        data = self.body()
        op_id = self.guarded(
            lambda: self.env(project).start(
                str(data.get("op") or ""), data.get("packages") or []
            )
        )
        if op_id is not None:
            self.set_status(202)
            self.finish(json.dumps({"op_id": op_id}))


class EnvOpHandler(MppHandler):
    @tornado.web.authenticated
    def get(self, project, op_id):
        status = self.guarded(lambda: self.env(project).op_status(op_id))
        if status is not None:
            self.finish(json.dumps(status))


class InstalledHandler(MppHandler):
    @tornado.web.authenticated
    def get(self, project):
        installed = self.guarded(lambda: self.env(project).installed())
        if installed is not None:
            self.finish(json.dumps({"packages": installed}))


class SearchHandler(MppHandler):
    @tornado.web.authenticated
    def get(self):
        try:
            offset = int(self.get_argument("offset", "0"))
            limit = min(max(int(self.get_argument("limit", "50")), 1), 200)
        except ValueError:
            self.fail(400, "offset and limit must be numbers")
            return
        page = self.guarded(
            self.mpp.index.browse, self.get_argument("q", "")[:100], offset, limit
        )
        if page is not None:
            self.finish(json.dumps(page))


class VersionsHandler(MppHandler):
    @tornado.web.authenticated
    def get(self, name):
        from packaging.tags import sys_tags

        python = ".".join(map(str, sys.version_info[:3]))
        versions = self.guarded(self.mpp.index.versions, name, python, sys_tags())
        if versions is not None:
            project = self.mpp.index.project(name)
            self.finish(
                json.dumps(
                    {
                        "name": project["name"],
                        "summary": project.get("summary"),
                        "versions": versions,
                    }
                )
            )


class SharedEnvsHandler(MppHandler):
    @tornado.web.authenticated
    def get(self):
        root = self.mpp.shared_envs_root
        envs = []
        if root and root.is_dir():
            for entry in sorted(root.iterdir()):
                if (entry / "bin" / "python").exists() or (
                    entry / "Scripts" / "python.exe"
                ).exists():
                    info = entry / "mpp-env.json"
                    meta = (
                        json.loads(info.read_text(encoding="utf-8"))
                        if info.is_file()
                        else {}
                    )
                    envs.append(
                        {
                            "name": entry.name,
                            "kernel": meta.get("kernel", f"mpp-shared-{entry.name}"),
                            "description": meta.get("description", ""),
                        }
                    )
        self.finish(json.dumps({"environments": envs}))


class JobsHandler(MppHandler):
    @tornado.web.authenticated
    def get(self):
        self.finish(json.dumps(hpc.my_jobs(self.mpp.slurm_bin)))


class PlatformProxyHandler(MppHandler):
    async def _forward(self, method: str, path: str):
        try:
            status, body = await self.mpp.platform.request(
                method,
                path,
                query=self.request.query,
                body=self.request.body if method != "GET" else None,
                headers={
                    "Content-Type": self.request.headers.get(
                        "Content-Type", "application/json"
                    ),
                    "Idempotency-Key": self.request.headers.get("Idempotency-Key", ""),
                },
            )
        except PlatformError as exc:
            return self.fail(exc.status, str(exc), "platform")
        self.set_status(status)
        self.set_header("Content-Type", "application/json")
        self.finish(body)

    @tornado.web.authenticated
    async def get(self, path):
        await self._forward("GET", path)

    @tornado.web.authenticated
    async def post(self, path):
        await self._forward("POST", path)


class ResultsImportHandler(MppHandler):
    @tornado.web.authenticated
    async def post(self, project, calculation_id):
        path = self.guarded(projects.find_project, self.mpp.projects_root, project)
        if path is None:
            return
        if not results.CALC_ID.match(calculation_id):
            return self.fail(400, "Invalid calculation id.", "invalid")
        client = self.mpp.platform
        try:
            overview = await client.json(
                "GET", f"calculations/{calculation_id}/results/"
            )
            dos = (await client.json("GET", f"calculations/{calculation_id}/dos/")).get(
                "items", []
            )
            bands = (
                await client.json("GET", f"calculations/{calculation_id}/bands/")
            ).get("items", [])
        except PlatformError as exc:
            return self.fail(exc.status, str(exc), "platform")
        written = results.write_bundle(
            path, calculation_id, results.bundle(calculation_id, overview, dos, bands)
        )
        meta = json.loads((path / projects.PROJECT_FILE).read_text(encoding="utf-8"))
        connected = sorted(
            set(meta.get("connected_calculations", [])) | {calculation_id}
        )
        projects.update_meta(path, connected_calculations=connected)
        self.mpp.audit_event(
            "results.import", {"project": project, "calculation_id": calculation_id}
        )
        self.finish(json.dumps({"files": written}))


class SubmitHandler(MppHandler):
    """Simulation Center: submit a calculation through the platform (its policies,
    approval and quotas apply)."""

    @tornado.web.authenticated
    async def post(self, project):
        path = self.guarded(projects.find_project, self.mpp.projects_root, project)
        if path is None:
            return
        request = self.body().get("request")
        if not isinstance(request, dict):
            return self.fail(400, "Missing calculation request.", "invalid")
        key = (
            re.sub(
                r"[^A-Za-z0-9_-]", "", self.request.headers.get("Idempotency-Key", "")
            )[:100]
            or uuid.uuid4().hex
        )
        try:
            body = await self.mpp.platform.json(
                "POST",
                "calculations/submit/",
                body=json.dumps(request).encode(),
                headers={"Content-Type": "application/json", "Idempotency-Key": key},
            )
        except PlatformError as exc:
            return self.fail(exc.status, str(exc), "platform")
        calc = body.get("calculation") or {}
        meta = json.loads((path / projects.PROJECT_FILE).read_text(encoding="utf-8"))
        watched = sorted(
            set(meta.get("submitted_calculations", []))
            | {calc.get("calculation_id")} - {None}
        )
        projects.update_meta(path, submitted_calculations=watched)
        self.mpp.audit_event(
            "calculation.submit",
            {"project": project, "calculation_id": calc.get("calculation_id")},
        )
        self.set_status(201 if body.get("created") else 200)
        self.finish(json.dumps(body))


def setup_handlers(web_app, mpp) -> None:
    base = url_path_join(web_app.settings["base_url"], "mpp", "api")
    web_app.settings["mpp"] = mpp
    routes = [
        (r"/health", HealthHandler),
        (r"/config", ConfigHandler),
        (r"/projects", ProjectsHandler),
        (rf"/projects/{PROJECT}/env", EnvHandler),
        (rf"/projects/{PROJECT}/env/ops/(?P<op_id>[0-9a-f-]{{1,40}})", EnvOpHandler),
        (rf"/projects/{PROJECT}/env/installed", InstalledHandler),
        (
            rf"/projects/{PROJECT}/results/(?P<calculation_id>[A-Za-z0-9_-]{{1,64}})",
            ResultsImportHandler,
        ),
        (rf"/projects/{PROJECT}/submit", SubmitHandler),
        (r"/packages/search", SearchHandler),
        (r"/packages/(?P<name>[A-Za-z0-9._-]{1,100})", VersionsHandler),
        (r"/shared-environments", SharedEnvsHandler),
        (r"/hpc/jobs", JobsHandler),
        (r"/platform/(?P<path>.*)", PlatformProxyHandler),
    ]
    web_app.add_handlers(
        ".*$", [(url_path_join(base, pattern), handler) for pattern, handler in routes]
    )
