# Slurm on Ubuntu: the head node

This guide installs the Slurm **controller** on the cluster's head node: `slurmctld` (the scheduler), `slurmdbd`
(accounting) with MariaDB, and munge (authentication). It is written for the HPC administrator, with root on every
node. The compute nodes follow [slurm-client-node.md](slurm-client-node.md). Do this guide first, up to
section 9, then the client guide on every compute node, then section 10 here.

If the cluster already runs Slurm, you don't need this guide. Check the existing installation with
[ubuntu-setup.md](ubuntu-setup.md) section 12.1 instead.

The examples use the platform's cluster: 8 compute nodes `node01`–`node08`, each with 16 cores and 32 GB, and one head
node `head`. Replace the names, addresses and passwords marked `CHANGE` with the site's values.

---

## 1. What runs where

| Daemon | Node | Port | Purpose |
|---|---|---|---|
| `munged` | every node | local socket | signs and checks every Slurm message |
| `slurmctld` | head | 6817/tcp | the scheduler: queue, nodes, partitions |
| `slurmdbd` | head (or a separate database host) | 6819/tcp | accounting: users, accounts, QOS, job history |
| MariaDB | same host as slurmdbd | 3306, localhost only | slurmdbd's database |
| `slurmd` | every compute node | 6818/tcp | starts and watches the jobs ([slurm-client-node.md](slurm-client-node.md)) |
| `srun` | wherever users run it | `SrunPortRange` (section 6) | interactive steps; the nodes connect back to it |

The head node can also be the login node and the platform host ([ubuntu-setup.md](ubuntu-setup.md)). It does not
run jobs itself in this layout.

---

## 2. Before you start

Every item applies to **all** nodes: the head node and every compute node.

| Requirement | Why | Check |
|---|---|---|
| The **same Ubuntu release** everywhere | Each release ships one Slurm version (table below), and all daemons should run the same one. | `lsb_release -d` |
| Host names resolve everywhere, to the cluster network address | `slurm.conf` refers to nodes by name. | `getent hosts head node01` on every node |
| The same users with the same UID/GID | Jobs run as the submitting user on the compute node. Use the site's LDAP with sssd. | `getent passwd <user>` gives the same line on every node |
| A `slurm` system user with the **same UID/GID** everywhere | `SlurmUser`; created in section 3 before the packages. | `id slurm` |
| Synchronized clocks | munge credentials expire after 5 minutes. | `timedatectl` shows "System clock synchronized: yes" |
| A shared file system for homes and job directories | Jobs read and write their files on the compute nodes. | `findmnt` shows the same mounts on every node |
| Root SSH, or another way to copy files to the nodes | for the munge key and the configuration | |

**Slurm version per Ubuntu release:**

| Ubuntu | Slurm package | cgroups |
|---|---|---|
| 24.04 LTS | 23.11 | cgroup v2, supported: **recommended** |
| 22.04 LTS | 21.08 | Ubuntu uses cgroup v2, which Slurm 21.08 does not support (its cgroup v2 plugin arrived in 22.05). Section 7.2 has the two ways around it. |

Use 24.04 on new installations. Mixing releases between nodes mixes Slurm versions, which works only within
Slurm's compatibility rules (the controller must be the newest), so avoid it.

Install the clock service on every node now if it is not already there:

```bash
sudo apt update
sudo apt install -y chrony
```

---

## 3. The `slurm` user (every node)

Ubuntu's packages create a `slurm` user when none exists, with whatever system UID is free. That UID then differs
between nodes. Create the user yourself first, with one UID and GID chosen for the whole cluster. The example uses
`64030`; any free system ID works if it is the same everywhere:

```bash
sudo groupadd --system --gid 64030 slurm                                  # CHANGE the ID if taken
sudo useradd --system --uid 64030 --gid slurm --home-dir /var/lib/slurm \
             --no-create-home --shell /usr/sbin/nologin slurm
id slurm
```

If the site's LDAP already has a `slurm` user, use that one instead and skip this step.

---

## 4. munge (head node first)

munge authenticates every message between the daemons and the commands. All nodes must share **one key**.

```bash
sudo apt install -y munge
ls -l /etc/munge/munge.key
```

If the package did not create a key, create one:

```bash
sudo mungekey --create --verbose          # munge 0.5.14 and newer
sudo chown munge:munge /etc/munge/munge.key
sudo chmod 0400 /etc/munge/munge.key
sudo systemctl enable --now munge
munge -n | unmunge                        # STATUS: Success (0)
```

This key is the cluster's master secret: anyone who has it can submit jobs as any user. Copy it to the compute
nodes only over SSH ([slurm-client-node.md](slurm-client-node.md) section 3), never through a shared directory or
email.

---

## 5. MariaDB and slurmdbd (accounting)

Accounting stores the users, accounts, QOS and job history. The platform needs it: `sacct` and `sreport` for the
cluster pages, and the QOS that limits JupyterLab sessions ([hpc/admin/slurm-qos.md](../hpc/admin/slurm-qos.md)).

### 5.1 MariaDB

```bash
sudo apt install -y mariadb-server
sudo mysql_secure_installation          # no remote root login, remove the test database
```

Settings recommended by SchedMD for slurmdbd, in `/etc/mysql/mariadb.conf.d/90-slurmdbd.cnf`:

```ini
[mysqld]
bind-address=127.0.0.1
innodb_buffer_pool_size=1G
innodb_log_file_size=64M
innodb_lock_wait_timeout=900
```

```bash
sudo systemctl restart mariadb
sudo mysql
```

```sql
CREATE USER 'slurm'@'localhost' IDENTIFIED BY '<database password>';   -- CHANGE
GRANT ALL ON slurm_acct_db.* TO 'slurm'@'localhost';
FLUSH PRIVILEGES;
```

### 5.2 slurmdbd

```bash
sudo apt install -y slurmdbd
sudo install -d -o slurm -g slurm -m 0755 /var/log/slurm
```

`/etc/slurm/slurmdbd.conf`:

```ini
AuthType=auth/munge
DbdHost=localhost
SlurmUser=slurm
DebugLevel=info
LogFile=/var/log/slurm/slurmdbd.log
StorageType=accounting_storage/mysql
StorageHost=localhost
StorageUser=slurm
StoragePass=<database password>          # CHANGE
StorageLoc=slurm_acct_db
```

It holds the database password, so slurmdbd refuses to start unless only `slurm` can read it:

```bash
sudo chown slurm:slurm /etc/slurm/slurmdbd.conf
sudo chmod 0600 /etc/slurm/slurmdbd.conf
sudo systemctl enable --now slurmdbd
sudo systemctl status slurmdbd
sudo tail /var/log/slurm/slurmdbd.log    # "slurmdbd version ... started"
```

---

## 6. `slurm.conf`

```bash
sudo apt install -y slurmctld slurm-client
```

Get the compute nodes' exact hardware first: run `slurmd -C` on one compute node after its packages are installed
([slurm-client-node.md](slurm-client-node.md) section 5). It prints a line like:

```
NodeName=node01 CPUs=16 Boards=1 SocketsPerBoard=1 CoresPerSocket=16 ThreadsPerCore=1 RealMemory=32091
```

Write `/etc/slurm/slurm.conf`. It must be **identical on every node** (section 8):

```ini
# --- cluster ---------------------------------------------------------------------------------------------
ClusterName=mpcluster                                  # CHANGE: lowercase, no spaces; fixed once accounting has data
SlurmctldHost=head                                     # CHANGE: the head node's short host name
SlurmUser=slurm
AuthType=auth/munge
MpiDefault=none
ReturnToService=2                                      # a node that reboots cleanly comes back by itself

# --- ports and directories -------------------------------------------------------------------------------
SlurmctldPort=6817
SlurmdPort=6818
SrunPortRange=60001-63000                              # opened in the firewall for interactive srun
StateSaveLocation=/var/lib/slurm/slurmctld
SlurmdSpoolDir=/var/lib/slurm/slurmd
SlurmctldLogFile=/var/log/slurm/slurmctld.log
SlurmdLogFile=/var/log/slurm/slurmd.log

# --- processes and resources -----------------------------------------------------------------------------
ProctrackType=proctrack/cgroup                         # see section 7.2 on Ubuntu 22.04
TaskPlugin=task/cgroup,task/affinity
SchedulerType=sched/backfill
SelectType=select/cons_tres
SelectTypeParameters=CR_Core_Memory                    # cores and memory are both consumable
DefMemPerCPU=1900                                      # memory of a job that asks for none (see below)

# --- accounting --------------------------------------------------------------------------------------------
AccountingStorageType=accounting_storage/slurmdbd
AccountingStorageHost=head                             # CHANGE: where slurmdbd runs
AccountingStorageEnforce=associations,limits,qos
JobAcctGatherType=jobacct_gather/cgroup
JobAcctGatherFrequency=30
PriorityType=priority/multifactor

# --- nodes and partitions ---------------------------------------------------------------------------------
# From `slurmd -C`. RealMemory a little below the reported value leaves memory to the operating system.
NodeName=node[01-08] CPUs=16 Boards=1 SocketsPerBoard=1 CoresPerSocket=16 ThreadsPerCore=1 RealMemory=31000 State=UNKNOWN
PartitionName=batch Nodes=node[01-08] Default=YES MaxTime=48:00:00 State=UP     # CHANGE the name
```

If you have only one node, write

```ini
# Cluster identity
ClusterName=mat-vmware-virtual-platform
SlurmctldHost=mat-VMware-Virtual-Platform
SlurmUser=slurm
# Authentication
AuthType=auth/munge
CredType=cred/munge

# Ports
SlurmctldPort=6817
SlurmdPort=6818

# Directories
StateSaveLocation=/var/lib/slurm/slurmctld
SlurmdSpoolDir=/var/lib/slurm/slurmd

# Scheduling
SchedulerType=sched/backfill
SelectType=select/cons_tres
SelectTypeParameters=CR_Core_Memory

# Process tracking
ProctrackType=proctrack/cgroup
TaskPlugin=task/cgroup

# Compute node
NodeName=mat-VMware-Virtual-Platform CPUs=8 Boards=1 SocketsPerBoard=8 CoresPerSocket=1 ThreadsPerCore=1 RealMemory=5500 State=UNKNOWN

# Partition
PartitionName=debug Nodes=mat-VMware-Virtual-Platform Default=YES MaxTime=INFINITE State=UP
```

Notes on the values:
- **`DefMemPerCPU`.** With `CR_Core_Memory`, a job that requests no memory gets `DefMemPerCPU` per core. Without
  it, such a job takes the node's whole memory and blocks the node for everyone else. 1900 MB × 16 cores fits in
  `RealMemory=31000`. Keep `16 × DefMemPerCPU ≤ RealMemory`, because the platform requests whole nodes with
  `--ntasks-per-node=16` (`CLUSTER_CORES_PER_NODE`).
- **`MaxTime=48:00:00`** matches the platform's `CLUSTER_MAX_WALLTIME_HOURS=48`. Keep the two consistent.
- **Topology.** Copy the `Boards`, `SocketsPerBoard`, `CoresPerSocket` and `ThreadsPerCore` values from your own
  `slurmd -C` output. With hyper-threading on, `CPUs` is twice the cores; decide whether jobs may use both threads
  before writing the line.
- **`ClusterName`** cannot be changed once accounting has data for it.

---

## 7. `cgroup.conf`

cgroups keep each job inside the cores and memory it was given. The platform's JupyterLab limits rely on this.

### 7.1 Ubuntu 24.04 (Slurm 23.11, cgroup v2)

`/etc/slurm/cgroup.conf`, identical on every node:

```ini
CgroupPlugin=autodetect
ConstrainCores=yes
ConstrainRAMSpace=yes
ConstrainSwapSpace=yes
AllowedSwapSpace=0
```

### 7.2 Ubuntu 22.04 (Slurm 21.08)

Slurm 21.08 supports only cgroup v1, and Ubuntu 22.04 boots with cgroup v2. On **every node**, choose one:

1. **Switch the node back to cgroup v1** (keeps the limits). Add the parameter to `GRUB_CMDLINE_LINUX` in
   `/etc/default/grub`, then:

   ```bash
   sudo sed -i 's/^GRUB_CMDLINE_LINUX="/&systemd.unified_cgroup_hierarchy=0 /' /etc/default/grub
   sudo update-grub && sudo reboot
   ```

   `cgroup.conf`:

   ```ini
   CgroupAutomount=yes
   ConstrainCores=yes
   ConstrainRAMSpace=yes
   ConstrainSwapSpace=yes
   AllowedSwapSpace=0
   ```

2. **Run without cgroups**. There are then no core or memory limits per job, and the JupyterLab limits are not
   enforced by the nodes. In `slurm.conf`, write `ProctrackType=proctrack/linuxproc`, `TaskPlugin=task/affinity`
   and `JobAcctGatherType=jobacct_gather/linux`, and leave `cgroup.conf` out.

Upgrading to Ubuntu 24.04 removes the problem.

---

## 8. Keeping the configuration identical

`slurm.conf` and `cgroup.conf` must be the same on every node. Choose one way:

- **Copy them** to every node after each change, then run `sudo scontrol reconfigure` on the head node:

  ```bash
  for n in node0{1..8}; do                                  # CHANGE the node names
      scp /etc/slurm/slurm.conf /etc/slurm/cgroup.conf root@$n:/etc/slurm/
  done
  ```

- **Configless mode**: the compute nodes fetch the files from slurmctld at start-up, so there is nothing to copy.
  Add `SlurmctldParameters=enable_configless` to `slurm.conf` on the head node, and start each `slurmd` with
  `--conf-server head` ([slurm-client-node.md](slurm-client-node.md) section 6.2). Submit-only hosts still need a
  copy of `slurm.conf`, or a DNS SRV record for `_slurmctld._tcp`.

---

## 9. Start the controller and set up accounting

```bash
sudo install -d -o slurm -g slurm -m 0755 /var/lib/slurm/slurmctld /var/log/slurm
sudo sacctmgr -i add cluster mpcluster                      # the ClusterName from slurm.conf
sudo systemctl enable --now slurmctld
sudo systemctl status slurmctld
scontrol ping                                               # Slurmctld(primary) at head is UP
sudo tail /var/log/slurm/slurmctld.log
```

Accounts and users. With `AccountingStorageEnforce=associations`, **only users with an association can submit
jobs**:

```bash
sudo sacctmgr -i add account materials Description="Materials platform" Organization=mpp
sudo sacctmgr -i add user mpplatform Account=materials       # the platform's service account
sudo sacctmgr -i add user <person> Account=<their account>   # every other user
sacctmgr show assoc format=cluster,account,user,qos
```

The platform's JupyterLab QOS and account (`lab-interactive`, `mpp-lab`) are in
[hpc/admin/slurm-qos.md](../hpc/admin/slurm-qos.md). Users that the platform creates in LDAP also need an
association before they can start a session.

Now set up the compute nodes with [slurm-client-node.md](slurm-client-node.md). Come back for section 10 when they
are done.

---

## 10. Firewall and first jobs

Open the controller's ports to the cluster network only (`ufw` example; adapt the subnet):

```bash
sudo ufw allow from 10.0.0.0/24 to any port 6817 proto tcp          # CHANGE subnet: slurmctld
sudo ufw allow from 10.0.0.0/24 to any port 6819 proto tcp          # slurmdbd, for sacct from login hosts
sudo ufw allow from 10.0.0.0/24 to any port 60001:63000 proto tcp   # srun run on this node
sudo ufw status
```

When the nodes are up:

```bash
sinfo                                   # the 8 nodes, state idle
sudo scontrol update nodename=node[01-08] state=resume       # only if they show down or drain
srun -N8 hostname                       # eight host names
srun -n1 --mem=1G bash -c 'cat /proc/self/cgroup; nproc'     # 1 core in the job's cgroup
sbatch -N2 --ntasks-per-node=16 -t 00:05:00 --wrap 'srun hostname | sort | uniq -c'
sacct -X --starttime today              # the jobs, from accounting
```

Check the limits are enforced (with cgroups on): a job that allocates more than it requested must be killed.

```bash
srun -n1 --mem=500M python3 -c 'b = b"x" * (2 * 1024**3)'          # killed: out of memory (OOM)
```

Then connect the platform: [ubuntu-setup.md](ubuntu-setup.md) section 12.1 and
[hpc-connection.md](hpc-connection.md) sections 6–7.

---

## 11. Operation

| Task | Command |
|---|---|
| Apply a changed `slurm.conf` | copy it to every node (section 8), then `sudo scontrol reconfigure`. Adding or removing nodes needs `sudo systemctl restart slurmctld` and a restart of every slurmd. |
| Take a node out for maintenance | `sudo scontrol update nodename=node03 state=drain reason="maintenance"` (running jobs finish first) |
| Bring it back | `sudo scontrol update nodename=node03 state=resume` |
| Why is a node down? | `sinfo -R`, then `scontrol show node node03` |
| Why is a job pending? | `squeue -j <id> -o '%i %T %r'` |
| Logs | `/var/log/slurm/slurmctld.log`, `/var/log/slurm/slurmdbd.log` |

**Backups.**
- The accounting database: `sudo mysqldump --single-transaction slurm_acct_db > slurm_acct_db.sql`, nightly.
- `/etc/slurm/` and `/etc/munge/munge.key`. Store the key as securely as a password.
- `StateSaveLocation` (`/var/lib/slurm/slurmctld`) holds the queue. Losing it loses the queued and running jobs,
  not the accounting history.

**Upgrades.**
- Hold the packages, so that a routine `apt upgrade` never changes the Slurm version on one node only:

  ```bash
  sudo apt-mark hold slurmctld slurmdbd slurm-client slurm-wlm-basic-plugins munge
  ```

- To upgrade Slurm, which in practice happens with an Ubuntu release upgrade, follow this order:
  1. back up the database;
  2. upgrade `slurmdbd` and let it convert the database, which can take a while;
  3. upgrade `slurmctld`;
  4. upgrade the compute nodes, one partition at a time.

  The controller may be at most two major releases ahead of the nodes (three from Slurm 24.11 on). 21.08 → 23.11
  is two, so 22.04 → 24.04 works in this order.

---

## 12. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `slurmctld` exits at start | Read `/var/log/slurm/slurmctld.log`. Usual causes: `StateSaveLocation` missing or not owned by `slurm`, a typo in `slurm.conf`, or `SlurmctldHost` not this host's short name (`hostname -s`). |
| `slurmdbd`: "slurmdbd.conf file should be 600" | `chmod 0600` and `chown slurm:slurm` on `slurmdbd.conf` (section 5.2). |
| `sacctmgr`: "Connection refused" | slurmdbd is not running, or port 6819 is blocked. |
| `sbatch: error: Invalid account or account/partition combination specified` | The user has no association: `sacctmgr add user <user> Account=<account>` (section 9). |
| Nodes stay `down` with "Not responding" | slurmd not running on the node, port 6818 blocked, or the name in `slurm.conf` does not resolve to the node. See [slurm-client-node.md](slurm-client-node.md) section 10. |
| A node is drained with "Low RealMemory" | `RealMemory` in `slurm.conf` is higher than the node reports. Lower it below `slurmd -C`'s value and reconfigure. |
| "Invalid authentication credential" / "Zero Bytes were transmitted or received" | munge: different keys, or clocks out of sync. `munge -n \| ssh node01 unmunge` from the head node. |
| Every job takes a whole node | `DefMemPerCPU` is missing, so jobs without `--mem` take all of the node's memory (section 6). |
| "cgroup" errors in slurmd's log on Ubuntu 22.04 | Section 7.2. |
| `srun` hangs after the allocation | The nodes cannot connect back to `srun`: open `SrunPortRange` on the host where srun runs. |

---

## 13. Security checklist

- The munge key is mode 0400, owned by `munge`, copied only over SSH, and the same on every node.
- `slurmdbd.conf` is mode 0600, owned by `slurm`. MariaDB listens on 127.0.0.1 only.
- Ports 6817, 6818, 6819 and `SrunPortRange` are open to the cluster network only.
- `AccountingStorageEnforce=associations,limits,qos`: only registered users submit, and QOS limits hold.
- cgroups are on (sections 7.1/7.2), so a job cannot use more than it was given.
- Slurm packages are held (`apt-mark hold`) and upgraded deliberately, in the order of section 11.
