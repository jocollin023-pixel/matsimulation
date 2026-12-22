#!/usr/bin/env python3
"""Download and prepare the programs' data in ONE folder of the project: <MPP_DATA>
(default <checkout>/data).

    python3 scripts/setup/prepare_data.py --all                       # QE, ABINIT, CP2K
    (downloads)
    python3 scripts/setup/prepare_data.py --qe --abinit
    python3 scripts/setup/prepare_data.py --cp2k --cp2k-source ~/cp2k-2024.1/data
    python3 scripts/setup/prepare_data.py --vasp-potcars /path/to/potpaw_PBE.54     #
    licensed, never downloaded
    python3 scripts/setup/prepare_data.py --status

Layout (the generated mpp-env.sh / pmgrc.yaml point the jobs here;
docs/programs-and-data.md):

    data/qe/SSSP_efficiency/            SSSP 1.3.0 PBE efficiency   (QE methods pbe,
                                        pbesol)
    data/qe/SSSP_precision/             SSSP 1.3.0 PBE precision    (QE method
                                        pbe_precision)
    data/qe/PseudoDojo_NC_SR_PBE/       --qe-extra: norm-conserving (optics, Raman:
                                        nc_pseudo_family)
    data/qe/PseudoDojo_NC_FR_PBE/       --qe-extra: fully relativistic (anisotropy:
                                        fr_pseudo_family)
    data/abinit/pseudos/                PseudoDojo ONCVPSP PBE and PBEsol tables (abipy,
                                        ABIPY_PSREPOS_ROOT)
    data/cp2k/raw/                      CP2K basis sets and GTH potentials (from the
                                        CP2K source or GitHub)
    data/cp2k/pmg/                      the same converted for pymatgen
                                        (PMG_CP2K_DATA_DIR)
    data/vasp/potcars/POT_GGA_PAW_PBE_54/   POTCARs in pymatgen's layout
                                            (PMG_VASP_PSP_DIR)
    data/downloads/                     the downloaded archives (cache;
                                        --clean-downloads removes it)
    data/MANIFEST.json                  what was installed, from where, with checksums

Needs internet access for the downloads (only on the machine that runs it; on a cluster
the folder is on the shared file system). The ABINIT and CP2K steps use the worker
environment's abips.py and pmg (from site.conf MPP_WORKER_ENV, or --worker-env). Safe to
re-run: finished parts are skipped unless --force.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import configure  # noqa: E402  (same folder; stdlib only)

# Materials Cloud archive record of SSSP (all versions) and its failover mirror; the MD5
# sums are the archive's own, so a file from either mirror is verified the same way.
SSSP_MIRRORS = (
    "https://archive.materialscloud.org",
    "https://materialscloud-archive-failover.cineca.it",
)
SSSP_PATH = "/api/records/rcyfm-68h65/files/{name}/content"
QE_SETS = {
    # family folder: (archive, md5)
    "SSSP_efficiency": (
        "SSSP_1.3.0_PBE_efficiency.tar.gz",
        "a58f1b3373f330179fd0832c48bb9a52",
    ),
    "SSSP_precision": (
        "SSSP_1.3.0_PBE_precision.tar.gz",
        "fde94756886f32ada7bf597547557eb5",
    ),
}
QE_EXTRA = {
    "PseudoDojo_NC_SR_PBE": (
        "http://www.pseudo-dojo.org/pseudos/nc-sr-04_pbe_standard_upf.tgz"
    ),
    "PseudoDojo_NC_FR_PBE": (
        "http://www.pseudo-dojo.org/pseudos/nc-fr-04_pbe_standard_upf.tgz"
    ),
}
ABINIT_TABLES = ("ONCVPSP-PBE-SR-PDv0.4", "ONCVPSP-PBEsol-SR-PDv0.4")
CP2K_TAG = "v2024.1"
CP2K_FILES = (
    "BASIS_MOLOPT",
    "BASIS_MOLOPT_UZH",
    "BASIS_ADMM",
    "BASIS_ADMM_UZH",
    "BASIS_ADMM_MOLOPT",
    "GTH_POTENTIALS",
    "POTENTIAL_UZH",
    "BASIS_SET",
    "POTENTIAL",
)
CP2K_URL = "https://raw.githubusercontent.com/cp2k/cp2k/{tag}/data/{name}"


def log(msg: str) -> None:
    print(f"[data] {msg}", flush=True)


def md5sum(path: Path) -> str:
    h = hashlib.md5()  # noqa: S324 (checksum published by the archive, not security)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(
    urls: str | list[str], dest: Path, md5: str | None = None, attempts: int = 3
) -> Path:
    """Fetch the first URL that works (mirrors in order, a few attempts each) and
    verify the MD5."""
    if dest.exists() and (md5 is None or md5sum(dest) == md5):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    errors = []
    for url in [urls] if isinstance(urls, str) else urls:
        for attempt in range(1, attempts + 1):
            log(f"download {url}" + (f" (attempt {attempt})" if attempt > 1 else ""))
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "mpplatform-prepare-data"}
                )
                with (
                    urllib.request.urlopen(req, timeout=120) as r,
                    tmp.open("wb") as f,
                ):  # noqa: S310
                    shutil.copyfileobj(r, f, 1 << 20)
            except OSError as exc:  # URLError, HTTPError (503 ...), timeouts
                errors.append(f"{url}: {exc}")
                time.sleep(5 * attempt)
                continue
            if md5 and md5sum(tmp) != md5:
                errors.append(f"{url}: checksum mismatch")
                tmp.unlink()
                continue
            tmp.replace(dest)
            return dest
    raise SystemExit("download failed:\n  " + "\n  ".join(errors))


def _safe_extract(archive: Path, target: Path) -> None:
    with tarfile.open(archive) as tar:
        tar.extractall(target, filter="data")


def _collect_upf(src: Path, dest: Path) -> int:
    """Copy every .upf/.UPF under src (any depth) flat into dest. Returns the count."""
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in src.rglob("*"):
        if f.is_file() and f.suffix.lower() == ".upf":
            shutil.copy2(f, dest / f.name)
            n += 1
    return n


def _replace_dir(new: Path, final: Path) -> None:
    final.parent.mkdir(parents=True, exist_ok=True)
    old = final.with_name(final.name + ".old")
    if final.exists():
        if old.exists():
            shutil.rmtree(old)
        final.rename(old)
    new.rename(final)
    if old.exists():
        shutil.rmtree(old)


# -----------------------------------------------------------------------------------
# programs
def prepare_qe(data: Path, manifest: dict, extra: bool, force: bool) -> None:
    sets = {
        k: ([b + SSSP_PATH.format(name=a) for b in SSSP_MIRRORS], a, m)
        for k, (a, m) in QE_SETS.items()
    }
    if extra:
        sets.update({k: (u, Path(u).name, None) for k, u in QE_EXTRA.items()})
    for family, (url, archive, md5) in sets.items():
        final = data / "qe" / family
        if final.is_dir() and any(final.iterdir()) and not force:
            log(f"qe/{family}: present")
            continue
        path = download(url, data / "downloads" / archive, md5)
        with tempfile.TemporaryDirectory(dir=data) as tmp:
            _safe_extract(path, Path(tmp) / "x")
            n = _collect_upf(Path(tmp) / "x", Path(tmp) / family)
            if n == 0:
                raise SystemExit(f"no UPF files in {archive}")
            _replace_dir(Path(tmp) / family, final)
        log(f"qe/{family}: {n} pseudopotentials")
        manifest[f"qe/{family}"] = {
            "source": url if isinstance(url, str) else url[0],
            "archive": archive,
            "md5": md5 or md5sum(path),
            "files": n,
        }


def _worker_tool(worker_env: Path, name: str) -> str:
    tool = worker_env / "bin" / name
    if not tool.exists():
        raise SystemExit(
            f"{tool} not found: build the worker environment first (MPP_WORKER_ENV)"
        )
    return str(tool)


def prepare_abinit(data: Path, manifest: dict, worker_env: Path, force: bool) -> None:
    root = data / "abinit" / "pseudos"
    root.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "ABIPY_PSREPOS_ROOT": str(root), "TQDM_DISABLE": "1"}
    for table in ABINIT_TABLES:
        if (root / table).is_dir() and not force:
            log(f"abinit/pseudos/{table}: present")
            continue
        if force and (root / table).exists():
            shutil.rmtree(root / table)
        log(f"abinit: abips.py install {table}")
        subprocess.run(
            [_worker_tool(worker_env, "abips.py"), "install", table],
            env=env,
            check=True,
        )
        manifest[f"abinit/pseudos/{table}"] = {
            "source": "PseudoDojo via abipy (abips.py install)"
        }


def prepare_cp2k(
    data: Path, manifest: dict, worker_env: Path, source: Path | None, force: bool
) -> None:
    raw, pmg = data / "cp2k" / "raw", data / "cp2k" / "pmg"
    if pmg.is_dir() and any(pmg.iterdir()) and not force:
        log("cp2k/pmg: present")
        return
    raw.mkdir(parents=True, exist_ok=True)
    if source:
        if not source.is_dir():
            raise SystemExit(f"--cp2k-source {source} is not a directory")
        files = [
            f
            for f in source.iterdir()
            if f.is_file() and ("BASIS" in f.name or "POTENTIAL" in f.name)
        ]
        for f in files:
            shutil.copy2(f, raw / f.name)
        origin = str(source)
        log(f"cp2k: {len(files)} basis/potential files from {source}")
    else:
        for name in CP2K_FILES:
            try:
                download(CP2K_URL.format(tag=CP2K_TAG, name=name), raw / name)
            except OSError as exc:
                log(f"cp2k: {name} not downloaded ({exc}); skipped")
        origin = CP2K_URL.format(tag=CP2K_TAG, name="*")
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        # pmg config --cp2k asks a question if the target exists
        target = Path(tmp) / "pmg"
        log("cp2k: pmg config --cp2k (conversion for pymatgen)")
        subprocess.run(
            [
                _worker_tool(worker_env, "pmg"),
                "config",
                "--cp2k",
                str(raw),
                str(target),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        _replace_dir(target, pmg)
    manifest["cp2k"] = {
        "source": origin,
        "raw_files": sorted(f.name for f in raw.iterdir()),
    }


def prepare_vasp(
    data: Path, manifest: dict, worker_env: Path, potcars: Path, force: bool
) -> None:
    """POTCARs are licensed by VASP Software GmbH: they are never downloaded, only
    converted."""
    final = data / "vasp" / "potcars"
    if (final / "POT_GGA_PAW_PBE_54").is_dir() and not force:
        log("vasp/potcars: present")
        return
    src = potcars
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        if potcars.is_file():  # a tar archive of potpaw_PBE.54
            _safe_extract(potcars, Path(tmp) / "src")
            src = Path(tmp) / "src"
        # pmg config -p wants the folder that CONTAINS potpaw_PBE.54 (or similar)
        # folders
        if (src / "Si").is_dir() or (src / "H").is_dir():
            wrapped = Path(tmp) / "wrap"
            wrapped.mkdir()
            (wrapped / "potpaw_PBE.54").symlink_to(
                src.resolve(), target_is_directory=True
            )
            src = wrapped
        target = Path(tmp) / "potcars"
        log(f"vasp: pmg config -p {src}")
        subprocess.run(
            [_worker_tool(worker_env, "pmg"), "config", "-p", str(src), str(target)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        if not (target / "POT_GGA_PAW_PBE_54").is_dir():
            raise SystemExit(
                "no POT_GGA_PAW_PBE_54 after conversion: give the potpaw_PBE.54"
                " distribution (atomate2's input sets use the PBE_54 POTCARs)"
            )
        _replace_dir(target, final)
    for p in [final, *final.rglob("*")]:  # licensed: owner (and group) only
        p.chmod(0o750 if p.is_dir() else 0o640)
    manifest["vasp/potcars"] = {
        "source": "licensed POTCARs supplied by the site (not redistributable)"
    }


def prepare_lammps(data: Path, manifest: dict, source: Path, force: bool) -> None:
    """Copy the potentials/ folder of a LAMMPS source tree (LAMMPS ships it; nothing
    is downloaded)."""
    final = data / "lammps" / "potentials"
    if final.is_dir() and any(final.iterdir()) and not force:
        log("lammps/potentials: present")
        return
    if (source / "potentials").is_dir():
        source = source / "potentials"
    if not source.is_dir():
        raise SystemExit(f"--lammps-potentials {source} is not a directory")
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        target = Path(tmp) / "potentials"
        shutil.copytree(source, target, symlinks=False)
        _replace_dir(target, final)
    manifest["lammps/potentials"] = {"source": str(source)}
    log(f"lammps: potentials copied from {source}")


# -----------------------------------------------------------------------------------
# status
def status(data: Path) -> None:
    def count(p: Path, pattern="*") -> int:
        return sum(1 for _ in p.glob(pattern)) if p.is_dir() else 0

    rows = [
        ("QE SSSP_efficiency", count(data / "qe/SSSP_efficiency")),
        ("QE SSSP_precision", count(data / "qe/SSSP_precision")),
        ("QE PseudoDojo_NC_SR_PBE (optional)", count(data / "qe/PseudoDojo_NC_SR_PBE")),
        ("QE PseudoDojo_NC_FR_PBE (optional)", count(data / "qe/PseudoDojo_NC_FR_PBE")),
        *[
            (f"ABINIT {t}", count(data / "abinit/pseudos" / t, "**/*"))
            for t in ABINIT_TABLES
        ],
        ("CP2K pmg data (elements)", count(data / "cp2k/pmg")),
        ("VASP POT_GGA_PAW_PBE_54", count(data / "vasp/potcars/POT_GGA_PAW_PBE_54")),
        ("LAMMPS potentials", count(data / "lammps/potentials")),
    ]
    print(f"data folder: {data}")
    for name, n in rows:
        print(f"  {'ok ' if n else '-- '} {name:<38} {n} files")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--site", default=str(configure.APP_DIR / "site" / "site.conf"))
    ap.add_argument(
        "--data",
        help="data folder (default: MPP_DATA of site.conf, else <checkout>/data)",
    )
    ap.add_argument(
        "--worker-env", help="worker environment (default: MPP_WORKER_ENV of site.conf)"
    )
    ap.add_argument("--all", action="store_true", help="--qe --abinit --cp2k")
    ap.add_argument(
        "--qe", action="store_true", help="SSSP 1.3.0 PBE efficiency and precision"
    )
    ap.add_argument(
        "--qe-extra",
        action="store_true",
        help="also PseudoDojo NC scalar- and fully-relativistic UPF",
    )
    ap.add_argument(
        "--abinit", action="store_true", help="PseudoDojo ONCVPSP PBE and PBEsol tables"
    )
    ap.add_argument(
        "--cp2k",
        action="store_true",
        help="CP2K basis sets/potentials, converted for pymatgen",
    )
    ap.add_argument(
        "--cp2k-source",
        type=Path,
        help="the data/ folder of your CP2K source (else GitHub)",
    )
    ap.add_argument(
        "--vasp-potcars",
        type=Path,
        help="potpaw_PBE.54 folder or .tgz (licensed, from your VASP account)",
    )
    ap.add_argument(
        "--lammps-potentials",
        type=Path,
        help="the potentials/ folder of your LAMMPS source (or the source root)",
    )
    ap.add_argument(
        "--force", action="store_true", help="redo parts that are already present"
    )
    ap.add_argument(
        "--clean-downloads",
        action="store_true",
        help="delete data/downloads afterwards",
    )
    ap.add_argument(
        "--status", action="store_true", help="show what is installed and exit"
    )
    args = ap.parse_args(argv)

    site = (
        configure.read_site(Path(args.site))
        if Path(args.site).exists()
        else configure.read_site(Path("/dev/null"))
    )
    data = Path(args.data or site["MPP_DATA"]).resolve()
    worker_env = Path(args.worker_env or site["MPP_WORKER_ENV"])
    if args.status:
        status(data)
        return 0
    if args.all:
        args.qe = args.abinit = args.cp2k = True
    if not (
        args.qe
        or args.qe_extra
        or args.abinit
        or args.cp2k
        or args.vasp_potcars
        or args.lammps_potentials
    ):
        ap.error(
            "choose what to prepare: --all, --qe, --abinit, --cp2k, --vasp-potcars,"
            " --lammps-potentials, or --status"
        )

    data.mkdir(parents=True, exist_ok=True)
    manifest_path = data / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    try:
        if args.qe or args.qe_extra:
            prepare_qe(data, manifest, args.qe_extra, args.force)
        if args.abinit:
            prepare_abinit(data, manifest, worker_env, args.force)
        if args.cp2k:
            prepare_cp2k(data, manifest, worker_env, args.cp2k_source, args.force)
        if args.vasp_potcars:
            prepare_vasp(data, manifest, worker_env, args.vasp_potcars, args.force)
        if args.lammps_potentials:
            prepare_lammps(data, manifest, args.lammps_potentials, args.force)
    finally:
        manifest["updated"] = _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds")
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    if args.clean_downloads:
        shutil.rmtree(data / "downloads", ignore_errors=True)
    status(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
