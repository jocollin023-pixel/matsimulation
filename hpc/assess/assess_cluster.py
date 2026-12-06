#!/usr/bin/env python3
"""Read-only assessment of the HPC head/login node before installing JupyterHub, BatchSpawner and the Python Lab.

Run it on the head (or login) node as a normal user and send back the report:

    python3 assess_cluster.py --json cluster.json
    python3 assess_cluster.py --path /home --path /scratch --group mpp-lab \\
        --pypi-url http://pypi-host:8080 --platform-url https://platform.example.org --json cluster.json
    python3 assess_cluster.py --with-srun ...       # also runs assess_node.sh in a 2-minute Slurm job (approval)

It changes nothing on the system:
* it only runs reporting commands (sinfo, scontrol show, sacctmgr show, getent, findmnt, df, ss, ...);
* files are read only when readable by the current user; for LDAP client configuration only allow-listed,
  non-secret keys are reported (URIs, search bases, id ranges); passwords and tokens are always redacted;
* ``--lock-test`` creates and removes one empty file in each ``--path`` to test file locking (off by default);
* ``--with-srun`` submits one tiny job (1 task, 2 minutes); off by default.

Standard library only (Python 3.8+). Exit code 0 unless the script itself fails.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
COUNTS = {"PASS": 0, "INFO": 0, "WARN": 0, "FAIL": 0, "SKIP": 0}
RESULT: Dict[str, object] = {}
SCONTROL_CONFIG_KEYS = ("SelectType", "SelectTypeParameters", "ProctrackType", "TaskPlugin", "JobAcctGatherType",
                        "AccountingStorageType", "AccountingStorageEnforce", "PrologFlags", "MaxJobCount",
                        "DefMemPerCPU", "DefMemPerNode", "MaxMemPerNode", "SchedulerType", "PriorityType",
                        "SlurmctldHost", "ClusterName", "SLURM_VERSION")
SSSD_KEYS = ("id_provider", "auth_provider", "access_provider", "ldap_uri", "ldap_search_base", "ldap_user_search_base",
             "ldap_group_search_base", "ldap_schema", "ldap_id_mapping", "min_id", "max_id", "ldap_tls_reqcert",
             "ipa_domain", "ipa_server", "ad_domain", "ad_server", "enumerate", "override_homedir",
             "fallback_homedir", "default_shell", "cache_credentials", "domains", "services")
LDAP_CONF_KEYS = ("URI", "BASE", "TLS_REQCERT", "TLS_CACERT", "uri", "base", "ssl", "tls_reqcert", "tls_cacertfile",
                  "map", "filter", "nss_initgroups_ignoreusers")
SECRET_RE = re.compile(r"(?i)\b([A-Za-z0-9_.-]*(?:pass(?:word|wd)?|secret|token|authtok|bindpw|credential|"
                       r"api[_-]?key|private[_-]?key)[A-Za-z0-9_.-]*)(\s*[=:]\s*|\s+)(\S+)")
URL_CRED_RE = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)([^/@\s:]+):([^/@\s]+)@")


# --- output -------------------------------------------------------------------------------------------------

def scrub(text: str) -> str:
    """Redact anything that looks like a credential."""
    text = URL_CRED_RE.sub(r"\1\2:<redacted>@", text)
    return SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)


def say(status: str, item: str, detail: str = "", hint: str = "") -> None:
    COUNTS[status] = COUNTS.get(status, 0) + 1
    print(scrub(f"[{status}] {item}" + (f": {detail}" if detail else "")))
    if hint and status in ("WARN", "FAIL"):
        print(f"       -> {hint}")


def section(title: str) -> None:
    print(f"\n== {title} " + "=" * max(0, 74 - len(title)))


def record(key: str, value) -> None:
    RESULT[key] = value


def run(cmd: List[str], timeout: int = 20) -> Optional[subprocess.CompletedProcess]:
    """Run a reporting command; None when the program is not installed."""
    if shutil.which(cmd[0]) is None:
        return None
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False,
                              env={**os.environ, "LANG": "C", "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))


def read_text(path: str) -> Optional[str]:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return None


# --- parsers (pure; unit-tested) -----------------------------------------------------------------------------

def parse_kv_line(line: str) -> Dict[str, str]:
    """`scontrol show -o` style "Key=Value Key2=Value with spaces" into a dict."""
    out = {}
    for match in re.finditer(r"(\w[\w:/.\-]*)=(.*?)(?=\s+\w[\w:/.\-]*=|$)", line.strip()):
        out[match.group(1)] = match.group(2).strip()
    return out


def parse_scontrol_config(text: str, keys=SCONTROL_CONFIG_KEYS) -> Dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            if key.strip() in keys:
                out[key.strip()] = value.strip()
    return out


def parse_nodes(text: str) -> List[Dict[str, str]]:
    nodes = []
    for line in text.splitlines():
        kv = parse_kv_line(line)
        if "NodeName" in kv:
            nodes.append({k: kv.get(k, "") for k in ("NodeName", "State", "CPUTot", "Sockets", "CoresPerSocket",
                                                       "ThreadsPerCore", "RealMemory", "Partitions", "Gres",
                                                       "AvailableFeatures", "OS")})
    return nodes


def parse_partitions(text: str) -> List[Dict[str, str]]:
    parts = []
    for line in text.splitlines():
        kv = parse_kv_line(line)
        if "PartitionName" in kv:
            parts.append({k: kv.get(k, "") for k in ("PartitionName", "Default", "State", "Nodes", "TotalCPUs",
                                                       "MaxTime", "DefaultTime", "MaxNodes", "AllowGroups",
                                                       "AllowAccounts", "AllowQos", "DefMemPerCPU", "MaxMemPerNode",
                                                       "OverSubscribe")})
    return parts


def parse_ini(text: str, keys) -> Dict[str, Dict[str, str]]:
    """Allow-listed keys of an INI file such as sssd.conf (everything else, secrets included, is dropped)."""
    sections: Dict[str, Dict[str, str]] = {}
    current = "global"
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            continue
        if "=" in line:
            key, _, value = line.partition("=")
            if key.strip() in keys:
                sections.setdefault(current, {})[key.strip()] = value.strip()
    return sections


def parse_space_conf(text: str, keys) -> Dict[str, List[str]]:
    """Allow-listed keys of "KEY value" files (ldap.conf, nslcd.conf); bindpw and similar are never kept."""
    out: Dict[str, List[str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0] in keys:
            out.setdefault(parts[0], []).append(parts[1])
    return out


def uid_ranges(passwd_text: str) -> Dict[str, object]:
    """Counts of UIDs by range, without user names (to choose a free range for platform-created accounts)."""
    uids = []
    for line in passwd_text.splitlines():
        fields = line.split(":")
        if len(fields) >= 3 and fields[2].isdigit():
            uids.append(int(fields[2]))
    regular = sorted(u for u in uids if 1000 <= u < 4_000_000_000)
    buckets: Dict[str, int] = {}
    for u in regular:
        low = (u // 10000) * 10000
        buckets[f"{low}-{low + 9999}"] = buckets.get(f"{low}-{low + 9999}", 0) + 1
    return {"total": len(uids), "regular": len(regular), "min_regular": regular[0] if regular else None,
            "max_regular": regular[-1] if regular else None, "by_range": buckets}


def parse_findmnt(text: str) -> List[Dict[str, str]]:
    mounts = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 4:
            mounts.append({"target": parts[0], "source": parts[1], "fstype": parts[2],
                           "options": parts[3]})
    return mounts


def mount_of(path: str, mounts: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    best = None
    for m in mounts:
        target = m["target"].rstrip("/") or "/"
        if path == target or path.startswith(target.rstrip("/") + "/") or target == "/":
            if best is None or len(target) > len(best["target"]):
                best = m
    return best


def listening_ports(ss_text: str) -> List[int]:
    ports = set()
    for line in ss_text.splitlines():
        parts = line.split()
        for field in parts:
            match = re.search(r":(\d+)$", field)
            if match and field != parts[-1]:
                ports.add(int(match.group(1)))
                break
    return sorted(ports)


# --- checks ------------------------------------------------------------------------------------------------

def check_system() -> None:
    section("System")
    os_release = read_text("/etc/os-release") or ""
    pretty = re.search(r'^PRETTY_NAME="?([^"\n]+)', os_release, re.M)
    record("os", {"pretty": pretty.group(1) if pretty else platform.platform(), "kernel": platform.release(),
                  "hostname": socket.gethostname(), "python": sys.version.split()[0]})
    say("INFO", "Host", f"{socket.gethostname()} - {pretty.group(1) if pretty else platform.platform()}")
    pythons = {}
    for exe in ("python3", "python3.12", "python3.11", "python3.10"):
        path = shutil.which(exe)
        if path:
            res = run([path, "--version"])
            pythons[exe] = {"path": path, "version": (res.stdout or res.stderr).strip() if res else ""}
    record("pythons", pythons)
    has312 = any("3.12" in v["version"] for v in pythons.values())
    say("PASS" if has312 else "WARN", "Python 3.12", ", ".join(f"{k}={v['path']}" for k, v in pythons.items()),
        hint="JupyterLab sessions and project environments need the same Python 3.12 path on every node")


def check_slurm(args) -> None:
    section("Slurm")
    ver = run(["sinfo", "-V"])
    if ver is None:
        say("FAIL", "Slurm", "sinfo not found on PATH", hint="run on the head/login node")
        return
    say("PASS", "Slurm version", ver.stdout.strip())
    cfg = run(["scontrol", "show", "config"])
    config = parse_scontrol_config(cfg.stdout) if cfg and cfg.returncode == 0 else {}
    record("slurm_config", config)
    for key in ("SelectType", "SelectTypeParameters", "ProctrackType", "TaskPlugin", "AccountingStorageEnforce"):
        if key in config:
            say("INFO", key, config[key])
    nodes_out = run(["scontrol", "show", "nodes", "-o"])
    nodes = parse_nodes(nodes_out.stdout) if nodes_out and nodes_out.returncode == 0 else []
    record("nodes", nodes)
    if nodes:
        cores = sorted({n["CPUTot"] for n in nodes})
        mem = sorted({n["RealMemory"] for n in nodes})
        say("INFO", "Compute nodes", f"{len(nodes)} nodes; CPUTot {', '.join(cores)}; RealMemory (MB) {', '.join(mem)}")
        if len(nodes) != 8 or cores != ["16"]:
            say("WARN", "Node shape", "differs from the expected 8 nodes x 16 cores",
                hint="the platform documentation and job profiles will use the values above")
    parts_out = run(["scontrol", "show", "partition", "-o"])
    parts = parse_partitions(parts_out.stdout) if parts_out and parts_out.returncode == 0 else []
    record("partitions", parts)
    for p in parts:
        say("INFO", f"Partition {p['PartitionName']}",
            f"default={p['Default']} state={p['State']} nodes={p['Nodes']} maxtime={p['MaxTime']} "
            f"groups={p['AllowGroups']} qos={p['AllowQos']}")
    cgroup = read_text("/etc/slurm/cgroup.conf")
    if cgroup is None:
        say("WARN", "cgroup.conf", "not readable at /etc/slurm/cgroup.conf",
            hint="memory/core limits of Jupyter sessions are only enforced with cgroup Constrain* settings")
    else:
        constrain = {k: v for k, v in (l.split("=", 1) for l in cgroup.splitlines() if "=" in l and
                                       l.strip().startswith("Constrain"))}
        record("cgroup", {k.strip(): v.strip() for k, v in constrain.items()})
        say("INFO", "cgroup", ", ".join(f"{k.strip()}={v.strip()}" for k, v in constrain.items()) or "no Constrain* keys")
    qos = run(["sacctmgr", "-nP", "show", "qos", "format=Name,MaxWall,MaxTRESPU,MaxJobsPU,GrpTRES"])
    if qos and qos.returncode == 0:
        record("qos", [l for l in qos.stdout.splitlines() if l])
        say("INFO", "QOS", "; ".join(l.split("|")[0] for l in qos.stdout.splitlines() if l) or "none")
    else:
        say("WARN", "sacctmgr", "accounting not available", hint="per-user limits need slurmdbd accounting")
    assoc = run(["sacctmgr", "-nP", "show", "assoc", f"where user={os.environ.get('USER', '')}",
                 "format=Account,User,Partition,QOS,DefaultQOS"])
    if assoc and assoc.returncode == 0:
        record("assoc_current_user", [l for l in assoc.stdout.splitlines() if l])


def check_identity(args) -> None:
    section("Identity and LDAP")
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    for name in [user, *args.sample_user]:
        if not name:
            continue
        res = run(["getent", "passwd", name])
        if res and res.returncode == 0 and res.stdout:
            f = res.stdout.strip().split(":")
            info = {"name": f[0], "uid": f[2], "gid": f[3], "home": f[5], "shell": f[6]}
            record(f"passwd_{name}", info)
            say("INFO", f"getent passwd {name}", f"uid={f[2]} gid={f[3]} home={f[5]} shell={f[6]}")
        else:
            say("WARN", f"getent passwd {name}", "not found")
    for group in args.group:
        res = run(["getent", "group", group])
        if res and res.returncode == 0 and res.stdout:
            f = res.stdout.strip().split(":")
            members = [m for m in f[3].split(",") if m] if len(f) > 3 else []
            record(f"group_{group}", {"gid": f[2], "members": len(members)})
            say("PASS", f"group {group}", f"gid={f[2]}, {len(members)} direct members")
        else:
            say("WARN", f"group {group}", "not found", hint="create the lab group in LDAP before Phase 4")
    passwd = run(["getent", "passwd"])
    if passwd and passwd.returncode == 0:
        ranges = uid_ranges(passwd.stdout)
        record("uid_ranges", ranges)
        say("INFO", "UIDs in use", f"{ranges['regular']} regular accounts, {ranges['min_regular']}-"
            f"{ranges['max_regular']} (getent may not enumerate LDAP users if sssd enumerate=false)")
    clients = {}
    for service in ("sssd", "nslcd", "nscd"):
        res = run(["systemctl", "is-active", service])
        clients[service] = res.stdout.strip() if res else "unknown"
    record("ldap_clients", clients)
    say("INFO", "Directory clients", ", ".join(f"{k}={v}" for k, v in clients.items()))
    nss = read_text("/etc/nsswitch.conf") or ""
    record("nsswitch", {k: v.strip() for k, v in re.findall(r"^(passwd|group|shadow):\s*(.+)$", nss, re.M)})
    for path, keys, parser in (("/etc/sssd/sssd.conf", SSSD_KEYS, parse_ini),
                               ("/etc/ldap/ldap.conf", LDAP_CONF_KEYS, parse_space_conf),
                               ("/etc/nslcd.conf", LDAP_CONF_KEYS, parse_space_conf)):
        text = read_text(path)
        if text is None:
            say("SKIP", path, "not present or not readable without root (expected for sssd.conf)",
                hint="ask the admin for: LDAP URI, users/groups base DN, server type") if "sssd" in path else None
            continue
        values = parser(text, keys)
        record(f"conf_{Path(path).name}", values)
        say("INFO", path, scrub(json.dumps(values)))
    sssctl = run(["sssctl", "domain-list"])
    if sssctl and sssctl.returncode == 0:
        record("sssd_domains", sssctl.stdout.split())
    pam = read_text("/etc/pam.d/common-session") or ""
    record("pam_mkhomedir", "pam_mkhomedir" in pam)
    say("INFO", "pam_mkhomedir", "enabled" if "pam_mkhomedir" in pam else "not in common-session",
        hint="home directories of platform-created accounts are created by the mpp-mkhome helper either way")
    if run(["sudo", "-n", "-l"]) is not None:
        res = run(["sudo", "-n", "-l"])
        record("sudo_current_user", scrub(res.stdout if res and res.returncode == 0 else "no passwordless sudo"))


def check_storage(args) -> None:
    section("Storage")
    res = run(["findmnt", "-rn", "-o", "TARGET,SOURCE,FSTYPE,OPTIONS"])
    mounts = parse_findmnt(res.stdout) if res and res.returncode == 0 else []
    shared_types = ("nfs", "nfs4", "lustre", "beegfs", "gpfs", "cephfs", "glusterfs")
    record("shared_mounts", [m for m in mounts if m["fstype"] in shared_types])
    for m in [m for m in mounts if m["fstype"] in shared_types]:
        say("INFO", f"Shared mount {m['target']}", f"{m['fstype']} from {m['source']}")
    home = os.path.expanduser("~")
    home_mount = mount_of(home, mounts)
    if home_mount:
        shared = home_mount["fstype"] in shared_types
        record("home_mount", home_mount)
        say("PASS" if shared else "WARN", "Home directory", f"{home} on {home_mount['fstype']} ({home_mount['target']})",
            hint="homes must be shared with the compute nodes, or another shared path chosen for user areas")
    for path in args.path:
        m = mount_of(os.path.abspath(path), mounts)
        df = run(["df", "-hT", path])
        size = df.stdout.splitlines()[-1] if df and df.returncode == 0 and df.stdout else "n/a"
        record(f"path_{path}", {"mount": m, "df": size})
        say("INFO", f"Path {path}", f"{m['fstype'] if m else '?'}; {size}")
        if args.lock_test:
            try:
                import fcntl
                with tempfile.NamedTemporaryFile(dir=path, prefix=".mpp-assess-") as fh:
                    fcntl.lockf(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                say("PASS", f"File locking on {path}", "fcntl lock works")
            except Exception as exc:  # noqa: BLE001
                say("WARN", f"File locking on {path}", str(exc)[:120], hint="package-manager locks need working locks")
    quotas = {tool: bool(shutil.which(tool)) for tool in ("quota", "repquota", "xfs_quota", "lfs")}
    record("quota_tools", quotas)
    say("INFO", "Quota tools", ", ".join(k for k, v in quotas.items() if v) or "none found")


def check_web_and_software() -> None:
    section("Web server, ports and software")
    ngx = run(["nginx", "-v"])
    record("nginx", (ngx.stderr or ngx.stdout).strip() if ngx else None)
    say("INFO", "nginx", (ngx.stderr or ngx.stdout).strip() if ngx else "not installed")
    vhosts = {}
    sites = Path("/etc/nginx/sites-enabled")
    if sites.is_dir():
        for conf in sorted(sites.iterdir()):
            text = read_text(str(conf)) or ""
            vhosts[conf.name] = sorted(set(re.findall(r"^\s*(server_name|listen|ssl_certificate)\s+([^;]+);", text,
                                                      re.M)))
        record("nginx_sites", {k: [" ".join(x) for x in v] for k, v in vhosts.items()})
        for name, lines in vhosts.items():
            say("INFO", f"nginx site {name}", "; ".join(" ".join(x) for x in lines)[:300])
    ss = run(["ss", "-ltnH"])
    if ss and ss.returncode == 0:
        ports = listening_ports(ss.stdout)
        record("listening_ports", ports)
        clash = [p for p in (8000, 8001, 8050, 8081) if p in ports]
        say("INFO", "Listening TCP ports", ", ".join(map(str, ports)))
        if clash:
            say("INFO", "Ports already used", ", ".join(map(str, sorted(set(clash)))),
                hint="the hub and its proxy will use other ports")
    tools = {}
    for tool in ("node", "npm", "configurable-http-proxy", "traefik", "jupyterhub", "jupyter", "conda", "mamba",
                 "micromamba", "uv", "apptainer", "singularity", "git"):
        path = shutil.which(tool)
        version = ""
        if path and tool in ("node", "npm", "jupyterhub", "uv", "apptainer"):
            res = run([path, "--version"])
            version = (res.stdout or res.stderr).strip().splitlines()[0] if res and (res.stdout or res.stderr) else ""
        tools[tool] = {"path": path, "version": version} if path else None
    tools["lmod"] = bool(os.environ.get("LMOD_CMD") or os.path.isdir("/usr/share/lmod"))
    record("software", tools)
    say("INFO", "Software", ", ".join(f"{k}{'=' + v['version'] if isinstance(v, dict) and v['version'] else ''}"
                                       for k, v in tools.items() if v) or "none")


def http_status(url: str, timeout: int = 6) -> str:
    try:
        with urlopen(Request(url, method="GET", headers={"User-Agent": "mpp-assess"}), timeout=timeout) as resp:
            return str(resp.status)
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", None)
        return str(code) if code else type(exc).__name__


def check_network(args) -> None:
    section("Network")
    checks = {}
    if args.pypi_url:
        base = args.pypi_url.rstrip("/")
        for path in ("/", "/simple/"):
            checks[f"pypi{path}"] = http_status(base + path)
            say("PASS" if checks[f"pypi{path}"] == "200" else "WARN", f"Private PyPI {path}", checks[f"pypi{path}"],
                hint="/simple/ exists only after the index generator ran" if path == "/simple/" else "")
    if args.platform_url:
        url = args.platform_url.rstrip("/") + "/api/v1/health/"
        checks["platform"] = http_status(url)
        say("PASS" if checks["platform"] == "200" else "WARN", "Platform API health", checks["platform"])
    for uri in args.ldap_uri:
        parts = urlsplit(uri)
        port = parts.port or (636 if parts.scheme == "ldaps" else 389)
        try:
            with socket.create_connection((parts.hostname, port), timeout=5):
                checks[f"ldap {uri}"] = "open"
                say("PASS", f"LDAP {parts.hostname}:{port}", "TCP connection works")
        except OSError as exc:
            checks[f"ldap {uri}"] = type(exc).__name__
            say("WARN", f"LDAP {parts.hostname}:{port}", type(exc).__name__)
    checks["internet"] = http_status("https://pypi.org/simple/", timeout=5)
    say("INFO", "Internet (pypi.org)", checks["internet"])
    record("network", checks)


def run_on_node(args) -> None:
    section("Compute node (srun)")
    script = HERE / "assess_node.sh"
    extra = []
    for url in [args.pypi_url, args.platform_url, *args.ldap_uri]:
        if url:
            parts = urlsplit(url)
            port = parts.port or {"https": 443, "http": 80, "ldaps": 636, "ldap": 389}.get(parts.scheme, 80)
            extra.append(f"{parts.hostname}:{port}")
    cmd = ["srun", "-N1", "-n1", "-t", "2", "--job-name=mpp-assess", "bash", str(script),
           *[f"--path={p}" for p in args.path], *[f"--endpoint={e}" for e in extra],
           *[f"--user={u}" for u in args.sample_user]]
    res = run(cmd, timeout=600)
    if res is None:
        say("FAIL", "srun", "not found")
        return
    record("node_report", res.stdout)
    print(scrub(res.stdout))
    if res.returncode != 0:
        say("WARN", "srun", res.stderr.strip()[:300])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--path", action="append", default=[], help="candidate shared path to inspect (repeatable)")
    parser.add_argument("--group", action="append", default=[], help="LDAP group to look up, e.g. the lab group")
    parser.add_argument("--sample-user", action="append", default=[], help="another account to look up")
    parser.add_argument("--pypi-url", help="base URL of the private PyPI, e.g. http://host:port")
    parser.add_argument("--platform-url", help="base URL of the platform backend as seen from the cluster")
    parser.add_argument("--ldap-uri", action="append", default=[], help="LDAP URI to test (TCP only)")
    parser.add_argument("--lock-test", action="store_true", help="create/remove one temp file per --path")
    parser.add_argument("--with-srun", action="store_true", help="run assess_node.sh in a 2-minute Slurm job")
    parser.add_argument("--json", type=Path, help="also write the findings as JSON to this file")
    args = parser.parse_args(argv)

    print("Materials platform: HPC assessment (read-only)")
    for check in (check_system, lambda: check_slurm(args), lambda: check_identity(args), lambda: check_storage(args),
                  check_web_and_software, lambda: check_network(args)):
        try:
            check()
        except Exception as exc:  # noqa: BLE001 - one failing section must not stop the report
            say("FAIL", "assessment section", f"{type(exc).__name__}: {exc}")
    if args.with_srun:
        run_on_node(args)
    section("Summary")
    print(", ".join(f"{k} {v}" for k, v in COUNTS.items()))
    if args.json:
        args.json.write_text(scrub(json.dumps(RESULT, indent=1, default=str)))
        print(f"JSON written to {args.json} (check it before sending: it contains no secrets by design)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
