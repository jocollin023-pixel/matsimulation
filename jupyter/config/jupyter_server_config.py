# Single-user JupyterLab server configuration for the Python Lab (installed into the shared Jupyter environment:
# <env>/etc/jupyter/jupyter_server_config.py). JupyterLab's own features (notebooks, terminal, file browser,
# kernels) stay as they are; mpp-jupyterlab adds the platform panels.
#
# Values marked CHANGE come from the assessment (docs/project overview/deployment-variables.md, section 7).
import os

c = get_config()  # noqa: F821

# mpp-jupyterlab server extension
c.MppLab.projects_root = os.path.expanduser("~/mpp/projects")                   # CHANGE (ST1)
c.MppLab.index_url = os.environ.get("MPP_INDEX_URL", "")                      # set by the hub (PY2)
c.MppLab.shared_envs_root = os.environ.get("MPP_SHARED_ENVS", "")             # CHANGE (ST2)/envs
c.MppLab.base_python = os.environ.get("MPP_BASE_PYTHON", "/usr/bin/python3.12")  # CHANGE (ST3)
c.MppLab.max_env_mb = 4096
c.MppLab.slurm_bin = "/usr/bin"                                              # CHANGE (H13)

# Security headers: JupyterLab must not be framed by other sites.
c.ServerApp.tornado_settings = {
    "headers": {"Content-Security-Policy": "frame-ancestors 'self'"},
}
c.ServerApp.allow_origin = ""
c.ServerApp.terminals_enabled = True       # the standard JupyterLab terminal (runs as the user)

# JupyterLab's own Extension Manager (puzzle icon) searches and installs from public pypi.org, which bypasses the
# private index (and fails on networks without internet). Read-only: it lists the installed extensions only.
# Packages for projects come from the private index through the MPP Package Manager.
c.LabApp.extension_manager = "readonly"
