"""Read-only assessment scripts (hpc/assess): secrets never leak, parsers work,
nothing is written."""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hpc" / "assess"))
import assess_cluster as cluster  # noqa: E402
import assess_pypi_host as pypi  # noqa: E402

from .test_simple_index import make_sdist, make_wheel  # noqa: E402

SSSD_CONF = """
[sssd]
domains = example.org
services = nss, pam

[domain/example.org]
id_provider = ldap
ldap_uri = ldaps://ldap1.example.org, ldaps://ldap2.example.org
ldap_search_base = dc=example,dc=org
ldap_default_bind_dn = cn=reader,dc=example,dc=org
ldap_default_authtok = SuperSecret!
min_id = 10000
"""
NSLCD_CONF = """uri ldaps://ldap.example.org
base dc=example,dc=org
binddn cn=nslcd,dc=example,dc=org
bindpw AnotherSecret
"""


def test_secrets_are_redacted():
    text = (
        "ldap_default_authtok = SuperSecret!\nbindpw AnotherSecret\nAPI_KEY=abc123\n"
        "url https://user:hunter2@host/x\nMONGODB_PASSWORD: pw\nnormal = value"
    )
    out = cluster.scrub(text)
    for secret in ("SuperSecret", "AnotherSecret", "abc123", "hunter2", ": pw"):
        assert secret not in out, secret
    assert "normal = value" in out and "user:<redacted>@host" in out


def test_ldap_config_keeps_only_allow_listed_keys():
    sssd = cluster.parse_ini(SSSD_CONF, cluster.SSSD_KEYS)
    domain = sssd["domain/example.org"]
    assert (
        domain["ldap_uri"].startswith("ldaps://ldap1") and domain["min_id"] == "10000"
    )
    flat = json.dumps(sssd)
    assert "SuperSecret" not in flat and "authtok" not in flat and "bind_dn" not in flat
    nslcd = cluster.parse_space_conf(NSLCD_CONF, cluster.LDAP_CONF_KEYS)
    assert nslcd == {"uri": ["ldaps://ldap.example.org"], "base": ["dc=example,dc=org"]}


def test_slurm_parsers():
    nodes = cluster.parse_nodes(
        "NodeName=n01 Arch=x86_64 CoresPerSocket=8 CPUTot=16 RealMemory=31800 Sockets=2"
        " State=IDLE ThreadsPerCore=1 Partitions=batch,lab OS=Linux 6.8.0-45 #1"
        " SMP\nNodeName=n02 CPUTot=16 RealMemory=31800 State=MIXED Partitions=batch\n"
    )
    assert [n["NodeName"] for n in nodes] == ["n01", "n02"]
    assert (
        nodes[0]["CPUTot"] == "16"
        and nodes[0]["RealMemory"] == "31800"
        and nodes[0]["Partitions"] == "batch,lab"
    )
    assert nodes[0]["OS"].startswith("Linux 6.8.0-45")  # values with spaces kept
    parts = cluster.parse_partitions(
        "PartitionName=batch AllowGroups=ALL Default=YES MaxTime=2-00:00:00 "
        "Nodes=n[01-08] State=UP TotalCPUs=128\n"
    )
    assert (
        parts[0]["PartitionName"] == "batch"
        and parts[0]["Nodes"] == "n[01-08]"
        and parts[0]["Default"] == "YES"
    )
    config = cluster.parse_scontrol_config(
        "SelectType              = select/cons_tres\n"
        "AccountingStoragePass   = secret\nTaskPlugin = task/cgroup\n"
    )
    assert config == {"SelectType": "select/cons_tres", "TaskPlugin": "task/cgroup"}


def test_identity_and_storage_parsers():
    ranges = cluster.uid_ranges(
        "root:x:0:0::/root:/bin/bash\nalice:x:10001:10001::/home/alice:/bin/bash\n"
        "bob:x:10002:10002::/home/bob:/bin/bash\nsvc:x:20500:20500::/srv:/bin/false\n"
    )
    assert (
        ranges["regular"] == 3
        and ranges["min_regular"] == 10001
        and ranges["max_regular"] == 20500
    )
    assert "alice" not in json.dumps(ranges)  # no user names
    mounts = cluster.parse_findmnt(
        "/ /dev/sda1 ext4 rw\n/home nfs1:/export/home nfs4 rw,hard\n"
        "/home/shared lustre@tcp:/fs lustre rw\n"
    )
    assert cluster.mount_of("/home/alice", mounts)["fstype"] == "nfs4"
    assert cluster.mount_of("/home/shared/x", mounts)["fstype"] == "lustre"
    assert cluster.mount_of("/opt", mounts)["target"] == "/"
    ss = (
        "LISTEN 0 4096 127.0.0.1:8000 0.0.0.0:*\nLISTEN 0 511 0.0.0.0:443 0.0.0.0:*\n"
        "LISTEN 0 128 [::]:22 [::]:*\n"
    )
    assert cluster.listening_ports(ss) == [22, 443, 8000]


def test_cluster_assessment_writes_only_the_json(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    before = set(os.listdir(tmp_path))
    assert cluster.main(["--path", str(tmp_path), "--json", "out.json"]) == 0
    assert set(os.listdir(tmp_path)) - before == {"out.json"}
    data = json.loads((tmp_path / "out.json").read_text())
    assert "os" in data and "software" in data
    assert "Summary" in capsys.readouterr().out


def test_pypi_server_command_line():
    assert pypi.server_args(
        [
            "python3",
            "-m",
            "http.server",
            "8080",
            "--directory",
            "/srv/pypi",
            "-b",
            "0.0.0.0",
        ]
    ) == {"port": "8080", "bind": "0.0.0.0", "directory": "/srv/pypi"}
    assert pypi.server_args(["python3", "-m", "http.server"])["port"] == "8000"


def test_pypi_repository_inspection(tmp_path):
    root = tmp_path / "pypi"
    make_wheel(root / "Foo_Bar", "foo_bar-1.0-py3-none-any.whl", "foo-bar", "1.0")
    make_wheel(root / "foo-bar", "foo_bar-2.0-py3-none-any.whl", "foo-bar", "2.0")
    make_sdist(root / "ipykernel", "ipykernel-6.29.0.tar.gz", "ipykernel", "6.29.0")
    make_wheel(root / "misplaced", "other-1.0-py3-none-any.whl", "other", "1.0")
    (root / "listed").mkdir()
    (root / "listed" / "index.html").write_text("<html></html>")
    (root / "simple").mkdir()  # not made by the generator
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
    report = pypi.inspect_root(root)
    assert (
        report["package_dirs"] == 5
        and report["files"]["wheel"] == 3
        and report["files"]["sdist"] == 1
    )
    assert report["colliding_dirs"] == {"foo-bar": ["Foo_Bar", "foo-bar"]}
    issues = "\n".join(report["issues"])
    assert "listed/index.html: hides this directory's listing" in issues
    assert (
        "a 'simple' directory exists" in issues
        and "belongs to project 'other'" in issues
    )
    assert (
        report["wanted_packages"]["ipykernel"] == ["6.29.0"]
        and report["wanted_packages"]["jupyterlab"] == []
    )
    # nothing written
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) == before
