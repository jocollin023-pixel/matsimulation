# Shared functions of scripts/setup/setup_single_node.sh, setup_cluster.sh and setup_compute_node.sh.
# Sourced, not run. Every function is idempotent: the setup scripts can be run again safely.
# shellcheck shell=bash

MPP_SETUP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MPP_SRC_APP="$(cd "$MPP_SETUP_DIR/../.." && pwd)"     # the checkout this script came from
ASSUME_YES=${ASSUME_YES:-0}
DRY_RUN=${DRY_RUN:-0}

# ------------------------------------------------------------------------------------ output
if [[ -t 1 ]]; then C_B=$'\e[1m'; C_G=$'\e[32m'; C_Y=$'\e[33m'; C_R=$'\e[31m'; C_0=$'\e[0m'
else C_B=""; C_G=""; C_Y=""; C_R=""; C_0=""; fi
step()  { printf '\n%s==> %s%s\n' "$C_B" "$*" "$C_0"; }
info()  { printf '    %s\n' "$*"; }
ok()    { printf '    %s[ok]%s %s\n' "$C_G" "$C_0" "$*"; }
warn()  { printf '    %s[warn]%s %s\n' "$C_Y" "$C_0" "$*" >&2; }
die()   { printf '%s[error]%s %s\n' "$C_R" "$C_0" "$*" >&2; exit 1; }

# run CMD...: execute, or only print it with --dry-run
run() {
    if [[ $DRY_RUN -eq 1 ]]; then printf '    (dry-run) %s\n' "$*"; return 0; fi
    "$@"
}

# ask VAR "question" [default]: read a value; with --yes (or no terminal) the default is taken.
ask() {
    local __var=$1 __q=$2 __def=${3:-} __ans
    if [[ $ASSUME_YES -eq 1 || ! -t 0 ]]; then
        printf -v "$__var" '%s' "$__def"
        info "$__q: $__def (default)"
        return
    fi
    read -r -p "    $__q${__def:+ [$__def]}: " __ans || true
    printf -v "$__var" '%s' "${__ans:-$__def}"
}

# confirm "question" [y|n]: 0 for yes
confirm() {
    local def=${2:-y} ans
    if [[ $ASSUME_YES -eq 1 || ! -t 0 ]]; then [[ $def == y ]]; return; fi
    read -r -p "    $1 [$( [[ $def == y ]] && echo Y/n || echo y/N )]: " ans || true
    ans=${ans:-$def}
    [[ ${ans,,} == y* ]]
}

require_root() { [[ $EUID -eq 0 ]] || die "Run with sudo (or --detect to only inspect this node)."; }

# as_user CMD...: run as the platform account, in its home, with its systemd user bus
as_user() {
    local uid; uid=$(id -u "$MPP_USER")
    if [[ $DRY_RUN -eq 1 ]]; then printf '    (dry-run, as %s) %s\n' "$MPP_USER" "$*"; return 0; fi
    if [[ $(id -un) == "$MPP_USER" ]]; then "$@"; return; fi
    sudo -u "$MPP_USER" -H env XDG_RUNTIME_DIR="/run/user/$uid" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" PATH="/usr/local/bin:/usr/bin:/bin" "$@"
}

# ------------------------------------------------------------------------------------ site.conf
# site_set FILE KEY VALUE: set KEY in a site file (appended if missing), value shell-quoted
site_set() {
    local file=$1 key=$2 value=$3 q=""
    [[ -n $value ]] && printf -v q '%q' "$value"
    if grep -qE "^${key}=" "$file" 2>/dev/null; then
        KEY="$key" VAL="$q" python3 - "$file" <<'EOF'
import os, re, sys
path, key, val = sys.argv[1], os.environ["KEY"], os.environ["VAL"]
lines = open(path).read().splitlines()
open(path, "w").write("\n".join(f"{key}={val}" if re.match(rf"^{key}=", l) else l for l in lines) + "\n")
EOF
    else
        printf '%s=%s\n' "$key" "$q" >>"$file"
    fi
}

# site_get FILE KEY: the expanded value of KEY (configure.py's parser)
site_get() { python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import configure, pathlib; print(configure.read_site(pathlib.Path(sys.argv[2])).get(sys.argv[3], ""))' "$MPP_SETUP_DIR" "$1" "$2"; }

# ------------------------------------------------------------------------------------ detection
detect_os() {
    # shellcheck disable=SC1091
    . /etc/os-release
    OS_ID=$ID; OS_VERSION=$VERSION_ID; OS_CODENAME=${VERSION_CODENAME:-}
    [[ $OS_ID == ubuntu ]] || warn "written for Ubuntu (this is $PRETTY_NAME)"
    case $OS_VERSION in
        24.04) ;;
        22.04) warn "Ubuntu 22.04: Slurm 21.08 needs cgroup v1 (docs/slurm-head-node.md); 24.04 is recommended" ;;
        *) warn "untested Ubuntu release $OS_VERSION (24.04 is recommended)" ;;
    esac
}

# CPU layout for slurm.conf: NODE_CPUS NODE_SOCKETS NODE_CORES (per socket) NODE_THREADS (per core)
detect_cpu() {
    NODE_CPUS=$(getconf _NPROCESSORS_ONLN)          # online CPUs (VMs may list more possible ones)
    NODE_SOCKETS=$(lscpu | awk -F: '/^Socket\(s\)/{gsub(/ /,"",$2); print $2}')
    NODE_CORES=$(lscpu | awk -F: '/^Core\(s\) per socket/{gsub(/ /,"",$2); print $2}')
    NODE_THREADS=$(lscpu | awk -F: '/^Thread\(s\) per core/{gsub(/ /,"",$2); print $2}')
    NODE_SOCKETS=${NODE_SOCKETS:-1}; NODE_CORES=${NODE_CORES:-$NODE_CPUS}; NODE_THREADS=${NODE_THREADS:-1}
    # Slurm counts CPUs = sockets x cores x threads; fall back to a flat layout if lscpu disagrees
    if (( NODE_SOCKETS * NODE_CORES * NODE_THREADS != NODE_CPUS )); then
        NODE_SOCKETS=1; NODE_CORES=$NODE_CPUS; NODE_THREADS=1
    fi
}

# NODE_MEM_MB: total memory; SLURM_MEM_MB: what Slurm may hand out (minus RESERVE_MB for the services)
detect_mem() {
    local reserve=${1:-0}
    NODE_MEM_MB=$(awk '/^MemTotal/{print int($2/1024)}' /proc/meminfo)
    SLURM_MEM_MB=$(( NODE_MEM_MB * 97 / 100 - reserve ))
    (( SLURM_MEM_MB > 512 )) || SLURM_MEM_MB=512
}

detect_net() {
    NODE_HOST=$(hostname -s)
    NODE_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
    NODE_CIDR=$(ip -o -f inet addr show 2>/dev/null | awk -v ip="$NODE_IP" '$4 ~ "^"ip"/" {print $4; exit}')
    if [[ -n $NODE_CIDR ]]; then
        NODE_CIDR=$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$NODE_CIDR")
    fi
}

# find_exe NAME [extra dirs...]: directory of the first executable NAME found (PATH, then common
# install prefixes of source builds); empty if none.
find_exe() {
    local name=$1; shift
    local p; p=$(command -v "$name" 2>/dev/null || true)
    if [[ -n $p ]]; then dirname "$(readlink -f "$p")"; return; fi
    local d
    for d in "$@" /opt /usr/local /shared/sw /home/*/Documents /home/*/opt /home/*/sw /home/*/apps; do
        [[ -d $d ]] || continue
        p=$(find "$d" -maxdepth 6 -type f -name "$name" -perm -u+x 2>/dev/null | head -1)
        if [[ -n $p ]]; then dirname "$p"; return; fi
    done
}

# detect_programs [extra dirs...]: <ID>_FOUND = bin directory of each source build (empty if none)
detect_programs() {
    VASP_FOUND=$(find_exe vasp_std "$@")
    QE_FOUND=$(find_exe pw.x "$@")
    CP2K_FOUND=$(find_exe cp2k.psmp "$@")
    ABINIT_FOUND=$(find_exe abinit "$@")
    LAMMPS_FOUND=$(find_exe lmp "$@")
    AIMS_FOUND=$(find_exe aims.x "$@")
}

print_programs() {
    local p v
    for p in VASP QE CP2K ABINIT LAMMPS AIMS; do
        v="${p}_FOUND"
        if [[ -n ${!v} ]]; then info "$(printf '%-7s %s' "$p" "${!v}")"; else info "$(printf '%-7s %s' "$p" "not found")"; fi
    done
    if [[ -n $QE_FOUND ]]; then
        warn "QE: the platform runs pw.x through QEpy (QE built as a Python module in the worker environment);"
        warn "    the pw.x command alone is not enough (docs/programs-and-data.md, 'Quantum ESPRESSO')"
    fi
}

# ------------------------------------------------------------------------------------ packages
BASE_PACKAGES="git curl gnupg ca-certificates build-essential gfortran pkg-config python3.12 python3.12-venv
python3.12-dev openssl chrony rsync cmake wget"
# Libraries the source-built programs link against; the same set on every node of a cluster.
RUNTIME_PACKAGES="openmpi-bin libopenmpi-dev libopenblas-dev libscalapack-openmpi-dev libfftw3-dev
libhdf5-openmpi-dev libxc-dev libnetcdff-dev"

apt_install() {
    local missing=() pkg
    for pkg in "$@"; do dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg"); done
    if (( ${#missing[@]} == 0 )); then ok "packages present"; return; fi
    info "installing: ${missing[*]}"
    run env DEBIAN_FRONTEND=noninteractive apt-get update -q
    run env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${missing[@]}"
}

# ------------------------------------------------------------------------------------ account
# ensure_user NAME [UID] [GID]: create the platform account (with fixed ids on a cluster)
ensure_user() {
    local name=$1 uid=${2:-} gid=${3:-}
    if id "$name" >/dev/null 2>&1; then
        [[ -z $uid || $(id -u "$name") == "$uid" ]] || die "$name exists with UID $(id -u "$name"), the cluster uses $uid"
        ok "account $name (uid $(id -u "$name"))"
        return
    fi
    if [[ -n $gid ]] && ! getent group "$name" >/dev/null; then run groupadd -g "$gid" "$name"; fi
    run useradd -m -s /bin/bash ${uid:+-u "$uid"} ${gid:+-g "$gid"} -c "Materials platform" "$name"
    ok "created account $name"
}

# ------------------------------------------------------------------------------------ MongoDB
install_mongodb() {
    if command -v mongod >/dev/null; then ok "MongoDB $(mongod --version | awk 'NR==1{print $3}')"; else
        info "installing MongoDB 8.0 from mongodb.org"
        run bash -c "curl -fsSL https://www.mongodb.org/static/pgp/server-8.0.asc | gpg --batch --yes -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor"
        run bash -c "echo 'deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu ${OS_CODENAME}/mongodb-org/8.0 multiverse' > /etc/apt/sources.list.d/mongodb-org-8.0.list"
        run apt-get update -q
        run env DEBIAN_FRONTEND=noninteractive apt-get install -y -q mongodb-org
    fi
    run systemctl enable --now mongod
    [[ $DRY_RUN -eq 1 ]] || for _ in $(seq 30); do mongosh --quiet --eval 'db.runCommand({ping:1}).ok' >/dev/null 2>&1 && break; sleep 1; done
}

mongo_auth_enabled() { grep -qE '^\s*authorization:\s*enabled' /etc/mongod.conf; }

# setup_mongodb_auth APP_DB QUEUE_DB: create the root and platform users once, then turn on
# authentication. Sets MPP_MONGO_PASSWORD for configure.py when it creates the platform user.
setup_mongodb_auth() {
    local app_db=$1 queue_db=$2
    if mongo_auth_enabled; then
        ok "MongoDB authentication is on"
        if ! grep -q '^MONGODB_URI=mongodb://[^:]*:[^@]*@' "$MPP_APP/.env" 2>/dev/null; then
            local pw
            [[ -t 0 ]] || die "MongoDB has authentication but .env has no password: set MONGODB_URI in $MPP_APP/.env"
            read -r -s -p "    password of MongoDB user ${MONGO_USER:-mpplatform}: " pw; echo
            export MPP_MONGO_PASSWORD=$pw
        fi
        return
    fi
    [[ $DRY_RUN -eq 1 ]] && { info "(dry-run) would create MongoDB users and enable authorization"; return; }
    local root_pw app_pw
    root_pw=$(openssl rand -base64 30 | tr -d '/+=' | cut -c1-32)
    app_pw=$(openssl rand -base64 30 | tr -d '/+=' | cut -c1-32)
    mongosh --quiet admin --eval "
      if (!db.getUser('admin')) db.createUser({user:'admin', pwd:'$root_pw', roles:['root']});
      const u = '${MONGO_USER:-mpplatform}';
      const roles = [{role:'readWrite', db:'$app_db'}, {role:'readWrite', db:'$queue_db'}];
      if (db.getUser(u)) db.updateUser(u, {pwd:'$app_pw', roles:roles}); else db.createUser({user:u, pwd:'$app_pw', roles:roles});
    " >/dev/null
    install -d -m 0700 /etc/mpp
    printf 'MongoDB root user: admin\npassword: %s\n' "$root_pw" >/etc/mpp/mongodb-admin.txt
    chmod 600 /etc/mpp/mongodb-admin.txt
    if grep -qE '^security:' /etc/mongod.conf; then
        sed -i '/^security:/a\  authorization: enabled' /etc/mongod.conf
    else
        printf '\nsecurity:\n  authorization: enabled\n' >>/etc/mongod.conf
    fi
    systemctl restart mongod
    sleep 3
    export MPP_MONGO_PASSWORD=$app_pw
    ok "MongoDB users created, authentication on (root password: /etc/mpp/mongodb-admin.txt)"
}

# ------------------------------------------------------------------------------------ Slurm
# write_slurm_conf FILE CLUSTER CONTROLLER PARTITION MAXTIME NODELINES...
# Each NODELINE: "name cpus sockets cores threads realmem_mb". DefMemPerCPU = smallest mem/cpu.
write_slurm_conf() {
    local file=$1 cluster=$2 controller=$3 partition=$4 maxtime=$5; shift 5
    local names=() defmem=0 line n c s co t m per
    {
        echo "# Generated by scripts/setup (Materials Modeling Platform) on $(date -I). docs/setup-*.md"
        echo "ClusterName=${cluster}"
        echo "SlurmctldHost=${controller}"
        echo "SlurmUser=slurm"
        echo "AuthType=auth/munge"
        echo "CredType=cred/munge"
        echo "SlurmctldPort=6817"
        echo "SlurmdPort=6818"
        echo "StateSaveLocation=/var/lib/slurm/slurmctld"
        echo "SlurmdSpoolDir=/var/lib/slurm/slurmd"
        echo "SlurmctldLogFile=/var/log/slurm/slurmctld.log"
        echo "SlurmdLogFile=/var/log/slurm/slurmd.log"
        echo "ReturnToService=2"
        echo "SchedulerType=sched/backfill"
        echo "SelectType=select/cons_tres"
        echo "SelectTypeParameters=CR_Core_Memory"
        echo "ProctrackType=proctrack/cgroup"
        echo "TaskPlugin=task/cgroup,task/affinity"
        echo "MpiDefault=pmix"
        echo "JobAcctGatherType=jobacct_gather/cgroup"
        for line in "$@"; do
            read -r n c s co t m <<<"$line"
            per=$(( m / c ))
            if (( defmem == 0 || per < defmem )); then defmem=$per; fi
        done
        echo "DefMemPerCPU=${defmem}"
        for line in "$@"; do
            read -r n c s co t m <<<"$line"
            echo "NodeName=${n} CPUs=${c} Sockets=${s} CoresPerSocket=${co} ThreadsPerCore=${t} RealMemory=${m} State=UNKNOWN"
            names+=("$n")
        done
        echo "PartitionName=${partition} Nodes=$(IFS=,; echo "${names[*]}") Default=YES MaxTime=${maxtime} State=UP"
    } >"$file"
}

write_cgroup_conf() {
    cat >"$1" <<'EOF'
# Generated by scripts/setup (Materials Modeling Platform)
CgroupPlugin=autodetect
ConstrainCores=yes
ConstrainRAMSpace=yes
ConstrainSwapSpace=yes
AllowedSwapSpace=0
EOF
}

# slurm_dirs: state and log directories owned by the slurm user
slurm_dirs() {
    run install -d -o slurm -g slurm -m 0755 /var/lib/slurm /var/lib/slurm/slurmctld /var/lib/slurm/slurmd /var/log/slurm
}

# pmix plugin present? (else MpiDefault=none)
slurm_fix_mpidefault() {
    local file=$1
    if ! ls /usr/lib/x86_64-linux-gnu/slurm-wlm/mpi_pmix*.so >/dev/null 2>&1 &&
       ! ls /usr/lib/x86_64-linux-gnu/slurm/mpi_pmix*.so >/dev/null 2>&1; then
        sed -i 's/^MpiDefault=pmix/MpiDefault=none/' "$file"
    fi
}

# ------------------------------------------------------------------------------------ platform
# python_envs: .venv-backend and .venv-frontend in MPP_APP (lock files + gunicorn)
python_envs() {
    local env req
    for env in backend frontend; do
        req="$MPP_APP/requirements/$env.lock"
        if [[ -x "$MPP_APP/.venv-$env/bin/gunicorn" ]]; then ok ".venv-$env"; continue; fi
        info "creating .venv-$env (several minutes)"
        as_user python3.12 -m venv "$MPP_APP/.venv-$env"
        as_user "$MPP_APP/.venv-$env/bin/pip" install -q --upgrade pip
        as_user "$MPP_APP/.venv-$env/bin/pip" install -q -r "$req" gunicorn
    done
}

# worker_env [ml]: the environment the jobs run in (same pinned versions as the backend)
worker_env() {
    local w=$MPP_WORKER_ENV
    if [[ -x $w/bin/jf && -x $w/bin/supervisord ]]; then ok "worker environment $w"; else
        info "creating the worker environment $w (several minutes)"
        as_user mkdir -p "$(dirname "$w")"
        as_user python3.12 -m venv "$w"
        as_user "$w/bin/pip" install -q --upgrade pip
        as_user "$w/bin/pip" install -q -r "$MPP_APP/requirements/worker.txt"
    fi
    if [[ ${1:-} == ml ]] && ! as_user "$w/bin/python" -c 'import chgnet, mace' 2>/dev/null; then
        info "adding ML force fields (CPU PyTorch, CHGNet, MACE)"
        as_user "$w/bin/pip" install -q torch --index-url https://download.pytorch.org/whl/cpu
        as_user "$w/bin/pip" install -q chgnet mace-torch
    fi
}

# platform_init: database indexes, catalog, administrator, jobflow-remote queue
platform_init() {
    local py="$MPP_APP/.venv-backend/bin/python" state
    as_user "$py" "$MPP_APP/backend/manage.py" check --deploy --fail-level ERROR >/dev/null
    as_user "$py" "$MPP_APP/backend/manage.py" setup_indexes >/dev/null
    as_user "$py" "$MPP_APP/backend/manage.py" seed_catalog >/dev/null
    ok "database indexes and catalog"
    if [[ $(as_user "$py" "$MPP_SETUP_DIR/platform_state.py" admins 2>/dev/null || echo 0) -gt 0 ]]; then
        ok "administrator account exists"
    else
        local name pw=""
        ask name "administrator user name" "admin"
        if [[ $ASSUME_YES -eq 1 || ! -t 0 ]]; then
            pw=$(openssl rand -base64 18 | tr -d '/+=')
            info "administrator password (shown once, change it after logging in): $pw"
        fi
        as_user env ADMIN_PASSWORD="$pw" "$py" "$MPP_APP/backend/manage.py" create_admin --username "$name" --full-name "Site Admin"
    fi
    state=$(as_user bash -c "source '$MPP_ETC/runner.env' && python '$MPP_SETUP_DIR/platform_state.py' queue" 2>/dev/null | tail -1)
    if [[ $state == ready ]]; then ok "jobflow-remote queue"; else
        as_user bash -c "source '$MPP_ETC/runner.env' && jf admin reset -y >/dev/null 2>&1"
        ok "jobflow-remote queue initialized"
    fi
}

# install_units: render (configure.py did) and enable the four user units
install_units() {
    run loginctl enable-linger "$MPP_USER"
    local uid; uid=$(id -u "$MPP_USER")
    [[ $DRY_RUN -eq 1 ]] || for _ in $(seq 20); do [[ -S /run/user/$uid/bus ]] && break; sleep 0.5; done
    as_user mkdir -p "$(getent passwd "$MPP_USER" | cut -d: -f6)/.config/systemd/user"
    as_user bash -c "cp '$MPP_ETC'/systemd/mpplatform-*.service ~/.config/systemd/user/"
    as_user systemctl --user daemon-reload
    as_user systemctl --user enable mpplatform-backend mpplatform-frontend mpplatform-ws mpplatform-runner >/dev/null 2>&1
    as_user systemctl --user restart mpplatform-backend mpplatform-frontend mpplatform-ws
    as_user systemctl --user restart mpplatform-runner || warn "the Runner did not start: journalctl --user -u mpplatform-runner"
    ok "services: $(as_user systemctl --user is-active mpplatform-backend mpplatform-frontend mpplatform-ws mpplatform-runner | paste -sd' ')"
}

# setup_nginx HOST: self-signed certificate (unless one exists) and the generated site
setup_nginx() {
    local host=$1 cert=/etc/ssl/certs/mpplatform.pem key=/etc/ssl/private/mpplatform.key san
    apt_install nginx openssl
    if [[ ! -s $cert ]]; then
        if [[ $host =~ ^[0-9.]+$ ]]; then san="IP:$host,DNS:$(hostname -s),DNS:localhost"; else san="DNS:$host,DNS:$(hostname -s),DNS:localhost"; fi
        run openssl req -x509 -nodes -newkey rsa:2048 -days 825 -keyout "$key" -out "$cert" -subj "/CN=$host" -addext "subjectAltName=$san"
        run chmod 600 "$key"
        warn "self-signed certificate for $host: replace $cert / $key with your CA's certificate for production"
    fi
    run install -m 0644 "$MPP_ETC/nginx-mpplatform.conf" /etc/nginx/sites-available/mpplatform
    run ln -sfn /etc/nginx/sites-available/mpplatform /etc/nginx/sites-enabled/mpplatform
    run rm -f /etc/nginx/sites-enabled/default
    run nginx -t -q
    run systemctl enable --now nginx
    run systemctl reload nginx
    ok "nginx: https://$host"
}

# setup_firewall [CIDR]: SSH and HTTPS for everyone; everything from the cluster network (if given)
setup_firewall() {
    apt_install ufw
    run ufw allow OpenSSH >/dev/null
    run ufw allow "Nginx Full" >/dev/null
    [[ -n ${1:-} ]] && run ufw allow from "$1" >/dev/null
    run ufw --force enable >/dev/null
    ok "firewall: SSH, 80, 443${1:+, all from $1}"
}

# ------------------------------------------------------------------------------------ cluster nodes
# expand_hostlist "node[01-04,07] gpu1": one name per line (Slurm's own expansion when available)
expand_hostlist() {
    local item
    for item in $*; do
        if command -v scontrol >/dev/null 2>&1; then scontrol show hostnames "$item" 2>/dev/null && continue; fi
        python3 - "$item" <<'EOF'
import re, sys
m = re.match(r"^(.*)\[([^\]]+)\](.*)$", sys.argv[1])
if not m:
    print(sys.argv[1]); sys.exit()
pre, body, post = m.groups()
for part in body.split(","):
    if "-" in part:
        a, b = part.split("-", 1)
        for i in range(int(a), int(b) + 1):
            print(f"{pre}{i:0{len(a)}d}{post}")
    else:
        print(f"{pre}{part}{post}")
EOF
    done
}

# node_hardware NAME: "cpus sockets cores threads mem_mb" over SSH (BatchMode), empty when unreachable
node_hardware() {
    ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new "$1" '
        c=$(getconf _NPROCESSORS_ONLN)
        s=$(lscpu | awk -F: "/^Socket\\(s\\)/{gsub(/ /,\"\",\$2); print \$2}")
        k=$(lscpu | awk -F: "/^Core\\(s\\) per socket/{gsub(/ /,\"\",\$2); print \$2}")
        t=$(lscpu | awk -F: "/^Thread\\(s\\) per core/{gsub(/ /,\"\",\$2); print \$2}")
        m=$(awk "/^MemTotal/{print int(\$2/1024)}" /proc/meminfo)
        echo "$c ${s:-1} ${k:-$c} ${t:-1} $m"' 2>/dev/null || true
}

# remote_root NAME: how to run commands as root on NAME ("ssh root@NAME", "ssh NAME sudo", or empty)
remote_root() {
    if ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new "root@$1" true 2>/dev/null; then
        echo "root@$1"
    elif ssh -o BatchMode=yes -o ConnectTimeout=5 "$1" sudo -n true 2>/dev/null; then
        echo "sudo:$1"
    fi
}
