"""The HPC configuration templates in deploy/ must stay valid for the pinned package versions."""

from __future__ import annotations

from pathlib import Path

import pytest
from monty.serialization import loadfn

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def _project_dict() -> dict:
    data = loadfn(DEPLOY / "jfremote" / "mp_prod.yaml")
    # The template uses POSIX paths; on a Windows development PC they are not "absolute".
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
        assert not worker.resources  # partition etc. come from SBATCH_* (job resources replace this)
    assert set(project.exec_config) == {"vasp", "cp2k", "abinit", "aims", "forcefields", "qe", "lammps"}
    assert "aims.out" in project.exec_config["aims"].export["ATOMATE2_AIMS_CMD"]
    assert not project.queue.store["database"].endswith("_dev")

    jobstore = project.get_jobstore()
    assert jobstore.docs_store.collection_name == "outputs"
    assert type(jobstore.additional_stores["data"]).__name__ == "GridFSStore"


def test_template_worker_names_match_settings_defaults():
    from django.conf import settings

    cfg = settings.JOBFLOW_REMOTE
    assert {cfg["WORKER_SINGLE_NODE"], cfg["WORKER_MULTI_NODE"]} <= set(_project_dict()["workers"])


def test_template_has_an_exec_config_per_program_adapter():
    from backend.engines.workflow.adapters.base import ProgramAdapter
    from backend.engines.workflow.adapters.registry import ADAPTERS

    programs = {key for key, adapter in ADAPTERS.items() if isinstance(adapter, ProgramAdapter)}
    assert programs == set(_project_dict()["exec_config"])


def test_atomate2_template_is_valid(monkeypatch):
    from atomate2.settings import Atomate2Settings

    values = loadfn(DEPLOY / "atomate2.yaml")
    assert set(values) <= set(Atomate2Settings.model_fields), "unknown keys make atomate2 refuse the file"
    assert not [k for k in values if k.endswith("_CMD")], "commands belong in the project file's exec_config"
    monkeypatch.setenv("ATOMATE2_CONFIG_FILE", str(DEPLOY / "atomate2.yaml"))
    assert pytest.approx(0.1) == Atomate2Settings().SYMPREC


def test_pmgrc_template_keys():
    assert set(loadfn(DEPLOY / "pmgrc.yaml")) == {"PMG_VASP_PSP_DIR", "PMG_CP2K_DATA_DIR", "AIMS_SPECIES_DIR"}


def test_windows_backend_project_template_matches_the_runner_copy():
    """docs/windows-backend.md: the backend's copy must share names and databases with the Runner's copy."""
    from jobflow_remote.config.base import Project

    data = loadfn(DEPLOY / "jfremote" / "mp_prod.windows.yaml")
    if not Path("C:/x").is_absolute():  # Linux test run: the template's Windows paths are not absolute here
        for worker in data["workers"].values():
            worker["work_dir"] = worker["work_dir"][2:]
    project = Project(**data)
    runner = Project(**_project_dict())

    assert project.name == runner.name
    assert set(project.workers) == set(runner.workers)
    assert all(w.type == "remote" and w.scheduler_type == "slurm" for w in project.workers.values())
    assert set(project.exec_config) == set(runner.exec_config)
    assert project.queue.store["database"] == runner.queue.store["database"]
    assert project.queue.store["port"] == 27018  # local end of scripts/deploy/start_mongodb_tunnel.ps1
    assert project.queue.store["collection_name"] == runner.queue.store["collection_name"]
    assert project.jobstore["docs_store"]["collection_name"] == runner.jobstore["docs_store"]["collection_name"]
    assert (project.jobstore["additional_stores"]["data"]["collection_name"]
            == runner.jobstore["additional_stores"]["data"]["collection_name"])
