"""exec_config exports must survive jobflow-remote's unquoted `export NAME=value` in
the SLURM script."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts/deploy" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module", params=["check_head_node", "check_cluster_side"])
def unquoted_exports(request):
    return _load(request.param).unquoted_exports


@pytest.mark.parametrize(
    "value",
    ["'srun vasp_std'", "'srun aims.x > aims.out'", "abinit", 1, "/opt/x:$PATH", ""],
)
def test_single_shell_word_passes(unquoted_exports, value):
    assert unquoted_exports({"X": value}) == []


@pytest.mark.parametrize(
    "value",
    ["srun vasp_std", "srun aims.x > aims.out", "mpirun /opt/cp2k.psmp", "'unbalanced"],
)
def test_unquoted_command_is_flagged(unquoted_exports, value):
    assert unquoted_exports({"X": value}) == ["X"]


def _configure():
    spec = importlib.util.spec_from_file_location(
        "mpp_configure", ROOT / "scripts/setup/configure.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rendered_project_has_no_exports_to_quote(unquoted_exports, tmp_path):
    """The standard exec_configs export nothing: commands live in the sourced
    programs/<id>.sh."""
    configure = _configure()
    site = configure.read_site(tmp_path / "missing.conf")
    project = yaml.safe_load(configure.project_yaml(site, "secret"))
    for name, ec in project["exec_config"].items():
        assert unquoted_exports(ec.get("export")) == [], name
        assert "export" not in ec, name


@pytest.mark.parametrize("launcher", ["mpirun", "srun"])
def test_generated_program_files_give_whole_commands(tmp_path, launcher):
    """Source mpp-env.sh + programs/<id>.sh like the Slurm script does and read the
    commands back."""
    import subprocess

    configure = _configure()
    site = configure.read_site(tmp_path / "missing.conf")
    worker = tmp_path / "worker-env"
    (worker / "bin").mkdir(parents=True)
    (worker / "bin" / "activate").write_text("")
    site.update(
        MPP_ETC=str(tmp_path / "etc"),
        MPP_WORKER_ENV=str(worker),
        MPI_LAUNCHER=launcher,
        VASP_BIN="/sw/vasp bin",
        CP2K_BIN="/sw/cp2k",
        AIMS_BIN="/sw/aims",
        CP2K_SETUP="",
    )
    for path, (text, _mode) in configure.outputs(site, None).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    etc = site["MPP_ETC"]

    def env_of(pid):
        out = subprocess.run(
            [
                "bash",
                "-c",
                (
                    f'export CP2K_DATA_DIR=/raw; source "{etc}/mpp-env.sh" || exit 3; '
                    f'source "$MPP_ETC/programs/{pid}.sh" || exit 3; env -0'
                ),
            ],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        )
        env = dict(line.split("=", 1) for line in out.stdout.split("\0") if "=" in line)
        return out.returncode, env, out.stderr

    code, env, _ = env_of("vasp")
    assert code == 0
    assert env["ATOMATE2_VASP_CMD"] == f"{launcher} vasp_std"
    assert env["PATH"].startswith("/sw/vasp bin:")
    # pymatgen would prefer it over the converted data
    assert "CP2K_DATA_DIR" not in env
    assert env["PYTHONPATH"].split(":")[0] == site["MPP_APP"]
    assert env["PMG_CONFIG_FILE"] == f"{etc}/pmgrc.yaml"
    assert env_of("cp2k")[1]["ATOMATE2_CP2K_CMD"] == f"{launcher} cp2k.psmp"
    assert env_of("aims")[1]["ATOMATE2_AIMS_CMD"] == f"{launcher} aims.x > aims.out"

    code, env, err = env_of("qe")  # QE_BIN empty: not installed
    assert code == 3
    assert "Quantum ESPRESSO is not installed" in err


def test_missing_worker_env_fails_the_job(tmp_path):
    import subprocess

    configure = _configure()
    site = configure.read_site(tmp_path / "missing.conf")
    site.update(MPP_ETC=str(tmp_path), MPP_WORKER_ENV=str(tmp_path / "nope"))
    (tmp_path / "mpp-env.sh").write_text(configure.mpp_env(site))
    out = subprocess.run(
        ["bash", "-c", f'source "{tmp_path}/mpp-env.sh" || exit 3; echo reached'],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 3 and "reached" not in out.stdout
    assert "worker environment" in out.stderr


def test_read_site_expands_and_strips_comments(tmp_path):
    configure = _configure()
    conf = tmp_path / "site.conf"
    conf.write_text(
        "MPP_ROOT=/shared/mpp      #"
        " comment\nMPP_JOBS=${MPP_ROOT}/jobs\nVASP_MODULES='intel/2023 vasp/6'\n"
    )
    site = configure.read_site(conf)
    assert site["MPP_ROOT"] == "/shared/mpp"
    assert site["MPP_JOBS"] == "/shared/mpp/jobs"
    # default ${MPP_ROOT}/worker-env
    assert site["MPP_WORKER_ENV"] == "/shared/mpp/worker-env"
    assert site["VASP_MODULES"] == "intel/2023 vasp/6"
    assert configure.validate(site) == []


def test_render_rejects_unknown_placeholders():
    configure = _configure()
    assert configure.render("a @X@ b", {"X": 1}) == "a 1 b"
    with pytest.raises(KeyError):
        configure.render("@MISSING@", {})
