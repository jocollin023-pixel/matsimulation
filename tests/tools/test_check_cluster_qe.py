"""The Quantum ESPRESSO section of scripts/deploy/check_cluster_side.py (read-only checks)."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("check_cluster_side", ROOT / "scripts/deploy/check_cluster_side.py")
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
    project = SimpleNamespace(exec_config={"qe": SimpleNamespace(export={
        "QE_PSEUDO_DIR": str(tmp_path / "pseudo"), "QE_BIN_DIR": str(bin_dir)})})
    check.check_qe(project)
    out = capsys.readouterr().out
    assert "[PASS] QE_PSEUDO_DIR" in out and "SSSP_efficiency" in out
    assert f"[PASS] projwfc.x: {bin_dir / 'projwfc.x'}" in out
    assert "epsilon.x: not found (needed for optics)" in out
    assert "phonopy" in out and "BoltzTraP2" in out and "QE_MPI_COMMAND" in out
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["SSSP_efficiency", "bin", "projwfc.x", "pseudo"]


def test_qe_section_skipped_when_not_offered(capsys):
    check = _module()
    check.check_qe(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""


def test_abinit_section_reports_programs_tables_and_packages(tmp_path, capsys, monkeypatch):
    check = _module()
    exe = tmp_path / "abinit"
    exe.write_text("")
    monkeypatch.setenv("ABINIT_OPTIC_CMD", str(tmp_path / "missing-optic"))
    monkeypatch.setattr(check.shutil, "which", lambda name: str(exe) if name == "abinit" else None)
    check.check_abinit(SimpleNamespace(exec_config={"abinit": SimpleNamespace(export={})}))
    out = capsys.readouterr().out
    assert "ABINIT property engines" in out and "abipy" in out
    assert f"[PASS] abinit: {exe}" in out
    assert "anaddb: not found (needed for DFPT" in out and "optic: not found (needed for optics)" in out
    assert "ABINIT_MPIRUN_CMD" in out and "BoltzTraP2" in out and "paw_pseudos" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["abinit"]


def test_abinit_section_skipped_when_not_offered(capsys):
    check = _module()
    check.check_abinit(SimpleNamespace(exec_config={}))
    assert capsys.readouterr().out == ""
