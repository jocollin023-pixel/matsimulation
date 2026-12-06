#!/usr/bin/env bash
# Read-only probe of one compute node; started by `assess_cluster.py --with-srun` inside a 2-minute Slurm job.
#   bash assess_node.sh --path=/home --endpoint=pypi-host:8080 --endpoint=ldap-host:636 --user=alice
# Reports: node identity, whether accounts resolve with the same UID/GID as on the head node (LDAP/sssd),
# shared mounts, the Python 3.12 path, free local scratch, and TCP reachability of the given endpoints.
# Writes nothing.
set -u
paths=(); endpoints=(); users=("${USER:-}")
for arg in "$@"; do
  case "$arg" in
    --path=*) paths+=("${arg#--path=}") ;;
    --endpoint=*) endpoints+=("${arg#--endpoint=}") ;;
    --user=*) users+=("${arg#--user=}") ;;
  esac
done

echo "== Node $(hostname) ($(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown OS}"))"
echo "cpus=$(nproc 2>/dev/null) mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null)"
for u in "${users[@]}"; do
  [ -n "$u" ] || continue
  entry=$(getent passwd "$u" | awk -F: '{print "uid="$3" gid="$4" home="$6" shell="$7}')
  echo "getent passwd $u: ${entry:-NOT FOUND}"
done
for p in "${paths[@]}"; do
  echo "path $p: $(findmnt -rn -o FSTYPE,SOURCE --target "$p" 2>/dev/null | head -1) $(df -h --output=avail "$p" 2>/dev/null | tail -1)"
done
for exe in python3.12 python3; do
  path=$(command -v "$exe" 2>/dev/null) && echo "$exe: $path $("$path" --version 2>&1)"
done
echo "tmp: $(df -h --output=avail /tmp 2>/dev/null | tail -1) free in /tmp; TMPDIR=${TMPDIR:-unset}"
for ep in "${endpoints[@]}"; do
  host=${ep%:*}; port=${ep##*:}
  if timeout 5 bash -c "exec 3<>/dev/tcp/$host/$port" 2>/dev/null; then
    echo "reach $host:$port: open"
  else
    echo "reach $host:$port: NOT reachable"
  fi
done
