# Slurm on Ubuntu: client (compute) nodes

This guide installs Slurm on the cluster's **compute nodes**: `slurmd`, which starts and watches the jobs, and munge.
Section 9 also covers **submit-only** machines that only need the commands, such as a login node or the platform
host. It is written for the HPC administrator, with root on every node.

Set up the head node first with [slurm-head-node.md](slurm-head-node.md), up to its section 9. Then repeat this
guide on every compute node, and finish with the head-node guide's section 10.

The examples use the platform's cluster: compute nodes `node01`–`node08` (16 cores and 32 GB each) and the head node
`head`. Replace the values marked `CHANGE`.

---

## 1. What runs on a compute node

| Component | Port | Purpose |
|---|---|---|
| `munged` | local socket | checks that messages come from the cluster (the shared key) |
| `slurmd` | 6818/tcp, from the head node | receives jobs from slurmctld, starts them as the user, enforces the cgroup limits |
| job steps (`srun`) | `SrunPortRange` | connect back to the `srun` that started them |
| programs and environments | — | QE, VASP, ABINIT, … and the platform's worker environment, from the shared file system |

---

## 2. Before you start

| Requirement | Check |
|---|---|
| The **same Ubuntu release** as the head node, so the same Slurm version (Ubuntu 24.04: Slurm 23.11; 22.04: 21.08) | `lsb_release -d` |
| The node's name resolves to its cluster address on every node, and it resolves `head` | `getent hosts head $(hostname -s)` |
| The same users with the same UID/GID as on the head node (LDAP with sssd) | `getent passwd <user>` gives the same line on the head node |
| The shared file systems at the same paths as on the head node: homes, job directories, `/SHARED` | `findmnt -t nfs,nfs4` (or the site's file system type) |
| Synchronized clocks | `timedatectl` shows "System clock synchronized: yes" |

```bash
sudo apt update
sudo apt install -y chrony
```

Create the `slurm` user **before** installing the packages, with the same UID/GID as on the head node
([slurm-head-node.md](slurm-head-node.md) section 3). Skip this if `slurm` comes from LDAP.

```bash
sudo groupadd --system --gid 64030 slurm                                  # CHANGE: the head node's IDs
sudo useradd --system --uid 64030 --gid slurm --home-dir /var/lib/slurm \
             --no-create-home --shell /usr/sbin/nologin slurm
id slurm                                                                  # same as on the head node
```

---

## 3. munge: the head node's key

```bash
sudo apt install -y munge
```

Copy the key from the head node over SSH, replacing the one the package may have created:

```bash
# on the head node, as root:
scp -p /etc/munge/munge.key root@node01:/etc/munge/munge.key             # CHANGE the node
```

```bash
# on the compute node:
sudo chown munge:munge /etc/munge/munge.key
sudo chmod 0400 /etc/munge/munge.key
sudo systemctl enable --now munge
sudo systemctl restart munge
munge -n | unmunge                          # STATUS: Success (0)
munge -n | ssh head unmunge                 # the head node accepts this node's credential
```

If the second test fails with "Invalid credential", the keys differ. If it fails with "Expired credential" or
"Rewound credential", the clocks differ.

---

## 4. Ubuntu 22.04 only: cgroups

Skip this section on Ubuntu 24.04.

Slurm 21.08 does not support the cgroup v2 that Ubuntu 22.04 uses. Do on this node what the head node's guide
chose in its section 7.2:
- **cgroup v1 (keeps the limits):**

  ```bash
  sudo sed -i 's/^GRUB_CMDLINE_LINUX="/&systemd.unified_cgroup_hierarchy=0 /' /etc/default/grub
  sudo update-grub && sudo reboot
  ```

  After the reboot, `stat -fc %T /sys/fs/cgroup` prints `tmpfs` (v1) instead of `cgroup2fs` (v2).
- **No cgroups:** nothing to do here; `slurm.conf` already says so.

---

## 5. slurmd and the node's hardware

```bash
sudo apt install -y slurmd slurm-client
slurmd -C
```

`slurmd -C` prints the node's real hardware, for example:

```
NodeName=node01 CPUs=16 Boards=1 SocketsPerBoard=1 CoresPerSocket=16 ThreadsPerCore=1 RealMemory=32091
```

Compare it with the `NodeName` line in the head node's `slurm.conf`:
- `CPUs`, `SocketsPerBoard`, `CoresPerSocket` and `ThreadsPerCore` must match.
- `RealMemory` in `slurm.conf` must be **at most** the reported value. Otherwise slurmctld drains the node with
  "Low RealMemory".
- If the nodes differ, give them separate `NodeName` lines on the head node.

---

## 6. Configuration

### 6.1 Copy the files from the head node

```bash
# on the head node, as root:
scp /etc/slurm/slurm.conf /etc/slurm/cgroup.conf root@node01:/etc/slurm/     # CHANGE the node
```

Both files must be byte-identical on every node: `sha256sum /etc/slurm/slurm.conf` gives the same value on the
node and on the head node. On Ubuntu 22.04 without cgroups there is no `cgroup.conf`.

### 6.2 Or configless mode

If the head node uses `SlurmctldParameters=enable_configless`
([slurm-head-node.md](slurm-head-node.md) section 8), don't copy anything. Tell slurmd where the controller is
instead. Ubuntu's `slurmd` unit reads its options from `/etc/default/slurmd`:

```bash
echo 'SLURMD_OPTIONS="--conf-server head"' | sudo tee /etc/default/slurmd       # CHANGE the head node's name
grep -E 'EnvironmentFile|ExecStart' /lib/systemd/system/slurmd.service          # check the unit uses it
```

slurmd then keeps a copy of the configuration under its spool directory and refreshes it on
`scontrol reconfigure`.

---

## 7. Start slurmd

```bash
sudo install -d -o slurm -g slurm -m 0755 /var/lib/slurm/slurmd /var/log/slurm
sudo systemctl enable --now slurmd
sudo systemctl status slurmd
sudo tail /var/log/slurm/slurmd.log
scontrol show node $(hostname -s) | grep -E 'State|RealMemory|CPUTot'
```

The node should show `State=IDLE`. A new node usually starts as `DOWN` or `UNKNOWN`; resume it once:

```bash
sudo scontrol update nodename=$(hostname -s) state=resume
```

slurmd runs as root: it has to start jobs as other users and manage their cgroups.

---

## 8. Firewall

The head node must reach slurmd. Nodes running a multi-node job must reach each other, and they must reach the
`srun` that started a step:

```bash
sudo ufw allow from 10.0.0.0/24 to any port 6818 proto tcp          # CHANGE subnet: slurmd
sudo ufw allow from 10.0.0.0/24 to any port 60001:63000 proto tcp   # SrunPortRange
sudo ufw status
```

MPI programs open their own connections between the nodes. If they fail on a node with ufw on, allow the whole
cluster network between compute nodes (`sudo ufw allow from 10.0.0.0/24`), or use a dedicated, firewall-free
cluster interface, as most sites do.

Test from the head node:

```bash
srun -w node01 hostname
srun -N8 hostname                           # once all nodes are up
```

---

## 9. Submit-only machines: login node, platform host

A machine that only submits and queries jobs runs **no slurmd**. It needs:
- the commands,
- the same munge key and `slurm.conf` as the cluster,
- the same users,
- the same shared file systems.

The platform host is such a machine when it is not the head node ([ubuntu-setup.md](ubuntu-setup.md) section 12.2).

1. Sections 2 and 3 of this guide: the users, the `slurm` user, clocks and munge with the head node's key.
2. The commands only, without slurmd:

   ```bash
   sudo apt install -y slurm-client
   ```

3. The configuration: copy `/etc/slurm/slurm.conf` from the head node (section 6.1). In configless mode, a
   submit-only host finds the controller only through a DNS SRV record (`_slurmctld._tcp`). Without one, copy
   the file anyway.
4. Network:
   - This machine must reach the head node on 6817 (slurmctld) and 6819 (slurmdbd, for `sacct`/`sreport`).
   - If users run `srun` here, the compute nodes must reach `SrunPortRange` on this machine.
5. Check:

   ```bash
   scontrol ping
   sinfo
   sbatch -N1 -t 00:02:00 --wrap hostname && squeue --me
   sacct -X --starttime today
   ```

---

## 10. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| slurmd exits at start | Read `/var/log/slurm/slurmd.log`, or run it in the foreground: `sudo slurmd -D -vvv`. Usual causes: this host's name has no `NodeName` line in `slurm.conf`, the spool directory is missing, or the cgroup setup does not match (section 4). |
| The node stays `DOWN`, "Not responding" | Port 6818 blocked from the head node, the name in `slurm.conf` resolves to the wrong address, or slurmd is not running. `scontrol ping` on the node checks the other direction. |
| Drained with "Low RealMemory" or "Low socket*core*thread count" | `slurm.conf` describes more than the node has. Compare with `slurmd -C` (section 5). |
| "Invalid authentication credential" | munge key differs from the head node's, or the clock is off (section 3). |
| "Node configuration differs from hardware" | `slurm.conf` differs between this node and the head node: compare `sha256sum` (section 6.1). |
| Jobs fail at once, as user "nobody" or "unknown user" | The user does not resolve on this node: `getent passwd <user>` (sssd/LDAP). |
| Jobs fail with "No such file or directory" for the working directory | The shared file system is not mounted at the same path here. |
| `srun` hangs after "job has been allocated resources" | `SrunPortRange` is blocked on the host where srun runs (section 8). |
| cgroup errors in slurmd.log on Ubuntu 22.04 | Section 4: the node still runs cgroup v2. |

---

## 11. Maintenance

- **Hold the Slurm packages** so a routine `apt upgrade` never changes the Slurm version on one node only:

  ```bash
  sudo apt-mark hold slurmd slurm-client slurm-wlm-basic-plugins munge
  ```

- **Maintenance on a node.**
  1. On the head node: `sudo scontrol update nodename=node03 state=drain reason="kernel update"`.
  2. Wait until `squeue -w node03` is empty.
  3. Do the work and reboot. With `ReturnToService=2` the node returns by itself once slurmd starts.
  4. If it doesn't, run `state=resume`.
- **Adding a node.**
  1. Do this guide on the new node.
  2. Add it to the `NodeName` and `PartitionName` lines on the head node.
  3. Copy `slurm.conf` to every node (or use configless mode).
  4. Restart slurmctld, then every slurmd.
- **Upgrades** go head node first, then the compute nodes ([slurm-head-node.md](slurm-head-node.md) section 11).
  A node must never run a newer Slurm than the controller.
