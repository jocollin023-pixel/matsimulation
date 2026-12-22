#!/usr/bin/env bash
# Set up ONE compute node of the platform's cluster. Runs from the bundle that setup_cluster.sh
# writes on the head node (/root/mpp-node-bundle.tar.gz), as root on the compute node:
#
#   tar xzf mpp-node-bundle.tar.gz && bash mpp-node-bundle/setup_compute_node.sh [--yes]
#
# The bundle holds: node.conf (values of the head node), slurm.conf, cgroup.conf, munge.key, hosts.
# It installs munge + slurmd + the NFS client + the libraries the source-built programs need,
# creates the platform account with the cluster's UID/GID, mounts the shared folder at the same
# path as on the head node, and starts slurmd. Idempotent. docs/setup-cluster.md, section 5.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$HERE/lib.sh"
while [[ $# -gt 0 ]]; do
    case $1 in
        --yes|-y) ASSUME_YES=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) die "unknown option $1" ;;
    esac
done
require_root
[[ -f $HERE/node.conf ]] || die "node.conf missing: run this from the bundle made by setup_cluster.sh"
# shellcheck source=/dev/null
source "$HERE/node.conf"

step "Compute node $(hostname -s) for controller $CONTROLLER"
detect_os

step "1. Host names"
while read -r ip n; do
    [[ -z ${n:-} || $n == "$(hostname -s)" ]] && continue
    getent hosts "$n" >/dev/null || { [[ $DRY_RUN -eq 1 ]] || echo "$ip $n" >>/etc/hosts; info "added $ip $n to /etc/hosts"; }
done <"$HERE/hosts"
ok "all cluster nodes resolve"

step "2. Packages"
apt_install munge slurmd slurm-client nfs-common chrony python3.12 python3.12-venv $RUNTIME_PACKAGES
ok "Slurm $(sinfo -V 2>/dev/null | awk '{print $2}') (must equal the controller's)"

step "3. Platform account"
ensure_user "$MPP_USER" "$MPP_UID" "$MPP_GID"

step "4. Shared folder $SHARED_DIR"
run install -d -m 0755 "$SHARED_DIR"
if [[ $SHARED_MODE == nfs ]]; then
    line="$NFS_SERVER:$SHARED_DIR $SHARED_DIR nfs defaults,_netdev,hard 0 0"
    grep -qE "^[^#]*\s$SHARED_DIR\s+nfs" /etc/fstab || { [[ $DRY_RUN -eq 1 ]] || echo "$line" >>/etc/fstab; }
    mountpoint -q "$SHARED_DIR" || run mount "$SHARED_DIR"
fi
[[ $DRY_RUN -eq 1 ]] || mountpoint -q "$SHARED_DIR" || [[ -d $SHARED_DIR/mpplatform ]] ||
    die "$SHARED_DIR is not mounted (the site's shared file system must be mounted here first)"
ok "$(findmnt -no SOURCE,FSTYPE "$SHARED_DIR" 2>/dev/null || echo "$SHARED_DIR")"

step "5. munge and slurmd"
run install -o munge -g munge -m 0400 "$HERE/munge.key" /etc/munge/munge.key
run install -d /etc/slurm
run install -m 0644 "$HERE/slurm.conf" /etc/slurm/slurm.conf
run install -m 0644 "$HERE/cgroup.conf" /etc/slurm/cgroup.conf
slurm_dirs
run systemctl enable --now chrony munge >/dev/null 2>&1
run systemctl restart munge
run systemctl enable slurmd >/dev/null 2>&1
run systemctl restart slurmd
if [[ $DRY_RUN -eq 0 ]]; then
    munge -n | unmunge >/dev/null && ok "munge works"
    ssh -o BatchMode=yes -o ConnectTimeout=5 "$CONTROLLER" true 2>/dev/null &&
        { munge -n | ssh -o BatchMode=yes "$CONTROLLER" unmunge >/dev/null 2>&1 && ok "munge key matches the controller"; } || true
    sleep 2
    systemctl is-active --quiet slurmd && ok "slurmd running" || warn "slurmd is not running: journalctl -u slurmd"
    info "this node's hardware as slurmd sees it (compare with its NodeName line in slurm.conf):"
    slurmd -C | head -1 | sed 's/^/      /'
fi

step "6. Firewall"
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
    run ufw allow from "$CLUSTER_NETWORK" >/dev/null
    ok "allowed everything from $CLUSTER_NETWORK"
else
    ok "ufw not active"
fi
echo
ok "$(hostname -s) is ready. On the head node: sinfo -N   (state idle; if 'down': sudo scontrol update nodename=$(hostname -s) state=resume)"
