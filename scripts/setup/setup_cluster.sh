#!/usr/bin/env bash
# Setup of the Materials Modeling Platform on an HPC cluster, run on the HEAD node:
#   - a shared folder for all nodes (NFS export from this node, or an existing shared file system)
#   - Slurm: controller on this node, slurmd on the compute nodes (found automatically, or typed in)
#   - the platform (web server, MongoDB, Runner) on this node, its files and data on the shared folder
#   - a bundle that sets up each compute node (pushed over SSH when possible)
# docs/setup-cluster.md is the guide.
#
#   scripts/setup/setup_cluster.sh --detect                      # inspect, change nothing
#   sudo scripts/setup/setup_cluster.sh                          # interactive
#   sudo scripts/setup/setup_cluster.sh --nodes "node[01-08]" --shared /shared --yes
#
# Options:
#   --user NAME          platform account, same UID on every node (default: mpplatform)
#   --uid N              its UID/GID if it has to be created (default: 2000, or the next free id)
#   --shared DIR         the shared folder, same path on every node (default: /shared)
#   --shared-mode MODE   nfs (this node exports DIR) | existing (DIR is already shared) (default: ask)
#   --network CIDR       the cluster network (default: this node's network)
#   --nodes "LIST"       compute nodes, e.g. "node[01-08] gpu01" (default: from Slurm, else asked)
#   --nodes-file FILE    one compute node per line
#   --head-compute       the head node runs jobs too
#   --partition NAME     Slurm partition (default: batch)   --max-walltime HOURS (default: 48)
#   --push | --no-push   set up the compute nodes over SSH (default: ask when SSH works)
#   --ml  --vasp-potcars PATH  --cp2k-data DIR  --search DIR  --public-host HOST
#   --reconfigure  --reconfigure-slurm  --skip-data  --no-firewall  --dry-run  --yes
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

MPP_USER=mpplatform MPP_UID="" SHARED=/shared SHARED_MODE="" NETWORK="" NODES_ARG="" NODES_FILE=""
HEAD_COMPUTE=0 PARTITION=batch MAXWALL=48 PUSH="" ML=0 POTCARS="" CP2K_DATA="" SEARCH=() PUBLIC_HOST=""
DETECT=0 RECONF=0 RECONF_SLURM=0 SKIP_DATA=0 FIREWALL=1
while [[ $# -gt 0 ]]; do
    case $1 in
        --user) MPP_USER=$2; shift 2 ;;
        --uid) MPP_UID=$2; shift 2 ;;
        --shared) SHARED=$2; shift 2 ;;
        --shared-mode) SHARED_MODE=$2; shift 2 ;;
        --network) NETWORK=$2; shift 2 ;;
        --nodes) NODES_ARG=$2; shift 2 ;;
        --nodes-file) NODES_FILE=$2; shift 2 ;;
        --head-compute) HEAD_COMPUTE=1; shift ;;
        --partition) PARTITION=$2; shift 2 ;;
        --max-walltime) MAXWALL=$2; shift 2 ;;
        --push) PUSH=yes; shift ;;
        --no-push) PUSH=no; shift ;;
        --ml) ML=1; shift ;;
        --vasp-potcars) POTCARS=$2; shift 2 ;;
        --cp2k-data) CP2K_DATA=$2; shift 2 ;;
        --search) SEARCH+=("$2"); shift 2 ;;
        --public-host) PUBLIC_HOST=$2; shift 2 ;;
        --detect) DETECT=1; shift ;;
        --reconfigure) RECONF=1; shift ;;
        --reconfigure-slurm) RECONF_SLURM=1; shift ;;
        --skip-data) SKIP_DATA=1; shift ;;
        --no-firewall) FIREWALL=0; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --yes|-y) ASSUME_YES=1; shift ;;
        -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
        *) die "unknown option $1 (--help)" ;;
    esac
done

# ================================================================================ 1. head node
step "1. Head node"
detect_os; detect_cpu; detect_net
detect_mem 0
HEAD=$NODE_HOST
NETWORK=${NETWORK:-$NODE_CIDR}
PUBLIC_HOST=${PUBLIC_HOST:-$NODE_IP}
info "head        $HEAD ($NODE_IP), cluster network $NETWORK"
info "            $NODE_CPUS CPUs, $NODE_MEM_MB MB, $PRETTY_NAME"
SLURM_WORKS=0; SLURM_NODES=""
if command -v sinfo >/dev/null && sinfo -h >/dev/null 2>&1; then
    SLURM_WORKS=1
    SLURM_NODES=$(sinfo -h -N -o '%N' | sort -u | paste -sd' ')
    info "Slurm       running; nodes: ${SLURM_NODES:-none}"
else
    info "Slurm       not configured on this node"
fi
info "programs (source builds, ideally under $SHARED/sw so every node sees them):"
detect_programs "$SHARED/sw" "${SEARCH[@]}"
print_programs

# ================================================================================ 2. compute nodes
step "2. Compute nodes"
NODES=()
if [[ -n $NODES_FILE ]]; then
    mapfile -t NODES < <(grep -vE '^\s*(#|$)' "$NODES_FILE" | awk '{print $1}')
elif [[ -n $NODES_ARG ]]; then
    mapfile -t NODES < <(expand_hostlist "$NODES_ARG")
elif [[ $SLURM_WORKS -eq 1 && -n $SLURM_NODES ]] && confirm "Use the nodes Slurm already knows ($SLURM_NODES)?" y; then
    read -ra NODES <<<"$SLURM_NODES"
else
    info "No automatic node list (Slurm is not running here). Type the compute nodes' host names,"
    info "separated by spaces; ranges like node[01-08] are allowed."
    list=""
    ask list "compute nodes" ""
    [[ -n $list ]] || die "no compute nodes given (--nodes \"node[01-04]\")"
    mapfile -t NODES < <(expand_hostlist "$list")
fi
_n=(); for x in "${NODES[@]}"; do [[ -n $x && $x != "$HEAD" ]] && _n+=("$x"); done
NODES=("${_n[@]}")    # the head node is added by --head-compute only
(( ${#NODES[@]} > 0 || HEAD_COMPUTE == 1 )) || die "no compute nodes"
info "nodes: ${NODES[*]:-none}$( [[ $HEAD_COMPUTE -eq 1 ]] && echo " + $HEAD (head-compute)")"

# Address and hardware of each node: SSH when possible, else asked.
declare -A NODE_IPS NODE_HW
HOSTS_ADD=""
prev_hw="$NODE_CPUS $NODE_SOCKETS $NODE_CORES $NODE_THREADS $NODE_MEM_MB"
for n in "${NODES[@]}"; do
    ip=$(getent ahostsv4 "$n" | awk '{print $1; exit}')
    if [[ -z $ip ]]; then
        ask ip "IP address of $n (not resolvable)" ""
        [[ -n $ip ]] || die "$n has no address"
        HOSTS_ADD+="$ip $n"$'\n'
    fi
    NODE_IPS[$n]=$ip
    hw=""
    if [[ $SLURM_WORKS -eq 1 ]] && scontrol show node "$n" >/dev/null 2>&1; then
        hw=$(scontrol show node "$n" | awk '
            {for (i=1;i<=NF;i++){split($i,a,"="); v[a[1]]=a[2]}}
            END{print v["CPUTot"], (v["Sockets"]?v["Sockets"]:1), (v["CoresPerSocket"]?v["CoresPerSocket"]:v["CPUTot"]), (v["ThreadsPerCore"]?v["ThreadsPerCore"]:1), v["RealMemory"]}')
        src="slurm"
    fi
    if [[ -z $hw ]]; then hw=$(node_hardware "$n"); src="ssh"; fi
    if [[ -z $hw ]]; then
        info "$n: not reachable over SSH (key login) -- type its hardware (Enter = same as the previous node)"
        read -r c s k t m <<<"$prev_hw"
        ask c "  $n CPUs" "$c"; ask s "  $n sockets" "$s"; ask k "  $n cores per socket" "$k"
        ask t "  $n threads per core" "$t"; ask m "  $n memory (MB)" "$m"
        hw="$c $s $k $t $m"; src="typed"
    else
        read -r c s k t m <<<"$hw"
        [[ $src == slurm ]] || m=$(( m * 97 / 100 - 512 ))   # leave room for the OS
        hw="$c $s $k $t $m"
    fi
    (( $(cut -d' ' -f2 <<<"$hw") * $(cut -d' ' -f3 <<<"$hw") * $(cut -d' ' -f4 <<<"$hw") == $(cut -d' ' -f1 <<<"$hw") )) ||
        { read -r c s k t m <<<"$hw"; hw="$c 1 $c 1 $m"; }
    NODE_HW[$n]=$hw; prev_hw=$hw
    info "$(printf '%-14s %-15s %s (%s)' "$n" "$ip" "$(awk '{printf "%s CPUs (%sx%sx%s), %s MB", $1,$2,$3,$4,$5}' <<<"$hw")" "$src")"
done
if [[ $HEAD_COMPUTE -eq 1 ]]; then
    detect_mem 4096
    NODE_HW[$HEAD]="$NODE_CPUS $NODE_SOCKETS $NODE_CORES $NODE_THREADS $SLURM_MEM_MB"
    NODE_IPS[$HEAD]=$NODE_IP
    NODES+=("$HEAD")
fi
MIN_CPUS=$(for n in "${NODES[@]}"; do cut -d' ' -f1 <<<"${NODE_HW[$n]}"; done | sort -n | head -1)
NNODES=${#NODES[@]}

# ================================================================================ 3. shared folder
step "3. Shared folder"
if [[ -z $SHARED_MODE ]]; then
    if mountpoint -q "$SHARED" 2>/dev/null && [[ $(findmnt -no FSTYPE "$SHARED") != nfs* || $(findmnt -no SOURCE "$SHARED") != "$HEAD:"* ]]; then
        SHARED_MODE=existing
        info "$SHARED is already a mounted file system ($(findmnt -no FSTYPE,SOURCE "$SHARED")): using it"
    else
        info "The platform's files, the worker environment, the data and the program builds must be at the"
        info "same path on every node. This node can export $SHARED over NFS (nfs), or $SHARED is already"
        info "shared by another file server / parallel file system (existing)."
        ask SHARED_MODE "shared folder mode (nfs|existing)" "nfs"
    fi
fi
[[ $SHARED_MODE == nfs || $SHARED_MODE == existing ]] || die "--shared-mode must be nfs or existing"
MPP_ROOT="$SHARED/mpplatform"
MPP_APP="$MPP_ROOT/app"
info "mode $SHARED_MODE; platform files $MPP_ROOT, checkout $MPP_APP"

if [[ $DETECT -eq 1 ]]; then
    echo; info "detection only (--detect): nothing was changed."; exit 0
fi
require_root
confirm "Set up the cluster with these values?" y || die "stopped"

# ================================================================================ 4. packages, account
step "4. Packages and the platform account"
apt_install $BASE_PACKAGES $RUNTIME_PACKAGES munge slurm-wlm
if [[ -z $MPP_UID ]]; then
    if id "$MPP_USER" >/dev/null 2>&1; then MPP_UID=$(id -u "$MPP_USER")
    else MPP_UID=2000; while getent passwd "$MPP_UID" >/dev/null || getent group "$MPP_UID" >/dev/null; do MPP_UID=$((MPP_UID+1)); done; fi
fi
ensure_user "$MPP_USER" "$MPP_UID" "$MPP_UID"
MPP_GID=$(id -g "$MPP_USER")
if [[ -n $HOSTS_ADD ]]; then
    while read -r ip n; do [[ -z $n ]] || grep -qE "\s$n(\s|$)" /etc/hosts || echo "$ip $n" >>/etc/hosts; done <<<"$HOSTS_ADD"
fi

# ================================================================================ 5. shared folder
step "5. Shared folder $SHARED"
run install -d -m 0755 "$SHARED"
if [[ $SHARED_MODE == nfs ]]; then
    apt_install nfs-kernel-server
    line="$SHARED $NETWORK(rw,sync,no_subtree_check,root_squash)"
    grep -qF "$line" /etc/exports || { [[ $DRY_RUN -eq 1 ]] || echo "$line" >>/etc/exports; }
    run systemctl enable --now nfs-server
    run exportfs -ra
    ok "exported: $line"
else
    [[ -w $SHARED ]] || die "$SHARED is not writable here"
    ok "using the existing shared file system"
fi
run install -d -o "$MPP_USER" -g "$MPP_GID" -m 0755 "$MPP_ROOT" "$SHARED/sw"
if [[ $MPP_SRC_APP != "$MPP_APP" ]]; then
    info "copying the checkout to $MPP_APP"
    run install -d -o "$MPP_USER" -g "$MPP_GID" "$MPP_APP"
    run rsync -a --exclude '.venv*' --exclude '/site/' --exclude '/data/' --exclude '.env' "$MPP_SRC_APP/" "$MPP_APP/"
    run chown -R "$MPP_USER:$MPP_GID" "$MPP_APP"
fi
MPP_SETUP_DIR="$MPP_APP/scripts/setup"

# ================================================================================ 6. Slurm controller
step "6. Slurm controller on $HEAD"
NODELINES=()
for n in "${NODES[@]}"; do NODELINES+=("$n ${NODE_HW[$n]}"); done
if [[ $SLURM_WORKS -eq 1 && $RECONF_SLURM -eq 0 ]]; then
    ok "Slurm already works; slurm.conf kept (--reconfigure-slurm rewrites it)"
else
    [[ -f /etc/slurm/slurm.conf ]] && run cp -p /etc/slurm/slurm.conf "/etc/slurm/slurm.conf.bak-$(date +%Y%m%d-%H%M%S)"
    if [[ $DRY_RUN -eq 0 ]]; then
        write_slurm_conf /etc/slurm/slurm.conf "${HEAD,,}" "$HEAD" "$PARTITION" "$((MAXWALL)):00:00" "${NODELINES[@]}"
        slurm_fix_mpidefault /etc/slurm/slurm.conf
        write_cgroup_conf /etc/slurm/cgroup.conf
    fi
    slurm_dirs
    [[ -s /etc/munge/munge.key ]] || run mungekey --create --force
    run systemctl enable --now munge
    run systemctl enable slurmctld >/dev/null 2>&1
    run systemctl restart slurmctld
    if [[ $HEAD_COMPUTE -eq 1 ]]; then run systemctl enable slurmd >/dev/null 2>&1; run systemctl restart slurmd
    else run systemctl disable --now slurmd >/dev/null 2>&1 || true; fi
    ok "slurm.conf: ${#NODES[@]} node(s), partition $PARTITION, max $MAXWALL h"
fi

# ================================================================================ 7. compute nodes
step "7. Compute node bundle"
BUNDLE=/root/mpp-node-bundle
run install -d -m 0700 "$BUNDLE"
if [[ $DRY_RUN -eq 0 ]]; then
    cp "$MPP_SETUP_DIR/setup_compute_node.sh" "$MPP_SETUP_DIR/lib.sh" "$BUNDLE/"
    install -m 0400 /etc/munge/munge.key "$BUNDLE/munge.key"
    cp /etc/slurm/slurm.conf /etc/slurm/cgroup.conf "$BUNDLE/"
    {
        echo "# Read by setup_compute_node.sh (generated by setup_cluster.sh on $HEAD, $(date -I))"
        echo "CONTROLLER=$HEAD"
        echo "CLUSTER_NETWORK=$NETWORK"
        echo "SHARED_DIR=$SHARED"
        echo "SHARED_MODE=$SHARED_MODE"
        echo "NFS_SERVER=$( [[ $SHARED_MODE == nfs ]] && echo "$NODE_IP" )"
        echo "MPP_USER=$MPP_USER"
        echo "MPP_UID=$MPP_UID"
        echo "MPP_GID=$MPP_GID"
    } >"$BUNDLE/node.conf"
    { echo "$NODE_IP $HEAD"; for n in "${NODES[@]}"; do echo "${NODE_IPS[$n]} $n"; done; } >"$BUNDLE/hosts"
    tar -C /root -czf /root/mpp-node-bundle.tar.gz mpp-node-bundle
    chmod 600 /root/mpp-node-bundle.tar.gz
fi
ok "/root/mpp-node-bundle.tar.gz (contains the munge key: root only)"

MANUAL=()
for n in "${NODES[@]}"; do
    [[ $n == "$HEAD" ]] && continue
    how=$(remote_root "$n")
    if [[ -z $how ]]; then MANUAL+=("$n"); continue; fi
    if [[ $PUSH == no ]] || { [[ -z $PUSH ]] && ! confirm "Set up $n over SSH now ($how)?" y; }; then MANUAL+=("$n"); continue; fi
    info "setting up $n"
    if [[ $how == root@* ]]; then
        run scp -q /root/mpp-node-bundle.tar.gz "$how:/root/"
        run ssh "$how" "cd /root && tar xzf mpp-node-bundle.tar.gz && bash mpp-node-bundle/setup_compute_node.sh --yes" | sed "s/^/    [$n] /"
    else
        run scp -q /root/mpp-node-bundle.tar.gz "${how#sudo:}:/tmp/"
        run ssh "${how#sudo:}" "sudo bash -c 'cd /root && mv /tmp/mpp-node-bundle.tar.gz . && tar xzf mpp-node-bundle.tar.gz && bash mpp-node-bundle/setup_compute_node.sh --yes'" | sed "s/^/    [$n] /"
    fi
done
if (( ${#MANUAL[@]} > 0 )); then
    warn "set up these nodes by hand: ${MANUAL[*]}"
    info "  copy /root/mpp-node-bundle.tar.gz to each (scp, USB...), then on the node as root:"
    info "    tar xzf mpp-node-bundle.tar.gz && bash mpp-node-bundle/setup_compute_node.sh"
    info "  The platform setup continues; jobs start once the nodes are up (sinfo)."
fi

# ================================================================================ 8. platform
step "8. MongoDB"
install_mongodb
SITE="$MPP_APP/site/site.conf"
setup_mongodb_auth materials_platform jobflow_remote

step "9. Site configuration (site/site.conf)"
if [[ ! -f $SITE || $RECONF -eq 1 ]]; then
    as_user mkdir -p "$MPP_APP/site"
    as_user cp "$MPP_APP/deploy/site.conf.example" "$SITE"
    for kv in "MPP_MODE=cluster" "MPP_USER=$MPP_USER" "MPP_APP=$MPP_APP" "MPP_ROOT=$MPP_ROOT" \
              "PUBLIC_HOST=$PUBLIC_HOST" "SLURM_PARTITION=$PARTITION" "CORES_PER_NODE=$MIN_CPUS" \
              "MAX_NODES=$NNODES" "MAX_WALLTIME_HOURS=$MAXWALL" "SINGLE_NODE_WALLTIME_HOURS=$(( MAXWALL < 24 ? MAXWALL : 24 ))" \
              "MAX_JOBS_SINGLE=$(( NNODES * 2 ))" "MAX_JOBS_MULTI=2" "MPI_LAUNCHER=mpirun" \
              "VASP_BIN=$VASP_FOUND" "QE_BIN=$QE_FOUND" "CP2K_BIN=$CP2K_FOUND" "ABINIT_BIN=$ABINIT_FOUND" \
              "LAMMPS_BIN=$LAMMPS_FOUND" "AIMS_BIN=$AIMS_FOUND"; do
        [[ $DRY_RUN -eq 1 ]] || site_set "$SITE" "${kv%%=*}" "${kv#*=}"
    done
    [[ $DRY_RUN -eq 1 ]] || chown "$MPP_USER:" "$SITE"
    ok "written; CORES_PER_NODE=$MIN_CPUS (smallest node), MAX_NODES=$NNODES"
else
    ok "kept (use --reconfigure to rewrite it)"
fi
for b in VASP_FOUND QE_FOUND CP2K_FOUND ABINIT_FOUND LAMMPS_FOUND AIMS_FOUND; do
    [[ -n ${!b} && ${!b} != "$SHARED"/* ]] && warn "${b%_FOUND} build ${!b} is not on $SHARED: the compute nodes need the same path"
done
MPP_WORKER_ENV=$(site_get "$SITE" MPP_WORKER_ENV)
MPP_ETC=$(site_get "$SITE" MPP_ETC)

step "10. Python environments (worker environment on the shared folder)"
python_envs
worker_env "$( [[ $ML -eq 1 ]] && echo ml )"

step "11. Configuration files"
as_user env ${MPP_MONGO_PASSWORD:+MPP_MONGO_PASSWORD="$MPP_MONGO_PASSWORD"} python3 "$MPP_APP/scripts/setup/configure.py" --site "$SITE" | sed 's/^/    /'
unset MPP_MONGO_PASSWORD

if [[ $SKIP_DATA -eq 0 ]]; then
    step "12. Programs' data on the shared folder"
    args=(--qe --abinit --cp2k)
    CP2K_BIN=$(site_get "$SITE" CP2K_BIN)
    [[ -z $CP2K_DATA && -n $CP2K_BIN && -d $CP2K_BIN/../../data ]] && CP2K_DATA=$(readlink -f "$CP2K_BIN/../../data")
    [[ -n $CP2K_DATA ]] && args+=(--cp2k-source "$CP2K_DATA")
    [[ -n $POTCARS ]] && args+=(--vasp-potcars "$POTCARS")
    LAMMPS_BIN=$(site_get "$SITE" LAMMPS_BIN)       # a LAMMPS source build: <src>/build, potentials in <src>/potentials
    for d in "$LAMMPS_BIN/../potentials" "$LAMMPS_BIN/../share/lammps/potentials"; do
        [[ -n $LAMMPS_BIN && -d $d ]] && { args+=(--lammps-potentials "$(readlink -f "$d")"); break; }
    done
    as_user python3 "$MPP_APP/scripts/setup/prepare_data.py" --site "$SITE" "${args[@]}" 2>&1 | grep -E '^\[data\]|^  (ok|--)|^data folder' | sed 's/^/    /'
fi

step "13. Platform database"
platform_init

step "14. Services, nginx and firewall"
install_units
setup_nginx "$PUBLIC_HOST"
[[ $FIREWALL -eq 1 ]] && setup_firewall "$NETWORK"

# ================================================================================ 15. check
step "15. Check"
[[ $DRY_RUN -eq 1 ]] || {
    run scontrol update nodename="$(IFS=,; echo "${NODES[*]}")" state=resume 2>/dev/null || true
    sleep 3
    sinfo -N -o '    %N %P %t %c CPUs %m MB' || true
    idle=$(sinfo -h -N -t idle,mix,alloc -o '%N' | sort -u | wc -l)
    if (( idle > 0 )); then
        if as_user timeout 120 srun -p "$PARTITION" -N "$idle" -t 2 bash -c "source '$MPP_ETC/mpp-env.sh' && echo \$(hostname): \$(python -c 'import atomate2; print(\"worker env ok\")')" 2>&1 | sed 's/^/    /'; then
            ok "jobs run on the compute nodes and see the shared worker environment"
        else
            warn "the test job failed: docs/setup-cluster.md, troubleshooting"
        fi
    else
        warn "no compute node is up yet (sinfo): set up the remaining nodes, then: sudo scontrol update nodename=<node> state=resume"
    fi
}
as_user bash -c "cd '$MPP_APP' && source '$MPP_ETC/runner.env' && '$MPP_APP/.venv-backend/bin/python' scripts/deploy/check_head_node.py --partition '$PARTITION' --worker-python '$MPP_WORKER_ENV/bin/python' --no-color" \
    | grep -E '^\[(FAIL|WARN)\]|^ *->' | sed 's/^/    /' || true
cat <<EOF

${C_B}Done.${C_0} Open https://$PUBLIC_HOST and log in as the administrator.
  - Install the DFT programs on $SHARED/sw (docs/programs-and-data.md), set <ID>_BIN in $SITE, then as $MPP_USER:
      python3 $MPP_APP/scripts/setup/configure.py && systemctl --user restart mpplatform-runner
  - Admin > Catalog: disable programs that are not installed, publish the properties to offer.
  - A node added later: add it to /etc/slurm/slurm.conf (NodeName + partition), copy slurm.conf to every node,
    run the bundle on the new node, then: sudo scontrol reconfigure
EOF
