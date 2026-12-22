"""The HPC configuration templates in deploy/ must stay valid for the pinned package
versions."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml
from monty.serialization import loadfn

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"


def _configure():
    """scripts/setup/configure.py (stdlib only), which renders the @KEY@ templates."""
    spec = importlib.util.spec_from_file_location(
        "mpp_configure", ROOT / "scripts" / "setup" / "configure.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("mpp_configure", module)
    spec.loader.exec_module(module)
    return module


def _sample_site() -> dict:
    configure = _configure()
    site = configure.read_site(Path("/nonexistent/site.conf"))  # the defaults
    site.update(
        MPP_APP="/opt/mpplatform/app",
        MPP_ETC="/opt/mpplatform/app/site/generated",
        MPP_JOBS="/shared/mpplatform/jobs",
        MPP_VAR="/opt/mpplatform/var",
    )
    return site


def _project_dict() -> dict:
    data = yaml.safe_load(_configure().project_yaml(_sample_site(), 'pa"ss:wo\\rd@x'))
    # The template uses POSIX paths; on a Windows development PC they are not
    # "absolute".
    if Path("/scratch").anchor != "/":
        for worker in data["workers"].values():
            worker["work_dir"] = "C:" + worker["work_dir"]
    return data


def test_jobflow_remote_project_template_is_valid():
    from jobflow_remote.config.base import Project

    project = Project(**_project_dict())
    assert project.name == "mp_prod"
    assert set(project.workers) == {"vasp_single", "vasp_multi"}
    for worker in project.workers.values():
        assert worker.type == "local"
        assert worker.scheduler_type == "slurm"
        # partition etc. come from SBATCH_* (job resources replace this)
        assert not worker.resources
    assert set(project.exec_config) == {
        "vasp",
        "cp2k",
        "abinit",
        "aims",
        "forcefields",
        "qe",
        "lammps",
    }
    for (
        pid,
        ec,
        # standard and site-independent: only the program file
    ) in project.exec_config.items():
        assert ec.pre_run.strip() == f'source "$MPP_ETC/programs/{pid}.sh" || exit 3'
        assert not ec.export and not ec.modules
    for worker in project.workers.values():
        assert (
            worker.pre_run.strip() == "export MPP_JOB_START=$(date +%s); "
            'source "/opt/mpplatform/app/site/generated/mpp-env.sh" || exit 3'
        )
        assert (
            worker.post_run.strip()
            == "python -m backend.engines.workflow.usage_probe || true"
        )
    # YAML-escaped, read back intact
    assert project.queue.store["password"] == 'pa"ss:wo\\rd@x'
    assert not project.queue.store["database"].endswith("_dev")

    jobstore = project.get_jobstore()
    assert jobstore.docs_store.collection_name == "outputs"
    assert type(jobstore.additional_stores["data"]).__name__ == "GridFSStore"


def test_template_worker_names_match_settings_defaults():
    from django.conf import settings

    cfg = settings.JOBFLOW_REMOTE
    assert {cfg["WORKER_SINGLE_NODE"], cfg["WORKER_MULTI_NODE"]} <= set(
        _project_dict()["workers"]
    )


def test_template_has_an_exec_config_per_program_adapter():
    from backend.engines.workflow.adapters.base import ProgramAdapter
    from backend.engines.workflow.adapters.registry import ADAPTERS

    programs = {
        key for key, adapter in ADAPTERS.items() if isinstance(adapter, ProgramAdapter)
    }
    assert programs == set(_project_dict()["exec_config"])


def test_atomate2_template_is_valid(monkeypatch):
    from atomate2.settings import Atomate2Settings

    values = loadfn(DEPLOY / "atomate2.yaml")
    assert set(values) <= set(
        Atomate2Settings.model_fields
    ), "unknown keys make atomate2 refuse the file"
    assert not [
        k for k in values if k.endswith("_CMD")
    ], "commands belong in the project file's exec_config"
    monkeypatch.setenv("ATOMATE2_CONFIG_FILE", str(DEPLOY / "atomate2.yaml"))
    assert pytest.approx(0.1) == Atomate2Settings().SYMPREC


def test_generated_pmgrc_keys_point_into_the_data_folder():
    site = _sample_site()
    values = yaml.safe_load(_configure().pmgrc(site))
    assert set(values) == {"PMG_VASP_PSP_DIR", "PMG_CP2K_DATA_DIR", "AIMS_SPECIES_DIR"}
    assert all(v.startswith(site["MPP_DATA"] + "/") for v in values.values())


def test_generated_aims_command_writes_aims_out():
    site = _sample_site()
    site["AIMS_BIN"] = "/shared/sw/aims/bin"
    assert '> aims.out"' in _configure().program_env(site, "aims")


def test_program_exec_config_defaults_to_the_program_id():
    from backend.apps.calculations.submission_service import program_exec_config

    assert program_exec_config({"program_id": "cp2k"}) == "cp2k"
    assert (
        program_exec_config(
            {"program_id": "cp2k", "execution": {"exec_config": "cp2k_gpu"}}
        )
        == "cp2k_gpu"
    )
    assert (
        program_exec_config({"program_id": "cp2k", "execution": {"exec_config": ""}})
        == "cp2k"
    )
    assert program_exec_config(None) is None


def test_windows_backend_project_template_matches_the_runner_copy():
    """docs/windows-backend.md: the backend's copy must share names and databases
    with the Runner's copy."""
    from jobflow_remote.config.base import Project

    data = loadfn(DEPLOY / "jfremote" / "mp_prod.windows.yaml")
    if not Path(
        "C:/x"
        # Linux test run: the template's Windows paths are not absolute here
    ).is_absolute():
        for worker in data["workers"].values():
            worker["work_dir"] = worker["work_dir"][2:]
    project = Project(**data)
    runner = Project(**_project_dict())

    assert project.name == runner.name
    assert set(project.workers) == set(runner.workers)
    assert all(
        w.type == "remote" and w.scheduler_type == "slurm"
        for w in project.workers.values()
    )
    assert set(project.exec_config) == set(runner.exec_config)
    assert project.queue.store["database"] == runner.queue.store["database"]
    # local end of scripts/deploy/start_mongodb_tunnel.ps1
    assert project.queue.store["port"] == 27018
    assert (
        project.queue.store["collection_name"] == runner.queue.store["collection_name"]
    )
    assert (
        project.jobstore["docs_store"]["collection_name"]
        == runner.jobstore["docs_store"]["collection_name"]
    )
    assert (
        project.jobstore["additional_stores"]["data"]["collection_name"]
        == runner.jobstore["additional_stores"]["data"]["collection_name"]
    )


def test_gunicorn_configs_load_and_the_units_use_them(monkeypatch):
    """The web units start gunicorn from deploy/gunicorn/*.conf.py; worker counts
    follow the machine and MPP_*_WORKERS overrides them."""
    import runpy
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for name, preload in (("backend", False), ("frontend", True)):
        unit = (root / "deploy" / "systemd" / f"mpplatform-{name}.service").read_text()
        assert f"-c @MPP_APP@/deploy/gunicorn/{name}.conf.py" in unit
        conf = runpy.run_path(str(root / "deploy" / "gunicorn" / f"{name}.conf.py"))
        assert (
            conf["worker_class"] == "gthread"
            and conf["preload_app"] is preload
            and conf["workers"] >= 2
        )
        monkeypatch.setenv(f"MPP_{name.upper()}_WORKERS", "5")
        assert (
            runpy.run_path(str(root / "deploy" / "gunicorn" / f"{name}.conf.py"))[
                "workers"
            ]
            == 5
        )


def test_nginx_site_compresses_and_caches_dash_assets():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "setup" / "configure.py"
    spec = importlib.util.spec_from_file_location("mpp_configure", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = mod.NGINX
    assert "gzip on;" in text and "application/json" in text
    assert (
        "_dash-component-suites|assets" in text
        and text.count("Strict-Transport-Security") == 2
    )
