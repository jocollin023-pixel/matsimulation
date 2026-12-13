# Private PyPI: PEP 503 index for the existing http.server repository

The site's private PyPI is a directory served by Python's built-in HTTP server. It holds one directory
per package, each with several `.whl` and `.tar.gz` versions. `pip` cannot use a bare directory
listing as an index. It can only use one with `--find-links`, which has no project pages, no
`requires-python` and no hashes. `jupyter/pypi_index/mpp_simple_index.py` adds a standard
[PEP 503](https://peps.python.org/pep-0503/) "simple" index next to the files. **The server is not
replaced, restarted or reconfigured.**

## How it works

`http.server` answers a request for a directory URL such as `/simple/foo/` with `index.html` from that
directory, if one exists. The generator therefore writes static pages:

```
<docroot>/
  Foo_Bar/  foo_bar-1.0-py3-none-any.whl  foo_bar-2.0.tar.gz      <- your files, only ever read
  PyYAML/   ...
  simple/                     <- written by the generator
    index.html                every project
    foo-bar/index.html        links ../../Foo_Bar/<file>#sha256=...  data-requires-python="..."
    packages.json             search feed (names, summaries, versions, files, hashes, wheel tags)
  .mpp-simple/                <- generator state: cache, lock, builds (symlink mode)
```

- **Links:** they point back to the original files, so nothing is copied, moved, renamed or modified.
  The script fingerprints every package file before and after a run to prove this.
- **Names:** directory and file names are normalized per PEP 503, so `Foo_Bar`, `foo-bar` and
  `Foo.Bar` are one project. The project comes from each *file* name (wheel and sdist rules), with the
  sdist's `PKG-INFO` as a fallback.
- **Hashes and Python versions:** each link carries a `#sha256=` fragment, which pip verifies, and
  `data-requires-python` from the file's metadata. pip uses the latter to pick versions that suit the
  user's Python.
- **Atomic updates:** on Linux the index is built in a new directory, then `simple` is switched to it
  with one atomic rename of a symbolic link. Clients never see a half-written index. Use
  `--mode in-place` where symlinks are not allowed; it does per-file atomic writes.
- **Unchanged runs:** a run with no changes rewrites nothing. A cache keyed by path, size and mtime
  means only new files are hashed.
- **Existing users:** directory listings are not changed, so `--find-links` keeps working. (The
  assessment checks that no package directory already contains an `index.html`, which would hide a
  listing.)

## Commands

On the PyPI host, as the account that owns the document root. Python 3.8 or newer is enough; the
script needs only the standard library.

```bash
cp jupyter/pypi_index/mpp_simple_index.py /opt/mpp-tools/        # CHANGE: where tools live on that host
python3 /opt/mpp-tools/mpp_simple_index.py --root <docroot> --dry-run   # what would be written; writes nothing
python3 /opt/mpp-tools/mpp_simple_index.py --root <docroot>             # build / update (approval: first real run)
python3 /opt/mpp-tools/mpp_simple_index.py --root <docroot> --check     # 0 current, 1 stale, 2 error
```

| Option | Meaning |
|---|---|
| `--index-dir NAME` | Index directory name. Use this if a package is called `simple`; the script refuses to touch a `simple` directory it did not create. |
| `--strict` | Bad file names, unreadable archives and duplicate files become errors instead of warnings. |
| `--json` | Also writes PEP 691 JSON pages (`index.json`). `http.server` cannot negotiate content types, so pip keeps using the HTML pages; the JSON is for tools. |
| `--mode in-place` | Per-file atomic writes instead of the symlink switch (default on Windows). |
| `--keep N` | Builds kept for rollback in symlink mode (default 3). |
| `--exclude DIR` | Skips a top-level directory (repeatable). |

Regeneration is an approval step. `jupyter/pypi_index/systemd/mpp-simple-index.{service,timer}` runs
the generator every 5 minutes. When nothing changed it costs one directory scan. An alternative cron
line:
`*/5 * * * * python3 /opt/mpp-tools/mpp_simple_index.py --root <docroot> --quiet`.

## Using it with pip

```bash
pip install --index-url http://<pypi-host>:<port>/simple/ --trusted-host <pypi-host> <package>
pip index versions <package> --index-url http://<pypi-host>:<port>/simple/ --trusted-host <pypi-host>
```

`--trusted-host` is needed because the server speaks plain HTTP. The sha256 fragments let pip detect a
corrupted download. They do not protect against someone who can change both the page and the file on
the network; only HTTPS would. A TLS front-end, for example nginx on another port in front of the same
directory, is a decision for the site administrator and is not part of this change.

**Source distributions need their build backends on the index.** pip builds a `.tar.gz` before
installing it. That needs `setuptools`, `wheel` and similar packages, plus their own dependencies, such
as `setuptools_scm` → `vcs-versioning`. With `--index-url` pointing only at the private index, a
missing backend fails the install. Publish the backends, or prefer wheels.

## Adding packages

Copy files into the package's directory, then wait for the timer or run the generator. Or use the
publisher:

```bash
python3 scripts/deploy/publish_to_private_pypi.py --root <docroot> dist/*.whl           # dry run
python3 scripts/deploy/publish_to_private_pypi.py --root <docroot> dist/*.whl --apply   # copy + re-index
```

The publisher copies only. It reuses the existing directory whose name normalizes to the project and
skips identical files. It **refuses** a file that has the same name as a published file but different
content: a released version must never change, because users' lock files record its hash.

## Testing locally with the virtual PyPI

`hpc/dev/build_virtual_pypi.py` builds `requirements/virtual-pypi/` (not version-controlled) with the
same shape as the real server:

- one directory per package, named after the distribution's own `Name`;
- hard links to the wheel bundles in `requirements/wheels/`;
- a few source distributions, older versions and the common build backends.

```bash
python scripts/deploy/download_wheels.py                 # bundles, if not there yet
python hpc/dev/build_virtual_pypi.py
python jupyter/pypi_index/mpp_simple_index.py --root requirements/virtual-pypi
python -m http.server 8765 --bind 127.0.0.1 --directory requirements/virtual-pypi
PIP_CONFIG_FILE=/dev/null pip install --index-url http://127.0.0.1:8765/simple/ -r requirements/backend.lock
```

What was verified this way on Windows:

- 245 projects indexed in about 2 s, with `--check` reporting the index current afterwards;
- a fresh virtual environment installed the full `backend.lock` and `frontend.lock` from the index
  only, and `pip check` was clean;
- every pinned Linux package (backend, frontend, HPC worker; 232 files) resolved for
  `manylinux`/CPython 3.12;
- an sdist (`tabulate==0.9.0`) was built and installed from the index.

## Tests

`.venv-backend/Scripts/python -m pytest tests/tools`:

- **`test_simple_index.py`** covers: name normalization and directory merging, legacy and odd sdist
  names, unicode paths, escaping, hashes, links resolving to real files, unchanged reruns, dry run and
  `--check`, warnings vs `--strict`, a foreign `simple` directory, PEP 691, and pip against a local
  `http.server` (download, and `requires-python` honoured).
- **`test_publish.py`**.
- **`test_virtual_pypi.py`** runs only when the mirror exists. It checks that every pin is on the index
  and that the index is current.
- **The symlink-switch test runs only on Linux/macOS.** Run the suite once on the head node before the
  first real run on the PyPI host.
