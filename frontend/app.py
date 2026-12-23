"""Dash application factory and development entry point.

python -m frontend.app                          # development server
gunicorn "frontend.app:create_app().server"     # production (from the project root)
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    # Crystal Toolkit / pymatgen imports take ~10 s (over a minute on a cold start), so
    # say we are alive.
    print(
        "Starting the frontend (loading Crystal Toolkit and pymatgen, this can take a"
        " while)...",
        flush=True,
    )

import dash
from flask import Flask, abort, redirect

from frontend import services
from frontend.components import structure_viewer
from frontend.components.common import JOB_URL_PREFIX, job_url
from frontend.config import FrontendSettings, load_settings, set_settings
from frontend.downloads import init_downloads
from frontend.lab_ws import init_lab_ws
from frontend.layouts.shell import serve_layout
from frontend.pages import (
    account,
    auth_pages,
    batches,
    calculation_detail,
    cluster,
    dashboard,
    jobs,
    lab,
    landing,
    messages,
    not_found,
    projects,
    results_browser,
    submit,
    tools,
    workflows,
)
from frontend.pages import admin as admin_pages
from frontend.security import init_security
from frontend.theme import register as register_plot_theme
from frontend.user_docs import init_user_docs

ASSETS = Path(__file__).resolve().parent / "assets"
_CALCULATION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# (module key, path, title, layout). Explicit registration: no folder auto-discovery.
PAGES = [
    ("landing", "/", "Home", landing.layout),
    ("dashboard", "/dashboard", "Dashboard", dashboard.layout),
    ("login", "/login", "Log in", auth_pages.login_layout),
    ("register", "/register", "Register", auth_pages.register_layout),
    ("projects", "/projects", "Projects", projects.list_layout),
    ("submit", "/submit", "Submit", submit.layout),
    ("jobs", "/jobs", "My jobs", jobs.layout),
    ("batches", "/batches", "Batches", batches.list_layout),
    ("results_browser", "/results", "Results", results_browser.layout),
    ("workflows", "/workflows", "Custom workflows", workflows.list_layout),
    ("tools", "/tools", "Tools", tools.layout),
    ("cluster", "/cluster", "Cluster status", cluster.layout),
    ("account", "/account", "Account", account.layout),
    ("messages", "/messages", "Messages", messages.inbox_layout),
    ("not_found_404", "/404", "Not found", not_found.layout),
]


def _job_title(calculation_id: str | None = None, **_) -> str:
    """Browser title of a job page: the calculation id, then the site."""
    job = f"Job {calculation_id}" if calculation_id else "Job"
    return f"{job} · Materials Modeling Platform"


def init_legacy_redirects(server: Flask) -> None:
    """Job pages moved from /calculations/<id> to /jobs/<id>; old links (bookmarks,
    messages) keep working."""

    @server.get("/calculations/<calculation_id>")
    def legacy_calculation_page(calculation_id: str):
        if not _CALCULATION_ID.match(calculation_id):
            abort(404)
        return redirect(job_url(calculation_id), code=301)


def create_app(settings: FrontendSettings | None = None) -> dash.Dash:
    settings = settings or load_settings()
    set_settings(settings)
    register_plot_theme()

    server = Flask(__name__)
    init_security(server, settings)
    # an administrator's role change applies within a minute
    services.init_user_refresh(server)
    init_downloads(server)
    init_user_docs(server)
    init_legacy_redirects(server)
    init_lab_ws(server)

    app = dash.Dash(
        __name__,
        server=server,
        use_pages=True,
        pages_folder="",
        assets_folder=str(ASSETS),
        # Served, but not added to every page: the Python Lab loads Monaco on demand
        # (assets/vendor/monaco).
        assets_path_ignore=["vendor"],
        title="Materials Modeling Platform",
        # page components exist only on their own page
        suppress_callback_exceptions=True,
        serve_locally=True,  # no CDN dependency on the head node
    )
    for module, path, title, layout in PAGES:
        dash.register_page(
            module,
            path=path,
            title=f"{title} · Materials Modeling Platform",
            name=title,
            layout=layout,
        )
    dash.register_page(
        "calculation_detail",
        path_template=f"{JOB_URL_PREFIX}/<calculation_id>",
        title=_job_title,
        name="Job",
        layout=calculation_detail.layout,
    )
    dash.register_page(
        "project_detail",
        path_template="/projects/<project_id>",
        title="Project · Materials Modeling Platform",
        name="Project",
        layout=projects.detail_layout,
    )
    dash.register_page(
        "batch_detail",
        path_template="/batches/<batch_id>",
        title="Batch · Materials Modeling Platform",
        name="Batch",
        layout=batches.detail_layout,
    )
    dash.register_page(
        "workflow_editor",
        path_template="/workflows/<workflow_id>",
        title="Workflow · Materials Modeling Platform",
        name="Workflow",
        layout=workflows.editor_layout,
    )
    dash.register_page(
        "lab",
        path="/lab",
        title="Python Lab · Materials Modeling Platform",
        name="Python Lab",
        layout=lab.layout,
    )
    dash.register_page(
        "lab_notebook",
        path_template="/lab/<notebook_id>",
        title="Python Lab · Materials Modeling Platform",
        name="Python Lab",
        layout=lab.layout,
    )
    dash.register_page(
        "message_thread",
        path_template="/messages/<conversation_id>",
        title="Conversation · Materials Modeling Platform",
        name="Conversation",
        layout=messages.thread_layout,
    )
    # Administrator interface (webapp.md 5); the backend enforces the administrator
    # role.
    for module, path, title, layout in admin_pages.ADMIN_PAGES:
        dash.register_page(
            module,
            path=path,
            title=f"{title} · Materials Modeling Platform",
            name=title,
            layout=layout,
        )
    dash.register_page(
        "admin_user_detail",
        path_template="/admin/users/<user_id>",
        title="User · Materials Modeling Platform",
        name="User",
        layout=admin_pages.user_detail_layout,
    )
    app.layout = serve_layout

    import frontend.callbacks  # noqa: F401  (registers callbacks)

    structure_viewer.install(app)

    return app


def _use_reloader(settings: FrontendSettings) -> bool:
    """Werkzeug's auto-reloader fails on Windows (WinError 10038 when the child process
    re-opens the listening socket), so it is off there unless FRONTEND_RELOAD=true."""
    value = os.environ.get("FRONTEND_RELOAD", "").strip().lower()
    if value:
        return value in {"1", "true", "yes", "on"}
    return settings.debug and sys.platform != "win32"


def main() -> None:
    settings = load_settings()
    app = create_app(settings)
    # dev_tools_disable_version_check: the debug tools would otherwise call
    # dash-version.plotly.com; the platform must work without internet access.
    app.run(
        host=settings.host,
        port=settings.port,
        debug=settings.debug,
        use_reloader=_use_reloader(settings),
        dev_tools_disable_version_check=True,
    )


if __name__ == "__main__":
    main()
