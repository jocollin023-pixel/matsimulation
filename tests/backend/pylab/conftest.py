"""Fixtures of the Python Lab tests: one real Jupyter Server per module and an expert
user."""

import pytest
from django.conf import settings

from backend.engines.jupyter import ENGINE_ID, JupyterEngine, KernelLimits
from backend.engines.registry import override_engine
from shared.enums import UserRole


@pytest.fixture(scope="module")
def jupyter(tmp_path_factory):
    """One real Jupyter Server for the module (starting one takes a few seconds)."""
    root = tmp_path_factory.mktemp("pylab")
    engine = JupyterEngine(root, KernelLimits(idle_seconds=300))
    yield engine
    engine.stop_server()


@pytest.fixture
def lab_root(jupyter, monkeypatch):
    monkeypatch.setattr(
        settings,
        "PYLAB",
        {**settings.PYLAB, "ROOT": str(jupyter.root), "MAX_UPLOAD_MB": 1},
    )
    override_engine(ENGINE_ID, jupyter)
    yield jupyter.root
    override_engine(ENGINE_ID, None)


@pytest.fixture
def expert(auth_client, lab_root):
    return auth_client("erin", role=UserRole.EXPERT)
