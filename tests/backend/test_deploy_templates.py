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
    assert set(project.exec_config) == {"vasp", "cp2k", "abinit", "aims", "forcefields"}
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
    import backend.workflow_engine.adapters as adapters

    programs = {d.name for d in Path(adapters.__file__).parent.iterdir()
                if d.is_dir() and (d / "__init__.py").exists()}
    assert programs == set(_project_dict()["exec_config"])


def test_atomate2_template_is_valid(monkeypatch):
    from atomate2.settings import Atomate2Settings

    values = loadfn(DEPLOY / "atomate2.yaml")
    assert set(values) <= set(Atomate2Settings.model_fields), "unknown keys make atomate2 refuse the file"
    assert not [k for k in values if k.endswith("_CMD")], "commands belong in the project file's exec_config"
    monkeypatch.setenv("ATOMATE2_CONFIG_FILE", str(DEPLOY / "atomate2.yaml"))
    assert Atomate2Settings().SYMPREC == pytest.approx(0.1)


def test_pmgrc_template_keys():
    assert set(loadfn(DEPLOY / "pmgrc.yaml")) == {"PMG_VASP_PSP_DIR", "PMG_CP2K_DATA_DIR", "AIMS_SPECIES_DIR"}
