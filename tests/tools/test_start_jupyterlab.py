"""scripts/dev/start_jupyterlab.py: reads MPP_INDEX_URL from .env."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("start_jupyterlab", ROOT / "scripts" / "dev" / "start_jupyterlab.py")
start_jupyterlab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(start_jupyterlab)


def test_read_dotenv(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\n\nMPP_INDEX_URL=http://127.0.0.1:8765/simple/\nexport QUOTED=\"a b\"\n"
                   "SINGLE='x=y'\nnot a pair\n", encoding="utf-8")
    values = start_jupyterlab.read_dotenv(env)
    assert values == {"MPP_INDEX_URL": "http://127.0.0.1:8765/simple/", "QUOTED": "a b", "SINGLE": "x=y"}
    assert start_jupyterlab.read_dotenv(tmp_path / "missing") == {}


def test_env_example_names_the_index():
    values = start_jupyterlab.read_dotenv(ROOT / ".env.example")
    assert values["MPP_INDEX_URL"].endswith("/simple/")


def test_unreachable_index_is_reported():
    assert start_jupyterlab.index_reachable("http://127.0.0.1:9/simple/")
