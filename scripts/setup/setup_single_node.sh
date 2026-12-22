#!/usr/bin/env bash
# Full setup of the Materials Modeling Platform on ONE Ubuntu node: web server, MongoDB, Slurm
# (controller and compute node on the same machine), the jobflow-remote Runner and the programs'
# data. docs/setup-single-node.md is the guide.
#
#   scripts/setup/setup_single_node.sh --detect          # inspect this node, change nothing (no sudo)
#   sudo scripts/setup/setup_single_node.sh              # interactive setup
#   sudo scripts/setup/setup_single_node.sh --yes        # take every default
#
# Options:
#   --user NAME          account that runs the platform (default: the user who ran sudo)
#   --app DIR            where the checkout is installed (default: this checkout if NAME owns it,
#                        else /opt/mpplatform/app, copied there)
#   --root DIR           platform files: worker env, jobs, Runner (default: /opt/mpplatform, or
#                        ~NAME/mpplatform when the checkout stays in NAME's home)
#   --public-host HOST   name or IP for the browser (default: this node's first IP)
#   --partition NAME     Slurm partition (default: the existing default partition, else "batch")
#   --reserve-mb N       memory kept from Slurm for the web services and MongoDB (default: auto)
#   --ml                 add the ML force fields (CHGNet, MACE; CPU PyTorch) to the worker env
#   --vasp-potcars PATH  your licensed potpaw_PBE.54 folder or archive, converted into data/
#   --cp2k-data DIR      CP2K's data/ folder (default: next to the detected cp2k.psmp, else GitHub)
#   --search DIR         extra directory to search for program builds (repeatable)
#   --reconfigure        rewrite site.conf from the detection (it is otherwise kept)
#   --reconfigure-slurm  rewrite slurm.conf even if Slurm already works
#   --skip-data | --skip-slurm | --skip-mongodb | --no-firewall
#   --dry-run            print what would be done
#   --yes                non-interactive: accept the defaults
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

MPP_USER=${SUDO_USER:-${USER}}
APP_ARG="" ROOT_ARG="" PUBLIC_HOST="" PARTITION="" RESERVE_MB="" ML=0 POTCARS="" CP2K_DATA=""
SEARCH=() DETECT=0 RECONF=0 RECONF_SLURM=0 SKIP_DATA=0 SKIP_SLURM=0 SKIP_MONGO=0 FIREWALL=1
while [[ $# -gt 0 ]]; do
    case $1 in
        --user) MPP_USER=$2; shift 2 ;;
        --app) APP_ARG=$2; shift 2 ;;
        --root) ROOT_ARG=$2; shift 2 ;;
        --public-host) PUBLIC_HOST=$2; shift 2 ;;
        --partition) PARTITION=$2; shift 2 ;;
        --reserve-mb) RESERVE_MB=$2; shift 2 ;;
        --ml) ML=1; shift ;;
        --vasp-potcars) POTCARS=$2; shift 2 ;;
        --cp2k-data) CP2K_DATA=$2; shift 2 ;;
        --search) SEARCH+=("$2"); shift 2 ;;
        --detect) DETECT=1; shift ;;
        --reconfigure) RECONF=1; shift ;;
        --reconfigure-slurm) RECONF_SLURM=1; shift ;;
        --skip-data) SKIP_DATA=1; shift ;;
        --skip-slurm) SKIP_SLURM=1; shift ;;
        --skip-mongodb) SKIP_MONGO=1; shift ;;
        --no-firewall) FIREWALL=0; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --yes|-y) ASSUME_YES=1; shift ;;
        -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
        *) die "unknown option $1 (--help)" ;;
    esac
done

# ================================================================================ 1. the node
step "1. This node"
detect_os
detect_cpu
detect_net
NODE_MEM_MB=$(awk '/^MemTotal/{print int($2/1024)}' /proc/meminfo)
# Web services + MongoDB need ~2-4 GB; keep that from Slurm so jobs cannot starve them.
if [[ -z $RESERVE_MB ]]; then
    RESERVE_MB=$(( NODE_MEM_MB * 30 / 100 )); (( RESERVE_MB < 1500 )) && RESERVE_MB=1500; (( RESERVE_MB > 4096 )) && RESERVE_MB=4096
fi
detect_mem "$RESERVE_MB"
DISK_FREE=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
info "host        $NODE_HOST ($NODE_IP, network $NODE_CIDR)"
info "OS          $PRETTY_NAME"
info "CPU         $NODE_CPUS CPUs = $NODE_SOCKETS socket(s) x $NODE_CORES core(s) x $NODE_THREADS thread(s)"
info "memory      $NODE_MEM_MB MB; Slurm gets $SLURM_MEM_MB MB ($RESERVE_MB MB kept for the services)"
info "disk        ${DISK_FREE} GB free on /"
(( NODE_MEM_MB >= 6000 )) || warn "less than 6 GB memory: the services alone use ~2.5 GB"
(( DISK_FREE >= 25 )) || warn "less than 25 GB free disk"
SLURM_WORKS=0
if command -v sinfo >/dev/null && sinfo -h >/dev/null 2>&1; then
    SLURM_WORKS=1
    EXISTING_PART=$(sinfo -h -o '%P' | grep '\*' | tr -d '*' | head -1)
    info "Slurm       running: $(sinfo -h -o '%P %D %c %a' | head -3 | paste -sd';')"
else
    info "Slurm       not configured"
fi
command -v mongod >/dev/null && info "MongoDB     $(mongod --version | awk 'NR==1{print $3}')$(mongo_auth_enabled && echo ', authentication on')" || info "MongoDB     not installed"
info "programs (source builds; set the paths later in site/site.conf if a build is not found):"
detect_programs "${SEARCH[@]}"
print_programs

PARTITION=${PARTITION:-${EXISTING_PART:-batch}}
PUBLIC_HOST=${PUBLIC_HOST:-$NODE_IP}

# Where the checkout and the platform files go
OWNER=$(stat -c %U "$MPP_SRC_APP")
if [[ -n $APP_ARG ]]; then MPP_APP=$APP_ARG
elif [[ $OWNER == "$MPP_USER" ]]; then MPP_APP=$MPP_SRC_APP
else MPP_APP=/opt/mpplatform/app; fi
if [[ -n $ROOT_ARG ]]; then MPP_ROOT=$ROOT_ARG
elif [[ $MPP_APP == /home/* ]]; then MPP_ROOT="$(getent passwd "$MPP_USER" | cut -d: -f6)/mpplatform"
else MPP_ROOT=/opt/mpplatform; fi
[[ $MPP_ROOT == /mpplatform ]] && MPP_ROOT=/opt/mpplatform    # account does not exist yet
info "platform    account $MPP_USER, checkout $MPP_APP, files $MPP_ROOT, partition $PARTITION"
info "            https://$PUBLIC_HOST"

if [[ $DETECT -eq 1 ]]; then
    echo; info "detection only (--detect): nothing was changed."
    exit 0
fi
require_root
confirm "Set up the platform on this node with these values?" y || die "stopped"

# ================================================================================ 2. packages
step "2. System packages"
apt_install $BASE_PACKAGES $RUNTIME_PACKAGES
ensure_user "$MPP_USER"

# ================================================================================ 3. checkout
step "3. Checkout"
if [[ $MPP_APP != "$MPP_SRC_APP" ]]; then
    info "copying the checkout to $MPP_APP"
    run install -d -o "$MPP_USER" -g "$(id -gn "$MPP_USER")" "$(dirname "$MPP_APP")" "$MPP_APP"
    run rsync -a --exclude '.venv*' --exclude '/site/' --exclude '/data/' --exclude '.env' "$MPP_SRC_APP/" "$MPP_APP/"
    [[ -f $MPP_SRC_APP/.env && ! -f $MPP_APP/.env ]] && run cp -p "$MPP_SRC_APP/.env" "$MPP_APP/.env"
    run chown -R "$MPP_USER:" "$MPP_APP"
fi
run install -d -o "$MPP_USER" -g "$(id -gn "$MPP_USER")" "$MPP_ROOT"
ok "$MPP_APP"
MPP_SETUP_DIR="$MPP_APP/scripts/setup"

# ================================================================================ 4. site.conf
step "4. Site configuration (site/site.conf)"
SITE="$MPP_APP/site/site.conf"
if [[ ! -f $SITE || $RECONF -eq 1 ]]; then
    as_user mkdir -p "$MPP_APP/site"
    as_user cp "$MPP_APP/deploy/site.conf.example" "$SITE"
    MAXJ=$(( NODE_CPUS / 2 )); (( MAXJ < 1 )) && MAXJ=1
    for kv in "MPP_MODE=single" "MPP_USER=$MPP_USER" "MPP_APP=$MPP_APP" "MPP_ROOT=$MPP_ROOT" \
              "PUBLIC_HOST=$PUBLIC_HOST" "SLURM_PARTITION=$PARTITION" "CORES_PER_NODE=$NODE_CPUS" \
              "MAX_NODES=1" "MAX_JOBS_SINGLE=$MAXJ" "MAX_JOBS_MULTI=1" "MPI_LAUNCHER=mpirun" \
              "VASP_BIN=$VASP_FOUND" "QE_BIN=$QE_FOUND" "CP2K_BIN=$CP2K_FOUND" "ABINIT_BIN=$ABINIT_FOUND" \
              "LAMMPS_BIN=$LAMMPS_FOUND" "AIMS_BIN=$AIMS_FOUND"; do
        [[ $DRY_RUN -eq 1 ]] || site_set "$SITE" "${kv%%=*}" "${kv#*=}"
    done
    [[ $DRY_RUN -eq 1 ]] || chown "$MPP_USER:" "$SITE"
    ok "written from the detection; edit it and re-run to change a value"
else
    ok "kept (use --reconfigure to rewrite it from the detection)"
fi
MPP_WORKER_ENV=$(site_get "$SITE" MPP_WORKER_ENV)
MPP_ETC=$(site_get "$SITE" MPP_ETC)
MONGO_USER=$(site_get "$SITE" MONGO_USER)

# ================================================================================ 5. MongoDB
if [[ $SKIP_MONGO -eq 0 ]]; then
    step "5. MongoDB"
    install_mongodb
    setup_mongodb_auth "$(site_get "$SITE" MONGO_APP_DB)" "$(site_get "$SITE" MONGO_QUEUE_DB)"
fi

# ================================================================================ 6. Slurm
if [[ $SKIP_SLURM -eq 0 ]]; then
    step "6. Slurm (controller and compute node on this machine)"
    apt_install munge slurm-wlm
    if [[ $SLURM_WORKS -eq 1 && $RECONF_SLURM -eq 0 ]]; then
        ok "Slurm already works; slurm.conf kept (--reconfigure-slurm rewrites it)"
        grep -q '^DefMemPerCPU=' /etc/slurm/slurm.conf || warn "slurm.conf has no DefMemPerCPU: each job reserves the whole memory"
    else
        [[ -f /etc/slurm/slurm.conf ]] && run cp -p /etc/slurm/slurm.conf "/etc/slurm/slurm.conf.bak-$(date +%Y%m%d-%H%M%S)"
        if [[ $DRY_RUN -eq 0 ]]; then
            write_slurm_conf /etc/slurm/slurm.conf "${NODE_HOST,,}" "$NODE_HOST" "$PARTITION" INFINITE \
                "$NODE_HOST $NODE_CPUS $NODE_SOCKETS $NODE_CORES $NODE_THREADS $SLURM_MEM_MB"
            slurm_fix_mpidefault /etc/slurm/slurm.conf
            write_cgroup_conf /etc/slurm/cgroup.conf
        fi
        slurm_dirs
        [[ -s /etc/munge/munge.key ]] || run create-munge-key -f 2>/dev/null || run mungekey --create --force
        run systemctl enable --now munge
        run systemctl restart slurmctld slurmd
        run systemctl enable slurmctld slurmd >/dev/null 2>&1
        sleep 3
        run scontrol update nodename="$NODE_HOST" state=resume 2>/dev/null || true
        ok "slurm.conf written: $NODE_CPUS CPUs, $SLURM_MEM_MB MB, partition $PARTITION"
    fi
    [[ $DRY_RUN -eq 1 ]] || { sinfo -h -o '    %P %a %D nodes %c CPUs %t' || die "Slurm does not answer (journalctl -u slurmctld)"; }
fi

# ================================================================================ 7. Python
step "7. Python environments"
python_envs
worker_env "$( [[ $ML -eq 1 ]] && echo ml )"

# ================================================================================ 8. configure
step "8. Configuration files (scripts/setup/configure.py)"
as_user env ${MPP_MONGO_PASSWORD:+MPP_MONGO_PASSWORD="$MPP_MONGO_PASSWORD"} python3 "$MPP_APP/scripts/setup/configure.py" --site "$SITE" | sed 's/^/    /'
unset MPP_MONGO_PASSWORD

# ================================================================================ 9. data
if [[ $SKIP_DATA -eq 0 ]]; then
    step "9. Programs' data (scripts/setup/prepare_data.py)"
    args=(--qe --abinit --cp2k)
    if [[ -z $CP2K_DATA ]]; then
        CP2K_BIN=$(site_get "$SITE" CP2K_BIN)
        [[ -n $CP2K_BIN && -d $CP2K_BIN/../../data ]] && CP2K_DATA=$(readlink -f "$CP2K_BIN/../../data")
    fi
    [[ -n $CP2K_DATA ]] && args+=(--cp2k-source "$CP2K_DATA")
    [[ -n $POTCARS ]] && args+=(--vasp-potcars "$POTCARS")
    LAMMPS_BIN=$(site_get "$SITE" LAMMPS_BIN)       # a LAMMPS source build: <src>/build, potentials in <src>/potentials
    for d in "$LAMMPS_BIN/../potentials" "$LAMMPS_BIN/../share/lammps/potentials"; do
        [[ -n $LAMMPS_BIN && -d $d ]] && { args+=(--lammps-potentials "$(readlink -f "$d")"); break; }
    done
    as_user python3 "$MPP_APP/scripts/setup/prepare_data.py" --site "$SITE" "${args[@]}" 2>&1 | grep -E '^\[data\]|^  (ok|--)|^data folder' | sed 's/^/    /'
fi

# ================================================================================ 10. database
step "10. Platform database"
platform_init

# ================================================================================ 11. services
step "11. Services, nginx and firewall"
install_units
setup_nginx "$PUBLIC_HOST"
[[ $FIREWALL -eq 1 ]] && setup_firewall

# ================================================================================ 12. check
step "12. Check"
as_user bash -c "cd '$MPP_APP' && source '$MPP_ETC/runner.env' && '$MPP_APP/.venv-backend/bin/python' scripts/deploy/check_head_node.py --partition '$PARTITION' --worker-python '$MPP_WORKER_ENV/bin/python' --no-color" \
    | grep -E '^\[(FAIL|WARN)\]|Summary|^ *->' | sed 's/^/    /' || true
cat <<EOF

${C_B}Done.${C_0} Open https://$PUBLIC_HOST (accept the self-signed certificate) and log in as the administrator.
Next (docs/setup-single-node.md, section 7):
  - Admin > Catalog: disable the programs that are not installed, publish (validate) the properties to offer.
  - Programs installed later: set <ID>_BIN in $SITE, then run
      python3 $MPP_APP/scripts/setup/configure.py && systemctl --user restart mpplatform-runner   (as $MPP_USER)
EOF
