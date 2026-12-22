"""scripts/deploy/download_wheels.py: both platforms share one folder, so each run
counts only its own wheels."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "download_wheels", ROOT / "scripts" / "deploy" / "download_wheels.py"
)
download_wheels = importlib.util.module_from_spec(spec)
spec.loader.exec_module(download_wheels)
fits = download_wheels.wheel_fits


def test_one_folder_for_both_platforms():
    assert download_wheels.BUNDLE == ROOT / "requirements" / "wheels" / "linux"


def test_wheel_fits_by_platform_tag():
    pure = "six-1.17.0-py2.py3-none-any.whl"
    win = "numpy-2.5.5-cp312-cp312-win_amd64.whl"
    linux = "pyyaml-6.0.4-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl"
    assert fits(pure, "linux") and fits(pure, "windows")
    assert fits(win, "windows") and not fits(win, "linux")
    assert fits(linux, "linux") and not fits(linux, "windows")
    assert not fits("x-1.0-cp312-cp312-macosx_11_0_arm64.whl", "linux")
