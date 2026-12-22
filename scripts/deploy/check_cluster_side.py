"""Check the HPC side when the backend runs elsewhere (e.g. on Windows,
docs/windows-backend.md).

Run it on the head node as the service account, with the WORKER environment's python:

    /opt/mpplatform/worker-env/bin/python scripts/deploy/check_cluster_side.py
    /opt/mpplatform/worker-env/bin/python scripts/deploy/check_cluster_side.py --project
    mp_prod --partition materials

Only the jobflow-remote/atomate2 packages are needed (no Django, no .env). It checks:
- the worker environment, with package versions compared to requirements/worker.txt
- the Runner's project file and the work_dir
- MongoDB (queue database and jobstore)
- whether the Runner is running
- SLURM (partition, `sbatch --test-only`)
- the atomate2 and pymatgen settings the jobs use
- Quantum ESPRESSO (when offered): pw.x, the pseudopotential root, the post-processing
  programs and the optional packages of the property engines (docs/modeling
  program/qe-properties.md)
- ABINIT and CP2K (when offered): executables, data files and the optional packages of
  the property engines (docs/modeling program/abinit-properties.md, docs/modeling
  program/cp2k-properties.md)

It changes nothing. `sbatch --test-only` validates a job request without submitting it,
and a temporary empty file is created and removed in each work_dir. Exit code: 0 when
nothing failed (warnings allowed), 1 otherwise.
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHARED = [
    "atomate2",
    "jobflow",
    "jobflow-remote",
    "pymatgen",
    "phonopy",
    "custodian",
    "maggma",
    "monty",
]
FORCEFIELDS = {"MACE-MP-0": "mace", "CHGNet": "chgnet", "M3GNet": "matgl"}
COUNTS = {"PASS": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}


def say(status: str, item: str, detail: str = "", hint: str = "") -> None:
    COUNTS[status] += 1
    print(f"[{status}] {item}" + (f": {detail}" if detail else ""))
    if hint and status in ("WARN", "FAIL"):
        print(f"       -> {hint}")


def section(title: str) -> None:
    print(f"\n== {title} " + "=" * max(0, 74 - len(title)))


def unquoted_exports(export: dict | None) -> list[str]:
    """Names of exec_config exports the SLURM script would break on.

    jobflow-remote writes each one as ``export NAME=value`` without quoting, so the
    value must be a single shell word: a command with a space or a redirect needs its
    own quotes inside the YAML string ("'srun vasp_std'"), otherwise bash fails on that
    line and the variable is not set.
    """
    import shlex

    bad = []
    for name, value in (export or {}).items():
        try:
            lexer = shlex.shlex(str(value), posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            words = list(lexer)
        except ValueError:  # unbalanced quotes
            words = [None, None]
        if len(words) > 1:
            bad.append(name)
    return bad


def effective_export(project, ec) -> tuple[dict, str | None]:
    """The environment an exec_config gives a job: its ``export`` block plus whatever
    its ``pre_run`` sets after a worker's ``pre_run`` (the order of the SLURM
    script). The standard project file (deploy/jfremote/mp_prod.yaml) sets everything
    in ``pre_run`` by sourcing the generated site/generated/programs/<id>.sh. Returns
    (variables, error message or None)."""
    env = {k: str(v) for k, v in (getattr(ec, "export", None) or {}).items()}
    worker = (
        next(iter(project.workers.values()), None)
        if project and project.workers
        else None
    )
    script = "\n".join(
        s for s in (getattr(worker, "pre_run", None), getattr(ec, "pre_run", None)) if s
    )
    if not script:
        return env, None
    try:
        # A clean baseline, so the result does not depend on the shell this check runs
        # in.
        base = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(Path.home()),
            "USER": os.environ.get("USER", ""),
            "LANG": "C.UTF-8",
        }
        out = subprocess.run(
            ["bash", "-c", script + "\nenv -0"],
            capture_output=True,
            timeout=60,
            check=False,
            env=base,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return env, str(exc)
    if out.returncode != 0:
        return (
            env,
            (
                out.stderr.decode(errors="replace").strip().splitlines()
                or [f"exit {out.returncode}"]
            )[-1],
        )
    after = dict(
        i.split("=", 1)
        for i in out.stdout.decode(errors="replace").split("\0")
        if "=" in i
    )
    env.update(
        {
            k: v
            for k, v in after.items()
            if base.get(k) != v and k not in ("_", "SHLVL", "PWD", "OLDPWD")
        }
    )
    return env, None


def short(exc: BaseException, limit: int = 250) -> str:
    return f"{type(exc).__name__}: {exc}".replace("\n", " ")[:limit]


def run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False
    )


# --------------------------------------------------------------------------------------------- checks


def check_host() -> None:
    section("Host and worker environment")
    (
        say("PASS", "Operating system", sys.platform)
        if sys.platform.startswith("linux")
        else say(
            "WARN", "Operating system", sys.platform, "Run this on the Linux head node."
        )
    )
    if os.name == "posix" and os.geteuid() == 0:
        say("FAIL", "User", "root", "Run as the unprivileged service account.")
    else:
        say("PASS", "User", os.environ.get("USER") or "?")
    say("PASS", "Host name", socket.gethostname())
    say("PASS", "Python", f"{sys.version.split()[0]} ({sys.executable})")
    jf = shutil.which("jf")
    mine = Path(sys.executable).parent / "jf"
    if not jf:
        say(
            "FAIL",
            "jf on PATH",
            "not found",
            "source site/generated/runner.env (it puts the worker environment on PATH)",
        )
    elif Path(jf).resolve() != mine.resolve():
        say(
            "WARN",
            "jf on PATH",
            jf,
            f"Not this environment's jf ({mine}); the Runner must use the worker"
            " environment.",
        )
    else:
        say("PASS", "jf on PATH", jf)


def check_versions(requirements: Path) -> None:
    section("Package versions (must equal the backend's)")
    wanted: dict[str, str] = {}
    if requirements.is_file():
        for line in requirements.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^([A-Za-z0-9._-]+)==(\S+)", line.strip())
            if m:
                wanted[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    else:
        say(
            "WARN",
            "requirements/worker.txt",
            f"{requirements} not found",
            "Copy it from the backend machine (export_worker_requirements.py) to"
            " compare versions.",
        )
    for dist in SHARED:
        try:
            have = md.version(dist)
        except md.PackageNotFoundError:
            say("FAIL", dist, "not installed", "pip install -r requirements/worker.txt")
            continue
        want = wanted.get(dist)
        if want and want != have:
            say(
                "FAIL",
                dist,
                f"{have} here, backend has {want}",
                "pip install -r requirements/worker.txt",
            )
        else:
            say("PASS", dist, have)


def load_project(name: str | None):
    section("jobflow-remote project (the Runner's copy)")
    try:
        from jobflow_remote.config.manager import ConfigManager

        cm = ConfigManager()
        data = cm.get_project_data(name)
    except Exception as exc:  # noqa: BLE001
        say(
            "FAIL",
            "Project file",
            short(exc),
            "Install deploy/jfremote/mp_prod.yaml as ~/.jfremote/mp_prod.yaml "
            "and export JFREMOTE_PROJECT=mp_prod.",
        )
        return None
    say("PASS", "Project", f"{data.project.name} ({data.filepath})")
    if os.name == "posix" and Path(data.filepath).stat().st_mode & 0o077:
        say(
            "FAIL",
            "Project file permissions",
            oct(Path(data.filepath).stat().st_mode & 0o777),
            f"chmod 600 {data.filepath}",
        )
    return data.project


def check_workers(project) -> None:
    for name, w in project.workers.items():
        sched = w.scheduler_type if isinstance(w.scheduler_type, str) else "custom"
        if w.type != "local" or sched != "slurm":
            say(
                "FAIL",
                f"Worker {name}",
                f"type={w.type}, scheduler_type={sched}",
                "On the head node use type: local and scheduler_type: slurm.",
            )
        else:
            say("PASS", f"Worker {name}", "local, slurm")
        work_dir = Path(str(w.work_dir))
        try:
            with tempfile.NamedTemporaryFile(dir=work_dir, prefix=".mp-check-"):
                pass
            say("PASS", f"Worker {name} work_dir", f"{work_dir} (writable)")
        except OSError as exc:
            say(
                "FAIL",
                f"Worker {name} work_dir",
                short(exc),
                f"mkdir -p {work_dir} on the shared file system",
            )
        if "activate" not in (w.pre_run or ""):
            say(
                "WARN",
                f"Worker {name} pre_run",
                "does not activate an environment",
                "source /opt/mpplatform/worker-env/bin/activate",
            )
        if w.resources:
            say(
                "WARN",
                f"Worker {name} resources",
                str(w.resources),
                "Ignored for platform jobs; set SBATCH_PARTITION/SBATCH_ACCOUNT in the"
                " Runner's environment.",
            )
    ec = project.exec_config or {}
    for prog in ("vasp", "qe", "cp2k", "abinit", "aims", "forcefields", "lammps"):
        if prog not in ec:
            say(
                "SKIP",
                f"exec_config {prog}",
                "not defined (fine if the program is not offered)",
            )
            continue
        export, env_err = effective_export(project, ec[prog])
        if env_err:
            say(
                "FAIL",
                f"exec_config {prog} environment",
                env_err,
                "set <ID>_BIN in site/site.conf, run scripts/setup/configure.py",
            )
        say(
            "PASS",
            f"exec_config {prog}",
            f"modules: {', '.join(ec[prog].modules or []) or '-'}",
        )
        # the raw YAML block, not the evaluated environment
        bad = unquoted_exports(ec[prog].export)
        if bad:
            say(
                "FAIL",
                f"exec_config {prog} quoting",
                f"not a single shell word: {', '.join(bad)}",
                "jobflow-remote writes `export NAME=value` unquoted; quote inside the"
                " YAML: \"'srun vasp_std'\".",
            )
        if prog == "aims" and "aims.out" not in str(
            export.get("ATOMATE2_AIMS_CMD", "")
        ):
            say(
                "FAIL",
                "aims command",
                "ATOMATE2_AIMS_CMD does not write aims.out",
                "e.g. \"'srun aims.x > aims.out'\"",
            )
        cmd_var = {
            "vasp": "ATOMATE2_VASP_CMD",
            "cp2k": "ATOMATE2_CP2K_CMD",
            "aims": "ATOMATE2_AIMS_CMD",
        }.get(prog)
        if cmd_var and cmd_var not in export:
            say(
                "WARN",
                f"{prog} command",
                f"{cmd_var} not exported",
                "atomate2 would run its default (no srun).",
            )


def check_databases(project) -> None:
    section("MongoDB")
    try:
        from jobflow_remote.jobs.jobcontroller import JobController

        jc = JobController.from_project(project)
        names = jc.db.list_collection_names()
    except Exception as exc:  # noqa: BLE001
        say(
            "FAIL",
            "Queue database",
            short(exc),
            "Check queue.store (host, port, user, password) and that mongod runs.",
        )
        return
    if jc.db.name.endswith("_dev"):
        say(
            "FAIL",
            "Queue database",
            f"{jc.db.name} ends in _dev",
            "Use a production database name.",
        )
    elif project.queue.auxiliary_collection not in names:
        say(
            "FAIL",
            "Queue database",
            f"{jc.db.name} not initialized",
            "jf admin reset   (first time only)",
        )
    else:
        say("PASS", "Queue database", jc.db.name)
    try:
        store = project.get_jobstore()
        store.connect()
        store.close()
        say("PASS", "Jobstore", "connected")
    except Exception as exc:  # noqa: BLE001
        say("FAIL", "Jobstore", short(exc))


def check_runner(project) -> None:
    section("Runner")
    try:
        from jobflow_remote.jobs.daemon import DaemonManager

        status = DaemonManager.from_project(project).check_status()
        (
            say("PASS", "Runner", "running")
            if status.name == "RUNNING"
            else say(
                "FAIL",
                "Runner",
                status.name.lower(),
                "jf runner start   (from a shell that sourced runner.env)",
            )
        )
    except Exception as exc:  # noqa: BLE001
        say("WARN", "Runner", f"status unknown ({short(exc, 120)})", "jf runner status")
    for var in ("JFREMOTE_PROJECT", "SBATCH_PARTITION", "SBATCH_ACCOUNT", "SBATCH_QOS"):
        value = os.environ.get(var)
        if value:
            say("PASS", var, value)
        elif var in ("JFREMOTE_PROJECT", "SBATCH_PARTITION"):
            say(
                "WARN",
                var,
                "not set in this shell",
                "source site/generated/runner.env (SLURM_* of site/site.conf), "
                "then restart the Runner so it has it too.",
            )
        else:
            say("SKIP", var, "not set (fine if your site does not need it)")


def check_slurm(partition: str | None, account: str | None) -> None:
    section("SLURM")
    for cmd in ("sbatch", "squeue", "scancel", "sinfo", "sacct"):
        path = shutil.which(cmd)
        say(
            "PASS" if path else "FAIL",
            cmd,
            path or "not on PATH",
            "Load SLURM in ~/.bashrc.",
        )
    if not shutil.which("sinfo"):
        return
    if not partition:
        say("SKIP", "Partition", "pass --partition or set SBATCH_PARTITION")
        return
    out = run(["sinfo", "-h", "-p", partition, "-o", "%P|%c|%l|%D|%a"])
    rows = [line for line in out.stdout.splitlines() if line.strip()]
    if out.returncode or not rows:
        say(
            "FAIL",
            f"Partition {partition}",
            out.stderr.strip() or "not found",
            "Ask the HPC administrator.",
        )
        return
    part, cpus, limit, nodes, avail = rows[0].split("|")
    say(
        "PASS",
        f"Partition {part.rstrip('*')}",
        f"{cpus} CPUs/node, time limit {limit}, {nodes} nodes, {avail}",
    )
    print(
        f"       (set CLUSTER_CORES_PER_NODE={cpus} and keep CLUSTER_MAX_WALLTIME_HOURS"
        f" within {limit} in the backend's .env)"
    )
    cmd = [
        "sbatch",
        "--test-only",
        "-p",
        partition,
        "--nodes=1",
        f"--ntasks-per-node={cpus.rstrip('+')}",
        "--time=00:10:00",
        "--wrap",
        "true",
    ]
    if account:
        cmd[2:2] = ["-A", account]
    test = run(cmd)
    if test.returncode == 0:
        say("PASS", "sbatch --test-only", (test.stderr or test.stdout).strip()[:160])
    else:
        say(
            "FAIL",
            "sbatch --test-only",
            (test.stderr or test.stdout).strip()[:200],
            "Check partition/account/QoS with the HPC administrator.",
        )


def check_job_settings(project) -> None:
    section("Settings the jobs read (atomate2, pymatgen)")
    path = Path(
        os.environ.get("ATOMATE2_CONFIG_FILE") or "~/.atomate2.yaml"
    ).expanduser()
    try:
        import atomate2  # noqa: F401  (loads and validates the settings file)

        say(
            "PASS" if path.is_file() else "WARN",
            "atomate2 settings",
            str(path) if path.is_file() else f"{path} not found, defaults used",
            "cp deploy/atomate2.yaml ~/.atomate2.yaml",
        )
    except Exception as exc:  # noqa: BLE001
        say(
            "FAIL",
            "atomate2 settings",
            f"{path}: {short(exc, 200)}",
            "Fix or remove the key named in the message.",
        )
    try:
        from pymatgen.core import SETTINGS as pmg
    except Exception as exc:  # noqa: BLE001
        say("FAIL", "pymatgen settings", short(exc))
        return
    ec = project.exec_config if project else {}

    def data_dir(label, key, extra=None):
        value = pmg.get(key)
        if not value or not Path(value).expanduser().is_dir():
            say(
                "FAIL",
                label,
                f"{key}={value or '(not set)'}",
                "Prepare the data (scripts/setup/prepare_data.py) and run configure.py:"
                " PMG_CONFIG_FILE -> site/generated/pmgrc.yaml.",
            )
        elif extra and not (Path(value).expanduser() / extra).is_dir():
            say(
                "FAIL",
                label,
                f"{Path(value) / extra} missing",
                "atomate2 uses the PBE_54 POTCARs: pmg config -p <folder with"
                " potpaw_PBE.54> <dir>",
            )
        else:
            say("PASS", label, value)

    if "vasp" in ec:
        data_dir("VASP POTCARs", "PMG_VASP_PSP_DIR", "POT_GGA_PAW_PBE_54")
    if "cp2k" in ec:
        data_dir("CP2K data", "PMG_CP2K_DATA_DIR")
    if "aims" in ec:
        data_dir("FHI-aims species", "AIMS_SPECIES_DIR")
    if "forcefields" in ec:
        import importlib.util

        for model, module in FORCEFIELDS.items():
            found = importlib.util.find_spec(module) is not None
            say(
                "PASS" if found else "WARN",
                f"{model} ({module})",
                "installed" if found else "missing",
                "pip install mace-torch chgnet matgl (only the models you offer)",
            )


QE_PROGRAMS = {
    "pw.x": "every QE property",
    "projwfc.x": "projected DOS, Löwdin charges",
    "pp.x": "charge density, potential, ELF, work function",
    "epsilon.x": "optics",
    "ph.x": "infrared/Raman",
    "dynmat.x": "infrared/Raman",
}
QE_PACKAGES = {
    "phonopy": "phonons, quasi-harmonic thermodynamics",
    "phono3py": "lattice thermal conductivity",
    "BoltzTraP2": "electronic transport",
}


def check_qe(project) -> None:
    """QE property engines: read-only checks (imports, directories, executables on
    this node's PATH)."""
    ec = project.exec_config if project else {}
    if "qe" not in ec:
        return
    import importlib.util

    section("Quantum ESPRESSO property engines")
    export = effective_export(project, ec["qe"])[0]
    root = export.get("QE_PSEUDO_DIR") or os.environ.get("QE_PSEUDO_DIR")
    if not root or not Path(root).is_dir():
        say(
            "FAIL",
            "QE_PSEUDO_DIR",
            root or "(not exported by exec_config.qe)",
            "export QE_PSEUDO_DIR=<root with one folder per pseudopotential family>",
        )
    else:
        families = sorted(d.name for d in Path(root).iterdir() if d.is_dir())
        say("PASS", "QE_PSEUDO_DIR", f"{root}: {', '.join(families) or 'no families'}")
    bin_dir = export.get("QE_BIN_DIR") or os.environ.get("QE_BIN_DIR")
    for program, used_for in QE_PROGRAMS.items():
        path = (
            (Path(bin_dir) / program)
            if bin_dir and (Path(bin_dir) / program).is_file()
            else shutil.which(program)
        )
        say(
            "PASS" if path else "WARN",
            program,
            str(path) if path else f"not found (needed for {used_for})",
            "Set QE_BIN in site/site.conf to the bin directory of the QE build, then"
            " run configure.py. This checks the head node; compute nodes must see the"
            " same path.",
        )
    for package, used_for in QE_PACKAGES.items():
        ok = importlib.util.find_spec(package) is not None
        say(
            "PASS" if ok else "WARN",
            package,
            "installed" if ok else f"missing (needed for {used_for})",
            f"pip install {package.lower()} in the worker environment (only if the"
            " property is offered).",
        )
    say(
        "PASS" if export.get("QE_MPI_COMMAND") else "WARN",
        "QE_MPI_COMMAND",
        export.get("QE_MPI_COMMAND")
        or "not set: post-processing programs run serially",
        "Set MPI_LAUNCHER in site/site.conf and run configure.py (programs/qe.sh sets"
        " QE_MPI_COMMAND).",
    )


ABINIT_PROGRAMS = {
    "abinit": ("ABINIT_CMD", "every ABINIT property"),
    "mrgddb": ("ABINIT_MRGDDB_CMD", "DFPT phonons, dielectric, QHA"),
    "anaddb": ("ABINIT_ANADDB_CMD", "DFPT phonons, dielectric, QHA"),
    "optic": ("ABINIT_OPTIC_CMD", "optics"),
}
ABINIT_TABLES = ("ONCVPSP-PBE-SR-PDv0.4", "ONCVPSP-PBEsol-SR-PDv0.4")


def check_abinit(project) -> None:
    """ABINIT property engines: read-only checks (abipy, executables, PseudoDojo
    tables, optional packages)."""
    ec = project.exec_config if project else {}
    if "abinit" not in ec:
        return
    import importlib.util

    section("ABINIT property engines")
    try:
        import abipy

        say("PASS", "abipy", getattr(abipy, "__version__", "importable"))
    except Exception as exc:  # noqa: BLE001
        say(
            "FAIL",
            "abipy",
            short(exc),
            "pip install abipy in the worker environment (requirements/worker.txt).",
        )
    try:
        from atomate2 import SETTINGS as a2
    except Exception:  # noqa: BLE001
        a2 = None
    abinit_cmd = getattr(a2, "ABINIT_CMD", None) or "abinit"
    for program, (setting, used_for) in ABINIT_PROGRAMS.items():
        configured = (
            os.environ.get(setting)
            if program == "optic"
            else getattr(a2, setting, None)
        )
        if program == "optic" and not configured and os.sep in abinit_cmd:
            sibling = Path(abinit_cmd.split()[0]).with_name("optic")
            configured = str(sibling) if sibling.exists() else None
        exe = (configured or program).split()[0]
        path = exe if Path(exe).is_file() else shutil.which(exe)
        say(
            "PASS" if path else ("FAIL" if program == "abinit" else "WARN"),
            program,
            str(path) if path else f"not found (needed for {used_for})",
            f"Set {setting}"
            f" ({'environment' if program == 'optic' else 'atomate2 settings'}) or add"
            " it to PATH. This checks the head node; compute nodes must see the same"
            " path.",
        )
    mpi = getattr(a2, "ABINIT_MPIRUN_CMD", None) or os.environ.get("ABINIT_MPIRUN_CMD")
    say(
        "PASS" if mpi else "WARN",
        "ABINIT_MPIRUN_CMD",
        mpi or "not set: the property engines run ABINIT serially",
        "e.g. ABINIT_MPIRUN_CMD=srun in the atomate2 settings",
    )
    try:
        from abipy.flowtk.psrepos import get_repo_from_name

        for name in ABINIT_TABLES:
            repo = get_repo_from_name(name)
            ok = repo.is_installed()
            say(
                "PASS" if ok else "WARN",
                f"PseudoDojo {name}",
                str(repo.dirpath) if ok else "not installed",
                f"abips.py install {name} (only the tables the methods use)",
            )
    except Exception as exc:  # noqa: BLE001
        say("SKIP", "PseudoDojo tables", short(exc))
    ok = importlib.util.find_spec("BoltzTraP2") is not None
    say(
        "PASS" if ok else "WARN",
        "BoltzTraP2",
        "installed" if ok else "missing (needed for transport)",
        "pip install boltztrap2 in the worker environment (only if the property is"
        " offered).",
    )
    say(
        "SKIP",
        "fr_pseudos / paw_pseudos",
        "method settings in the catalog (magnetic anisotropy and spin-orbit bands need"
        " fr_pseudos, DFT+U needs paw_pseudos); see docs/modeling"
        " program/abinit-properties.md",
    )


CP2K_PACKAGES = {
    "phonopy": "phonons, quasi-harmonic thermodynamics, dielectric response",
    "BoltzTraP2": "electronic transport",
}
CP2K_FEATURES = {
    "libint": "hybrid functionals (PBE0, HSE06) and hybrid TDDFT",
    "libxc": "extra functionals",
}
MPI_LAUNCHERS = {"srun", "mpirun", "mpiexec", "aprun", "ibrun"}


def check_cp2k(project) -> None:
    """CP2K property engines: read-only checks (executable and its build flags, D3
    data, optional packages)."""
    ec = project.exec_config if project else {}
    if "cp2k" not in ec:
        return
    import importlib.util
    import shlex

    section("CP2K property engines")
    try:
        from atomate2 import SETTINGS as a2
    except Exception:  # noqa: BLE001
        a2 = None
    argv = shlex.split(getattr(a2, "CP2K_CMD", None) or "cp2k.psmp")
    exe = next((a for a in argv if "cp2k" in Path(a).name), argv[-1])
    path = exe if Path(exe).is_file() else shutil.which(exe)
    say(
        "PASS" if path else "FAIL",
        "CP2K",
        str(path) if path else f"{exe} not found",
        "Set CP2K_CMD in the atomate2 settings (e.g. 'srun cp2k.psmp') or add CP2K to"
        " PATH. This checks the head node; compute nodes must see the same path.",
    )
    if path and not MPI_LAUNCHERS & {Path(a).name for a in argv}:
        try:
            out = run([str(path), "--version"], timeout=30).stdout
            version = next(
                (ln.strip() for ln in out.splitlines() if "CP2K version" in ln),
                "version not printed",
            )
            say("PASS", "CP2K version", version)
            flags = " ".join(ln for ln in out.splitlines() if "cp2kflags" in ln.lower())
            for feature, used_for in CP2K_FEATURES.items():
                if flags:
                    ok = feature in flags.lower()
                    say(
                        "PASS" if ok else "WARN",
                        f"CP2K built with {feature}",
                        "yes" if ok else "no",
                        f"needed for {used_for}",
                    )
        except Exception as exc:  # noqa: BLE001
            say("SKIP", "CP2K version", short(exc))
    else:
        say(
            "SKIP",
            "CP2K version",
            "CP2K_CMD starts an MPI launcher: not run on the head node",
        )
    data_dir = os.environ.get("CP2K_DATA_DIR")
    if data_dir and (Path(data_dir) / "dftd3.dat").exists():
        say("PASS", "CP2K_DATA_DIR", f"{data_dir} (dftd3.dat present)")
    else:
        say(
            "WARN",
            "CP2K_DATA_DIR",
            f"{data_dir or 'not set'}: dftd3.dat not found (needed for PBE-D3)",
            "CP2K usually finds its data directory by itself; set CP2K_DATA_DIR in the"
            " job environment if the D3 method fails.",
        )
    for package, used_for in CP2K_PACKAGES.items():
        ok = importlib.util.find_spec(package) is not None
        say(
            "PASS" if ok else "WARN",
            package,
            "installed" if ok else f"missing (needed for {used_for})",
            f"pip install {package.lower()} in the worker environment (only if the"
            " properties are offered).",
        )


AIMS_PACKAGES = {
    "phonopy": "quasi-harmonic thermodynamics",
    "BoltzTraP2": "electronic transport",
}
AIMS_LEVELS = ("light", "intermediate", "tight")


def check_aims(project) -> None:
    """FHI-aims property engines: read-only checks (executable, species defaults,
    optional packages)."""
    ec = project.exec_config if project else {}
    if "aims" not in ec:
        return
    import importlib.util
    import shlex

    section("FHI-aims property engines")
    try:
        from atomate2 import SETTINGS as a2
    except Exception:  # noqa: BLE001
        a2 = None
    cmd = getattr(a2, "AIMS_CMD", None) or "aims.x > aims.out"
    argv = shlex.split(cmd.split(">")[0]) or ["aims.x"]
    exe = next((a for a in reversed(argv) if "aims" in Path(a).name.lower()), argv[-1])
    path = exe if Path(exe).is_file() else shutil.which(exe)
    say(
        "PASS" if path else "FAIL",
        "FHI-aims",
        str(path) if path else f"{exe} not found",
        "Set AIMS_CMD in the atomate2 settings (e.g. 'srun aims.x > aims.out') or add"
        " FHI-aims to PATH. This checks the head node; compute nodes must see the same"
        " path. FHI-aims is not started here.",
    )
    root = None
    try:
        from pymatgen.core import SETTINGS as pmg

        root = pmg.get("AIMS_SPECIES_DIR")
    except Exception:  # noqa: BLE001
        pass
    root = root or os.environ.get("AIMS_SPECIES_DIR")
    if root and Path(root).is_dir():
        for level in AIMS_LEVELS:
            found = (Path(root) / level).is_dir() or (
                Path(root) / "defaults_2020" / level
            ).is_dir()
            say(
                "PASS" if found else "WARN",
                f"species defaults: {level}",
                "present" if found else "missing",
                f"{root}/{level} (or defaults_2020/{level}) holds the <ZZ>_<El>_default"
                " files",
            )
    else:
        say(
            "FAIL",
            "AIMS_SPECIES_DIR",
            root or "not set",
            "Set AIMS_SPECIES_DIR (pymatgen settings or the job environment) to the"
            " species_defaults root of the FHI-aims installation.",
        )
    for package, used_for in AIMS_PACKAGES.items():
        ok = importlib.util.find_spec(package) is not None
        say(
            "PASS" if ok else "WARN",
            package,
            "installed" if ok else f"missing (needed for {used_for})",
            f"pip install {package.lower()} in the worker environment (only if the"
            " properties are offered).",
        )


LAMMPS_PACKAGES = {
    "phonopy": "phonons and quasi-harmonic thermodynamics",
    "phono3py": "thermal conductivity with kappa_method bte",
}
# Potential files of the default LAMMPS methods
# (backend/engines/workflow/adapters/lammps/catalog.py)
LAMMPS_POTENTIALS = (
    "Al99.eam.alloy",
    "Cu_u3.eam",
    "Ni_u3.eam",
    "NiAlH_jea.eam.alloy",
    "Fe_mm.eam.fs",
    "Si.sw",
    "Si.tersoff",
    "SiC.tersoff",
    "GaN.tersoff",
)


def check_lammps(project) -> None:
    """LAMMPS property engines: read-only checks (executable, potentials directory
    and files, packages)."""
    ec = project.exec_config if project else {}
    if "lammps" not in ec:
        return
    import importlib.util
    import shlex

    section("LAMMPS property engines")
    export = effective_export(project, ec["lammps"])[0]
    try:
        from atomate2 import SETTINGS as a2
    except Exception:  # noqa: BLE001
        a2 = None
    cmd = str(
        export.get("ATOMATE2_LAMMPS_CMD") or getattr(a2, "LAMMPS_CMD", None) or "lmp"
    )
    exe = (shlex.split(cmd) or ["lmp"])[0]
    path = exe if Path(exe).is_file() else shutil.which(exe)
    say(
        "PASS" if path else "FAIL",
        "LAMMPS",
        str(path) if path else f"{exe} not found",
        "Set LAMMPS_BIN/LAMMPS_EXE (or LAMMPS_MODULES) in site/site.conf and run"
        " configure.py. This checks the head node; compute nodes must see the same"
        " path. LAMMPS is not started here.",
    )
    if not (export.get("ATOMATE2_LAMMPS_MPICMD") or getattr(a2, "LAMMPS_MPICMD", None)):
        say(
            "WARN",
            "LAMMPS MPI launcher",
            "ATOMATE2_LAMMPS_MPICMD not set",
            "Molecular dynamics and Green-Kubo runs would use one process; set"
            " MPI_LAUNCHER in site/site.conf and run configure.py.",
        )
    directory = str(
        export.get("LAMMPS_POTENTIALS") or os.environ.get("LAMMPS_POTENTIALS") or ""
    )
    if directory and Path(directory).is_dir():
        missing = [f for f in LAMMPS_POTENTIALS if not (Path(directory) / f).is_file()]
        say(
            "WARN" if missing else "PASS",
            "Potential files of the default methods",
            (
                f"missing: {', '.join(missing)}"
                if missing
                else f"all {len(LAMMPS_POTENTIALS)} present"
            ),
            "Disable the methods whose files are missing (Admin > Catalog), or copy"
            f" the files into {directory}.",
        )
    else:
        say(
            "FAIL",
            "LAMMPS_POTENTIALS",
            directory or "not set",
            "Copy the potentials/ directory of the LAMMPS source into"
            " data/lammps/potentials (mpp-env.sh exports LAMMPS_POTENTIALS there), or"
            " export it in LAMMPS_SETUP.",
        )
    for package, used_for in LAMMPS_PACKAGES.items():
        ok = importlib.util.find_spec(package) is not None
        say(
            "PASS" if ok else "WARN",
            package,
            "installed" if ok else f"missing (needed for {used_for})",
            f"pip install {package} in the worker environment (only if the properties"
            " are offered).",
        )


VASP_PACKAGES = {
    "phonopy": "phonons, quasi-harmonic thermodynamics, infrared/Raman mode analysis",
    "phono3py": "lattice thermal conductivity",
    "BoltzTraP2": "electronic transport",
}


def _vasp_executable(cmd: str, default: str) -> tuple[str, str | None]:
    import shlex

    argv = shlex.split(cmd.split(">")[0]) or [default]
    exe = next((a for a in reversed(argv) if "vasp" in Path(a).name.lower()), argv[-1])
    return exe, exe if Path(exe).is_file() else shutil.which(exe)


def check_vasp(project) -> None:
    """VASP property engines: read-only checks (vasp_std/vasp_ncl, platform checkout,
    bader, packages)."""
    ec = project.exec_config if project else {}
    if "vasp" not in ec:
        return
    import importlib.util

    section("VASP property engines")
    export = effective_export(project, ec["vasp"])[0]
    try:
        from atomate2 import SETTINGS as a2
    except Exception:  # noqa: BLE001
        a2 = None
    for key, default, used_for in (
        ("VASP_CMD", "vasp_std", "every VASP run"),
        ("VASP_NCL_CMD", "vasp_ncl", "spin-orbit bands and magnetic anisotropy"),
    ):
        cmd = str(export.get(f"ATOMATE2_{key}") or getattr(a2, key, None) or default)
        exe, path = _vasp_executable(cmd, default)
        say(
            "PASS" if path else ("FAIL" if key == "VASP_CMD" else "WARN"),
            f"VASP ({default})",
            str(path) if path else f"{exe} not found (needed for {used_for})",
            "Set VASP_BIN (or VASP_MODULES) in site/site.conf and run configure.py."
            " This checks the head node; compute nodes must see the same path. VASP is"
            " not started here.",
        )
    checkout = str(export.get("PYTHONPATH") or "")
    found = any(
        (Path(p) / "backend" / "engines").is_dir()
        for p in checkout.split(os.pathsep)
        if p
    )
    say(
        "PASS" if found else "FAIL",
        "Platform checkout (PYTHONPATH)",
        checkout or "not set (programs/vasp.sh failed or mpp-env.sh not sourced)",
        "The VASP property engines are Python jobs of this platform: mpp-env.sh sets"
        " PYTHONPATH to MPP_APP; fix the VASP environment first (see the line above),"
        " then run configure.py.",
    )
    bader = shutil.which("bader")
    say(
        "PASS" if bader else "WARN",
        "bader",
        bader or "not found (optional: Bader charges of pdos/charge_density)",
        "Install the Henkelman group's 'bader' program on the compute nodes' PATH to"
        " get Bader charges.",
    )
    for package, used_for in VASP_PACKAGES.items():
        ok = importlib.util.find_spec(package) is not None
        say(
            "PASS" if ok else "WARN",
            package,
            "installed" if ok else f"missing (needed for {used_for})",
            f"pip install {package.lower()} in the worker environment (only if the"
            " properties are offered).",
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--project",
        default=os.environ.get("JFREMOTE_PROJECT"),
        help="default: $JFREMOTE_PROJECT",
    )
    parser.add_argument("--partition", default=os.environ.get("SBATCH_PARTITION"))
    parser.add_argument("--account", default=os.environ.get("SBATCH_ACCOUNT"))
    parser.add_argument(
        "--requirements", type=Path, default=ROOT / "requirements" / "worker.txt"
    )
    args = parser.parse_args()

    print("Materials Modeling Platform: cluster-side check (backend runs elsewhere)")
    check_host()
    check_versions(args.requirements)
    project = load_project(args.project)
    if project is not None:
        check_workers(project)
        check_databases(project)
        check_runner(project)
    check_slurm(args.partition, args.account)
    check_job_settings(project)
    check_qe(project)
    check_abinit(project)
    check_cp2k(project)
    check_aims(project)
    check_lammps(project)
    check_vasp(project)

    print(
        f"\nSummary: {COUNTS['PASS']} passed, {COUNTS['WARN']} warnings,"
        f" {COUNTS['FAIL']} failed, {COUNTS['SKIP']} skipped"
    )
    print(
        "Fix the FAIL items, then run it again."
        if COUNTS["FAIL"]
        else (
            "No failures. Next: on the Windows PC, check_head_node.py --remote-cluster."
        )
    )
    return 1 if COUNTS["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
