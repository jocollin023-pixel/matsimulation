# Setting up the platform on several nodes (HPC cluster)

This guide installs the platform on a small cluster of Ubuntu 24.04 machines:

- one **head node** runs the web server, MongoDB, the jobflow-remote Runner and the Slurm controller;
- the **compute nodes** run the calculations (`slurmd`);
- a **shared folder** holds the checkout, the worker environment, the data, the program builds and
  the job directories. Every node sees it at the same path.

For a single machine, see [setup-single-node.md](setup-single-node.md). For a cluster that already
has Slurm and a shared file system run by an HPC team, the same script works: it keeps a working
Slurm, and `--shared-mode existing` uses the existing file system.

```text
                     ┌──────────────── head node ────────────────┐
 browser ─https─►    │ nginx ─► frontend ─► backend ─► MongoDB    │
                     │ Runner ─sbatch─► slurmctld                 │
                     │ NFS server: /shared  (or a mount of it)    │
                     └────────┬───────────────────────────────────┘
                cluster network (e.g. 10.0.0.0/24)
        ┌─────────────────┬──────┴──────────┬─────────────────┐
     node01: slurmd    node02: slurmd     node03 ...         (each mounts /shared)
```

## 1. Requirements

| | Head node | Each compute node |
|---|---|---|
| OS | Ubuntu 24.04 | Ubuntu 24.04 (same Slurm version as the head node, so the same release) |
| Memory | 8 GB or more | what the calculations need |
| Disk | the shared folder: 200 GB or more for job directories and program builds (NFS mode) | the OS |
| Network | a fixed address on the cluster network, plus the address users reach | a fixed address on the cluster network |
| Access | `sudo` | root over SSH from the head node (best), or a person who can run one command as root |

- **Host names.** Each node must know the others' names. With DNS this is automatic. Otherwise the
  script asks for the missing addresses and writes them into `/etc/hosts` on every node.
- **Clocks.** munge needs synchronized clocks, so the scripts install `chrony`.
- **Same account everywhere.** The platform account (`mpplatform`) must have the same UID and GID
  on every node, because files on the shared folder are owned by numbers. The scripts create it
  with the same numbers on every node: UID 2000 by default, or the next free one.

## 2. The shared folder

Everything the jobs need must be at **the same path on every node**. The head node writes job
inputs, the compute nodes run in those directories, and the head node reads the results back. The
layout under `/shared` (change it with `--shared`):

```
/shared/
├── mpplatform/                     MPP_ROOT
│   ├── app/                        MPP_APP: the checkout, site/site.conf, site/generated/, data/, .env
│   ├── worker-env/                 the jobs' Python (built once, used by every node)
│   ├── jobs/single  jobs/multi     job run directories
│   └── var/                        Runner files, Python Lab
└── sw/                             program builds (VASP, QE, CP2K, ABINIT, LAMMPS) for all nodes
```

There are two ways to provide it.

### 2a. NFS from the head node (`--shared-mode nfs`, the default)

The head node exports a local directory and the compute nodes mount it. The script does this for
you. Here is what it does, for reference or for doing it by hand.

On the head node, as root:

```bash
apt install nfs-kernel-server
mkdir -p /shared
echo "/shared 10.0.0.0/24(rw,sync,no_subtree_check,root_squash)" >> /etc/exports   # your cluster network
systemctl enable --now nfs-server
exportfs -ra
exportfs -v                                       # shows the export
ufw allow from 10.0.0.0/24                         # if ufw is on: NFS (2049) and Slurm from the cluster
```

On each compute node, as root:

```bash
apt install nfs-common
mkdir -p /shared
echo "head01:/shared /shared nfs defaults,_netdev,hard 0 0" >> /etc/fstab
mount /shared
df -h /shared                                      # head01:/shared ...
sudo -u mpplatform touch /shared/mpplatform/.w && sudo -u mpplatform rm /shared/mpplatform/.w
```

Notes:

- `sync` and `hard` trade some speed for safety. A job never sees half-written files, and a node
  waits instead of failing while the server reboots.
- `root_squash`: root on a compute node is not root on the share. The files belong to
  `mpplatform`, and that is why the UIDs must match.
- **Put `/shared` on a large, separate disk** of the head node if you can (mount it at `/shared`
  before running the script). DFT job directories grow quickly.
- NFS through one head node suits a few to a few dozen nodes. For heavy I/O on bigger clusters, use
  a dedicated file server or a parallel file system (Lustre, BeeGFS, GPFS) with option 2b.

### 2b. An existing shared file system (`--shared-mode existing`)

If the cluster already has a shared file system mounted on every node (an NFS server,
Lustre, BeeGFS, GPFS, CephFS), give its path:

```bash
sudo scripts/setup/setup_cluster.sh --shared /lustre/mpp --shared-mode existing
```

- The path must be mounted at the same place on the head node and on every compute node before you
  start.
- The platform account must be able to write to it.
- The script does not export anything, and the compute-node script only checks that the path is
  mounted.

## 3. Quick start

On the head node, with a checkout anywhere. The script copies it to `/shared/mpplatform/app`:

```bash
git clone <repository> ~/MP && cd ~/MP
scripts/setup/setup_cluster.sh --detect                         # look; change nothing
sudo scripts/setup/setup_cluster.sh                             # interactive
```

**How the compute nodes are found:**

1. `--nodes-file FILE` (one host name per line), or `--nodes "node[01-08] gpu01"` (ranges allowed).
2. Otherwise, if Slurm already runs on the head node, the nodes it knows (`sinfo`), after you
   confirm.
3. Otherwise the script **asks you to type the node names**, for example `node[01-04]`.

For each node, the script then needs two things:

- **Address.** DNS or `/etc/hosts` provides it. If a name does not resolve, the script asks for its IP.
- **Hardware** (CPUs, sockets, cores per socket, threads per core, memory). The script tries Slurm
  first (`scontrol show node`), then SSH (`lscpu`, `/proc/meminfo`). If neither works it asks you,
  and pressing Enter reuses the previous node's values. On the node itself, `slurmd -C` prints the
  exact line.

Example session without Slurm or SSH keys:

```text
==> 2. Compute nodes
    No automatic node list (Slurm is not running here). Type the compute nodes' host names,
    separated by spaces; ranges like node[01-08] are allowed.
    compute nodes []: node[01-03]
    IP address of node01 (not resolvable) []: 10.0.0.11
    node01: not reachable over SSH (key login) -- type its hardware (Enter = same as the previous node)
      node01 CPUs [16]: 32
      node01 sockets [1]: 2
      node01 cores per socket [16]: 16
      node01 threads per core [1]:
      node01 memory (MB) [15800]: 128000
    ...
```

Non-interactive, when everything is known:

```bash
sudo scripts/setup/setup_cluster.sh --nodes "node[01-08]" --shared /shared --shared-mode nfs \
     --public-host mpp.example.org --partition batch --max-walltime 48 --push --yes
```

### Options

| Option | Use |
|---|---|
| `--user NAME`, `--uid N` | platform account and its UID/GID (default `mpplatform`, 2000 or the next free id) |
| `--shared DIR`, `--shared-mode nfs\|existing` | the shared folder (section 2) |
| `--network CIDR` | the cluster network for the NFS export and the firewall (default: the head node's network) |
| `--nodes "LIST"`, `--nodes-file FILE` | the compute nodes |
| `--head-compute` | the head node runs jobs too (keeps 4 GB of its memory for the services) |
| `--partition NAME`, `--max-walltime HOURS` | Slurm partition and its time limit (default `batch`, 48) |
| `--push` / `--no-push` | set up the compute nodes over SSH, or not (default: ask, when SSH works) |
| `--ml`, `--vasp-potcars PATH`, `--cp2k-data DIR`, `--search DIR`, `--public-host HOST` | as in the single-node script |
| `--reconfigure`, `--reconfigure-slurm`, `--skip-data`, `--no-firewall`, `--dry-run`, `--yes` | as in the single-node script |

## 4. What the script does on the head node

| Step | What happens |
|---|---|
| 1. Head node | Detects the OS, CPUs, memory, network, and whether Slurm already runs |
| 2. Compute nodes | The node list, addresses and hardware (section 3) |
| 3. Shared folder | Chooses NFS or an existing file system (asks if not given) |
| 4. Packages, account | Compilers and libraries, munge and Slurm; the platform account with a fixed UID/GID; `/etc/hosts` entries |
| 5. Shared folder | NFS export (2a); `/shared/mpplatform` and `/shared/sw`; copies the checkout to `/shared/mpplatform/app` |
| 6. Slurm controller | Keeps a working Slurm. Otherwise writes `slurm.conf` (one `NodeName` line per node, `DefMemPerCPU`, `MpiDefault=pmix`, cgroups), creates the munge key, starts `slurmctld` |
| 7. Compute node bundle | `/root/mpp-node-bundle.tar.gz` (section 5); pushed to each node over SSH when root or sudo works |
| 8. MongoDB | MongoDB 8.0 with authentication on the head node (only the head node uses it) |
| 9. Site configuration | `site/site.conf` with `MPP_MODE=cluster`, the shared paths, `CORES_PER_NODE` = the smallest node, `MAX_NODES` = number of nodes |
| 10. Python environments | `.venv-backend`, `.venv-frontend`, and the worker environment on the shared folder |
| 11. Configuration files | `configure.py` ([programs-and-data.md](programs-and-data.md)) |
| 12. Programs' data | `prepare_data.py` into `/shared/mpplatform/app/data` |
| 13. Platform database | Indexes, catalog, administrator, jobflow-remote queue |
| 14. Services | The platform services, nginx and HTTPS; ufw allows SSH, 80, 443 and everything from the cluster network |
| 15. Check | A test job on all nodes that are up, which sources `mpp-env.sh` from the shared folder; then `check_head_node.py` |

The compute nodes need **neither MongoDB access nor the web services**. The Runner on the head node
submits the jobs and reads their results from the shared folder.

## 5. Setting up the compute nodes

The bundle `/root/mpp-node-bundle.tar.gz` contains:

- `setup_compute_node.sh` and `lib.sh`
- `node.conf`: controller name, shared folder, NFS server, the platform account's UID/GID
- `slurm.conf`, `cgroup.conf`
- the **munge key**
- `hosts`

It is readable only by root, because the munge key lets anyone with it run jobs as any user.

- **Automatic.** If the head node can reach a node as `root@node` or as a user with `sudo` over SSH,
  the script offers to copy the bundle and run it there.
- **By hand**, for nodes without SSH access. Copy the bundle by `scp`, a USB stick or the
  provisioning system, then run on the node, as root:

  ```bash
  tar xzf mpp-node-bundle.tar.gz
  bash mpp-node-bundle/setup_compute_node.sh          # --yes to skip the questions
  ```

On each node the bundle script does the following, and it is safe to run again:

1. Adds the cluster's host names to `/etc/hosts` where DNS does not know them.
2. Installs munge, slurmd, the NFS client, chrony, Python 3.12 and the same libraries as the head
   node (OpenMPI, OpenBLAS, ScaLAPACK, FFTW, HDF5, libxc, netCDF). The source-built programs on
   `/shared/sw` load these at run time.
3. Creates the platform account with the cluster's UID and GID.
4. Adds the NFS line to `/etc/fstab` and mounts `/shared`. In `existing` mode it only checks that
   the path is mounted.
5. Installs the munge key, `slurm.conf` and `cgroup.conf`, starts munge and slurmd, and checks the
   munge key against the controller.
6. Opens ufw to the cluster network, if ufw is active.

Then, on the head node:

```bash
sinfo -N -l                                          # every node "idle"
sudo scontrol update nodename=node[01-03] state=resume   # if a node is "down" after its first start
srun -N3 hostname                                    # one line per node
```

A node is `down` with the reason `Low RealMemory` or `Low CPUs` when its line in `slurm.conf`
promises more than the node has. Compare it with `slurmd -C` on that node. Fix the `NodeName` line
in `/etc/slurm/slurm.conf` on the head node, copy the file to every node, and run
`sudo scontrol reconfigure`.

## 6. Programs

Build each program **once, on the shared folder** (`/shared/sw`), as the platform user, following
[programs-and-data.md](programs-and-data.md), section 4. Every compute node then runs the same
binaries, linked against the same Ubuntu libraries that the bundle installed on each node.

```bash
sudo -iu mpplatform
cd /shared/mpplatform/app
nano site/site.conf                         # e.g. VASP_BIN=/shared/sw/vasp.6.4.3/bin
python3 scripts/setup/configure.py
python3 scripts/setup/prepare_data.py --vasp-potcars ~/potpaw_PBE.54.tar.gz
systemctl --user restart mpplatform-runner
```

Build on a compute node (`srun -N1 --pty bash`) when the head node has a different CPU type, and
use matching `-march` flags. A build for the head node's newer CPU can crash with "illegal
instruction" on older compute nodes.

To test a program on the nodes, run a short job through the platform's environment:

```bash
srun -N2 --ntasks-per-node=4 bash -c 'source /shared/mpplatform/app/site/generated/mpp-env.sh &&
    source /shared/mpplatform/app/site/generated/programs/cp2k.sh && echo $(hostname) $ATOMATE2_CP2K_CMD && which cp2k.psmp'
```

## 7. First login and calculation

As in [setup-single-node.md](setup-single-node.md), section 5:

1. Open `https://<PUBLIC_HOST>` and log in as the administrator.
2. On the Catalog admin page, disable the programs that are not installed and validate the
   properties you want to offer.
3. Submit a small static calculation.

With more than one node, also try a property with a **multi-node** profile. It runs through the
`vasp_multi` worker.

## 8. Adding a node later

1. Set up the node's OS and network, and make sure that `hostname -s` is its final name.
2. On the head node, add a `NodeName=` line for it (copy one and adjust it to `slurmd -C` of the new
   node), and add the node to the partition's `Nodes=` in `/etc/slurm/slurm.conf`.
3. Rebuild the bundle so that it carries the new `slurm.conf`:
   `sudo scripts/setup/setup_cluster.sh --nodes "<all nodes>" --no-push`. This keeps everything
   else. Alternatively, copy `/etc/slurm/slurm.conf` into `/root/mpp-node-bundle/` and re-tar it.
4. Copy the new `slurm.conf` to the existing nodes, and run the bundle on the new node.
5. Run `sudo scontrol reconfigure` and update `MAX_NODES` in `site.conf` (then `configure.py`).

## 9. Daily use and troubleshooting

Daily use is the same as on one node ([setup-single-node.md](setup-single-node.md), section 6).
These are the things specific to a cluster:

| Symptom | Cause and fix |
|---|---|
| Jobs `FAILED` at once; `queue.err` has `No such file or directory` for `/shared/...` | `/shared` is not mounted on that node: `findmnt /shared`, `mount /shared` |
| Files on `/shared` show as owned by a number, or `Permission denied` | The UID/GID of `mpplatform` differs on that node: `id mpplatform` on each node must match |
| Node `down`, reason `Not responding` | slurmd is not running, or the firewall blocks it: `systemctl status slurmd` on the node; `ufw allow from <cluster network>` on both sides |
| `Invalid credential` / munge errors | Different munge keys, or clocks out of sync: copy `/etc/munge/munge.key` from the head node; `chronyc tracking` |
| Node `down`, reason `Low RealMemory` | `slurm.conf` promises more memory than `slurmd -C` reports; lower `RealMemory` (section 5) |
| `slurmd` refuses to start: version mismatch | The node runs another Ubuntu release; use the same release on every node |
| MPI jobs over several nodes hang | The nodes block each other's random ports: allow the whole cluster network in ufw on every node (the bundle does this) |
| Head node slow during big runs | NFS is the bottleneck: move job directories to a file server or parallel file system (2b) |
| `illegal instruction` | The program was built for a newer CPU than the node's: rebuild on a compute node (section 6) |
