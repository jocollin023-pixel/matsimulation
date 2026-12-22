"""The private PyPI's package feed (``<index>/packages.json`` written by
jupyter/pypi_index/mpp_simple_index.py).

Used for searching and for choosing versions: only names and versions that exist in the
feed can be installed (no free-text requirement strings), versions are filtered by
``Requires-Python`` and by the wheel tags the environment's interpreter supports, and
every file's sha256 goes into the project's hashed lock file.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterable
from urllib.request import Request, urlopen

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import Tag, parse_tag
from packaging.version import InvalidVersion, Version

NAME_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")


class IndexError_(RuntimeError):
    """The package index could not be read."""


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def feed_url(index_url: str) -> str:
    return index_url.rstrip("/") + "/packages.json"


# --- plain pip (terminal, %pip in notebooks, project environments) uses the private index too ---
PIP_SOURCE_VARS = (
    "PIP_INDEX_URL",
    "PIP_EXTRA_INDEX_URL",
    "PIP_FIND_LINKS",
    "PIP_NO_INDEX",
    "PIP_TRUSTED_HOST",
)


def pip_settings(index_url: str) -> dict[str, str]:
    """pip options that make the private index the only package source
    (``--trusted-host`` for plain http)."""
    url = index_url.rstrip("/") + "/"
    out = {"index-url": url}
    if url.startswith("http://"):
        out["trusted-host"] = url.split("/")[2].split(":")[0]
    return out


def pip_environment(index_url: str, environ: dict[str, str]) -> dict[str, str]:
    """``environ`` with pip pointed at the private index only (other package sources
    removed)."""
    env = {k: v for k, v in environ.items() if k not in PIP_SOURCE_VARS}
    for key, value in pip_settings(index_url).items():
        env["PIP_" + key.upper().replace("-", "_")] = value
    return env


def pip_config_text(index_url: str) -> str:
    """Contents of a pip configuration file (``<venv>/pip.conf``, ``pip.ini`` on
    Windows)."""
    lines = [
        "# Written by mpp-jupyterlab: packages come from the private index only.",
        "[global]",
    ]
    lines += [f"{key} = {value}" for key, value in pip_settings(index_url).items()]
    return "\n".join(lines) + "\n"


class PackageIndex:
    def __init__(self, index_url: str, ttl: float = 60.0, opener=urlopen):
        self.index_url = index_url.rstrip("/") + "/"
        self.ttl = ttl
        self._opener = opener
        self._cached: dict | None = None
        self._fetched = 0.0
        self._last_modified: str | None = None

    def _load(self) -> dict[str, dict]:
        if self._cached is not None and time.monotonic() - self._fetched < self.ttl:
            return self._cached
        request = Request(
            feed_url(self.index_url), headers={"User-Agent": "mpp-jupyterlab"}
        )
        if self._last_modified and self._cached is not None:
            request.add_header("If-Modified-Since", self._last_modified)
        try:
            with self._opener(request, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self._last_modified = resp.headers.get("Last-Modified")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "code", None) == 304 and self._cached is not None:
                self._fetched = time.monotonic()
                return self._cached
            if self._cached is not None:  # keep serving the last good copy
                return self._cached
            raise IndexError_(
                f"The package index is not reachable ({exc.__class__.__name__})."
            ) from exc
        self._cached = {p["normalized"]: p for p in data.get("projects", [])}
        self._fetched = time.monotonic()
        return self._cached

    def search(self, query: str, limit: int | None = 50, offset: int = 0) -> list[dict]:
        """Matching projects: exact name first, then name prefix, then the rest; A-Z
        within each group. An empty query lists every project A-Z (browsing)."""
        return self.browse(query, offset, limit)["results"]

    def browse(self, query: str = "", offset: int = 0, limit: int | None = 50) -> dict:
        """One page of :meth:`search` with the total number of matches."""
        projects = self._load()
        q = (query or "").strip().lower()
        nq = normalize(q) if q else ""
        hits = []
        for norm, p in projects.items():
            if (
                not q
                or q in norm
                or q in (p.get("summary") or "").lower()
                or q in p["name"].lower()
            ):
                score = (
                    0 if not q else 0 if norm == nq else 1 if norm.startswith(nq) else 2
                )
                hits.append(
                    (
                        score,
                        norm,
                        {
                            "name": p["name"],
                            "normalized": norm,
                            "summary": p.get("summary"),
                            "latest": p.get("latest"),
                            "versions": len(p.get("versions") or {}),
                        },
                    )
                )
        hits.sort(key=lambda h: (h[0], h[1]))
        offset = max(0, offset)
        page = hits[offset:] if limit is None else hits[offset : offset + max(0, limit)]
        return {"total": len(hits), "offset": offset, "results": [h[2] for h in page]}

    def project(self, name: str) -> dict:
        if not NAME_RE.match(name or ""):
            raise ValueError("Invalid package name.")
        p = self._load().get(normalize(name))
        if p is None:
            raise KeyError(name)
        return p

    def versions(
        self, name: str, python_version: str, supported_tags: Iterable[Tag]
    ) -> list[dict]:
        """Versions installable into an environment with this Python and these tags,
        newest first."""
        tags = set(supported_tags)
        out = []
        for version, files in self.project(name)["versions"].items():
            usable = [
                f
                for f in files
                if _python_ok(f.get("requires_python"), python_version)
                and (
                    f["packagetype"] == "sdist"
                    or any(t in tags for w in f["wheel_tags"] for t in parse_tag(w))
                )
            ]
            out.append(
                {
                    "version": version,
                    "installable": bool(usable),
                    "kinds": sorted({f["packagetype"] for f in usable}),
                    "requires_python": next(
                        (
                            f.get("requires_python")
                            for f in files
                            if f.get("requires_python")
                        ),
                        None,
                    ),
                }
            )
        return sorted(out, key=lambda v: _vkey(v["version"]), reverse=True)

    def hashes(self, name: str, version: str) -> list[str]:
        try:
            files = self.project(name)["versions"].get(version, [])
        except KeyError:
            return []
        return sorted({f["sha256"] for f in files if f.get("sha256")})

    def check_requirement(self, name: str, version: str) -> str:
        """``name==version`` when both exist in the feed; raises otherwise."""
        project = self.project(name)
        if version not in project["versions"]:
            raise KeyError(f"{name} {version}")
        return f"{project['name']}=={version}"


def _python_ok(spec: str | None, python_version: str) -> bool:
    if not spec:
        return True
    try:
        return SpecifierSet(spec).contains(python_version, prereleases=True)
    except InvalidSpecifier:
        return True


def _vkey(version: str):
    try:
        return (1, Version(version))
    except InvalidVersion:
        return (0, Version("0"))
