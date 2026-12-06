"""scripts/deploy/publish_to_private_pypi.py: copy-only publishing into the private PyPI layout."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "deploy"))
import publish_to_private_pypi as publish  # noqa: E402

from .test_simple_index import make_wheel  # noqa: E402


def test_publish_rules(tmp_path, capsys):
    repo = tmp_path / "pypi"
    make_wheel(repo / "Foo_Bar", "foo_bar-1.0-py3-none-any.whl", "foo-bar", "1.0")
    dist = tmp_path / "dist"
    new = make_wheel(dist, "foo_bar-2.0-py3-none-any.whl", "foo-bar", "2.0")
    other = make_wheel(dist, "mpp_tool-0.1-py3-none-any.whl", "mpp-tool", "0.1")

    assert publish.main(["--root", str(repo), str(new), str(other)]) == 0           # dry run by default
    assert not (repo / "Foo_Bar" / new.name).exists() and not (repo / "mpp-tool").exists()

    assert publish.main(["--root", str(repo), str(new), str(other), "--apply"]) == 0
    assert (repo / "Foo_Bar" / new.name).is_file()                                    # existing dir reused
    assert (repo / "mpp-tool" / other.name).is_file()                                # new dir, metadata Name
    assert (repo / "Foo_Bar" / "foo_bar-1.0-py3-none-any.whl").is_file()            # nothing removed
    assert "foo_bar-2.0-py3-none-any.whl" in (repo / "simple" / "foo-bar" / "index.html").read_text()
    assert new.is_file()                                                              # copied, not moved

    capsys.readouterr()
    assert publish.main(["--root", str(repo), str(new), "--apply"]) == 0             # identical: skipped
    assert "skip (identical)" in capsys.readouterr().out

    changed = make_wheel(tmp_path / "rebuilt", "foo_bar-2.0-py3-none-any.whl", "foo-bar", "2.0", ">=3.12")
    before = (repo / "Foo_Bar" / new.name).read_bytes()
    assert publish.main(["--root", str(repo), str(changed), "--apply"]) == 1          # different content: refused
    assert (repo / "Foo_Bar" / new.name).read_bytes() == before
