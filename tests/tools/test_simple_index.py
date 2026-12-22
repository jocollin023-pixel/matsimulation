"""PEP 503 index generator for the http.server-based private PyPI
(jupyter/pypi_index/mpp_simple_index.py).

Run with the backend venv:  .venv-backend/Scripts/python -m pytest tests/tools
"""

import hashlib
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import zipfile
from functools import partial
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "jupyter" / "pypi_index"))
import mpp_simple_index as idx  # noqa: E402

# --- building a fake repository -------------------------------------------------------


def metadata(name, version, requires_python=None, summary="A package"):
    lines = [
        "Metadata-Version: 2.1",
        f"Name: {name}",
        f"Version: {version}",
        f"Summary: {summary}",
    ]
    if requires_python:
        lines.append(f"Requires-Python: {requires_python}")
    return ("\n".join(lines) + "\n\n").encode()


def make_wheel(
    directory: Path, filename: str, name: str, version: str, requires_python=None
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    dist_info = f"{name.replace('-', '_')}-{version}.dist-info"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{name.replace('-', '_')}/__init__.py", "")
        zf.writestr(f"{dist_info}/METADATA", metadata(name, version, requires_python))
        zf.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        zf.writestr(f"{dist_info}/RECORD", "")
    return path


def make_sdist(
    directory: Path, filename: str, name: str, version: str, requires_python=None
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    top = filename[: -len(".tar.gz")]
    with tarfile.open(path, "w:gz") as tf:
        data = metadata(name, version, requires_python)
        info = tarfile.TarInfo(f"{top}/PKG-INFO")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return path


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "pypi"
    make_wheel(
        root / "Foo.Bar", "foo_bar-1.0-py3-none-any.whl", "Foo.Bar", "1.0", ">=3.8"
    )
    make_wheel(
        root / "foo_bar", "foo_bar-2.0-py3-none-any.whl", "Foo.Bar", "2.0", ">=3.10,<4"
    )
    make_sdist(root / "foo_bar", "foo_bar-2.0.tar.gz", "Foo.Bar", "2.0", ">=3.10,<4")
    make_wheel(root / "PyYAML", "PyYAML-6.0-cp312-cp312-win_amd64.whl", "PyYAML", "6.0")
    make_sdist(root / "legacy-pkg", "legacy-pkg-1.2.tar.gz", "legacy-pkg", "1.2")
    # name/version from PKG-INFO
    make_sdist(root / "odd", "odd-1.0-beta.tar.gz", "odd", "1.0b1")
    # unicode directory name
    make_wheel(root / "naïve", "naive-0.1-py3-none-any.whl", "naive", "0.1")
    (root / "foo_bar" / "README.txt").write_text("not a distribution")
    (root / "foo_bar" / "foo_bar-0.5.egg").write_bytes(b"egg")
    (root / "broken").mkdir()
    (root / "broken" / "broken-1.0-py3-none-any.whl").write_bytes(b"not a zip")
    return root


def run(root, *args):
    return idx.main(["--root", str(root), "--mode", "in-place", "--quiet", *args])


def page(root, project):
    return (root / "simple" / project / "index.html").read_text(encoding="utf-8")


# --- tests ----------------------------------------------------------------------------


def test_index_pages_and_links(repo):
    before = idx.fingerprint(repo, "simple")
    assert run(repo) == 0
    root_page = (repo / "simple" / "index.html").read_text(encoding="utf-8")
    for project in ("foo-bar", "pyyaml", "legacy-pkg", "odd", "naive", "broken"):
        assert f'href="{project}/"' in root_page, project
    foo = page(repo, "foo-bar")
    # directories Foo.Bar and foo_bar are one project; files sorted by version
    assert foo.index("foo_bar-1.0-py3") < foo.index("foo_bar-2.0-py3")
    assert (
        'data-requires-python="&gt;=3.10,&lt;4"' in foo
        and 'data-requires-python="&gt;=3.8"' in foo
    )
    sha = hashlib.sha256(
        (repo / "Foo.Bar" / "foo_bar-1.0-py3-none-any.whl").read_bytes()
    ).hexdigest()
    assert f'href="../../Foo.Bar/foo_bar-1.0-py3-none-any.whl#sha256={sha}"' in foo
    assert ".egg" not in foo and "README" not in foo
    # every link resolves to a real file, relative to the page
    for project_dir in (repo / "simple").iterdir():
        if project_dir.is_dir():
            for href in re.findall(
                r'href="([^"#]+)#sha256=',
                (project_dir / "index.html").read_text(encoding="utf-8"),
            ):
                from urllib.parse import unquote

                assert (project_dir / unquote(href)).resolve().is_file(), href
    # percent-encoded path
    assert "na%C3%AFve/naive-0.1-py3-none-any.whl" in page(repo, "naive")
    assert "odd-1.0-beta.tar.gz" in page(repo, "odd")
    assert '<meta name="pypi:repository-version" content="1.0">' in foo
    assert idx.fingerprint(repo, "simple") == before  # package files untouched


def test_packages_json_feed(repo):
    run(repo)
    feed = json.loads((repo / "simple" / "packages.json").read_text(encoding="utf-8"))
    foo = next(p for p in feed["projects"] if p["normalized"] == "foo-bar")
    assert (
        foo["name"] == "Foo.Bar"
        and foo["latest"] == "2.0"
        and foo["summary"] == "A package"
    )
    assert sorted(foo["versions"]) == ["1.0", "2.0"]
    kinds = sorted(f["packagetype"] for f in foo["versions"]["2.0"])
    assert kinds == ["bdist_wheel", "sdist"]
    wheel = next(f for f in foo["versions"]["2.0"] if f["packagetype"] == "bdist_wheel")
    assert (
        wheel["wheel_tags"] == ["py3-none-any"]
        and wheel["requires_python"] == ">=3.10,<4"
    )
    assert (
        wheel["url"] == "/foo_bar/foo_bar-2.0-py3-none-any.whl"
        and len(wheel["sha256"]) == 64
    )


def test_idempotent_dry_run_and_check(repo, capsys):
    assert run(repo, "--check") == 1  # no index yet: stale
    assert not (repo / "simple").exists()
    assert idx.main(["--root", str(repo), "--dry-run"]) == 0  # reports, writes nothing
    assert "would change" in capsys.readouterr().out and not (repo / "simple").exists()
    run(repo)
    pages = {p: p.stat().st_mtime_ns for p in (repo / "simple").rglob("*.html")}
    assert run(repo) == 0 and run(repo, "--check") == 0
    # nothing rewritten
    assert {p: p.stat().st_mtime_ns for p in (repo / "simple").rglob("*.html")} == pages
    make_wheel(repo / "newpkg", "newpkg-1.0-py3-none-any.whl", "newpkg", "1.0")
    assert run(repo, "--check") == 1
    run(repo)
    assert (repo / "simple" / "newpkg" / "index.html").is_file() and run(
        repo, "--check"
    ) == 0
    for f in (repo / "newpkg").iterdir():
        f.unlink()
    (repo / "newpkg").rmdir()
    run(repo)
    assert not (repo / "simple" / "newpkg").exists()  # vanished projects dropped


def test_problems_are_warnings_or_strict_errors(repo, capsys):
    assert idx.main(["--root", str(repo), "--mode", "in-place"]) == 0
    out = capsys.readouterr().out
    assert "broken/broken-1.0-py3-none-any.whl: metadata unreadable" in out
    assert (
        "egg files are not indexed" in out and "are the same project 'foo-bar'" in out
    )
    assert run(repo, "--strict") == 2


def test_refuses_a_foreign_simple_directory(tmp_path):
    root = tmp_path / "pypi"
    # a package called "simple"
    make_wheel(root / "simple", "simple-1.0-py3-none-any.whl", "simple", "1.0")
    assert run(root) == 2
    assert run(root, "--index-dir", "_simple") == 0
    assert (
        "simple-1.0-py3-none-any.whl"
        in (root / "_simple" / "simple" / "index.html").read_text()
    )
    assert sorted(p.name for p in (root / "simple").iterdir()) == [
        "simple-1.0-py3-none-any.whl"
    ]


def test_pep691_json(repo):
    run(repo, "--json")
    data = json.loads((repo / "simple" / "foo-bar" / "index.json").read_text())
    assert data["meta"]["api-version"] == "1.0" and len(data["files"]) == 3


@pytest.mark.skipif(
    os.name != "posix", reason="symbolic links need POSIX (or admin rights on Windows)"
)
def test_symlink_swap(repo):
    assert (
        idx.main(
            ["--root", str(repo), "--mode", "symlink-swap", "--quiet", "--keep", "2"]
        )
        == 0
    )
    assert (repo / "simple").is_symlink()
    make_wheel(repo / "newpkg", "newpkg-1.0-py3-none-any.whl", "newpkg", "1.0")
    first = os.readlink(repo / "simple")
    idx.main(["--root", str(repo), "--mode", "symlink-swap", "--quiet", "--keep", "2"])
    assert (
        os.readlink(repo / "simple") != first
        and (repo / "simple" / "newpkg" / "index.html").is_file()
    )


# --- pip against http.server ----------------------------------------------------------


@pytest.fixture
def served(repo):
    run(repo)
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(repo))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/simple/"
    server.shutdown()


def pip(*args):
    env = {
        **os.environ,
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    }
    return subprocess.run(
        [sys.executable, "-m", "pip", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def test_pip_downloads_through_the_index(served, tmp_path):
    result = pip(
        "download",
        "--no-deps",
        "--index-url",
        served,
        "-d",
        str(tmp_path / "dl"),
        "Foo.Bar==2.0",
        "--only-binary",
        ":all:",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "dl" / "foo_bar-2.0-py3-none-any.whl").is_file()


def test_pip_honours_requires_python(served, tmp_path):
    result = pip(
        "download",
        "--no-deps",
        "--index-url",
        served,
        "-d",
        str(tmp_path / "dl"),
        "Foo.Bar",
        "--only-binary",
        ":all:",
        "--python-version",
        "3.9",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(p.name for p in (tmp_path / "dl").iterdir()) == [
        "foo_bar-1.0-py3-none-any.whl"
    ]
    refused = pip(
        "download",
        "--no-deps",
        "--index-url",
        served,
        "-d",
        str(tmp_path / "dl2"),
        "Foo.Bar==2.0",
        "--only-binary",
        ":all:",
        "--python-version",
        "3.9",
    )
    assert refused.returncode != 0
