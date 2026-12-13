# PEP 503 index for the private PyPI

`mpp_simple_index.py` adds a pip-compatible `simple/` index to the existing `http.server` package
directory without changing the server or the package files. Full documentation: [docs/project overview/private-pypi-index.md](../../docs/project%20overview/private-pypi-index.md).

```bash
python3 mpp_simple_index.py --root <docroot> --dry-run     # shows what would be written
python3 mpp_simple_index.py --root <docroot>               # build / update  (first real run: with approval)
python3 mpp_simple_index.py --root <docroot> --check       # 0 current, 1 stale, 2 error
```

`systemd/` holds the regeneration timer (install with approval). Tests: `tests/tools/test_simple_index.py`.
