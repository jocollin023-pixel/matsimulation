"""The Quantum ESPRESSO section of scripts/deploy/check_cluster_side.py (read-only
checks)."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location(
        "check_cluster_side", ROOT / "scripts/deploy/check_cluster_side.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_cluster_side"] = module
    spec.loader.exec_module(module)
    return module


def test_qe_section_reports_programs_and_packages(tmp_path, capsys):
    check = _module()
    (tmp_path / "pseudo" / "SSSP_efficiency").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "projwfc.x").write_text("")
    project = SimpleNamespace(
        exec_config={
            "qe": SimpleNamespace(
                export={
                    "QE_PSEUDO_DIR": str(tmp_path / "pseudo"),
                    "QE_BIN_DIR": str(bin_dir),
                }
            )
        }
    )
    check.check_qe(project)
    out = capsys.readouterr().out
    assert "[PASS] QE_PSEUDO_DIR" in out and "SSSP_efficiency" in out
    assert f"[PASS] projwfc.x: {bin_dir / 'projwfc.x'}" in out
    assert "epsilon.x: not found (needed for optics)" in out
    assert "phonopy" in out and "BoltzTraP2" in out and "QE_MPI_COMMAND" in out
    assert sorted(p.name for p in tmp_path.rglob("*")) == [
        "SSSP_efficiency",
        "bin",
        "projwfc.x",
        "pseudo",
    ]


def test_qe_section_skipped_when_not_offered(capsys):
    check = _module()
    check.check_qe(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""


def test_abinit_section_reports_programs_tables_and_packages(
    tmp_path, capsys, monkeypatch
):
    check = _module()
    exe = tmp_path / "abinit"
    exe.write_text("")
    monkeypatch.setenv("ABINIT_OPTIC_CMD", str(tmp_path / "missing-optic"))
    monkeypatch.setattr(
        check.shutil, "which", lambda name: str(exe) if name == "abinit" else None
    )
    check.check_abinit(
        SimpleNamespace(exec_config={"abinit": SimpleNamespace(export={})})
    )
    out = capsys.readouterr().out
    assert "ABINIT property engines" in out and "abipy" in out
    assert f"[PASS] abinit: {exe}" in out
    assert (
        "anaddb: not found (needed for DFPT" in out
        and "optic: not found (needed for optics)" in out
    )
    assert "ABINIT_MPIRUN_CMD" in out and "BoltzTraP2" in out and "paw_pseudos" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["abinit"]


def test_abinit_section_skipped_when_not_offered(capsys):
    check = _module()
    check.check_abinit(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""


def test_cp2k_section_reports_executable_build_flags_and_packages(
    tmp_path, capsys, monkeypatch
):
    check = _module()
    exe = tmp_path / "cp2k.psmp"
    exe.write_text("")
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(
        check.shutil, "which", lambda name: str(exe) if "cp2k" in name else None
    )
    monkeypatch.setenv("CP2K_DATA_DIR", str(data))
    calls = []

    def fake_run(cmd, timeout=30):
        calls.append(cmd)
        return SimpleNamespace(
            stdout=" CP2K version 2024.1\n cp2kflags: omp fftw3 libint libxc\n",
            stderr="",
        )

    monkeypatch.setattr(check, "run", fake_run)
    from atomate2 import SETTINGS

    monkeypatch.setattr(SETTINGS, "CP2K_CMD", "cp2k.psmp", raising=False)
    check.check_cp2k(SimpleNamespace(exec_config={"cp2k": SimpleNamespace(export={})}))
    out = capsys.readouterr().out
    assert (
        "CP2K property engines" in out
        and f"[PASS] CP2K: {exe}" in out
        and "CP2K version 2024.1" in out
    )
    assert "[PASS] CP2K built with libint: yes" in out and "dftd3.dat not found" in out
    assert "phonopy" in out and "BoltzTraP2" in out
    assert calls == [[str(exe), "--version"]]
    # nothing written
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "cp2k.psmp",
        "data",
    ]


def test_cp2k_section_does_not_start_mpi_launchers(capsys, monkeypatch):
    check = _module()
    monkeypatch.setattr(
        check.shutil,
        "which",
        lambda name: "/opt/cp2k/bin/cp2k.psmp" if "cp2k" in name else None,
    )
    monkeypatch.setattr(
        check,
        "run",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run")),
    )
    from atomate2 import SETTINGS

    monkeypatch.setattr(SETTINGS, "CP2K_CMD", "srun cp2k.psmp", raising=False)
    check.check_cp2k(SimpleNamespace(exec_config={"cp2k": SimpleNamespace(export={})}))
    out = capsys.readouterr().out
    assert "[PASS] CP2K: /opt/cp2k/bin/cp2k.psmp" in out and "MPI launcher" in out


def test_cp2k_section_skipped_when_not_offered(capsys):
    check = _module()
    check.check_cp2k(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""


def test_aims_section_reports_executable_species_and_packages(
    tmp_path, capsys, monkeypatch
):
    import pytest
    from atomate2 import SETTINGS
    from pymatgen.core import SETTINGS as PMG

    species = tmp_path / "species_defaults"
    (species / "defaults_2020" / "light").mkdir(parents=True)
    (species / "tight").mkdir()
    monkeypatch.setitem(PMG, "AIMS_SPECIES_DIR", str(species))
    check = _module()
    monkeypatch.setattr(SETTINGS, "AIMS_CMD", "srun aims.x > aims.out", raising=False)
    monkeypatch.setattr(
        check.shutil,
        "which",
        lambda name: "/opt/aims/bin/aims.x" if "aims" in name else None,
    )
    monkeypatch.setattr(
        check, "run", lambda *a, **k: pytest.fail("FHI-aims must not be started")
    )
    check.check_aims(SimpleNamespace(exec_config={"aims": SimpleNamespace(export={})}))
    out = capsys.readouterr().out
    assert "[PASS] FHI-aims: /opt/aims/bin/aims.x" in out
    assert (
        "[PASS] species defaults: light" in out
        and "[WARN] species defaults: intermediate" in out
    )
    assert "[PASS] species defaults: tight" in out and "phonopy" in out


def test_aims_section_fails_without_species_and_skips_when_not_offered(
    capsys, monkeypatch
):
    from pymatgen.core import SETTINGS as PMG

    monkeypatch.delitem(PMG, "AIMS_SPECIES_DIR", raising=False)
    monkeypatch.delenv("AIMS_SPECIES_DIR", raising=False)
    check = _module()
    check.check_aims(SimpleNamespace(exec_config={"aims": SimpleNamespace(export={})}))
    assert "[FAIL] AIMS_SPECIES_DIR: not set" in capsys.readouterr().out
    check.check_aims(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""


def test_lammps_section_reports_executable_potentials_and_packages(
    tmp_path, capsys, monkeypatch
):
    import pytest

    check = _module()
    (tmp_path / "Al99.eam.alloy").write_text("")
    (tmp_path / "Si.sw").write_text("")
    monkeypatch.setattr(
        check.shutil,
        "which",
        lambda name: "/opt/lammps/bin/lmp" if name == "lmp" else None,
    )
    monkeypatch.setattr(
        check, "run", lambda *a, **k: pytest.fail("LAMMPS must not be started")
    )
    export = {"ATOMATE2_LAMMPS_CMD": "lmp", "LAMMPS_POTENTIALS": str(tmp_path)}
    check.check_lammps(
        SimpleNamespace(exec_config={"lammps": SimpleNamespace(export=export)})
    )
    out = capsys.readouterr().out
    assert (
        "[PASS] LAMMPS: /opt/lammps/bin/lmp" in out
        and "[WARN] LAMMPS MPI launcher" in out
    )
    assert "[WARN] Potential files of the default methods: missing: Cu_u3.eam" in out
    assert (
        "Al99.eam.alloy" not in out.split("missing:")[1].split("\n")[0]
        and "phono3py" in out
    )


def test_lammps_section_fails_without_potentials_and_skips_when_not_offered(
    capsys, monkeypatch
):
    monkeypatch.delenv("LAMMPS_POTENTIALS", raising=False)
    check = _module()
    check.check_lammps(
        SimpleNamespace(
            exec_config={
                "lammps": SimpleNamespace(export={"ATOMATE2_LAMMPS_MPICMD": "srun"})
            }
        )
    )
    out = capsys.readouterr().out
    assert "[FAIL] LAMMPS_POTENTIALS: not set" in out and "MPI launcher" not in out
    check.check_lammps(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""


def test_vasp_section_reports_executables_checkout_and_packages(
    tmp_path, capsys, monkeypatch
):
    import pytest

    check = _module()
    (tmp_path / "backend" / "engines").mkdir(parents=True)
    monkeypatch.setattr(
        check.shutil,
        "which",
        lambda name: "/opt/vasp/bin/vasp_std" if name == "vasp_std" else None,
    )
    monkeypatch.setattr(
        check, "run", lambda *a, **k: pytest.fail("VASP must not be started")
    )
    export = {
        "ATOMATE2_VASP_CMD": "srun vasp_std",
        "ATOMATE2_VASP_NCL_CMD": "srun vasp_ncl",
        "PYTHONPATH": str(tmp_path),
    }
    check.check_vasp(
        SimpleNamespace(exec_config={"vasp": SimpleNamespace(export=export)})
    )
    out = capsys.readouterr().out
    assert "[PASS] VASP (vasp_std): /opt/vasp/bin/vasp_std" in out
    assert "[WARN] VASP (vasp_ncl): vasp_ncl not found" in out
    assert f"[PASS] Platform checkout (PYTHONPATH): {tmp_path}" in out
    assert "[WARN] bader" in out and "BoltzTraP2" in out


def test_vasp_section_fails_without_checkout_and_skips_when_not_offered(
    capsys, monkeypatch
):
    check = _module()
    monkeypatch.setattr(check.shutil, "which", lambda name: None)
    check.check_vasp(SimpleNamespace(exec_config={"vasp": SimpleNamespace(export={})}))
    out = capsys.readouterr().out
    assert (
        "[FAIL] VASP (vasp_std)" in out
        and "[FAIL] Platform checkout (PYTHONPATH): not set" in out
    )
    check.check_vasp(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""
